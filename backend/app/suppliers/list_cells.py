"""What one cell of the DMC list means (AA-1489), read without the database; used by :mod:`app.suppliers.list_sheet`
and :mod:`app.suppliers.list_import`, so the count-only run and the apply read a cell the same way.

- **Bank details** (:func:`bank_details`): never stored, shown or logged. A cell with an IBAN, or a bank word next
  to an account number or a SWIFT / BIC code, is dropped whole and its column is named (never its text). Letters 5
  and 6 of a code are a country, so "BANK TRANSFER" in capitals holds none. A season or a date ("2026-2027") that
  stands alone is no account number. In a payment column a long number alone is
  enough. A street such as "Bank Road" in an address is not a bank word. The tax code, the names a row is found by and
  the document link are not checked: a VAT number has the shape of an IBAN.
- **Website** (:func:`website`): the first web address in the cell (one with a scheme first, then ``www.``); ``https://``
  is added to a clean host. The rest of the cell is a remark, which goes to the notes; a cell without an address is a
  row problem.
- **Deposit / Balance** (:func:`share`): a percentage ("30%", 30, or a percent cell that reads 0.3) or the supplier's
  own words. A bare 1 is refused (1% or 100%?), and so are a number above 100 and one with a thousands separator
  ("1,500", "30.000") without a currency or a % sign.
- **Lines in the notes** (:func:`merge_notes`): Place, the payment columns and the website remark have no supplier
  field. Contract terms are the only structured payment terms (AA-1362), and the list names no contract, so each is
  kept as one labelled line in the supplier's notes, as stated. A matched supplier keeps its own notes: a missing
  line is added, a line that says something else is a replacement the person must choose.
- **Lengths** (:data:`MAX_LENGTH`): the bounds of the supplier form (``app.routers.suppliers.SupplierFields``).
"""

from __future__ import annotations

import re
from decimal import Decimal

IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]){11,30}\b")
BANK_WORD = re.compile(
    r"\b(iban|swift|bic|bank|account (no|number)|acct|a/c|beneficiary|stk|so tai khoan|số tài khoản)\b", re.I
)
ACCOUNT_NO = re.compile(r"\d(?:[ .-]?\d){5,}")  # six digits or more, single separators allowed
_DAY, _MONTH = r"(?:0?[1-9]|[12]\d|3[01])", r"(?:0?[1-9]|1[0-2])"
DATES = re.compile(  # "2026-2027", "2026-27", "2027-01-31", "31.01.2027" standing alone: a season or a date, no account
    rf"(?<!\d)(?<!\d[ .-])(?:20\d\d ?- ?(?:20)?\d\d|20\d\d-{_MONTH}-{_DAY}|{_DAY}([.-]){_MONTH}\1 ?20\d\d)(?![ .-]?\d)"
)
SWIFT = re.compile(r"\b[A-Z]{4}([A-Z]{2})[A-Z0-9]{2}(?:[A-Z0-9]{3})?\b")
SWIFT_COUNTRIES = frozenset(  # ISO 3166-1 alpha-2, and XK as SWIFT uses it: letters 5 and 6 of a code
    "AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ "
    "CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO "
    "FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE "
    "JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO "
    "MP MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW "
    "PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM "
    "TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS XK YE YT ZA ZM ZW".split()
)
SWIFT_WORDS = frozenset(  # ordinary words typed in capitals that also have the shape of a code
    "ACCEPTED ARRIVALS BALANCES BENEFICIARY BOOKINGS BUSINESS CUSTOMER DEPOSITS DOMESTIC OVERSEAS PARTNERS REQUIRED "
    "SUPPLIER TRANSACTION".split()
)
LONG_NUMBER = re.compile(r"\d{8,}|\b\d{2,}(?:[ -]\d{3,}){2,}")  # in a payment column; a date does not match
STREET = re.compile(
    r"\bbank (street|st|road|rd|lane|avenue|ave|side|view)\b|\b(north|south|east|west|left|right|river) bank\b", re.I
)
PLACE_COLUMNS = ("address", "place", "region")
PAYMENT_COLUMNS = ("deposit", "balance", "terms_basis", "terms_method", "terms_note")
BANK_UNCHECKED = ("code", "company_name", "tax_code", "document_url", "replaces")

MAX_LENGTH = {  # technical-constant: the bounds of the supplier form (a test keeps the two equal), not a policy
    "company_name": 200,
    "website": 500,
    "internal_notes": 5000,
    "contact_name": 200,
    "contact_title": 120,
    "contact_email": 254,
    "contact_phone": 40,
    "address": 500,
    "region": 120,
    "postal_code": 20,
}
LINE_LENGTH = {"place": 120, "deposit": 120, "balance": 120, "terms_note": 300}  # technical-constant: shape of a line

