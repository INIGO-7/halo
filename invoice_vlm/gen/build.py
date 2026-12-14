"""Build one split of the synthetic invoice corpus: page images, labels.jsonl, the Halo SFT-VLM jsonl and a parquet
with the images embedded.

    python -m invoice_vlm.gen.build --version v0 --split train --n 100 --seed 0
    python -m invoice_vlm.gen.build --version v0 --split fresh_eval --families heldout --mix test --n 500 --seed 7
"""

import argparse
import collections
import dataclasses
import hashlib
import json
import logging
import multiprocessing as mp
import os
import random
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

import jsonschema
import numpy as np
from datasets import Dataset, Features, Image, List, Value
from faker import Faker

from invoice_vlm.gen import distributions
from invoice_vlm.gen.arithmetic import verify_label_arithmetic
from invoice_vlm.gen.degrade import CHANNELS, degrade, draw_dpi
from invoice_vlm.gen.distributions import Profile, choose_family, load_profile, use_profile
from invoice_vlm.gen.layout import (
    DENSITIES,
    Family,
    build_context,
    eligible_families,
    initial_density,
    printed_document,
    render_html,
    sample_layout,
    select_families,
)
from invoice_vlm.gen.legibility import assess, key_cap_px
from invoice_vlm.gen.overlays import apply_overlays
from invoice_vlm.gen.render import ChromiumRenderer, rasterize
from invoice_vlm.gen.semantic import Document, expected_ticket_share, sample_document
from invoice_vlm.gen.sheets import place_on_sheet, purchase_of
from invoice_vlm.gen.visibility import check_fields

logger = logging.getLogger(__name__)

PACKAGE_DIR = Path(__file__).resolve().parent.parent
SCHEMA = json.loads((PACKAGE_DIR / "schema_v2.json").read_text(encoding="utf-8"))
PROMPT_FILE = "prompt_v4.txt"
PROMPT = (PACKAGE_DIR / PROMPT_FILE).read_text(encoding="utf-8").strip()
MIX_PRESETS = {"train": (0.4, 0.3, 0.3), "test": (0.7, 0.2, 0.1)}
MAX_ATTEMPTS = 6
MAX_KIND_DRAWS = 3000
VALIDATION_SAMPLES = 10
MAX_VALIDATION_FAILURES = 2  # isolated text-layer misses are resampled; more means a broken template
PHOTO_SHARE_OF_TICKETS = 0.75
TICKET_DIGITAL_SHARE = 0.04
DATA_ROOT_ENV = "INVOICE_DATA_ROOT"
A4_WIDTH_MM = 210

worker_state: dict = {}


class SampleRejected(Exception):
    pass


class IllegibleSample(SampleRejected):
    """A rendered sample whose key fields the model could not read; its replacement keeps the ``channel``."""

    def __init__(self, channel: str, legibility: dict) -> None:
        super().__init__(f"illegible {channel}: {legibility}")
        self.channel = channel


@dataclass(frozen=True)
class SampleTask:
    seed: int
    split: str
    index: int
    families: tuple[Family, ...]
    mix: tuple[float, float, float]
    out_dir: str | None
    reject_illegible: bool = False


def derive_seed(*parts) -> int:
    """A 63-bit seed from the global seed and a path of names; each layer of each sample gets its own."""
    digest = hashlib.sha256("/".join(str(p) for p in parts).encode()).digest()
    return int.from_bytes(digest[:8], "big") >> 1


def channel_probabilities(mix: tuple[float, float, float], ticket_share: float, ticket: bool) -> list[float]:
    """Per-kind channel weights whose average over the expected ticket share is exactly ``mix`` (when the mix allows
    it); tickets take as much of the photo share as they can, up to ``PHOTO_SHARE_OF_TICKETS``, are digital at most
    ``TICKET_DIGITAL_SHARE`` of the time (real PDFs almost never are tickets) and are scanned otherwise."""
    digital, scan, photo = mix
    if ticket_share <= 0:
        return list(mix)
    t_photo = min(PHOTO_SHARE_OF_TICKETS, photo / ticket_share)
    t_digital = min(TICKET_DIGITAL_SHARE, digital / ticket_share)
    t_scan = 1 - t_photo - t_digital
    if ticket:
        return [t_digital, t_scan, t_photo]
    if ticket_share >= 1:
        return list(mix)
    inv = [(m - ticket_share * t) / (1 - ticket_share) for m, t in zip(mix, (t_digital, t_scan, t_photo), strict=True)]
    inv = [max(v, 0.0) for v in inv]
    total = sum(inv)
    return [v / total for v in inv]


