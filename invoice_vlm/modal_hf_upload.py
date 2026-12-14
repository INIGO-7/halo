"""Upload the competition submission (models and datasets) from the halo-runs Volume to private Hugging Face repos.

Runs on CPU containers with the `hf-write` secret; nothing on the Volume is written or deleted.

    modal run -m invoice_vlm.modal_hf_upload --step inspect --needles-json <file>
    modal run -m invoice_vlm.modal_hf_upload --step upload --cards-dir <dir>
"""

import json
import re
from pathlib import Path

import modal

app = modal.App("invoice-vlm-hf-upload")
volume = modal.Volume.from_name("halo-runs")
image = modal.Image.debian_slim(python_version="3.12").pip_install("huggingface_hub[hf_xet]>=0.34,<1.0", "pyarrow>=18")
secret = modal.Secret.from_name("hf-write")

ROOT = "/mnt/halo"
MODEL_35B = ("INIGOGGLLTN-00/qwen3.5-35b-a3b-invoices-es", f"{ROOT}/checkpoints/sft-final-35b-002/checkpoint-1000")
MODEL_9B = ("INIGOGGLLTN-00/qwen3.5-9b-invoices-es-lora", f"{ROOT}/checkpoints/sft-final-9b-001/checkpoint-500")
DATASET = "INIGOGGLLTN-00/invoices-es-synthetic"
EVAL_DATASET = "INIGOGGLLTN-00/invoices-es-synthetic-eval"
TRAIN_PARQUET = f"{ROOT}/data/v5/train_all_legible.parquet"
VAL_PARQUET = f"{ROOT}/data/v5/val_all_marked.parquet"
SHARD_BYTES = 500 * 1024**2

SERVING_FILES = re.compile(
    r"^(.*\.safetensors|model\.safetensors\.index\.json|config\.json|generation_config\.json|tokenizer.*|"
    r"vocab\.json|merges\.txt|special_tokens_map\.json|added_tokens\.json|chat_template\.(jinja|json)|"
    r"processor_config\.json|preprocessor_config\.json|video_preprocessor_config\.json|adapter_config\.json)$"
)

common = dict(image=image, volumes={ROOT: volume}, secrets=[secret], cpu=8, memory=32768, timeout=6 * 3600)


def _listing(path: str) -> list[tuple[str, int]]:
    return sorted((str(p.relative_to(path)), p.stat().st_size) for p in Path(path).rglob("*") if p.is_file())


def _text_rows(table) -> list[str]:
    import pyarrow as pa

    cols = [n for n, t in zip(table.column_names, table.schema.types) if not pa.types.is_binary(t)]
    rows = table.select(cols).to_pylist()
    return [json.dumps(_strip_bytes(r), ensure_ascii=False).lower() for r in rows]


def _strip_bytes(x):
    if isinstance(x, dict):
        return {k: _strip_bytes(v) for k, v in x.items() if not isinstance(v, (bytes, bytearray))}
    if isinstance(x, list):
        return [_strip_bytes(v) for v in x]
    return x


@app.function(**common)
def inspect(needles: list[str]) -> dict:
    import pyarrow.parquet as pq

    out = {"model_35b": _listing(MODEL_35B[1]), "model_9b": _listing(MODEL_9B[1])}
    needles = sorted({n.lower() for n in needles})
    for name, path in (("train", TRAIN_PARQUET), ("validation", VAL_PARQUET)):
        f = pq.ParquetFile(path)
        sample = f.read_row_group(0).slice(0, 3).to_pylist()
        out[name] = {
            "rows": f.metadata.num_rows,
            "row_groups": f.metadata.num_row_groups,
            "bytes": Path(path).stat().st_size,
            "schema": str(f.schema_arrow),
            "hf_metadata": (f.schema_arrow.metadata or {}).get(b"huggingface", b"").decode()[:2000],
            "sample": [json.dumps(_truncate(r), ensure_ascii=False)[:3000] for r in sample],
        }
        rows = [t for i in range(f.metadata.num_row_groups) for t in _text_rows(f.read_row_group(i))]
        corpus = "\x00".join(rows)
        hit_needles = [n for n in needles if n in corpus]
        hit_rows = sum(1 for t in rows if any(n in t for n in hit_needles))
        out[name]["meta_check"] = {
            "needles": len(needles),
            "text_chars": len(corpus),
            "rows_hit": hit_rows,
            "needles_hit": len(hit_needles),
            "hit_lengths": sorted(len(n) for n in hit_needles),
        }
    return out


@app.function(**common)
def meta_hits(needles: list[str]) -> list[dict]:
    """The train rows holding a quarantined string, with the string's context, for a manual review."""
    import pyarrow.parquet as pq

    needles = sorted({n.lower() for n in needles})
    f = pq.ParquetFile(TRAIN_PARQUET)
    hits = []
    for i in range(f.metadata.num_row_groups):
        table = f.read_row_group(i, columns=["id", "messages", "metadata"])
        for row, text in zip(table.column("id").to_pylist(), _text_rows(table)):
            for n in needles:
                j = text.find(n)
                if j >= 0:
                    hits.append({"id": row, "needle": n, "context": text[max(0, j - 150) : j + 150]})
    return hits


