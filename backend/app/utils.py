import re
from datetime import date

_DATE_PATTERNS = [
    # 2026-12-09, 2026_12_09, 2026.12.09, 20261209
    (re.compile(r"(?<!\d)(20\d{2})[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])(?!\d)"), ("y", "m", "d")),
    # 09-12-2026, 09_12_2026, 09.12.2026  (day first)
    (re.compile(r"(?<!\d)(0[1-9]|[12]\d|3[01])[-_.](0[1-9]|1[0-2])[-_.](20\d{2})(?!\d)"), ("d", "m", "y")),
]


def date_from_filename(filename: str) -> date | None:
    """Find a date in a filename, e.g. 'exec_sales_report_2026-12-09.xlsx' -> 2026-12-09."""
    for pattern, order in _DATE_PATTERNS:
        if m := pattern.search(filename or ""):
            parts = dict(zip(order, m.groups()))
            try:
                return date(int(parts["y"]), int(parts["m"]), int(parts["d"]))
            except ValueError:
                continue
    return None


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "dataset"
