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
    "Follow-ups": logic.FOLLOW_HEADERS,
    "Later": logic.LATER_HEADERS,
    "Archive": logic.ARCHIVE_HEADERS,
    "Intake": logic.INTAKE_HEADERS,
}
LISTS = {"Today": "the companies to reach out to today", "B batch": "the best B leads, for a weekly automated run"}
TAB_ORDER = ["Today", "Follow-ups", "New leads", "B batch", "Later", "Stats", "Archive", "Intake", "Attio"]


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
        if "In outreach" in existing and "Follow-ups" not in existing:  # the tab's name before 2026-12-08
            existing["In outreach"].update_title("Follow-ups")
            existing["Follow-ups"] = existing.pop("In outreach")
        self.tabs = {}
        self.rearranged: list[str] = []
        brand_new = "New leads" not in existing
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
        if brand_new:
            # A brand-new Google Sheet starts with one empty tab; remove it so the leads open first.
            for title, ws in existing.items():
                if title not in TABS and not ws.get_all_values():
                    self.book.del_worksheet(ws)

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

    def reload(self, candidates: list[dict], today: str) -> str:
        """Replace the list with a freshly judged one, keeping everything Will has done.

        His marks are carried out first, as on a daily run. Companies in Follow-ups, companies he set
        aside or skipped, and finished sequences stay where they are. His notes on leads still in the
        inbox are kept. Everything else (New leads, rows the judge archived, companies set aside for
        having no product yet) is rebuilt from `candidates`. Nothing "comes back" during a reload:
        the candidates are the whole history, not new events.
        """
        first, _ = self.sync([], today)
        notes = {r.get("Key", ""): r.get("Your note", "") for r in self._records("New leads") if str(r.get("Your note", "")).strip()}
        later = [r for r in self._records("Later") if r.get("Why later") != "No live product yet"]
        archive = [r for r in self._records("Archive") if not str(r.get("Why archived", "")).startswith("Judge:")]
        settled = {r.get("Key", "") for r in self._records("Follow-ups") + later + archive}
        self._rewrite("Later", later)
        self._rewrite("Archive", archive)
        self._rewrite("New leads", [])

        # A company can have several rows on file (one per sighting). The newest one says whether it has a product.
        keys = [logic.candidate_to_row(c)["Key"] for c in candidates]
        newest = {k: c.get("product", "") for k, c in zip(keys, candidates) if c.get("product")}
        fresh = [{**c, "product": newest.get(k, "")} for k, c in zip(keys, candidates) if k not in settled]
        result, _ = self.sync(fresh, today, returns=False)
        if notes:
            ws, note_at = self.tabs["New leads"], logic.NEW_HEADERS.index("Your note") + 1
            for i, row in enumerate(self._records("New leads")):
                if notes.get(row.get("Key", "")):
                    ws.update_cell(i + 2, note_at, notes[row["Key"]])
        return f"{first}; then reloaded: {result}"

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

    def _write_lists(self, new_leads: list[dict], today: str) -> None:
        """Rewrite the Today and B batch tabs. They belong to the script, and marks can be made on them directly."""
        today_rows = logic.build_today(new_leads, today)
        batch_rows = logic.build_b_batch(new_leads, today, today_rows)
        footers = {
            "Today": f"Updated {today}. Mark each company in column A: Sent (and how), Later or Skip. The next update files it and refills the list.",
            "B batch": f"Updated {today}. The best B leads that are not on Today, known funding first. Mark them here the same way.",
        }
        sheets = {w.title: w for w in self.book.worksheets()}
        for title, rows in (("Today", today_rows), ("B batch", batch_rows)):
            ws = sheets.get(title) or self.book.add_worksheet(title=title, rows=80, cols=len(logic.TODAY_HEADERS) + 2)
            sheets[title] = ws
            ws.clear()
            table = [logic.TODAY_HEADERS] + [[r.get(h, "") for h in logic.TODAY_HEADERS] for r in rows] + [[""], [footers[title]]]
            ws.update(values=table, range_name="A1", value_input_option="RAW")
            ws.freeze(rows=1, cols=3)
            self._make_links_clickable(ws, rows, logic.TODAY_HEADERS)
        wanted = [sheets[t] for t in TAB_ORDER if t in sheets] + [w for t, w in sheets.items() if t not in TAB_ORDER]
        if [w.title for w in wanted] != list(sheets):
            try:
                self.book.reorder_worksheets(wanted)
            except Exception as exc:  # noqa: BLE001 - tab order is a nicety
                print(f"could not put the tabs in order: {type(exc).__name__}: {exc}")

    def write_stats(self, today: str, totals: dict, health: list[dict] | None = None) -> None:
        """Rewrite the Stats tab from scratch. It belongs to the script; nothing typed there is kept."""
        table = stats.build(today, totals, health, self._records("Follow-ups"), self._records("Archive"))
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

    def _dress(self) -> None:
        """Dropdowns and colours, set afresh on every run so they always match the columns.

        Colour rules live on the column and follow the text, so they survive rows moving. Colours
        painted by hand on the two lists are cleared, because the rows under them change on each update.
        """
        green, pale, grey, amber, red = (0.42, 0.80, 0.52), (0.80, 0.94, 0.82), (0.91, 0.91, 0.91), (1.0, 0.90, 0.60), (0.96, 0.78, 0.75)
        rules = [("Priority", "TEXT_EQ", "A", green), ("Priority", "TEXT_EQ", "B", pale), ("Priority", "TEXT_EQ", "C", grey)]
        rules += [("Status", "TEXT_EQ", name, green if name.startswith(("Net new", "Mine")) else pale) for name in attio.OPEN]
        rules += [("Status", "TEXT_EQ", attio.UNSURE, amber), ("Status", "TEXT_EQ", attio.NOT_CHECKED, grey)]
        rules += [("Status", "TEXT_EQ", name, amber) for name in attio.HOLD]
        rules += [("Status", "TEXT_STARTS_WITH", name, red) for name in attio.BLOCKED]
        rules += [("Due", "TEXT_EQ", "Due today", green), ("Due", "TEXT_STARTS_WITH", "Overdue", red),
                  ("Due", "TEXT_EQ", "Replied", pale), ("Due", "TEXT_EQ", "Meeting booked", pale)]
        sheets = {w.title: w for w in self.book.worksheets()}
        dressed = [("New leads", logic.NEW_HEADERS, logic.LEAD_ACTIONS), ("Today", logic.TODAY_HEADERS, logic.LEAD_ACTIONS),
                   ("B batch", logic.TODAY_HEADERS, logic.LEAD_ACTIONS), ("Follow-ups", logic.FOLLOW_HEADERS, logic.FOLLOW_ACTIONS)]
        try:
            meta = self.book.fetch_sheet_metadata(params={"fields": "sheets(properties(sheetId),conditionalFormats)"})
            have = {sh["properties"]["sheetId"]: len(sh.get("conditionalFormats", [])) for sh in meta.get("sheets", [])}
        except Exception as exc:  # noqa: BLE001 - appearance only
            print(f"could not read existing colour rules: {type(exc).__name__}: {exc}")
            have = {}
        requests = []
        for title, headers, actions in dressed:
            ws = sheets.get(title)
            if ws is None:
                continue
            requests += [{"deleteConditionalFormatRule": {"sheetId": ws.id, "index": 0}} for _ in range(have.get(ws.id, 0))]
            requests.append({"setDataValidation": {
                "range": {"sheetId": ws.id, "startRowIndex": 1, "startColumnIndex": 0, "endColumnIndex": 1},
                "rule": {"condition": {"type": "ONE_OF_LIST", "values": [{"userEnteredValue": a} for a in actions]},
                         "showCustomUi": True, "strict": False},
            }})
            if title in LISTS:
                requests.append({"repeatCell": {"range": {"sheetId": ws.id, "startRowIndex": 1}, "cell": {"userEnteredFormat": {}},
                                                "fields": "userEnteredFormat.backgroundColor"}})
            for header, kind, text, (r, g, b) in rules:
                if header not in headers:
                    continue
                at = headers.index(header)
                requests.append({"addConditionalFormatRule": {"index": 0, "rule": {
                    "ranges": [{"sheetId": ws.id, "startRowIndex": 1, "startColumnIndex": at, "endColumnIndex": at + 1}],
                    "booleanRule": {"condition": {"type": kind, "values": [{"userEnteredValue": text}]},
                                    "format": {"backgroundColor": {"red": r, "green": g, "blue": b}}},
                }}})
        try:
            self.book.batch_update({"requests": requests})
        except Exception as exc:  # noqa: BLE001 - dropdowns and colours are a nicety
            print(f"could not set dropdowns and colours: {type(exc).__name__}: {exc}")

    def _rewrite(self, title: str, rows: list[dict]) -> None:
        """Replace every row of one of the script's own tabs. Text goes in RAW so nothing scraped can run as a formula."""
        ws, headers = self.tabs[title], TABS[title]
        ws.batch_clear([f"A2:{col(len(headers))}"])
        if not rows:
            return
        if getattr(ws, "row_count", 10**9) < len(rows) + 50:
            ws.resize(rows=len(rows) + 500)  # a new tab has 1,000 rows; a list can be longer
        ws.update(values=[[r.get(h, "") for h in headers] for r in rows], range_name="A2", value_input_option="RAW")
        if title in ("New leads", "Follow-ups"):
            self._make_links_clickable(ws, rows, headers)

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

    def later_due(self, today: str) -> list[dict]:
        """Companies set aside in Later whose website is due to be read again."""
        return logic.later_due(self._records("Later"), today)

    def sync(self, candidates: list[dict], today: str, returns: bool = True) -> tuple[str, list[str]]:
        """Carry out Will's marks and add today's candidates. Returns (note, feedback lines)."""
        index = self._attio_index(today)
        inbox = self._records("New leads")
        today_rows = self._other_tab("Today")
        later = self._records("Later")
        logic.apply_list_actions(inbox, today_rows, later)
        logic.apply_list_actions(inbox, self._other_tab("B batch"), later)
        plan = logic.plan_sync(
            inbox, candidates, today, index, followups=self._records("Follow-ups"), later=later,
            archive=self._records("Archive"), marked_on=logic.marked_on(today_rows, today), returns=returns,
        )
        # Where a company is going is written before the list it leaves, so a failure half way never loses it.
        for title, rows in (("Follow-ups", plan["followups"]), ("Later", plan["later"]), ("Archive", plan["archive"]), ("New leads", plan["new_leads"])):
            self._rewrite(title, rows)
        try:
            self._write_lists(plan["new_leads"], today)
            self._dress()
        except Exception as exc:  # noqa: BLE001 - the lists are views; the leads are already saved
            print(f"could not write the Today and B batch tabs: {type(exc).__name__}: {exc}")

        n = plan["counts"]
        due = sum(1 for r in plan["followups"] if str(r.get("Due", "")).startswith(("Due today", "Overdue")))
        note = (
            f"sheet updated: {len(plan['new_leads'])} in New leads, {len(plan['followups'])} in Follow-ups ({due} due), "
            f"{len(plan['later'])} in Later; this run: {n['sent']} sent, {n['later']} set aside, {n['skipped']} skipped, "
            f"{n['back']} brought back, {n['no product']} with no product yet, {n['judged out']} judged not a lead, {n['ended']} sequences ended"
        )
        return note, plan["feedback"]
