"""Excel (.xlsx) export builder with openpyxl and formula-injection sanitization."""

from __future__ import annotations

import io
import re

from openpyxl import Workbook

_FORBIDDEN_SHEET_CHARS_RE = re.compile(r"[\[\]:*?/\\]")
_FORMULA_PREFIXES = ("=", "+", "-", "@")


def sanitize_spreadsheet_cell(val):
    """Neutralize Excel/CSV formula injection on string cells without altering numbers."""
    if isinstance(val, str) and val:
        stripped = val.lstrip(" \t\r\n")
        if val[0] in ("\t", "\r") or (stripped and stripped[0] in _FORMULA_PREFIXES):
            return "'" + val
    return val


def build_xlsx_bytes(sheet_title: str, headers: list[str], rows: list[list]) -> bytes:
    """Render headers + rows into an .xlsx workbook bytes buffer."""
    safe_title = _FORBIDDEN_SHEET_CHARS_RE.sub("-", sheet_title or "Report").strip()[:31] or "Report"
    safe_headers = [sanitize_spreadsheet_cell(h) for h in headers]
    safe_rows = [[sanitize_spreadsheet_cell(c) for c in row] for row in rows]
    wb = Workbook(write_only=True)
    ws = wb.create_sheet(title=safe_title)
    ws.append(safe_headers)
    for row in safe_rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
