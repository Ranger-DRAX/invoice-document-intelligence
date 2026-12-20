"""JSON repair, Decimal/date/currency normalization, and regex cross-check."""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.exceptions import LLMInvalidResponseError
from app.schemas.document_text import DocumentText
from app.schemas.extraction import ExtractedField, ExtractionResult, LineItemExtracted

ISO_4217_CURRENCIES: frozenset[str] = frozenset(
    {
        "AED",
        "AFN",
        "ALL",
        "AMD",
        "ANG",
        "AOA",
        "ARS",
        "AUD",
        "AWG",
        "AZN",
        "BAM",
        "BBD",
        "BDT",
        "BGN",
        "BHD",
        "BIF",
        "BMD",
        "BND",
        "BOB",
        "BRL",
        "BSD",
        "BTN",
        "BWP",
        "BYN",
        "BZD",
        "CAD",
        "CDF",
        "CHF",
        "CLP",
        "CNY",
        "COP",
        "CRC",
        "CUP",
        "CVE",
        "CZK",
        "DJF",
        "DKK",
        "DOP",
        "DZD",
        "EGP",
        "ERN",
        "ETB",
        "EUR",
        "FJD",
        "FKP",
        "GBP",
        "GEL",
        "GHS",
        "GIP",
        "GMD",
        "GNF",
        "GTQ",
        "GYD",
        "HKD",
        "HNL",
        "HRK",
        "HTG",
        "HUF",
        "IDR",
        "ILS",
        "INR",
        "IQD",
        "IRR",
        "ISK",
        "JMD",
        "JOD",
        "JPY",
        "KES",
        "KGS",
        "KHR",
        "KMF",
        "KPW",
        "KRW",
        "KWD",
        "KYD",
        "KZT",
        "LAK",
        "LBP",
        "LKR",
        "LRD",
        "LSL",
        "LYD",
        "MAD",
        "MDL",
        "MGA",
        "MKD",
        "MMK",
        "MNT",
        "MOP",
        "MRU",
        "MUR",
        "MVR",
        "MWK",
        "MXN",
        "MYR",
        "MZN",
        "NAD",
        "NGN",
        "NIO",
        "NOK",
        "NPR",
        "NZD",
        "OMR",
        "PAB",
        "PEN",
        "PGK",
        "PHP",
        "PKR",
        "PLN",
        "PYG",
        "QAR",
        "RON",
        "RSD",
        "RUB",
        "RWF",
        "SAR",
        "SBD",
        "SCR",
        "SDG",
        "SEK",
        "SGD",
        "SHP",
        "SLE",
        "SOS",
        "SRD",
        "SSP",
        "STN",
        "SYP",
        "SZL",
        "THB",
        "TJS",
        "TMT",
        "TND",
        "TOP",
        "TRY",
        "TTD",
        "TWD",
        "TZS",
        "UAH",
        "UGX",
        "USD",
        "UYU",
        "UZS",
        "VES",
        "VND",
        "VUV",
        "WST",
        "XAF",
        "XCD",
        "XOF",
        "XPF",
        "YER",
        "ZAR",
        "ZMW",
        "ZWL",
    }
)

_SYMBOL_TO_CURRENCY: dict[str, str] = {
    "€": "EUR",
    "£": "GBP",
    "¥": "JPY",
    "₹": "INR",
    "৳": "BDT",
}

_TRAILING_COMMA_RE = re.compile(r",\s*([}\]])")
_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE | re.MULTILINE)
_NUMBER_TOKEN_RE = re.compile(r"[-+]?[\d.,\s]+")

_DATE_FORMATS: tuple[str, ...] = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%d.%m.%Y",
    "%d/%m/%Y",
    "%m/%d/%Y",
    "%d-%m-%Y",
    "%m-%d-%Y",
    "%b %d, %Y",
    "%B %d, %Y",
    "%d %b %Y",
    "%d %B %Y",
    "%d-%b-%Y",
)

_INVOICE_NO_RE = re.compile(
    r"(?:Invoice\s*(?:No\.?|Number|#)|Inv\.?\s*No\.?)[:\s#]+([A-Z0-9][A-Z0-9\-/]{2,30})",
    re.IGNORECASE,
)
_INVOICE_DATE_RE = re.compile(
    r"(?:Invoice\s*Date|Date\s*of\s*Issue|Issue\s*Date)[:\s]+([0-9]{4}[-/][0-9]{1,2}[-/][0-9]{1,2}|[0-9]{1,2}[./-][0-9]{1,2}[./-][0-9]{4}|[A-Za-z]{3,9}\s+[0-9]{1,2},\s*[0-9]{4}|[0-9]{1,2}\s+[A-Za-z]{3,9}\s+[0-9]{4})",
    re.IGNORECASE,
)


