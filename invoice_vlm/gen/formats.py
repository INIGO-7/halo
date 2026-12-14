"""Printed forms of dates, amounts, percentages and tax IDs: the one formatter both the templates and the
visibility check use, so a label field and its search needle can never disagree."""

import dataclasses
import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

MONTHS_ES = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)  # fmt: skip
DATE_FORMATS = (
    "dmy_slash",
    "dmy_dash_short",
    "long_es",
    "dmy_dot",
    "dmy_slash_short",
    "iso",
    "dmy_dash",
    "dmy_mon_short",
    "d_mon_yyyy",
    "en_long",
    "en_d_mon",
    "en_mdy_slash",
    "en_dmy_slash",
)
MONTHS_EN = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)  # fmt: skip
MONTHS_ES_SHORT = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
ALT_DATE_FORMATS = {
    "dmy_slash": "long_es",
    "dmy_dash_short": "dmy_slash",
    "long_es": "dmy_slash",
    "dmy_dot": "iso",
    "dmy_slash_short": "iso",
    "iso": "dmy_slash",
    "dmy_dash": "dmy_slash_short",
    "dmy_mon_short": "dmy_slash",
    "d_mon_yyyy": "dmy_dash_short",
    "en_long": "en_dmy_slash",
    "en_d_mon": "iso",
    "en_mdy_slash": "en_long",
    "en_dmy_slash": "en_d_mon",
}
ALT_TAX_ID_STYLES = {"plain": "dashed", "dashed": "plain"}
TAX_ID_STYLES = ("plain", "dashed", "dotted")


@dataclass(frozen=True)
class NumberStyle:
    thousands: str
    decimal: str
    currency: str  # template around the number, "{n}"
    trailing_sign: bool = False  # "46,00-", as abonos print negative amounts

    def number(self, value: Decimal) -> str:
        """The value at its own scale, with this style's separators."""
        text = format(value, "f")
        sign = "-" if text.startswith("-") and value != 0 else ""
        whole, _, frac = text.lstrip("-").partition(".")
        if self.thousands:
            groups = []
            while len(whole) > 3:
                groups.insert(0, whole[-3:])
                whole = whole[:-3]
            whole = self.thousands.join([whole, *groups])
        digits = f"{whole}{self.decimal + frac if frac else ''}"
        return f"{digits}{sign}" if self.trailing_sign else f"{sign}{digits}"

    def money(self, value: Decimal) -> str:
        return self.currency.format(n=self.number(value))

    def percent(self, value: Decimal, spaced: bool) -> str:
        return f"{self.number(value)}{' %' if spaced else '%'}"


NUMBER_STYLES = {
    "es_grouped": NumberStyle(".", ",", "{n}"),
    "es_grouped_eur": NumberStyle(".", ",", "{n} €"),
    "es_plain_eur": NumberStyle("", ",", "{n} €"),
    "es_plain": NumberStyle("", ",", "{n}"),
    "en_eur_prefix": NumberStyle(",", ".", "EUR {n}"),
    "en_grouped": NumberStyle(",", ".", "{n}"),
    "en_plain": NumberStyle("", ".", "{n}"),
}


def number_style(params: dict, document_type: str) -> NumberStyle:
    """The family's number style; a corrective invoice titled only "ABONO" puts the minus sign after the number."""
    style = NUMBER_STYLES[params["number_style"]]
    if document_type == "rectificativa" and params.get("abono_title"):
        return dataclasses.replace(style, trailing_sign=True)
    return style


def issuer_tax_id_style(params: dict) -> str:
    """The issuer's NIF style: grouped with dots inside a registry sentence, else the family's style."""
    return "dotted" if params.get("issuer_tax_id_place") == "registry" else params["tax_id_style"]


def format_date(value: dt.date, style: str) -> str:
    if style == "dmy_slash":
        return value.strftime("%d/%m/%Y")
    if style == "dmy_dash_short":
        return value.strftime("%d-%m-%y")
    if style == "long_es":
        return f"{value.day} de {MONTHS_ES[value.month - 1]} de {value.year}"
    if style == "dmy_dot":
        return value.strftime("%d.%m.%Y")
    if style == "dmy_slash_short":
        return value.strftime("%d/%m/%y")
    if style == "iso":
        return value.isoformat()
    if style == "dmy_dash":
        return value.strftime("%d-%m-%Y")
    if style == "dmy_mon_short":
        return f"{value.day:02d}-{MONTHS_ES_SHORT[value.month - 1]}-{value.year % 100:02d}"
    if style == "d_mon_yyyy":
        return f"{value.day} {MONTHS_ES_SHORT[value.month - 1]} {value.year}"
    if style == "en_long":
        return f"{MONTHS_EN[value.month - 1]} {value.day}, {value.year}"
    if style == "en_d_mon":
        return f"{value.day} {MONTHS_EN[value.month - 1][:3]} {value.year}"
    if style == "en_mdy_slash":
        return value.strftime("%m/%d/%Y")
    if style == "en_dmy_slash":
        return value.strftime("%d/%m/%Y")
    raise ValueError(f"Unknown date format {style!r}; choose one of {DATE_FORMATS}")


def printed_tax_id(party, style: str) -> str:
    """A party's identifier as printed: a foreign one as its issuer prints it, a Spanish one in ``style``."""
    return party.tax_id_printed or format_tax_id(party.tax_id, style)


def format_tax_id(value: str, style: str) -> str:
    """A NIF/CIF/VAT as printed; ``dashed`` puts a dash after a CIF letter or before a DNI/NIE letter, ``dotted``
    also groups the digits ("B-12.345.678", "12.345.678-Z")."""
    if style not in TAX_ID_STYLES:
        raise ValueError(f"Unknown tax ID style {style!r}; choose one of {TAX_ID_STYLES}")
    if style == "plain" or len(value) != 9:
        return value
    if style == "dotted":
        if value[0].isdigit():
            return f"{value[:2]}.{value[2:5]}.{value[5:8]}-{value[8]}"
        if value[0] in "XYZ":
            return f"{value[0]}-{value[1:8]}-{value[8]}"
        return f"{value[0]}-{value[1:3]}.{value[3:6]}.{value[6:]}"
    if value[0].isdigit() or value[0] in "XYZ":
        return f"{value[:8]}-{value[8]}"
    return f"{value[0]}-{value[1:]}"
