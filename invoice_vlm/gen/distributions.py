"""Distribution profile: the generator's tunable frequencies in one YAML file (``build --profile``). An empty profile
reproduces the built-in distributions draw for draw; each key overrides one knob and every other key keeps its
default. See ``validate_profile`` for the accepted keys."""

import random
from dataclasses import dataclass, field
from pathlib import Path

import yaml

PROBABILITIES = {
    "rectificativa": 0.1,  # share of full invoices that are corrective
    "multipage": 0.05,  # share of non-corrective full invoices printed over two pages
    "long_tail_lines": 0.05,  # share of documents drawing past their sector's line range
    "real_line_counts": 1.0,  # share of full invoices whose line count follows the real survey (else geometric)
    "line_count_stop": 0.4,  # geometric line count: chance to stop at each line past the sector's minimum
    "line_discount_doc": 0.2,  # share of full invoices with per-line discounts
    "global_discount": 0.12,  # share of full invoices with a global discount
    "combo": 0.35,  # share of IRPF invoices combining global discount, supplied expenses and withholding
    "long_description": 0.12,  # per-line chance of a qualified description, in documents that use them
    "line_vat_rounding": 0.3,  # share of eligible invoices rounding VAT per line instead of on the total
    "no_factura": 0.1,  # share of documents that are neither invoice nor receipt (label all null)
    "foreign_currency": 0.065,  # share of full invoices billed in USD, GBP or CHF by a foreign company
    "foreign_reverse_charge": 0.65,  # share of those under reverse charge; the rest charge no VAT (no_sujeto)
    "foreign_zero_legend": 0.6,  # share of no-VAT foreign invoices printing a "VAT not applicable" legend
    "recargo_mixed_rates": 0.3,
    "mixed_rates": 0.5,  # share of other multi-line invoices of mixed-rate sectors billing several VAT rates  # share of equivalence-surcharge invoices billing one line of every VAT rate
    "export": 0.03,  # share of full EUR invoices exporting outside the EU, VAT exempt under art. 21
    "foreign_vat_hidden": 0.5,  # share of foreign and export invoices printing no VAT column, row or summary
    "large_amounts": 0.0,  # share of non-ticket documents scaled to a net subtotal of 1,000 to 600,000
    "no_sujeto": 0.06,  # share of general-regime invoices that are not subject to VAT
    "other_charges": 0.06,  # share of full invoices with a charge outside the VAT base (fee, deposit, tip)
    "ticket_tip": 0.35,  # share of hospitality tickets adding a tip after the VAT-inclusive total
    "ticket_unprinted_ids": 0.1,  # share of tickets printing no invoice number or no supplier tax ID
    "amount_only_lines": 0.3,  # share of eligible invoices printing lines as concept + amount (no qty, no price)
    "catalog_activity": 0.75,  # share of documents of a sector with catalog activities billing one of them
    "trade_name": 0.75,  # share of Spanish companies named from the sector patterns (else Faker's company())
    "overlay_stamp_invoice": 0.15,  # share of scanned or photographed invoices carrying an ink stamp
    "overlay_stamp_ticket": 0.03,
    "overlay_handwriting_invoice": 0.12,  # share of scanned or photographed invoices with handwritten marks
    "overlay_handwriting_ticket": 0.1,
    "overlay_watermark": 0.05,  # share of invoices, any channel, under a faint COPIA/DUPLICADO watermark
    "ticket_on_sheet": 0.3,  # share of scanned tickets laid on an A4 sheet
    "voucher_beside_ticket": 0.5,  # share of those, paid by card, scanned beside their separate card voucher
    "photo_wrinkles_ticket": 0.6,  # share of photographed till rolls with creases
    "scan_saturated_paper": 0.6,  # share of scans whose paper saturates to white, noise only on ink and greys
    "photo_messaging_width": 0.65,  # share of phone photos at 1,080 px wide, the size messaging apps send
}
SECTOR_KEYS = ("weight", "ticket_prob", "supplier", "customer", "regimes", "lines")
DEFAULT_HARD_SHARE = 0.5
KINDS = ("invoice", "ticket", "invoice_en", "no_factura")  # template family kinds