def _init_worker(profile: Profile | None = None) -> None:
    use_profile(profile or Profile())
    worker_state["renderer"] = ChromiumRenderer()
    worker_state["faker"] = Faker("es_ES")
    worker_state["validator"] = jsonschema.Draft202012Validator(SCHEMA)


def _draw_document(seed: int, families: tuple[Family, ...]) -> tuple[Document, int, list[Family]]:
    """The first semantic draw some of ``families`` can print, its seed and those families."""
    fake = worker_state["faker"]
    for draw in range(MAX_KIND_DRAWS):
        layer_seed = derive_seed(seed, "semantic", draw)
        fake.seed_instance(layer_seed)
        doc = sample_document(random.Random(layer_seed), fake)
        eligible = eligible_families(doc, families)
        if eligible:
            return doc, layer_seed, eligible
    names = sorted(f.name for f in families)
    raise RuntimeError(f"No document printable by {names} in {MAX_KIND_DRAWS} semantic draws")


def _make_sample(
    sample_seed: int,
    families: tuple[Family, ...],
    mix: tuple[float, float, float],
    channel: str | None = None,
    reject_illegible: bool = False,
) -> dict:
    """Render one sample, or raise SampleRejected if its label, arithmetic or visibility check fails, and with
    ``reject_illegible`` IllegibleSample if the model could not read it (``legibility``)."""
    kinds = {f.kind for f in families}
    doc, semantic_seed, eligible = _draw_document(sample_seed, families)
    kind = doc.kind

    layout_seed = derive_seed(sample_seed, "layout")
    layout_rng = random.Random(layout_seed)
    family = choose_family(layout_rng, eligible)
    params = sample_layout(family, layout_rng)
    if params.get("date_format") == "en_mdy_slash" and doc.supplier.address_lines[-1:] != ("United States",):
        params["date_format"] = "en_dmy_slash"  # only a US issuer writes month first; elsewhere 04/06 is 4 June
    narrow = "width_mm" in params  # a till roll: tickets and card vouchers
    printed = printed_document(doc, family, params)
    label = printed.label()
    schema_errors = [e.message for e in worker_state["validator"].iter_errors(label)]
    arithmetic_errors = []
    gd = str(printed.global_discount_pct) if printed.global_discount_pct is not None else None
    if kind != "no_factura":
        arithmetic_errors = verify_label_arithmetic(
            label, prices_include_vat=printed.prices_include_vat, global_discount_pct=gd
        )
    if schema_errors or arithmetic_errors:
        raise SampleRejected(f"label: {schema_errors + arithmetic_errors}")

    render_seed = derive_seed(sample_seed, "render")
    render_rng = np.random.default_rng(render_seed)
    ticket_share = expected_ticket_share() if "ticket" in kinds else 0.0
    if channel is None:
        channel = str(render_rng.choice(CHANNELS, p=channel_probabilities(mix, ticket_share, narrow)))
    if params.get("screen"):  # a screen is shared as a screenshot at the device's width, never scanned or shot
        channel = "digital"
    dpi = draw_dpi(channel, render_rng, narrow)
    fit_width = params["width_mm"] if narrow else (A4_WIDTH_MM if printed.multipage else None)
    if "screen_width_px" in params:  # a screenshot keeps the device's pixel width, never a print resolution
        dpi = max(dpi, round(params["screen_width_px"] * 25.4 / (fit_width or params["screen_width_mm"])))
    for density in DENSITIES[DENSITIES.index(initial_density(len(printed.lines))) :]:
        html = render_html(family, build_context(printed, params, density))
        page = rasterize(worker_state["renderer"].pdf(html, fit_width), dpi)
        if page.n_pages == 1:
            break
    fields = check_fields(page.text, page.char_boxes, printed, params)
    if page.n_pages != 1 or fields.missing:
        raise SampleRejected(f"{family.name}: pages={page.n_pages} missing={fields.missing[:8]}")
    overlay_seed = derive_seed(sample_seed, "overlay")
    image, overlays = apply_overlays(
        page.image,
        channel,
        narrow,
        list(fields.field_boxes),
        page.image.width / (fit_width or A4_WIDTH_MM),
        doc.issue_date,
        np.random.default_rng(overlay_seed),
    )
    sheet_seed = derive_seed(sample_seed, "sheet")
    keep_box, sheet = fields.keep_box, None
    if channel == "scan" and kind == "ticket":
        image, keep_box, sheet = place_on_sheet(
            image, keep_box, image.width / fit_width, purchase_of(doc), np.random.default_rng(sheet_seed)
        )
    image_bytes, ext, degradation = degrade(
        image,
        channel,
        render_rng,
        narrow,
        keep_box,
        fields.min_char_px,
        distributions.active_profile.hard_share,
    )
    legibility = assess(
        key_cap_px(page.text, page.glyph_heights, fields.field_spans),
        channel,
        degradation,
        tuple(degradation["output_size"]),
    )
    if reject_illegible and legibility["illegible"]:
        raise IllegibleSample(channel, legibility)
    return {
        "label": label,
        "image_bytes": image_bytes,
        "ext": ext,
        "metadata": {
            "channel": channel,
            "template_family": family.name,
            "family_split": family.split,
            "kind": kind,
            "seed": {
                "sample": sample_seed,
                "semantic": semantic_seed,
                "layout": layout_seed,
                "render": render_seed,
                "overlay": overlay_seed,
            },
            "sector": doc.sector,
            "activity": doc.activity,
            "regime": doc.regime,
            "currency": doc.currency,
            "nonfiscal_type": (doc.extra.get("nonfiscal") or {}).get("type"),
            "unprinted": sorted(doc.unprinted),
            "document_type": doc.document_type,
            "n_lines": len(doc.lines),
            "prices_include_vat": doc.prices_include_vat,
            "vat_rounding": doc.vat_rounding,
            "global_discount_pct": gd,
            "dpi": dpi,
            "density": density,
            "layout": {k: v for k, v in params.items() if k != "words"},
            "overlays": overlays,
            "sheet": sheet,
            "degradation": degradation,
            "legibility": legibility,
            "illegible": legibility["illegible"],
        },
    }