def repair_and_parse_json(raw: str) -> dict[str, Any]:
    """Strip markdown fences, extract outermost JSON object, remove trailing commas, and parse."""
    cleaned = _FENCE_RE.sub("", raw or "").strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise LLMInvalidResponseError("LLM response does not contain a JSON object.")

    candidate = cleaned[start : end + 1]
    for attempt in (candidate, _TRAILING_COMMA_RE.sub(r"\1", candidate)):
        try:
            loaded = json.loads(attempt)
            if isinstance(loaded, dict):
                return loaded
        except json.JSONDecodeError:
            continue

    raise LLMInvalidResponseError("LLM response JSON could not be parsed after repair.")


def parse_decimal(raw: Any) -> Decimal | None:
    """Parse US, European, space-grouped, or parenthesized-negative monetary strings to Decimal."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, Decimal):
        return raw if raw.is_finite() else None
    if isinstance(raw, int):
        return Decimal(raw)
    if isinstance(raw, float):
        return Decimal(str(raw))

    text = str(raw).strip()
    if not text:
        return None

    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1].strip()

    # Remove currency codes/symbols and non-numeric prefixes
    match = _NUMBER_TOKEN_RE.search(text)
    if not match:
        return None
    token = match.group(0).replace(" ", "").replace("\u00a0", "")
    if not token or token in {"-", "+", ".", ","}:
        return None

    if token.startswith("-"):
        negative = True
        token = token[1:]
    elif token.startswith("+"):
        token = token[1:]

    if "," in token and "." in token:
        # Whichever separator appears last is the decimal separator.
        if token.rfind(",") > token.rfind("."):
            token = token.replace(".", "").replace(",", ".")
        else:
            token = token.replace(",", "")
    elif "," in token:
        parts = token.split(",")
        if len(parts) == 2 and len(parts[1]) in (1, 2):
            token = f"{parts[0]}.{parts[1]}"
        elif all(len(p) == 3 for p in parts[1:]):
            token = "".join(parts)
        else:
            token = token.replace(",", ".")

    try:
        dec = Decimal(token)
    except InvalidOperation:
        return None
    if not dec.is_finite():
        return None
    return -dec if negative else dec


def parse_iso_date(raw: Any) -> date | None:
    """Parse common invoice date formats into datetime.date."""
    if raw is None:
        return None
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    if isinstance(raw, datetime):
        return raw.date()

    text = " ".join(str(raw).strip().split())
    if not text:
        return None

    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def normalize_currency(raw: Any) -> str | None:
    """Normalize currency string or unambiguous symbol to uppercase code."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if text in _SYMBOL_TO_CURRENCY:
        return _SYMBOL_TO_CURRENCY[text]
    upper = text.upper()
    return upper


def is_valid_iso4217(code: str | None) -> bool:
    """Check whether code is a valid 3-letter ISO 4217 currency code."""
    return bool(code and code.upper() in ISO_4217_CURRENCIES)


def _clamp_conf(val: Any) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(1.0, num))


def _coerce_page(val: Any) -> int | None:
    try:
        p = int(val)
        return p if p >= 1 else None
    except (TypeError, ValueError):
        return None


def _extract_raw_field(data: dict[str, Any], key: str) -> tuple[Any, float, str | None, int | None]:
    node = data.get(key)
    if not isinstance(node, dict):
        return None, 0.0, None, None
    raw_val = node.get("value")
    conf = _clamp_conf(node.get("confidence"))
    evidence = node.get("evidence")
    ev_str = str(evidence).strip() if isinstance(evidence, str) and evidence.strip() else None
    page = _coerce_page(node.get("page"))
    return raw_val, conf, ev_str, page


