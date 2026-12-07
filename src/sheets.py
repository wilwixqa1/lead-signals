"""Google Sheets connection for the leads sheet. All decisions live in sheet_logic.py.

Needs two repository secrets:
  GOOGLE_SERVICE_ACCOUNT_JSON  the key file of a Google "service account" (a robot account)
  LEADS_SHEET_ID               the id of a Google Sheet shared with that account as Editor
Without them connect() returns None and the run writes files only.
"""
from __future__ import annotations

import json
import os
import re

from . import attio
from . import sheet_logic as logic
from . import stats

def col(n: int) -> str:
    """Column letter for the n-th column, counting from 1: 1 is A, 27 is AA."""
    letters = ""
    while n:
        n, rest = divmod(n - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


SAFE_LINK = re.compile(r"^https?://[^\s\"'<>]+$")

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

    # Google allows 60 reads a minute. The backing-off client waits and retries instead of failing.
    client = gspread.service_account_from_dict(json.loads(creds), http_client=gspread.BackOffHTTPClient)
    return LeadsSheet(client.open_by_key(sheet_id))


class LeadsSheet:
    def __init__(self, spreadsheet):
        self.book = spreadsheet
        existing = {ws.title: ws for ws in self.book.worksheets()}
        self.tabs = {}
        self.rearranged: list[str] = []
        for title, headers in TABS.items():
            ws = existing.get(title) or self.book.add_worksheet(title=title, rows=1000, cols=len(headers) + 2)
            current = ws.row_values(1)
            if current != headers:
                if current and title in existing:
                    self._rearrange(ws, headers)
                    self.rearranged.append(title)
                else:
                    ws.update(values=[headers], range_name="A1", value_input_option="RAW")
                ws.freeze(rows=1)
            self.tabs[title] = ws
        if "New leads" not in existing:
            self._add_action_dropdown()
            self._add_colours(self.tabs["New leads"], logic.NEW_HEADERS)
            # A brand-new Google Sheet starts with one empty tab; remove it so New leads opens first.
            for title, ws in existing.items():
                if title not in TABS and not ws.get_all_values():
                    self.book.del_worksheet(ws)
        elif "New leads" in self.rearranged:
            # The sheet began life as an uploaded file with colours painted on single cells. Rows move
            # on every update, so those are cleared once and replaced by rules that follow the text.
            self._clear_painted_cells()
            self._add_colours(self.tabs["New leads"], logic.NEW_HEADERS)

    @staticmethod
    def _rearrange(ws, headers: list[str]) -> None:
        """Rewrite a tab whose columns are in an older order, matching each value to its column by name."""
        values = ws.get_all_values()
        was = values[0]
        rows = [dict(zip(was, row + [""] * (len(was) - len(row)))) for row in values[1:]]
        ws.clear()
        if getattr(ws, "col_count", 10**9) < len(headers):
            ws.resize(cols=len(headers) + 2)
        ws.update(values=[headers] + [[r.get(h, "") for h in headers] for r in rows], range_name="A1", value_input_option="RAW")

    def _clear_painted_cells(self) -> None:
        requests = [
            {"repeatCell": {"range": {"sheetId": self.tabs[title].id, "startRowIndex": 1}, "cell": {"userEnteredFormat": {}},
                            "fields": "userEnteredFormat(backgroundColor,textFormat)"}}
            for title in ("New leads", "Archive", "In outreach")
        ]
        try:
            self.book.batch_update({"requests": requests})
        except Exception as exc:  # noqa: BLE001 - appearance only
            print(f"could not clear old cell colours: {type(exc).__name__}: {exc}")

    def _add_action_dropdown(self, ws=None) -> None:
        ws = ws or self.tabs["New leads"]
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

    def reload(self, candidates: list[dict], today: str) -> str:
        """Replace the list with a freshly judged one, keeping everything Will has done.

        Send and Skip choices are carried out first, as on a daily run. Leads in In outreach and
        leads he skipped stay where they are. His notes on leads still in the inbox are kept.
        Everything else in New leads, and every row the judge archived, is rebuilt from `candidates`.
        """
        inbox = self._records("New leads")
        logic.apply_today_actions(inbox, self._other_tab("Today"))
        acted = [r for r in inbox if str(r.get("Action", "")).strip().lower() in ("send", "skip")]
        notes = {r.get("Key", ""): r.get("Your note", "") for r in inbox if r not in acted and str(r.get("Your note", "")).strip()}
        note, _ = self.sync([], today) if acted else ("", [])

        outreach_keys = {r.get("Key", "") for r in self._records("In outreach")}
        archive = self._records("Archive")
        skipped = [r for r in archive if not str(r.get("Why archived", "")).startswith("Judge:")]
        settled = outreach_keys | {r.get("Key", "") for r in skipped}

        ws = self.tabs["Archive"]
        ws.batch_clear([f"A2:{col(len(logic.ARCHIVE_HEADERS))}"])
        if skipped:
            ws.update(values=[[r.get(h, "") for h in logic.ARCHIVE_HEADERS] for r in skipped], range_name="A2", value_input_option="RAW")
        self.tabs["New leads"].batch_clear([f"A2:{col(len(logic.NEW_HEADERS))}"])

        fresh = [c for c in candidates if logic.candidate_to_row(c)["Key"] not in settled]
        result, _ = self.sync(fresh, today)
        if notes:
            ws, note_at = self.tabs["New leads"], logic.NEW_HEADERS.index("Your note") + 1
            for i, row in enumerate(self._records("New leads")):
                if notes.get(row.get("Key", "")):
                    ws.update_cell(i + 2, note_at, notes[row["Key"]])
        return (note + "; then " if note else "") + "reloaded: " + result

    def _other_tab(self, title: str) -> list[dict]:
        """Rows of a tab the script does not own, or [] if the tab does not exist."""
        for ws in self.book.worksheets():
            if ws.title.strip().lower() == title.lower():
                values = ws.get_all_values()
                if len(values) < 2:
                    return []
                headers = values[0]
                return [dict(zip(headers, row + [""] * (len(headers) - len(row)))) for row in values[1:]]
        return []

    def _attio_index(self, today: str) -> dict:
        """What Attio says about each company, from the Attio tabs. Kept in memory only."""
        try:
            summary, export = self._other_tab("Attio"), self._other_tab("Attio export")
            return attio.build_index(summary, export, today) if summary or export else {}
        except Exception as exc:  # noqa: BLE001 - never lose a run because an export has an odd shape
            print(f"could not read the Attio tabs: {type(exc).__name__}: {exc}")
            return {}

    def _write_today(self, new_leads: list[dict], today: str) -> None:
        """Rewrite the Today tab: the companies to reach out to today. It belongs to the script.

        It is kept as the first tab, and Send or Skip can be chosen on it directly.
        """
        rows = logic.build_today(new_leads, today)
        sheets = self.book.worksheets()
        ws = next((w for w in sheets if w.title == "Today"), None)
        # The dropdown and colours sit on columns, so they are set again whenever the columns change.
        set_up = ws is None or ws.row_values(1) != logic.TODAY_HEADERS
        if ws is None:
            ws = self.book.add_worksheet(title="Today", rows=80, cols=len(logic.TODAY_HEADERS) + 2)
        ws.clear()
        table = [logic.TODAY_HEADERS] + [[r.get(h, "") for h in logic.TODAY_HEADERS] for r in rows]
        table += [[""], [f"Updated {today}. Choose Send or Skip in column A. On the next run a sent company moves to In outreach, "
                         "a skipped one to Archive, and the list refills."]]
        ws.update(values=table, range_name="A1", value_input_option="RAW")
        ws.freeze(rows=1, cols=3)
        self._make_links_clickable(ws, rows, logic.TODAY_HEADERS)
        if set_up:
            self._add_action_dropdown(ws)
            self._add_colours(ws, logic.TODAY_HEADERS)
        if sheets and sheets[0].title != "Today":
            try:
                self.book.reorder_worksheets([ws] + [w for w in sheets if w.title != "Today"])
            except Exception as exc:  # noqa: BLE001 - tab order is a nicety
                print(f"could not move the Today tab to the front: {type(exc).__name__}: {exc}")

    def write_stats(self, today: str, totals: dict, health: list[dict] | None = None) -> None:
        """Rewrite the Stats tab from scratch. It belongs to the script; nothing typed there is kept."""
        table = stats.build(today, totals, health, self._records("In outreach"), self._records("Archive"))
        existing = {ws.title: ws for ws in self.book.worksheets()}
        ws = existing.get("Stats") or self.book.add_worksheet(title="Stats", rows=100, cols=len(stats.HEADERS) + 2)
        ws.clear()
        ws.update(values=table, range_name="A1", value_input_option="RAW")
        ws.freeze(rows=1, cols=1)

    def _make_links_clickable(self, ws, rows: list[dict], headers: list[str]) -> None:
        """Write the link columns again as typed-in text, which Google turns into links.

        Everything else stays RAW. Only plain web addresses are written this way; anything else
        in those columns is left as it was, so no scraped text can ever run as a formula.
        """
        if not rows:
            return
        for header in logic.LINK_COLUMNS:
            if header not in headers:
                continue
            letter = col(headers.index(header) + 1)
            column = []
            for r in rows:
                value = str(r.get(header, "")).strip()
                column.append([value if SAFE_LINK.match(value) else None])  # None leaves the cell untouched
            try:
                ws.update(values=column, range_name=f"{letter}2:{letter}{len(rows) + 1}", value_input_option="USER_ENTERED")
            except Exception as exc:  # noqa: BLE001 - links are a nicety; never lose the run over them
                print(f"could not make the {header} column clickable: {type(exc).__name__}: {exc}")

    def _add_colours(self, ws, headers: list[str]) -> None:
        """Colour the Priority and Status cells. Rules live on the column, so they survive every update.

        Any colour rules already on the tab are removed first, so the columns can move without
        leaving stale rules behind.
        """
        green, pale, grey, amber, red = (0.42, 0.80, 0.52), (0.80, 0.94, 0.82), (0.91, 0.91, 0.91), (1.0, 0.90, 0.60), (0.96, 0.78, 0.75)
        rules = [("Priority", "TEXT_EQ", "A", green), ("Priority", "TEXT_EQ", "B", pale), ("Priority", "TEXT_EQ", "C", grey)]
        rules += [("Status", "TEXT_EQ", name, green if name.startswith(("Net new", "Mine")) else pale) for name in attio.OPEN]
        rules += [("Status", "TEXT_EQ", attio.UNSURE, amber), ("Status", "TEXT_EQ", attio.NOT_CHECKED, grey)]
        rules += [("Status", "TEXT_EQ", name, amber) for name in attio.HOLD]
        rules += [("Status", "TEXT_STARTS_WITH", name, red) for name in attio.BLOCKED]
        requests = []
        try:
            meta = self.book.fetch_sheet_metadata(params={"fields": "sheets(properties(sheetId),conditionalFormats)"})
            mine = next((sh for sh in meta.get("sheets", []) if sh["properties"]["sheetId"] == ws.id), {})
            requests += [{"deleteConditionalFormatRule": {"sheetId": ws.id, "index": 0}} for _ in mine.get("conditionalFormats", [])]
        except Exception as exc:  # noqa: BLE001 - appearance only
            print(f"could not read existing colour rules: {type(exc).__name__}: {exc}")
        for header, kind, text, (r, g, b) in rules:
            if header not in headers:
                continue
            at = headers.index(header)
            requests.append({
                "addConditionalFormatRule": {
                    "index": 0,
                    "rule": {
                        "ranges": [{"sheetId": ws.id, "startRowIndex": 1, "startColumnIndex": at, "endColumnIndex": at + 1}],
                        "booleanRule": {
                            "condition": {"type": kind, "values": [{"userEnteredValue": text}]},
                            "format": {"backgroundColor": {"red": r, "green": g, "blue": b}},
                        },
                    },
                }
            })
        try:
            self.book.batch_update({"requests": requests})
        except Exception as exc:  # noqa: BLE001 - colours are a nicety
            print(f"could not add colours: {type(exc).__name__}: {exc}")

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
        index = self._attio_index(today)
        inbox = self._records("New leads")
        logic.apply_today_actions(inbox, self._other_tab("Today"))
        plan = logic.plan_sync(inbox, candidates, outreach_keys, today, index)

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
        ws.batch_clear([f"A2:{col(len(logic.NEW_HEADERS))}"])
        if body:
            if getattr(ws, "row_count", 10**9) < len(body) + 50:
                ws.resize(rows=len(body) + 500)  # a new tab has 1,000 rows; the list can be longer
            ws.update(values=body, range_name="A2", value_input_option="RAW")
            self._make_links_clickable(ws, plan["new_leads"], logic.NEW_HEADERS)
        try:
            self._write_today(plan["new_leads"], today)
        except Exception as exc:  # noqa: BLE001 - the daily list is a view; the leads are already saved
            print(f"could not write the Today tab: {type(exc).__name__}: {exc}")

        note = (
            f"sheet updated: {len(plan['new_leads'])} in New leads, {len(plan['to_outreach'])} sent to In outreach, "
            f"{len(plan['to_archive'])} archived, {len(plan['flags'])} outreach rows flagged with a new signal"
        )
        return note, plan["feedback"]
