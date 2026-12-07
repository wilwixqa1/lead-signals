"""Offline check of the leads sheet: a stand-in for Google Sheets that behaves like a grid.

Run with:  python -m unittest tests.test_sheet -v
"""
import re
import unittest

from src import sheet_logic as logic
from src.sheets import LeadsSheet, col


class FakeTab:
    def __init__(self, title, ident):
        self.title, self.id, self.grid, self.frozen, self.linked = title, ident, [], 0, []

    def get_all_values(self):
        return [list(r) for r in self.grid]

    def row_values(self, n):
        return list(self.grid[n - 1]) if len(self.grid) >= n else []

    def reorder_noop(self):
        pass

    def freeze(self, rows=0, cols=0):
        self.frozen = rows

    def _ensure(self, rows):
        while len(self.grid) < rows:
            self.grid.append([])

    def update(self, values, range_name, value_input_option=None):
        if ":" in range_name:  # one column, written as typed-in text so Google makes it a link
            assert value_input_option == "USER_ENTERED"
            letters = re.match(r"[A-Z]+", range_name).group(0)
            start = int(range_name[len(letters):].split(":")[0]) - 1
            col_at = sum((ord(ch) - 64) * 26 ** i for i, ch in enumerate(reversed(letters))) - 1
            for i, (value,) in enumerate(values):
                assert value is None or value.startswith("http")
                if value is not None:
                    self.linked.append((start + i, col_at, value))
            return
        assert value_input_option == "RAW"
        start = int(range_name[1:]) - 1
        self._ensure(start + len(values))
        for i, row in enumerate(values):
            self.grid[start + i] = list(row)

    def append_rows(self, rows, value_input_option=None):
        assert value_input_option == "RAW"
        self.grid.extend(list(r) for r in rows)

    def update_cell(self, row, col, value):
        self._ensure(row)
        line = self.grid[row - 1]
        line.extend([""] * (col - len(line)))
        line[col - 1] = value

    def batch_clear(self, ranges):
        assert len(ranges) == 1 and ranges[0].startswith("A2:")
        del self.grid[1:]

    def clear(self):
        self.grid = []

    def set(self, row, header, value):  # what Will does by hand in the sheet
        self.update_cell(row, self.grid[0].index(header) + 1, value)


class FakeBook:
    def __init__(self):
        self.tabs, self.validations = [FakeTab("Sheet1", 0)], []

    def worksheets(self):
        return list(self.tabs)

    def add_worksheet(self, title, rows, cols):
        tab = FakeTab(title, len(self.tabs))
        self.tabs.append(tab)
        return tab

    def del_worksheet(self, ws):
        self.tabs.remove(ws)

    def reorder_worksheets(self, tabs):
        self.tabs = list(tabs)

    def fetch_sheet_metadata(self, params=None):
        return {"sheets": []}

    def batch_update(self, body):
        self.validations.append(body)


def cand(company="", bucket="Good", source="DefiLlama Raises", signal="Raised $4M Seed", headline="", link="", repeat="", day="2026-12-05"):
    return {"company": company, "bucket": bucket, "source": source, "signal": signal, "headline": headline,
            "link": link or f"https://x.example/{company or 'article'}", "repeat_signal": repeat, "date_found": day,
            "what_it_does": "Stablecoin payroll", "signal_date": day, "reason": "", "website": "", "provider_mentioned": ""}