def _run_task(task: SampleTask) -> dict:
    errors = []
    channel = None
    for attempt in range(MAX_ATTEMPTS):
        sample_seed = derive_seed(task.seed, task.split, task.index, attempt)
        try:
            sample = _make_sample(sample_seed, task.families, task.mix, channel, task.reject_illegible)
        except IllegibleSample as exc:
            errors.append(str(exc))
            channel = exc.channel  # the replacement keeps the channel mix
            continue
        except SampleRejected as exc:
            errors.append(str(exc))
            continue
        sample["metadata"]["attempts"] = attempt + 1
        sample_id = f"{task.split}-{task.seed}-{task.index:06d}"
        image_path = Path(task.out_dir) / "images" / f"{sample_id}.{sample.pop('ext')}"
        image_path.write_bytes(sample.pop("image_bytes"))
        return {"id": sample_id, "image": str(image_path), **sample, "rejections": errors}
    raise RuntimeError(f"Sample {task.split}/{task.index} rejected {MAX_ATTEMPTS} times: {errors}")


def _validate_family(args: tuple[Family, int]) -> dict:
    family, seed = args
    failures = []
    for i in range(VALIDATION_SAMPLES):
        try:
            _make_sample(derive_seed(seed, "validate", family.name, i), (family,), (1.0, 0.0, 0.0), channel="digital")
        except SampleRejected as exc:
            failures.append(str(exc))
    return {"family": family.name, "kind": family.kind, "split": family.split, "failures": failures}


