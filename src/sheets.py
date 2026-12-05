"""Google Sheets connection for the leads sheet. All decisions live in sheet_logic.py.

Needs two repository secrets:
  GOOGLE_SERVICE_ACCOUNT_JSON  the key file of a Google "service account" (a robot account)
  LEADS_SHEET_ID               the id of a Google Sheet shared with that account as Editor
Without them connect() returns None and the run writes files only.
"""
from __future__ import annotations

import json
import os

from . import sheet_logic as logic

TABS = {
    "New leads": logic.NEW_HEADERS,
    "In outreach": logic.OUTREACH_HEADERS,
    "Archive": logic.ARCHIVE_HEADERS,
    "Intake": logic.INTAKE_HEADERS,
}


def connect():
    creds, sheet_id = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip(), os.environ.get("LEADS_SHEET_ID", "").strip()
    if not creds or not sheet_id:
        return None
    import gspread  # imported here so the run works without it when no sheet is configured

    client = gspread.service_account_from_dict(json.loads(creds))
    return LeadsSheet(client.open_by_key(sheet_id))


class LeadsSheet:
    def __init__(self, spreadsheet):
        self.book = spreadsheet
        existing = {ws.title: ws for ws in self.book.worksheets()}
        self.tabs = {}
        for title, headers in TABS.items():
            ws = existing.get(title) or self.book.add_worksheet(title=title, rows=1000, cols=len(headers) + 2)
            if ws.row_values(1) != headers:
                ws.update(values=[headers], range_name="A1", value_input_option="RAW")
                ws.freeze(rows=1)
            self.tabs[title] = ws
        if "New leads" not in existing:
            self._add_action_dropdown()
            # A brand-new Google Sheet starts with one empty tab; remove it so New leads opens first.
            for title, ws in existing.items():
                if title not in TABS and not ws.get_all_values():
                    self.book.del_worksheet(ws)

    def _add_action_dropdown(self) -> None:
        ws = self.tabs["New leads"]
        self.book.batch_update(
            {
                "requests": [
                    {
                        "setDataValidation": {
                            "range": {"sheetId": ws.id, "startRowIndex": 1, "startColumnIndex": 0, "endColumnIndex": 1},
                            "rule": {
                                "condition": {"type": "ONE_OF_LIST", "values": [{"userEnteredValue": "Send"}, {"userEnteredValue": "Skip"}]},
                                "showCustomUi": True,
                                "strict": False,
                            },
                        }
                    }
                ]
            }
        )

    def _records(self, title: str) -> list[dict]:
        values = self.tabs[title].get_all_values()
        if len(values) < 2:
            return []
        headers = values[0]
        return [dict(zip(headers, row + [""] * (len(headers) - len(row)))) for row in values[1:]]

    def read_intake(self, today: str) -> list[dict]:
        items, marks = logic.read_intake(self._records("Intake"), today)
        ws = self.tabs["Intake"]
        for row_number in marks:
            ws.update_cell(row_number, 3, f"Picked up {today}")
        return items

    def sync(self, candidates: list[dict], today: str) -> tuple[str, list[str]]:
        """Apply Will's Send / Skip choices and add today's candidates. Returns (note, feedback lines)."""
        outreach = self._records("In outreach")
        outreach_keys = {r.get("Key", "") for r in outreach}
        plan = logic.plan_sync(self._records("New leads"), candidates, outreach_keys, today)

        # Text is written RAW so a scraped headline that starts with "=" can never run as a formula.
        if plan["to_outreach"]:
            self.tabs["In outreach"].append_rows(
                [[r.get(h, "") for h in logic.OUTREACH_HEADERS] for r in plan["to_outreach"]], value_input_option="RAW"
            )
        if plan["to_archive"]:
            self.tabs["Archive"].append_rows(
                [[r.get(h, "") for h in logic.ARCHIVE_HEADERS] for r in plan["to_archive"]], value_input_option="RAW"
            )
        if plan["flags"]:
            ws = self.tabs["In outreach"]
            for i, r in enumerate(outreach):
                if r.get("Key") in plan["flags"]:
                    ws.update_cell(i + 2, 1, plan["flags"][r["Key"]])

        ws = self.tabs["New leads"]
        body = [[r.get(h, "") for h in logic.NEW_HEADERS] for r in plan["new_leads"]]
        ws.batch_clear([f"A2:{chr(64 + len(logic.NEW_HEADERS))}"])
        if body:
            ws.update(values=body, range_name="A2", value_input_option="RAW")

        note = (
            f"sheet updated: {len(plan['new_leads'])} in New leads, {len(plan['to_outreach'])} sent to In outreach, "
            f"{len(plan['to_archive'])} archived, {len(plan['flags'])} outreach rows flagged with a new signal"
        )
        return note, plan["feedback"]
