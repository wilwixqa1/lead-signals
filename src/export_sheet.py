"""Write the leads sheet as an Excel file, laid out exactly like the Google Sheet.

Used until the Google connection is set up: the file is uploaded to Drive by hand, where it opens
as a Google Sheet. Run:  python -m src.export_sheet <output file>
"""
from __future__ import annotations

import csv
import pathlib
import sys

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from . import sheet_logic as logic
from .collectors import now_utc

ROOT = pathlib.Path(__file__).resolve().parent.parent
FILLS = {
    "Good": "C6EFCE", "Good, uses a competitor": "FFE699", "Unsure": "EDEDED",
    "No use case": "F8CBAD", "Not a company": "F8CBAD", "Competitor": "F4B183", "Existing customer or partner": "BDD7EE",
}
WIDTHS = {
    "Action": 9, "Why archived": 26, "New signal since sent": 24, "Company": 24, "Bucket": 22, "Provider named": 20, "Stage": 10, "Priority": 9, "Funding": 30,
    "Signal": 34, "What it does": 52, "Link": 30, "Website": 26, "Your note": 24, "Source": 22, "Signal date": 12,
    "Date found": 12, "Reason": 70, "Other signals": 34, "Headline": 34, "Key": 10, "Moved on": 12,
}
LINK_COLUMNS = ("Link", "Website")


def _write_tab(ws, headers: list[str], rows: list[dict], dropdown: bool = False) -> None:
    ws.append(headers)
    for row in rows:
        ws.append([row.get(h, "") for h in headers])
    for col, name in enumerate(headers, 1):
        head = ws.cell(row=1, column=col)
        head.font, head.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F3864")
        ws.column_dimensions[get_column_letter(col)].width = WIDTHS.get(name, 18)
    bucket_col = headers.index("Bucket") + 1 if "Bucket" in headers else None
    link_cols = [headers.index(h) + 1 for h in LINK_COLUMNS if h in headers]
    for r in range(2, ws.max_row + 1):
        if bucket_col:
            cell = ws.cell(row=r, column=bucket_col)
            if cell.value in FILLS:
                cell.fill = PatternFill("solid", fgColor=FILLS[cell.value])
        for col in link_cols:
            cell = ws.cell(row=r, column=col)
            address = str(cell.value or "").strip()
            if address and not address.startswith("http"):
                address = "https://" + address
            if address:
                cell.value, cell.hyperlink = address, address
                cell.font = Font(color="0563C1", underline="single")
        for cell in ws[r]:
            cell.alignment = Alignment(vertical="top", wrap_text=False)
    ws.freeze_panes = "C2"
    if ws.max_row > 1:
        ws.auto_filter.ref = ws.dimensions
    if dropdown:
        choice = DataValidation(type="list", formula1='"Send,Skip"', allow_blank=True)
        ws.add_data_validation(choice)
        choice.add(f"A2:A{max(ws.max_row, 2) + 500}")


def export(out_file: pathlib.Path) -> dict:
    with (ROOT / "out" / "candidates_all.csv").open() as f:
        candidates = list(csv.DictReader(f))
    plan = logic.plan_sync([], candidates, set(), now_utc().strftime("%Y-%m-%d"))
    wb = Workbook()
    _write_tab(wb.active, logic.NEW_HEADERS, plan["new_leads"], dropdown=True)
    wb.active.title = "New leads"
    _write_tab(wb.create_sheet("In outreach"), logic.OUTREACH_HEADERS, [])
    _write_tab(wb.create_sheet("Archive"), logic.ARCHIVE_HEADERS, plan["to_archive"])
    _write_tab(wb.create_sheet("Intake"), logic.INTAKE_HEADERS, [])
    wb.save(out_file)
    return plan


if __name__ == "__main__":
    import collections

    result = export(pathlib.Path(sys.argv[1]))
    print("New leads:", len(result["new_leads"]), collections.Counter(r["Bucket"] for r in result["new_leads"]).most_common())
    print("  by source:", collections.Counter(r["Source"] for r in result["new_leads"]).most_common(8))
    print("Archive:", len(result["to_archive"]), collections.Counter(r["Bucket"] for r in result["to_archive"]).most_common())