def validate_families(pool, families: tuple[Family, ...], seed: int) -> tuple[tuple[Family, ...], list[dict]]:
    """Render every family ``VALIDATION_SAMPLES`` times; a family with more than ``MAX_VALIDATION_FAILURES``
    failures is dropped."""
    report = pool.map(_validate_family, [(f, seed) for f in families])
    passed = {r["family"] for r in report if len(r["failures"]) <= MAX_VALIDATION_FAILURES}
    return tuple(f for f in families if f.name in passed), report


def sft_messages(image: str | None, label: dict) -> list[dict]:
    """The Halo SFT-VLM conversation; every part carries the same keys so ``datasets`` loads them as one struct."""
    return [
        {
            "role": "user",
            "content": [
                {"type": "image", "image": image, "text": None},
                {"type": "text", "image": None, "text": PROMPT},
            ],
        },
        {
            "role": "assistant",
            "content": [
                {"type": "text", "image": None, "text": json.dumps(label, ensure_ascii=False, separators=(",", ":"))}
            ],
        },
    ]


def write_parquet(records: list[dict], path: Path, cache_dir: Path) -> None:
    """One parquet file with the images embedded as bytes; the conversation's image part is a placeholder that
    Halo fills from the ``images`` column (``images_field: images``)."""
    part = {"type": Value("string"), "image": Value("string"), "text": Value("string")}
    features = Features(
        {
            "id": Value("string"),
            "messages": List({"role": Value("string"), "content": List(part)}),
            "images": List(Image()),
            "metadata": Value("string"),
        }
    )

    def rows():
        for r in records:
            yield {
                "id": r["id"],
                "messages": sft_messages(None, r["label"]),
                "images": [{"bytes": Path(r["image"]).read_bytes(), "path": None}],
                "metadata": json.dumps(r["metadata"], ensure_ascii=False),
            }

    ds = Dataset.from_generator(rows, features=features, cache_dir=str(cache_dir))
    ds.to_parquet(str(path))


def _distribution(records: list[dict]) -> dict:
    meta = [r["metadata"] for r in records]

    def count(key):
        return dict(sorted(collections.Counter(m[key] for m in meta).items()))

    buckets = collections.Counter(
        "1-5" if m["n_lines"] <= 5 else "6-15" if m["n_lines"] <= 15 else "16-30" if m["n_lines"] <= 30 else "31+"
        for m in meta
    )
    return {
        "channel": count("channel"),
        "template_family": count("template_family"),
        "family_split": count("family_split"),
        "severity": dict(sorted(collections.Counter(m["degradation"].get("severity", "clean") for m in meta).items())),
        "regime": count("regime"),
        "sector": count("sector"),
        "activity": dict(sorted(collections.Counter(m["activity"] or "-" for m in meta).items())),
        "document_type": count("document_type"),
        "nonfiscal_type": dict(
            sorted(collections.Counter(m["nonfiscal_type"] for m in meta if m["nonfiscal_type"]).items())
        ),
        "currency": count("currency"),
        "unprinted": dict(sorted(collections.Counter(f for m in meta for f in m["unprinted"]).items())),
        "n_lines": dict(sorted(buckets.items())),
        "overlays": dict(sorted(collections.Counter(o["type"] for m in meta for o in m["overlays"]).items())),
        "rejections": sum(len(r["rejections"]) for r in records),
        "illegible_marked": sum(m["illegible"] for m in meta),
        "illegible_replaced": dict(
            sorted(
                collections.Counter(
                    e.split(":")[0] for r in records for e in r["rejections"] if e.startswith("illegible")
                ).items()
            )
        ),
    }