class SheetFlow(unittest.TestCase):
    def test_reload_keeps_notes_and_sent_companies(self):
        book = FakeBook()
        sheet = LeadsSheet(book)
        sheet.sync([cand("Alpha"), cand("Beta"), cand("Gamma", bucket="No use case")], "2026-12-05")
        new = sheet.tabs["New leads"]
        rows = [dict(zip(new.grid[0], r)) for r in new.grid[1:]]
        new.set(2 + [r["Company"] for r in rows].index("Alpha"), "Action", "Send")
        new.set(2 + [r["Company"] for r in rows].index("Beta"), "Your note", "ask about payroll")
        text = sheet.reload([cand("Alpha"), cand("Beta"), cand("Delta"), cand("Gamma", bucket="No use case")], "2026-12-06")
        self.assertIn("reloaded", text)
        rows = [dict(zip(new.grid[0], r)) for r in new.grid[1:]]
        self.assertEqual(sorted(r["Company"] for r in rows), ["Beta", "Delta"])  # Alpha was sent, so it stays in In outreach
        self.assertEqual(next(r for r in rows if r["Company"] == "Beta")["Your note"], "ask about payroll")
        self.assertEqual([r[logic.OUTREACH_HEADERS.index("Company")] for r in sheet.tabs["In outreach"].grid[1:]], ["Alpha"])

    def test_inbox_empties_as_will_works(self):
        book = FakeBook()
        sheet = LeadsSheet(book)
        self.assertEqual([t.title for t in book.tabs], ["New leads", "In outreach", "Archive", "Intake"])
        self.assertEqual(len(book.validations), 2)  # the Send/Skip dropdown and the colour rules on New leads, set once
        new, outreach, archive, intake = (sheet.tabs[t] for t in ["New leads", "In outreach", "Archive", "Intake"])

        # Day 1: four candidates. The rejected one goes straight to Archive.
        note, feedback = sheet.sync([
            cand("Acme"),
            cand(headline="Payroll startup raises seed for stablecoin payouts", bucket="Unsure", source="CoinDesk"),
            cand("WalletCo", bucket="Competitor"),
            cand("Twice Inc", bucket="Unjudged", repeat="yes: also Y Combinator directory (YC Fall 2026, team of 4)"),
        ], "2026-12-05")
        names = [r[1] or r[logic.NEW_HEADERS.index("Headline")] for r in new.grid[1:]]
        self.assertEqual(names, ["Acme", "Payroll startup raises seed for stablecoin payouts", "Twice Inc"])  # good leads, then unsure, then unjudged
        self.assertEqual([r[0] for r in archive.grid[1:]], ["Judge: Competitor"])
        self.assertEqual(feedback, [])

        # Will sends Acme, skips the article with a reason, and adds a company by hand.
        new.set(2, "Action", "Send")
        new.set(3, "Action", "Skip")
        new.set(3, "Your note", "too big, already public")
        intake.append_rows([["https://www.new-pay.io", "met at an event", ""], ["Already Done", "", "Picked up 2026-12-01"]], value_input_option="RAW")

        # Day 2
        items = sheet.read_intake("2026-12-06")
        self.assertEqual([(i["title"], i["website"]) for i in items], [("New Pay", "https://www.new-pay.io")])
        self.assertEqual(intake.grid[1][2], "Picked up 2026-12-06")
        note, feedback = sheet.sync([
            cand("ACME Inc.", source="SEC Form D filings", signal="Filed Form D", day="2026-12-06"),  # same Acme, now in outreach
            cand("Delta", day="2026-12-06"),
            cand("Twice Inc", bucket="Good", source="CoinDesk", signal="launch", day="2026-12-06"),      # third signal on an inbox lead
        ], "2026-12-06")

        self.assertEqual([r[1] for r in outreach.grid[1:]], ["Acme"])
        self.assertEqual(outreach.grid[1][0], "2026-12-06: SEC Form D filings (Filed Form D)")           # flagged, not re-listed
        self.assertEqual(archive.grid[2][0], "Skipped: too big, already public")
        self.assertEqual(len(feedback), 1)
        self.assertIn("too big, already public", feedback[0])
        names = [r[1] for r in new.grid[1:]]
        self.assertEqual(names, ["Delta", "Twice Inc"])                                                   # the inbox holds only what is untouched
        self.assertIn("CoinDesk (launch)", new.grid[2][logic.NEW_HEADERS.index("Other signals")])
        self.assertIn("1 sent to In outreach", note)

        # Day 3: another signal on Acme, which has been in outreach since yesterday.
        sheet.sync([cand("Acme", source="The Block", signal="launch", day="2026-12-07")], "2026-12-07")
        self.assertEqual(outreach.grid[1][0], "2026-12-07: The Block (launch)")
        self.assertEqual(len(outreach.grid), 2)
        self.assertEqual([r[1] for r in new.grid[1:]], ["Delta", "Twice Inc"])

        # Opening the same sheet again must not rebuild headers or add a second dropdown.
        LeadsSheet(book)
        self.assertEqual(len(book.validations), 4)  # a dropdown and colour rules on New leads and on Today, each set once
        self.assertEqual(new.grid[0], logic.NEW_HEADERS)


if __name__ == "__main__":
    unittest.main()
