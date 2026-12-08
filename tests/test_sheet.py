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


def cand(company="", bucket="Good", source="DefiLlama Raises", signal="Raised $4M Seed", headline="", link="", repeat="", day="2026-12-05",
         product="Live", **more):
    return {"company": company, "bucket": bucket, "source": source, "signal": signal, "headline": headline,
            "link": link or f"https://x.example/{company or 'article'}", "repeat_signal": repeat, "date_found": day,
            "what_it_does": "Stablecoin payroll", "signal_date": day, "reason": "", "website": "", "provider_mentioned": "",
            "priority": "A", "product": product, **more}


def rows_of(tab):
    return [dict(zip(tab.grid[0], r + [""] * (len(tab.grid[0]) - len(r)))) for r in tab.grid[1:]]


def mark(tab, company, header, value):
    tab.set(2 + [r["Company"] for r in rows_of(tab)].index(company), header, value)


class SheetFlow(unittest.TestCase):
    def test_reload_keeps_notes_and_everything_will_has_done(self):
        book = FakeBook()
        sheet = LeadsSheet(book)
        sheet.sync([cand("Alpha"), cand("Beta"), cand("Gamma", bucket="No use case"), cand("Epsilon")], "2026-12-05")
        new = sheet.tabs["New leads"]
        mark(new, "Alpha", "Action", "Sent: Email")
        mark(new, "Epsilon", "Action", "Later")
        mark(new, "Beta", "Your note", "ask about payroll")
        everything = [cand("Alpha"), cand("Beta"), cand("Delta"), cand("Gamma", bucket="No use case"), cand("Epsilon"), cand("Unbuilt", product="Not yet")]
        text = sheet.reload(everything, "2026-12-06")
        self.assertIn("reloaded", text)
        rows = rows_of(new)
        self.assertEqual(sorted(r["Company"] for r in rows), ["Beta", "Delta"])
        self.assertEqual(next(r for r in rows if r["Company"] == "Beta")["Your note"], "ask about payroll")
        self.assertEqual([r["Company"] for r in rows_of(sheet.tabs["Follow-ups"])], ["Alpha"])
        self.assertEqual({r["Company"]: r["Why later"] for r in rows_of(sheet.tabs["Later"])},
                         {"Epsilon": "You chose Later", "Unbuilt": "No live product yet"})
        self.assertEqual([r["Why archived"] for r in rows_of(sheet.tabs["Archive"])], ["Judge: No use case"])
        sheet.reload(everything, "2026-12-07")  # a second reload changes nothing
        self.assertEqual(sorted(r["Company"] for r in rows_of(new)), ["Beta", "Delta"])
        self.assertEqual(len(rows_of(sheet.tabs["Later"])), 2)
        self.assertEqual(len(rows_of(sheet.tabs["Archive"])), 1)

    def test_inbox_empties_as_will_works(self):
        book = FakeBook()
        sheet = LeadsSheet(book)
        self.assertEqual([t.title for t in book.tabs], ["New leads", "Follow-ups", "Later", "Archive", "Intake"])
        new, follow, archive, intake = (sheet.tabs[t] for t in ["New leads", "Follow-ups", "Archive", "Intake"])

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
        self.assertEqual([t.title for t in book.tabs][:4], ["Today", "Follow-ups", "New leads", "B batch"])
        today = next(t for t in book.tabs if t.title == "Today")
        self.assertEqual([r["Company"] for r in rows_of(today)][:1], ["Acme"])

        # Will marks Acme as sent on the Today tab, skips the article with a reason, and adds a company by hand.
        mark(today, "Acme", "Action", "Sent: LinkedIn")
        new.set(3, "Action", "Skip")
        new.set(3, "Your note", "too big, already public")
        intake.append_rows([["https://www.new-pay.io", "met at an event", ""], ["Already Done", "", "Picked up 2026-12-01"]], value_input_option="RAW")

        # Day 2
        items = sheet.read_intake("2026-12-06")
        self.assertEqual([(i["title"], i["website"]) for i in items], [("New Pay", "https://www.new-pay.io")])
        self.assertEqual(intake.grid[1][2], "Picked up 2026-12-06")
        note, feedback = sheet.sync([
            cand("ACME Inc.", source="SEC Form D filings", signal="Filed Form D", day="2026-12-06"),  # same Acme, now being followed up
            cand("Delta", day="2026-12-06"),
            cand("Twice Inc", bucket="Good", source="CoinDesk", signal="launch", day="2026-12-06"),      # third signal on an inbox lead
        ], "2026-12-06")

        acme = rows_of(follow)[0]
        self.assertEqual((acme["Company"], acme["Channel"], acme["Messages sent"], acme["Next message"]), ("Acme", "LinkedIn", 1, "2 of 4"))
        self.assertEqual((acme["First sent"], acme["Next due"]), ("2026-12-05", "2026-12-08"))            # marked on the day the list was written
        self.assertEqual(acme["New signal since sent"], "2026-12-06: SEC Form D filings (Filed Form D)")   # flagged, not re-listed
        self.assertEqual(archive.grid[2][0], "Skipped: too big, already public")
        self.assertEqual(len(feedback), 1)
        self.assertIn("too big, already public", feedback[0])
        self.assertEqual([r[1] for r in new.grid[1:]], ["Delta", "Twice Inc"])                             # the inbox holds only what is untouched
        self.assertIn("CoinDesk (launch)", new.grid[2][logic.NEW_HEADERS.index("Other signals")])
        self.assertIn("1 sent", note)

        # Day 3: another signal on Acme, which is being followed up.
        sheet.sync([cand("Acme", source="The Block", signal="launch", day="2026-12-07")], "2026-12-07")
        self.assertEqual(rows_of(follow)[0]["New signal since sent"], "2026-12-07: The Block (launch)")
        self.assertEqual(len(follow.grid), 2)
        self.assertEqual([r[1] for r in new.grid[1:]], ["Delta", "Twice Inc"])

        # Opening the same sheet again must not rebuild headers.
        LeadsSheet(book)
        self.assertEqual(new.grid[0], logic.NEW_HEADERS)

    def test_four_messages_three_days_apart_then_the_sequence_ends(self):
        book = FakeBook()
        sheet = LeadsSheet(book)
        sheet.sync([cand("Acme"), cand("Beta")], "2026-12-07")                     # a Monday
        follow = sheet.tabs["Follow-ups"]
        mark(sheet.tabs["New leads"], "Acme", "Action", "Sent: Email")
        mark(sheet.tabs["New leads"], "Beta", "Action", "Sent: X")
        sheet.sync([], "2026-12-08")
        self.assertEqual([(r["Company"], r["Due"]) for r in rows_of(follow)], [("Acme", "Thu Dec 10"), ("Beta", "Thu Dec 10")])
        sheet.sync([], "2026-12-10")
        self.assertEqual(rows_of(follow)[0]["Due"], "Due today")
        mark(follow, "Acme", "Action", "Sent: LinkedIn")                            # message 2, on a different channel
        mark(follow, "Beta", "Action", "Replied")
        sheet.sync([], "2026-12-11")
        acme, beta = rows_of(follow)
        self.assertEqual((acme["Messages sent"], acme["Channel"], acme["Last sent"], acme["Next due"], acme["Next message"]),
                         (2, "LinkedIn", "2026-12-10", "2026-12-14", "3 of 4"))                           # Sunday moves to Monday
        self.assertEqual((beta["Due"], beta["Next due"]), ("Replied", ""))
        sheet.sync([], "2026-12-16")
        self.assertEqual(rows_of(follow)[0]["Due"], "Overdue 2 days")
        for day in ("2026-12-16", "2026-12-17"):                                    # messages 3 and 4
            mark(follow, "Acme", "Action", "Sent: Email")
            sheet.sync([], day)
        acme = rows_of(follow)[0]
        self.assertEqual((acme["Messages sent"], acme["Due"]), (4, "Waiting for a reply"))
        sheet.sync([], "2026-12-22")                                                # three more days with no reply
        self.assertEqual([r["Company"] for r in rows_of(follow)], ["Beta"])
        self.assertEqual(rows_of(sheet.tabs["Archive"])[-1]["Why archived"], "No reply after 4 messages")

    def test_nothing_is_parked_for_ever(self):
        book = FakeBook()
        sheet = LeadsSheet(book)
        new, later, archive = (sheet.tabs[t] for t in ["New leads", "Later", "Archive"])
        sheet.sync([cand("Skipped Co"), cand("Later Co"), cand("Unbuilt Co", product="Not yet")], "2026-12-01")
        self.assertEqual([(r["Company"], r["Why later"], r["Next check"]) for r in rows_of(later)], [("Unbuilt Co", "No live product yet", "2026-12-31")])
        mark(new, "Skipped Co", "Action", "Skip")
        mark(new, "Later Co", "Action", "Later")
        sheet.sync([], "2026-12-02")
        self.assertEqual(rows_of(new), [])
        self.assertEqual(logic.later_due(rows_of(later), "2026-12-30"), [])
        self.assertEqual(len(logic.later_due(rows_of(later), "2027-01-02")), 2)

        # An ordinary post a week later does not bring a skipped company back; a raise does, with the history in the note.
        sheet.sync([cand("Skipped Co", source="X search", signal="Weekly product update", day="2026-12-09")], "2026-12-09")
        self.assertEqual(rows_of(new), [])
        sheet.sync([cand("Skipped Co", source="X search", signal="Raised a $6M seed round", day="2026-12-10")], "2026-12-10")
        back = rows_of(new)[0]
        self.assertEqual(back["Company"], "Skipped Co")
        self.assertIn("Back 2026-12-10: a raise or launch since then. Was: Skipped on 2026-12-02", back["Your note"])
        self.assertEqual([r["Company"] for r in rows_of(archive)], [])

        # After a month, any new event brings a company back from Later.
        sheet.sync([cand("Later Co", source="X search", signal="Weekly product update", day="2027-01-05")], "2027-01-05")
        self.assertEqual(sorted(r["Company"] for r in rows_of(new)), ["Later Co", "Skipped Co"])

        # The monthly check: still no product means another month; a live product brings it back.
        sheet.sync([cand("Unbuilt Co", product="Not yet", day="2026-12-31", _recheck=True)], "2026-12-31")
        self.assertEqual([(r["Company"], r["Next check"]) for r in rows_of(later)], [("Unbuilt Co", "2027-02-01")])  # Jan 30 is a Saturday
        sheet.sync([cand("Unbuilt Co", product="Live", day="2027-02-01", _recheck=True)], "2027-02-01")
        self.assertEqual(rows_of(later), [])
        self.assertIn("now has a live product", next(r for r in rows_of(new) if r["Company"] == "Unbuilt Co")["Your note"])


if __name__ == "__main__":
    unittest.main()