def _parse_mix(value: str) -> tuple[float, float, float]:
    if value in MIX_PRESETS:
        return MIX_PRESETS[value]
    parts = tuple(float(v) for v in value.split(","))
    if len(parts) != 3 or min(parts) < 0 or sum(parts) <= 0:
        raise argparse.ArgumentTypeError(f"--mix takes 'train', 'test' or three weights digital,scan,photo: {value!r}")
    return tuple(v / sum(parts) for v in parts)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", required=True)
    parser.add_argument("--split", default="train")
    parser.add_argument("--n", type=int, required=True)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--families", choices=("train", "heldout", "all"), default=None,
                        help="template families to draw from; default heldout for a split named test_heldout or "
                             "fresh_eval, else train")  # fmt: skip
    parser.add_argument("--family-names", nargs="*", default=(), help="narrow --families to these names")
    parser.add_argument("--mix", type=_parse_mix, default=None, help="train (40/30/30), test (70/20/10) or d,s,p")
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2)))
    parser.add_argument(
        "--out-root", type=Path, default=None, help=f"default ${DATA_ROOT_ENV} or ~/halo-data/invoices"
    )
    parser.add_argument("--no-parquet", action="store_true")
    parser.add_argument("--profile", type=Path, default=None, help="distribution profile YAML (distributions.py)")
    parser.add_argument(
        "--illegible",
        choices=("reject", "mark"),
        default=None,
        help="reject illegible samples (replaced in the same channel) or mark them "
        "(metadata.illegible); default reject for splits named train*, mark otherwise",
    )
    args = parser.parse_args()
    profile = load_profile(args.profile)
    use_profile(profile)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    held = args.split in ("test_heldout", "fresh_eval")
    selection = args.families or ("heldout" if held else "train")
    mix = args.mix or MIX_PRESETS["train" if args.split == "train" else "test"]
    root = args.out_root or Path(os.environ.get(DATA_ROOT_ENV, "~/halo-data/invoices")).expanduser()
    out_dir = root / args.version / args.split
    if out_dir.exists():
        shutil.rmtree(out_dir)
    (out_dir / "images").mkdir(parents=True)

    families = select_families(selection, tuple(args.family_names))
    if not families:
        raise SystemExit(f"No template family matches --families {selection} {list(args.family_names)}")
    start = time.time()
    ctx = mp.get_context("spawn")
    with ctx.Pool(args.workers, initializer=_init_worker, initargs=(profile,)) as pool:
        kept, report = validate_families(pool, families, args.seed)
        for r in report:
            verdict = "OK" if r["family"] in {f.name for f in kept} else "DROPPED"
            logger.info("family %-22s %-8s %-8s %s", r["family"], r["kind"], r["split"], verdict)
            for failure in r["failures"]:
                logger.info("    %s", failure)
        if not {f.kind for f in kept} >= {f.kind for f in families}:
            raise SystemExit("Validation dropped every family of a kind; fix the templates before building")
        reject = args.illegible == "reject" if args.illegible else args.split.startswith("train")
        tasks = [SampleTask(args.seed, args.split, i, kept, mix, str(out_dir), reject) for i in range(args.n)]
        records = []
        for i, record in enumerate(pool.imap(_run_task, tasks, chunksize=2)):
            records.append(record)
            if (i + 1) % 250 == 0:
                logger.info("%d/%d samples, %.0fs", i + 1, args.n, time.time() - start)
    render_seconds = time.time() - start

    with open(out_dir / "labels.jsonl", "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps({"id": r["id"], "image": r["image"], "label": r["label"], "metadata": r["metadata"]},
                               ensure_ascii=False) + "\n")  # fmt: skip
    with open(out_dir / "sft.jsonl", "w", encoding="utf-8") as f:
        for r in records:
            f.write(
                json.dumps({"id": r["id"], "messages": sft_messages(r["image"], r["label"])}, ensure_ascii=False)
                + "\n"
            )
    if not args.no_parquet:
        cache = out_dir / ".hf_cache"
        write_parquet(records, out_dir / f"{args.split}.parquet", cache)
        shutil.rmtree(cache, ignore_errors=True)

    manifest = {
        "version": args.version,
        "split": args.split,
        "n": len(records),
        "seed": args.seed,
        "prompt": PROMPT_FILE,
        "profile": dataclasses.asdict(profile),
        "families_selection": selection,
        "families": [f.name for f in kept],
        "mix": dict(zip(CHANNELS, mix, strict=True)),
        "family_validation": report,
        "seconds_render": round(render_seconds, 1),
        "seconds_total": round(time.time() - start, 1),
        "workers": args.workers,
        "distribution": _distribution(records),
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = {k: manifest[k] for k in ("n", "families", "seconds_total", "distribution")}
    logger.info("%s", json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