def _truncate(x):
    if isinstance(x, (bytes, bytearray)):
        return f"<{len(x)} bytes>"
    if isinstance(x, str) and len(x) > 400:
        return x[:400] + f"...<{len(x)} chars>"
    if isinstance(x, dict):
        return {k: _truncate(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_truncate(v) for v in x]
    return x


def _api():
    from huggingface_hub import HfApi

    return HfApi()


@app.function(**common)
def upload_model(repo_id: str, src: str, card: str, extras: dict[str, str]) -> list[tuple[str, int]]:
    import tempfile

    api = _api()
    api.create_repo(repo_id, repo_type="model", private=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp())
    for name, _ in _listing(src):
        if "/" not in name and SERVING_FILES.match(name):
            (staging / name).symlink_to(Path(src) / name)
    (staging / "README.md").write_text(card)
    for name, text in extras.items():
        (staging / name).write_text(text)
    api.upload_large_folder(repo_id=repo_id, folder_path=str(staging), repo_type="model", private=True)
    return _remote_listing(repo_id, "model")


@app.function(**common)
def upload_dataset(card: str) -> list[tuple[str, int]]:
    import tempfile

    import pyarrow.parquet as pq

    api = _api()
    api.create_repo(DATASET, repo_type="dataset", private=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp())
    (staging / "data").mkdir()
    for split, path in (("train", TRAIN_PARQUET), ("validation", VAL_PARQUET)):
        f = pq.ParquetFile(path)
        n = max(1, round(Path(path).stat().st_size / SHARD_BYTES))
        per = -(-f.metadata.num_rows // n)
        shard, writer, written = 0, None, 0
        for batch in f.iter_batches(batch_size=200):
            if writer is None:
                writer = pq.ParquetWriter(staging / "data" / f"{split}-{shard:05d}-of-{n:05d}.parquet", f.schema_arrow)
            writer.write_batch(batch)
            written += batch.num_rows
            if written >= per * (shard + 1):
                writer.close()
                writer, shard = None, shard + 1
        if writer is not None:
            writer.close()
    (staging / "README.md").write_text(card)
    api.upload_large_folder(repo_id=DATASET, folder_path=str(staging), repo_type="dataset", private=True)
    return _remote_listing(DATASET, "dataset")


@app.function(**common)
def create_eval_repo() -> dict:
    api = _api()
    api.create_repo(EVAL_DATASET, repo_type="dataset", private=True, exist_ok=True)
    return {"private": api.repo_info(EVAL_DATASET, repo_type="dataset").private}


@app.function(**common)
def verify(repos: list[tuple[str, str]]) -> dict:
    api = _api()
    out = {}
    for repo_id, kind in repos:
        if not api.repo_exists(repo_id, repo_type=kind):
            out[repo_id] = {"exists": False}
            continue
        info = api.repo_info(repo_id, repo_type=kind, files_metadata=True)
        out[repo_id] = {"private": info.private, "files": [(s.rfilename, s.size) for s in info.siblings]}
    return out


def _remote_listing(repo_id: str, kind: str) -> list[tuple[str, int]]:
    info = _api().repo_info(repo_id, repo_type=kind, files_metadata=True)
    if not info.private:
        raise RuntimeError(f"{repo_id} is not private")
    return [(s.rfilename, s.size) for s in info.siblings]


@app.local_entrypoint()
def main(step: str, needles_json: str = "", cards_dir: str = "", only: str = "") -> None:
    if step == "inspect":
        print(json.dumps(inspect.remote(json.loads(Path(needles_json).read_text())), indent=1, ensure_ascii=False))
        return
    if step == "meta-hits":
        print(json.dumps(meta_hits.remote(json.loads(Path(needles_json).read_text())), ensure_ascii=False))
        return
    if step == "verify":
        repos = [(MODEL_35B[0], "model"), (MODEL_9B[0], "model"), (DATASET, "dataset"), (EVAL_DATASET, "dataset")]
        print(json.dumps(verify.remote(repos), indent=1))
        return
    cards = Path(cards_dir)
    extras = {p.name: p.read_text() for p in (cards / "extras").iterdir()}
    calls = {}
    if only in ("", "35b"):
        calls["35b"] = upload_model.spawn(MODEL_35B[0], MODEL_35B[1], (cards / "model_35b.md").read_text(), extras)
    if only in ("", "9b"):
        calls["9b"] = upload_model.spawn(MODEL_9B[0], MODEL_9B[1], (cards / "model_9b.md").read_text(), extras)
    if only in ("", "dataset"):
        calls["dataset"] = upload_dataset.spawn((cards / "dataset.md").read_text())
    if only in ("", "eval"):
        calls["eval"] = create_eval_repo.spawn()
    for name, call in calls.items():
        print(name, json.dumps(call.get(), indent=1))