def build_extraction_result(data: dict[str, Any]) -> ExtractionResult:
    """Convert repaired LLM JSON dict into a strongly-typed ExtractionResult."""
    warnings: list[str] = []

    inv_no_raw, inv_no_conf, inv_no_ev, inv_no_pg = _extract_raw_field(data, "invoice_number")
    inv_no_val = str(inv_no_raw).strip() if inv_no_raw not in (None, "") else None

    inv_dt_raw, inv_dt_conf, inv_dt_ev, inv_dt_pg = _extract_raw_field(data, "invoice_date")
    inv_dt_val = parse_iso_date(inv_dt_raw)
    if inv_dt_raw not in (None, "") and inv_dt_val is None:
        warnings.append(f"unparseable_date:{inv_dt_raw}")

    sup_raw, sup_conf, sup_ev, sup_pg = _extract_raw_field(data, "supplier_name")
    sup_val = str(sup_raw).strip() if sup_raw not in (None, "") else None

    cus_raw, cus_conf, cus_ev, cus_pg = _extract_raw_field(data, "customer_name")
    cus_val = str(cus_raw).strip() if cus_raw not in (None, "") else None

    sub_raw, sub_conf, sub_ev, sub_pg = _extract_raw_field(data, "subtotal")
    sub_val = parse_decimal(sub_raw)

    tax_raw, tax_conf, tax_ev, tax_pg = _extract_raw_field(data, "tax")
    tax_val = parse_decimal(tax_raw)

    tot_raw, tot_conf, tot_ev, tot_pg = _extract_raw_field(data, "total")
    tot_val = parse_decimal(tot_raw)

    cur_raw, cur_conf, cur_ev, cur_pg = _extract_raw_field(data, "currency")
    cur_val = normalize_currency(cur_raw)
    if cur_val is not None and not is_valid_iso4217(cur_val):
        warnings.append(f"non_iso_currency:{cur_val}")

    line_items: list[LineItemExtracted] = []
    raw_items = data.get("line_items")
    if isinstance(raw_items, list):
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            desc = item.get("description")
            desc_str = str(desc).strip() if desc not in (None, "") else None
            qty = parse_decimal(item.get("quantity"))
            unit_price = parse_decimal(item.get("unit_price"))
            amount = parse_decimal(item.get("amount"))
            if desc_str is None and qty is None and unit_price is None and amount is None:
                continue
            ev = item.get("evidence")
            line_items.append(
                LineItemExtracted(
                    description=desc_str,
                    quantity=qty,
                    unit_price=unit_price,
                    amount=amount,
                    confidence=_clamp_conf(item.get("confidence")),
                    evidence=str(ev).strip() if isinstance(ev, str) and ev.strip() else None,
                    page=_coerce_page(item.get("page")),
                )
            )

    return ExtractionResult(
        invoice_number=ExtractedField[str](
            value=inv_no_val,
            confidence=inv_no_conf if inv_no_val else 0.0,
            evidence=inv_no_ev,
            page=inv_no_pg,
        ),
        invoice_date=ExtractedField[date](
            value=inv_dt_val,
            confidence=inv_dt_conf if inv_dt_val else 0.0,
            evidence=inv_dt_ev,
            page=inv_dt_pg,
        ),
        supplier_name=ExtractedField[str](
            value=sup_val,
            confidence=sup_conf if sup_val else 0.0,
            evidence=sup_ev,
            page=sup_pg,
        ),
        customer_name=ExtractedField[str](
            value=cus_val,
            confidence=cus_conf if cus_val else 0.0,
            evidence=cus_ev,
            page=cus_pg,
        ),
        subtotal=ExtractedField[Decimal](
            value=sub_val,
            confidence=sub_conf if sub_val is not None else 0.0,
            evidence=sub_ev,
            page=sub_pg,
        ),
        tax=ExtractedField[Decimal](
            value=tax_val,
            confidence=tax_conf if tax_val is not None else 0.0,
            evidence=tax_ev,
            page=tax_pg,
        ),
        total=ExtractedField[Decimal](
            value=tot_val,
            confidence=tot_conf if tot_val is not None else 0.0,
            evidence=tot_ev,
            page=tot_pg,
        ),
        currency=ExtractedField[str](
            value=cur_val,
            confidence=cur_conf if cur_val else 0.0,
            evidence=cur_ev,
            page=cur_pg,
        ),
        line_items=line_items,
        warnings=warnings,
    )


def cross_check_with_regex(doc: DocumentText, result: ExtractionResult) -> ExtractionResult:
    """Cross-check invoice_number and invoice_date against explicit regex matches in source."""
    pages_text = (
        [(p.page_no, p.text) for p in doc.pages] if doc.pages else [(1, s.text) for s in doc.sheets]
    )

    if result.invoice_number.value is None:
        for page_no, text in pages_text:
            match = _INVOICE_NO_RE.search(text)
            if match:
                val = match.group(1).strip()
                result.invoice_number = ExtractedField[str](
                    value=val,
                    confidence=0.80,
                    evidence=match.group(0).strip(),
                    page=page_no,
                )
                break

    if result.invoice_date.value is None:
        for page_no, text in pages_text:
            match = _INVOICE_DATE_RE.search(text)
            if match:
                parsed = parse_iso_date(match.group(1).strip())
                if parsed is not None:
                    result.invoice_date = ExtractedField[date](
                        value=parsed,
                        confidence=0.80,
                        evidence=match.group(0).strip(),
                        page=page_no,
                    )
                    break

    return result