@dataclass(frozen=True)
class Profile:
    probabilities: dict[str, float] = field(default_factory=dict)
    sectors: dict[str, dict] = field(default_factory=dict)
    family_weights: dict[str, float] = field(default_factory=dict)
    layout_params: dict[str, dict[str, dict]] = field(default_factory=dict)
    hard_share: float = DEFAULT_HARD_SHARE


active_profile = Profile()


def validate_profile(raw: dict) -> Profile:
    """A Profile from parsed YAML with the keys ``probabilities`` (names in ``PROBABILITIES``), ``sectors``
    (sector -> any of ``SECTOR_KEYS``), ``family_weights`` (family -> weight, default 1), ``layout_params``
    (a kind of ``KINDS`` -> parameter -> {value: weight}, replacing the families' choice lists) and
    ``hard_share``; raises ValueError on an unknown key or a probability outside [0, 1]."""
    raw = raw or {}
    unknown = set(raw) - {"probabilities", "sectors", "family_weights", "layout_params", "hard_share"}
    if unknown:
        raise ValueError(f"Unknown profile keys {sorted(unknown)}")
    probabilities = raw.get("probabilities", {})
    if set(probabilities) - set(PROBABILITIES):
        raise ValueError(f"Unknown probabilities {sorted(set(probabilities) - set(PROBABILITIES))}")
    for name, value in {**probabilities, "hard_share": raw.get("hard_share", DEFAULT_HARD_SHARE)}.items():
        if not 0 <= value <= 1:
            raise ValueError(f"Profile value {name}={value} must lie in [0, 1]")
    for sector, overrides in raw.get("sectors", {}).items():
        if set(overrides) - set(SECTOR_KEYS):
            raise ValueError(f"Sector {sector}: unknown keys {sorted(set(overrides) - set(SECTOR_KEYS))}")
    if set(raw.get("layout_params", {})) - set(KINDS):
        raise ValueError(f"layout_params takes the kinds {list(KINDS)}")
    return Profile(
        probabilities=probabilities,
        sectors=raw.get("sectors", {}),
        family_weights=raw.get("family_weights", {}),
        layout_params=raw.get("layout_params", {}),
        hard_share=raw.get("hard_share", DEFAULT_HARD_SHARE),
    )


def load_profile(path: Path | None) -> Profile:
    if path is None:
        return Profile()
    return validate_profile(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def use_profile(profile: Profile) -> None:
    """Make ``profile`` the process's active profile (call in every worker before drawing)."""
    global active_profile
    active_profile = profile


def probability(name: str) -> float:
    return active_profile.probabilities.get(name, PROBABILITIES[name])


def merge_sectors(sectors: dict) -> dict:
    """The sector catalog with the active profile's per-sector overrides applied."""
    unknown = set(active_profile.sectors) - set(sectors)
    if unknown:
        raise ValueError(f"Profile names unknown sectors {sorted(unknown)}")
    return {name: {**spec, **active_profile.sectors.get(name, {})} for name, spec in sectors.items()}


def choose_family(rng: random.Random, families: list):
    """One family; uniform (``rng.choice``) unless a family or the active profile weights some of them."""
    weights = [active_profile.family_weights.get(f.name, f.weight) for f in families]
    if all(w == 1.0 for w in weights):
        return rng.choice(families)
    return rng.choices(families, weights=weights)[0]


def choose_param(rng: random.Random, kind: str, key: str, choices: list | dict):
    """One value of layout parameter ``key``: from the family's choices (a list drawn uniformly, or a {value: weight}
    map), unless the active profile gives weighted values for it."""
    weighted = active_profile.layout_params.get(kind, {}).get(key, choices)
    if isinstance(weighted, list):
        return rng.choice(weighted)
    values = list(weighted)
    return rng.choices(values, weights=[weighted[v] for v in values])[0]
