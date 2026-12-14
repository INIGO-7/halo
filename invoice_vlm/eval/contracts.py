"""The evaluation contract of each label schema version: its JSON Schema, scored fields, critical fields and
total formula. A split is scored under the contract its labels' `schema_version` names."""

from dataclasses import dataclass
from pathlib import Path

from invoice_vlm.eval.normalization import (
    amounts_match,
    currencies_match,
    dates_match,
    enums_match,
    invoice_numbers_match,
    names_match,
    optional_amounts_match,
    tax_ids_match,
)

_PACKAGE_DIR = Path(__file__).resolve().parents[1]
NO_INVOICE = "no_factura"

# Field name -> (path into the document, comparator), shared by every version.
_V1_FIELDS = {
    "document_type": (("document_type",), enums_match),
    "invoice_number": (("invoice_number",), invoice_numbers_match),
    "issue_date": (("issue_date",), dates_match),
    "supplier.name": (("supplier", "name"), names_match),
    "supplier.tax_id": (("supplier", "tax_id"), tax_ids_match),
    "customer.name": (("customer", "name"), names_match),
    "customer.tax_id": (("customer", "tax_id"), tax_ids_match),
    "withholding.rate": (("withholding", "rate"), optional_amounts_match),
    "withholding.amount": (("withholding", "amount"), optional_amounts_match),
    "supplied_expenses": (("supplied_expenses",), optional_amounts_match),
    "total": (("total",), amounts_match),
    "regime_notes": (("regime_notes",), enums_match),
}
_V1_CRITICAL = ("supplier.tax_id", "issue_date", "invoice_number", "total", "tax_breakdown")


@dataclass(frozen=True)
class EvalContract:
    """How one label schema version is scored. `tax_breakdown` is scored beside `fields` by row matching.

    `routes_no_invoice`: the schema has a `no_factura` document type, scored by document type alone in
    doc_exact and reported as routing precision/recall. `other_charges_in_total`: the total formula adds
    `other_charges`.
    """

    eval_version: int
    schema_version: str
    status: str
    schema_path: Path
    fields: dict
    critical_fields: tuple[str, ...]
    other_charges_in_total: bool
    routes_no_invoice: bool

    @property
    def field_names(self) -> tuple[str, ...]:
        return (*self.fields, "tax_breakdown")


CONTRACTS = {
    contract.schema_version: contract
    for contract in (
        EvalContract(
            eval_version=1,
            schema_version="1",
            status="frozen",
            schema_path=_PACKAGE_DIR / "schema_v1.json",
            fields=_V1_FIELDS,
            critical_fields=_V1_CRITICAL,
            other_charges_in_total=False,
            routes_no_invoice=False,
        ),
        EvalContract(
            eval_version=2,
            schema_version="2",
            status="frozen",
            schema_path=_PACKAGE_DIR / "schema_v2.json",
            fields={
                **_V1_FIELDS,
                "currency": (("currency",), currencies_match),
                "other_charges": (("other_charges",), optional_amounts_match),
            },
            # A total read in the wrong currency is a wrong total for the books.
            critical_fields=(*_V1_CRITICAL, "currency"),
            other_charges_in_total=True,
            routes_no_invoice=True,
        ),
    )
}

CONTRACTS_BY_EVAL_VERSION = {contract.eval_version: contract for contract in CONTRACTS.values()}


def resolve_contract(labels: list[dict]) -> EvalContract:
    """The contract every label's `schema_version` names.

    Raises ValueError on a split that mixes versions or names one no contract covers.
    """
    versions = {str(record["label"].get("schema_version")) for record in labels}
    if len(versions) != 1:
        raise ValueError(f"labels mix schema versions {sorted(versions)}; score each version as its own split")
    (version,) = versions
    if version not in CONTRACTS:
        raise ValueError(f"no eval contract for schema_version {version!r}; contracts cover {sorted(CONTRACTS)}")
    return CONTRACTS[version]
