import csv
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from zr_cz.db import Database

COLUMNS = [
    "ico", "first_name", "last_name", "business_name", "street", "house_number",
    "city", "postal_code", "region", "activity_name", "activity_code",
    "activity_active", "registration_status", "emails", "phones", "websites",
    "source", "source_url", "last_checked",
]


def export_csv(db: Database, path: Path) -> int:
    rows = db.export_rows()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


def export_xlsx(db: Database, path: Path) -> int:
    rows = db.export_rows()
    wb = Workbook()
    ws = wb.active
    ws.title = "OSVC"
    ws.append(COLUMNS)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="243447")
    for row in rows:
        ws.append([row.get(column) for column in COLUMNS])
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    for idx, column in enumerate(COLUMNS, 1):
        width = min(max(len(column) + 2, 14), 36)
        for cell in ws[get_column_letter(idx)]:
            if cell.value is not None:
                width = min(max(width, len(str(cell.value)) + 2), 36)
        ws.column_dimensions[get_column_letter(idx)].width = width
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return len(rows)