_HOST = r"(?:[^\W_](?:[\w-]*[^\W_])?\.)+[^\W\d_]{2,}(?::\d{1,5})?"
FULL_URL = re.compile(rf"https?://{_HOST}(?:[/?#]\S*)?", re.I)
ADDRESS = re.compile(rf"(?<![@\w./-])(?:https?://)?{_HOST}(?:[/?#][^\s()<>\[\]]*)?(?![@\w-])", re.I)
NUMBER = re.compile(r"(-?\d+(?:[.,]\d+)?)\s*(%?)")
THOUSANDS = re.compile(r"-?(?!0[.,])\d{1,3}(?:[., ']\d{3})+(?:[.,]\d+)?")  # "1,500", "30.000", "1 500 000"; not "0.125"

PLACE_LINE = "Place (DMC list): "
TERMS_LINE = "Payment terms (DMC list): "
WEBSITE_LINE = "Website remark (DMC list): "
LINES = (PLACE_LINE, TERMS_LINE, WEBSITE_LINE)


def _swift(text: str) -> bool:
    return any(m[1] in SWIFT_COUNTRIES and m[0] not in SWIFT_WORDS for m in SWIFT.finditer(text))


def looks_like_bank(text: str) -> bool:
    """An IBAN anywhere, or a bank word next to an account number or a SWIFT / BIC code."""
    return bool(
        IBAN.search(text) or (BANK_WORD.search(text) and (ACCOUNT_NO.search(DATES.sub(" ", text)) or _swift(text)))
    )


def bank_details(column: str, text: str) -> bool:
    if column in BANK_UNCHECKED:
        return False
    if column in PLACE_COLUMNS:
        text = STREET.sub(" ", text)
    return looks_like_bank(text) or (column in PAYMENT_COLUMNS and LONG_NUMBER.search(text) is not None)


def website(text: str) -> tuple[str | None, str | None]:
    """``(address, remark)``; the address is None when the cell holds none."""
    if FULL_URL.fullmatch(text):
        return text, None
    found = list(ADDRESS.finditer(text))
    if not found:
        return None, None
    hit = min(found, key=lambda m: (not m[0].lower().startswith("http"), not m[0].lower().startswith("www.")))
    url = hit[0].rstrip(".,;:!?")
    rest = f"{text[: hit.start()]} {text[hit.start() + len(url) :]}"
    remark = " ".join(rest.split()).strip(" ()[]<>,.;:|/-\u2013\u2014")
    return url if url.lower().startswith("http") else f"https://{url}", remark or None


def share(text: str) -> str:
    """A deposit or balance: ``"30%"`` or the words as given; ``ValueError`` for a number that is not a clear share."""
    if THOUSANDS.fullmatch(text):  # 1,500 is an amount or 1.5
        raise ValueError(f"{text} can be an amount or a percentage: write the currency or the % sign")
    match = NUMBER.fullmatch(text)
    if match is None:
        return text
    number, sign = Decimal(match[1].replace(",", ".")), match[2]
    if not sign and number == 1:
        raise ValueError("1 can mean 1% or 100%: write the % sign")
    if not sign and 0 < number < 1:  # a cell formatted as a percentage
        number *= 100
    if not 0 <= number <= 100:  # noqa: PLR2004 — per cent
        raise ValueError(f"{text} is not a percentage: write an amount with its currency")
    return f"{number.quantize(Decimal('0.01')).normalize():f}%"


def _fold(text: str) -> str:
    return " ".join(text.split()).lower()


def merge_notes(stored: str | None, notes: str | None, lines: list[str]) -> tuple[str | None, str | None]:
    """The notes a row leads to and what that does to the stored ones: ``fill``, ``add``, ``replace`` or None (no
    change). ``notes``: the row's Notes cell (None = blank, never a change); ``lines``: its labelled lines."""
    before = [line.strip() for line in (stored or "").splitlines() if line.strip()]
    own = "\n".join(line for line in before if not line.startswith(LINES))
    if notes and _fold(notes) != _fold(own):
        own = notes
    kept = {p: line for p in LINES for line in before if line.startswith(p)}
    kept.update({p: line for p in LINES for line in lines if line.startswith(p)})
    after = [*own.splitlines(), *(kept[p] for p in LINES if p in kept)]
    had, has = {_fold(line) for line in before}, {_fold(line) for line in after}
    if had == has:
        return stored, None
    return "\n".join(after), "fill" if not had else "add" if had <= has else "replace"
