"""Master CSV report generation (pandas + csv)."""
import csv
import shutil

import pandas as pd

from .config import REPORT_COLUMNS, REPORT_DIR
from .extractor import T_DATE, T_EMAIL, T_MOBILE, T_TXN, mask_value

_FIELDS = (("emails", T_EMAIL), ("txns", T_TXN), ("mobiles", T_MOBILE), ("dates", T_DATE))


def _safe(value):
    """Neutralise spreadsheet formula injection (=, +, -, @ at start of a cell)."""
    s = "" if value is None else str(value)
    return "'" + s if s and s[0] in "=+-@\t\r" else s


def csv_rows(file_rows, mask=True):
    """Convert internal per-file rows to the 9 required report columns."""
    rows = []
    for r in file_rows:
        row = {c: r.get(c, "") for c in REPORT_COLUMNS}
        for key, kind in _FIELDS:
            vals = [mask_value(kind, v) if mask else v for v in r.get(key, [])]
            row[{"emails": "Extracted Email", "txns": "Transaction ID",
                 "mobiles": "Mobile Number", "dates": "Date"}[key]] = "; ".join(vals)
        rows.append(row)
    return rows


def write_report(rows, run_id):
    df = pd.DataFrame(rows, columns=REPORT_COLUMNS)
    for col in df.columns:
        df[col] = df[col].map(_safe)
    path = REPORT_DIR / f"master_report_{run_id}.csv"
    df.to_csv(path, index=False, encoding="utf-8-sig", quoting=csv.QUOTE_MINIMAL)
    shutil.copyfile(path, REPORT_DIR / "master_report.csv")   # always the latest run
    return path.name
