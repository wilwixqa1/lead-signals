"""Offline checks for the Attio half: Will's rules, matching, and the daily list. No network."""
import datetime as dt
import unittest

from src import attio
from src import sheet_logic as logic

TODAY = dt.date(2026, 12, 7)


def status(**fields):
    base = {"status": "", "deal_stage": "", "owner": "", "last": "", "last_by": "", "lost_on": ""}
    return attio.work_out_status({**base, **fields}, TODAY)


class Rules(unittest.TestCase):
    def test_wills_rules(self):
        self.assertEqual(status(), "Never contacted")
        self.assertEqual(status(status="Customer"), "Customer")
        self.assertEqual(status(deal_stage="Closed Won"), "Customer")
        self.assertEqual(status(deal_stage="Negotiation", owner="Sam AE"), "Open deal with AE")
        self.assertEqual(status(owner="Lena B", last="2026-10-01"), "Another owner, active")        # contact 2 months ago
        self.assertEqual(status(owner="Lena B", last="2026-03-01"), "Gone quiet")                   # 9 months ago: Will may work it
        self.assertEqual(status(owner="Will Wendt", last="2026-11-20"), "Will is working it")
        self.assertEqual(status(deal_stage="Closed Lost", lost_on="2026-09-01"), "Closed lost, under 6 months")
        self.assertEqual(status(deal_stage="Closed Lost", lost_on="2026-02-01"), "Closed lost, 6 to 12 months")
        self.assertEqual(status(deal_stage="Closed Lost", lost_on="2025-06-01"), "Closed lost, over 12 months")
        self.assertEqual(status(deal_stage="Closed Lost"), "Closed lost, under 6 months")            # no date: treated as recent
        self.assertEqual(status(owner="Lena B"), "Another owner, active")                           # owned, no date: leave it
        self.assertEqual(status(status="gone quiet"), "Gone quiet")                                 # a status already given is kept

    def test_an_export_of_people_is_grouped_by_company_and_matched_by_website_first(self):
        export = [
            {"Name": "Ana", "Company": "Acme Pay", "Domains": "acmepay.com", "Owner": "Lena B", "Last interaction": "Mar 1, 2026"},
            {"Name": "Bo", "Company": "Acme Pay", "Domains": "acmepay.com, acme.io", "Owner": "Lena B", "Last interaction": "2026-11-15"},
            {"Name": "Cy", "Company": "Rain", "Domains": "rain.insure", "Status": "Customer"},
        ]
        index = attio.build_index([], export, "2026-12-07")
        acme = attio.look_up(index, "ACME Pay Inc.", "https://www.acmepay.com/about")
        self.assertEqual((acme["attio_status"], acme["match"]), ("Another owner, active", "website"))   # the newer contact decides
        self.assertEqual(attio.look_up(index, "Acme", "https://acme.io")["match"], "website")
        self.assertIsNone(attio.look_up(index, "Nobody Here", "https://nobody.example"))
        # A different company that happens to share a short name must not be blocked on the name alone.
        row = {"Company": "Rain", "Website": "https://www.rain.xyz", "Key": "c:rain"}
        logic.annotate(row, index)
        self.assertEqual(row["Attio status"], "Unsure match")


def lead(company, priority="A", bucket="Good", signal_date="", attio_status="", action="", stage="Early"):
    return {"Company": company, "Priority": priority, "Bucket": bucket, "Signal date": signal_date, "Attio status": attio_status,
            "Action": action, "Stage": stage, "Signal": "Raised a seed round", "Key": "c:" + company.lower().replace(" ", ""), "Website": ""}


class Today(unittest.TestCase):
    def test_the_daily_list_takes_only_free_leads_and_puts_fresh_events_first(self):
        leads = [
            lead("Old A"), lead("Fresh A", signal_date="2026-12-05"), lead("Customer A", attio_status="Customer"),
            lead("Lena A", attio_status="Another owner, active"), lead("Quiet A", attio_status="Gone quiet"),
            lead("Sent A", action="Send"), lead("Watch C", priority="C"), lead("Fresh B", priority="B", signal_date="2026-12-06"),
            lead("Lost Recently", attio_status="Closed lost, under 6 months"), lead("Big B", priority="B", stage="Growth"),
        ]
        rows = logic.build_today(leads, "2026-12-07", checked=True)
        names = [r["Company"] for r in rows]
        self.assertEqual(names, ["Fresh A", "Old A", "Quiet A", "Fresh B", "Big B"])
        self.assertEqual([r["Outreach"] for r in rows], ["Personal email"] * 3 + ["Automated"] * 2)
        self.assertEqual(rows[1]["Attio status"], "Not in Attio")
        self.assertEqual(rows[4]["Who to contact"], "Head of Product or Payments; Head of Engineering")

    def test_never_more_than_25_and_at_most_10_personal_when_there_are_enough_automated(self):
        leads = [lead(f"A{i}") for i in range(30)] + [lead(f"B{i}", priority="B") for i in range(40)]
        rows = logic.build_today(leads, "2026-12-07", checked=False)
        self.assertEqual(len(rows), 25)
        self.assertEqual(sum(r["Priority"] == "A" for r in rows), 10)
        self.assertEqual(rows[0]["Attio status"], "Attio not checked yet")


if __name__ == "__main__":
    unittest.main()
