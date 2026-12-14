"""Synthetic Spanish NIF/NIE/CIF and EU VAT numbers with valid check digits, plus their validators.

Numbers are drawn at random and tied to no person or company; a check digit only makes them well formed.
"""

import random

DNI_LETTERS = "TRWAGMYFPDXBNJZSQVHLCKE"
NIE_PREFIXES = {"X": "0", "Y": "1", "Z": "2"}
CIF_CONTROL_LETTERS = "JABCDEFGHI"
CIF_LETTER_CONTROL = set("KPQRSNW")
CIF_DIGIT_CONTROL = set("ABEH")
CIF_ORG_LETTERS = "ABCDEFGHJNPQRSUVW"
EU_VAT_COUNTRIES = ("DE", "FR", "IT", "PT")


def dni_letter(number: int) -> str:
    return DNI_LETTERS[number % 23]


def build_dni(rng: random.Random) -> str:
    number = rng.randrange(1_000_000, 100_000_000)
    return f"{number:08d}{dni_letter(number)}"


def build_nie(rng: random.Random) -> str:
    prefix = rng.choice(sorted(NIE_PREFIXES))
    digits = rng.randrange(0, 10_000_000)
    return f"{prefix}{digits:07d}{dni_letter(int(NIE_PREFIXES[prefix] + f'{digits:07d}'))}"


def cif_control_digit(body: str) -> int:
    """Control digit of a CIF's seven digits: odd positions doubled and digit-summed, even positions added."""
    total = 0
    for i, ch in enumerate(body):
        d = int(ch)
        if i % 2 == 0:
            d *= 2
            d = d // 10 + d % 10
        total += d
    return (10 - total % 10) % 10


def build_cif(rng: random.Random, org_letter: str = "B") -> str:
    if org_letter not in CIF_ORG_LETTERS:
        raise ValueError(f"CIF organization letter {org_letter!r} is not one of {CIF_ORG_LETTERS}")
    body = f"{rng.randrange(1, 100):02d}{rng.randrange(0, 100_000):05d}"
    digit = cif_control_digit(body)
    if org_letter in CIF_LETTER_CONTROL:
        control = CIF_CONTROL_LETTERS[digit]
    elif org_letter in CIF_DIGIT_CONTROL:
        control = str(digit)
    else:
        control = rng.choice((str(digit), CIF_CONTROL_LETTERS[digit]))
    return f"{org_letter}{body}{control}"


def is_valid_nif(value: str) -> bool:
    """True for a well-formed DNI, NIE or CIF (no spaces or dashes)."""
    if len(value) != 9:
        return False
    head, body, tail = value[0], value[1:8], value[8]
    if head.isdigit():
        return value[:8].isdigit() and tail == dni_letter(int(value[:8]))
    if head in NIE_PREFIXES:
        return body.isdigit() and tail == dni_letter(int(NIE_PREFIXES[head] + body))
    if head in CIF_ORG_LETTERS and body.isdigit():
        digit = cif_control_digit(body)
        allowed = set()
        if head not in CIF_DIGIT_CONTROL:
            allowed.add(CIF_CONTROL_LETTERS[digit])
        if head not in CIF_LETTER_CONTROL:
            allowed.add(str(digit))
        return tail in allowed
    return False


def _de_check(digits: str) -> int:
    product = 10
    for ch in digits:
        s = (int(ch) + product) % 10 or 10
        product = (2 * s) % 11
    check = 11 - product
    return 0 if check == 10 else check


def _fr_key(siren: int) -> int:
    return (12 + 3 * (siren % 97)) % 97


def _luhn_check(digits: str) -> int:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 0:
            d *= 2
            d = d - 9 if d > 9 else d
        total += d
    return (10 - total % 10) % 10


def _pt_check(digits: str) -> int:
    check = 11 - sum(int(ch) * (9 - i) for i, ch in enumerate(digits)) % 11
    return 0 if check >= 10 else check


def build_eu_vat(rng: random.Random, country: str) -> str:
    if country == "DE":
        body = f"{rng.randrange(1, 10)}{rng.randrange(0, 10_000_000):07d}"
        return f"DE{body}{_de_check(body)}"
    if country == "FR":
        siren_body = f"{rng.randrange(10_000_000, 100_000_000):08d}"
        siren = int(siren_body + str(_luhn_check(siren_body)))
        return f"FR{_fr_key(siren):02d}{siren:09d}"
    if country == "IT":
        body = f"{rng.randrange(0, 10_000_000):07d}{rng.randrange(1, 101):03d}"
        return f"IT{body}{_luhn_check(body)}"
    if country == "PT":
        body = f"{rng.choice('125')}{rng.randrange(0, 10_000_000):07d}"
        return f"PT{body}{_pt_check(body)}"
    raise ValueError(f"No EU VAT generator for {country!r}; choose one of {EU_VAT_COUNTRIES}")


def is_valid_eu_vat(value: str) -> bool:
    country, body = value[:2], value[2:]
    if not body.isdigit():
        return False
    if country == "DE":
        return len(body) == 9 and _de_check(body[:8]) == int(body[8])
    if country == "FR":
        return len(body) == 11 and _fr_key(int(body[2:])) == int(body[:2])
    if country == "IT":
        return len(body) == 11 and _luhn_check(body[:10]) == int(body[10])
    if country == "PT":
        return len(body) == 9 and _pt_check(body[:8]) == int(body[8])
    return False


def build_foreign_tax_id(rng: random.Random, scheme: str) -> tuple[str, str]:
    """(label form, printed form) of a non-Spanish identifier: a US ``ein``, an Irish ``ie`` VAT, a UK ``gb`` VAT or
    a Swiss ``che`` UID. The label keeps the country prefix and drops spaces, dashes and dots."""
    if scheme == "ein":
        digits = f"{rng.randrange(10, 99)}{rng.randrange(10**7):07d}"
        return digits, f"{digits[:2]}-{digits[2:]}"
    if scheme == "ie":
        value = f"IE{rng.randrange(10**7):07d}{rng.choice('ABCDEFGHKLMNPRSTVW')}"
        return value, value
    if scheme == "gb":
        digits = f"{rng.randrange(10**8, 10**9)}"
        return f"GB{digits}", rng.choice((f"GB{digits}", f"GB {digits[:3]} {digits[3:7]} {digits[7:]}"))
    if scheme == "che":
        digits = f"{rng.randrange(10**8, 10**9)}"
        dotted = f"CHE-{digits[:3]}.{digits[3:6]}.{digits[6:]}"
        return f"CHE{digits}", f"{dotted} {rng.choice(('MWST', 'VAT', 'TVA'))}"
    raise ValueError(f"No foreign tax ID scheme {scheme!r}; choose ein, ie, gb or che")
