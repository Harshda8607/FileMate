"""Regex-based information extraction for TXT / LOG / CSV files."""
import hashlib
import re
from datetime import date
from pathlib import Path

T_EMAIL, T_TXN, T_MOBILE, T_DATE = "Email", "Transaction ID", "Mobile Number", "Date"
T_IP, T_URL, T_ORDER, T_PAN, T_AMOUNT = "IP Address", "URL", "Order/Invoice ID", "PAN Number", "Amount"
TYPES = [T_EMAIL, T_TXN, T_MOBILE, T_DATE, T_ORDER, T_AMOUNT, T_IP, T_URL, T_PAN]

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}\b")
TXN_PREFIX_RE = re.compile(r"\b(?:TXN|TRX|TRN|TID|UTR)[-_#]?(?=[A-Z0-9\-]*\d)[A-Z0-9\-]{5,}\b", re.I)
TXN_LABEL_RE = re.compile(
    r"\b(?:transaction|txn|trans|payment|ref(?:erence)?)\s*(?:id|no\.?|number|ref)?\s*[:#=]\s*([A-Z0-9][A-Z0-9\-_]{5,})", re.I)
MOBILE_IN_RE = re.compile(r"(?<![\w.+])(?:(?:\+91|91|0)[\s\-]?)?[6-9]\d{4}[\s\-]?\d{5}(?![\w])")
MOBILE_INTL_RE = re.compile(r"(?<![\w.])\+(?!91\b)\d{1,3}[\s\-]\(?\d{2,4}\)?[\s\-]?\d{3,4}[\s\-]?\d{3,4}(?![\w])")

_MON = r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?"
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
DATE_ISO_RE = re.compile(r"\b(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})\b")
DATE_DMY_RE = re.compile(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})\b")
DATE_TXT1_RE = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?[\s\-]+{_MON}[\s\-,]+(\d{{4}})\b", re.I)
DATE_TXT2_RE = re.compile(rf"\b{_MON}\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.I)

IP_RE = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b")
URL_RE = re.compile(r"\bhttps?://[^\s<>\"')\]]+", re.I)
ORDER_RE = re.compile(r"\b(?:INV|ORD|PO|BILL)[-_#]?\d{3,}[A-Z0-9\-]*\b", re.I)
PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
AMOUNT_RE = re.compile(r"(?<![A-Za-z])(?:₹|Rs\.?|INR|USD|\$)\s?\d[\d,]*(?:\.\d{1,2})?", re.I)


def _iso(y, m, d):
    try:
        if 1900 <= int(y) <= 2100:
            return date(int(y), int(m), int(d)).isoformat()
    except ValueError:
        pass
    return None


def _norm_mobile_in(raw):
    digits = re.sub(r"\D", "", raw)
    if len(digits) > 10:
        digits = digits[-10:]
    return f"+91 {digits[:5]} {digits[5:]}"


def _line_hits(line):
    """Yield (type, normalised_value) for one line of text."""
    for m in EMAIL_RE.finditer(line):
        yield T_EMAIL, m.group(0).lower()
    for m in TXN_PREFIX_RE.finditer(line):
        yield T_TXN, m.group(0).upper()
    for m in TXN_LABEL_RE.finditer(line):
        if re.search(r"\d", m.group(1)):
            yield T_TXN, m.group(1).upper()
    for m in MOBILE_IN_RE.finditer(line):
        yield T_MOBILE, _norm_mobile_in(m.group(0))
    for m in MOBILE_INTL_RE.finditer(line):
        yield T_MOBILE, re.sub(r"[\s\-()]+", " ", m.group(0)).strip()
    for m in DATE_ISO_RE.finditer(line):
        v = _iso(m.group(1), m.group(2), m.group(3))
        if v:
            yield T_DATE, v
    for m in DATE_DMY_RE.finditer(line):
        v = _iso(m.group(3), m.group(2), m.group(1))
        if v:
            yield T_DATE, v
    for m in DATE_TXT1_RE.finditer(line):
        v = _iso(m.group(3), MONTHS[m.group(2).lower()], m.group(1))
        if v:
            yield T_DATE, v
    for m in DATE_TXT2_RE.finditer(line):
        v = _iso(m.group(3), MONTHS[m.group(1).lower()], m.group(2))
        if v:
            yield T_DATE, v
    for m in ORDER_RE.finditer(line):
        yield T_ORDER, m.group(0).upper()
    for m in AMOUNT_RE.finditer(line):
        yield T_AMOUNT, re.sub(r"\s+", "", m.group(0)).upper().replace("RS.", "Rs.")
    for m in IP_RE.finditer(line):
        yield T_IP, m.group(0)
    for m in URL_RE.finditer(line):
        yield T_URL, m.group(0).rstrip(".,;:!?")
    for m in PAN_RE.finditer(line):
        yield T_PAN, m.group(0)


def extract_text(text: str):
    """Return de-duplicated records [{type, value, line}] (first occurrence wins)."""
    seen, out = set(), []
    for n, line in enumerate(text.splitlines(), 1):
        if len(line) > 5000:          # guard against minified one-line blobs
            line = line[:5000]
        for kind, value in _line_hits(line):
            key = (kind, value)
            if key not in seen:
                seen.add(key)
                out.append({"type": kind, "value": value, "line": n})
    return out


def extract_file(path: Path, max_bytes: int):
    """Read up to max_bytes of a text file. Returns (records, truncated)."""
    with open(path, "rb") as fh:
        data = fh.read(max_bytes + 1)
    truncated = len(data) > max_bytes
    data = data[:max_bytes]
    if b"\x00" in data[:4096]:
        raise ValueError("file does not contain readable text")
    return extract_text(data.decode("utf-8-sig", errors="replace")), truncated


def hash_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def mask_value(kind: str, value: str) -> str:
    """Hide most of a sensitive value for display / reports."""
    if kind == T_EMAIL:
        local, _, domain = value.partition("@")
        return f"{local[:1]}***@{domain}"
    if kind == T_TXN:
        return value[:3] + "*" * max(len(value) - 5, 3) + value[-2:] if len(value) >= 7 else value[:2] + "***"
    if kind == T_MOBILE:
        if value.startswith("+91 "):
            return "+91 " + re.sub(r"\d(?=(?:\D*\d){4})", "*", value[4:])
        return re.sub(r"\d(?=(?:\D*\d){4})", "*", value)
    if kind == T_PAN:
        return value[:2] + "*****" + value[-2:]
    return value
