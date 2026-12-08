"""Offline checks for the Attio half: Will's rules, matching, the status shown, and the daily list. No network."""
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
        self.assertEqual(status(), "In Attio, untouched")
        self.assertEqual(status(status="Customer"), "Customer")
        self.assertEqual(status(deal_stage="Closed Won"), "Customer")
        self.assertEqual(status(deal_stage="Negotiation", owner="Sam AE"), "With AE")
        self.assertEqual(status(deal_stage="Qualification", owner="Sam R"), "Another BDR")
        self.assertEqual(status(owner="Sam R", last="2026-10-01"), "Another BDR")                  # contact 2 months ago
        self.assertEqual(status(owner="Sam R", last="2026-03-01"), "Gone quiet 6+ months")         # 9 months ago: Will may work it
        self.assertEqual(status(owner="Will Wendt", last="2026-11-20"), "Mine, in progress")
        self.assertEqual(status(owner="Will Wendt"), "Mine, not started")
        self.assertEqual(status(deal_stage="Closed Lost", lost_on="2026-09-01"), "Lost recently")
        self.assertEqual(status(deal_stage="Closed Lost", lost_on="2026-02-01"), "Lost 6 to 12 months ago")
        self.assertEqual(status(deal_stage="Closed Lost", lost_on="2025-06-01"), "Lost over a year ago")
        self.assertEqual(status(deal_stage="Closed Lost"), "Lost recently")                         # no date: treated as recent
        self.assertEqual(status(owner="Sam R"), "Another BDR")                                     # owned, no date: leave it
        self.assertEqual(status(status="gone quiet"), "Gone quiet 6+ months")                       # an older name is understood
        self.assertEqual(status(status="Open deal with AE"), "With AE")

    def test_an_export_of_people_is_grouped_by_company_and_matched_by_website_first(self):
        export = [
            {"Name": "Ana", "Company": "Acme Pay", "Domains": "acmepay.com", "Owner": "Sam R", "Last interaction": "Mar 1, 2026"},
            {"Name": "Bo", "Company": "Acme Pay", "Domains": "acmepay.com, acme.io", "Owner": "Sam R", "Last interaction": "2026-11-15"},
            {"Name": "Cy", "Company": "Rain", "Domains": "rain.insure", "Status": "Customer"},
        ]
        index = attio.build_index([], export, "2026-12-07")
        acme = attio.look_up(index, "ACME Pay Inc.", "https://www.acmepay.com/about")
        self.assertEqual((acme["attio_status"], acme["match"]), ("Another BDR", "website"))   # the newer contact decides
        self.assertEqual(attio.look_up(index, "Acme", "https://acme.io")["match"], "website")
        self.assertIsNone(attio.look_up(index, "Nobody Here", "https://nobody.example"))

    def test_the_status_a_bdr_sees(self):
        summary = [
            {"Company": "Acme Pay", "Domains": "acmepay.com", "Attio status": "With AE", "Owner": "Jordan Lee"},
            {"Company": "Rain", "Domains": "rain.insure", "Attio status": "Customer"},
        ]
        index = attio.build_index(summary, [], "2026-12-07")
        acme = {"Company": "Acme Pay", "Website": "https://acmepay.com", "Key": "c:acmepay", "Stage": "Growth"}
        logic.decorate(acme, index, "2026-12-07")
        self.assertEqual(acme["Status"], "With AE: Jordan Lee")
        self.assertEqual(logic.group(acme), 3)
        fresh = {"Company": "Brand New Co", "Website": "https://brandnew.example", "Key": "c:brandnewco", "Signal": "Raised a seed", "Signal date": "2026-12-05"}
        logic.decorate(fresh, index, "2026-12-07")
        self.assertEqual((fresh["Status"], logic.group(fresh)), ("Net new", 0))
        self.assertEqual(fresh["Why now"], "2026-12-05: Raised a seed")
        self.assertIn("linkedin.com/search/results/people", fresh["Find people"])
        self.assertEqual(fresh["Who to contact"], "Founder or CTO")
        # A different company that happens to share a short name must not be blocked on the name alone.
        rain = {"Company": "Rain", "Website": "https://www.rain.xyz", "Key": "c:rain"}
        logic.decorate(rain, index, "2026-12-07")
        self.assertEqual((rain["Status"], logic.group(rain)), ("Check match", 1))
        unchecked = {"Company": "Anyone", "Website": "", "Key": "c:anyone"}
        logic.decorate(unchecked, {}, "2026-12-07")
        self.assertEqual(unchecked["Status"], "Not checked")


def lead(company, priority="A", bucket="Good", signal_date="", status="Net new", action="", stage="Early", funding="not found", product="Live"):
    return {"Company": company, "Priority": priority, "Bucket": bucket, "Signal date": signal_date, "Status": status, "Action": action,
            "Stage": stage, "Funding": funding, "Product": product, "Signal": "Raised a seed round",
            "Key": "c:" + company.lower().replace(" ", ""), "Website": ""}


class Lists(unittest.TestCase):
    def test_the_daily_list_is_a_first_and_takes_only_free_leads_with_a_product(self):
        leads = [
            lead("Old A"), lead("Fresh A", signal_date="2026-12-05"), lead("Customer A", status="Customer"),
            lead("Owned A", status="Another BDR: Sam Rivera"), lead("Quiet A", status="Gone quiet 6+ months"),
            lead("Sent A", action="Sent: Email"), lead("Watch C", priority="C"), lead("Fresh B", priority="B", signal_date="2026-12-06"),
            lead("Lost Recently", status="Lost recently"), lead("Funded B", priority="B", funding="$2M seed"),
            lead("Funded A", funding="$5M seed"), lead("Check A", status="Check match"), lead("Unbuilt A", product="Not yet"),
        ]
        rows = logic.build_today(leads, "2026-12-07")
        # every A before any B; a B needs known funding, so the fresh but unfunded one waits for the B batch
        self.assertEqual([r["Company"] for r in rows], ["Fresh A", "Funded A", "Old A", "Quiet A", "Funded B"])
        self.assertEqual([r["#"] for r in rows], [1, 2, 3, 4, 5])
        batch = logic.build_b_batch(leads, "2026-12-07", rows)
        self.assertEqual([r["Company"] for r in batch], ["Fresh B"])

    def test_never_more_than_25_and_no_b_while_there_are_as(self):
        leads = [lead(f"A{i}") for i in range(30)] + [lead(f"B{i}", priority="B", funding="$1M") for i in range(60)]
        rows = logic.build_today(leads, "2026-12-07")
        self.assertEqual((len(rows), {r["Priority"] for r in rows}), (25, {"A"}))
        self.assertEqual(len(logic.build_b_batch(leads, "2026-12-07", rows)), 40)

    def test_a_mark_on_a_list_reaches_the_lead_even_if_it_was_set_aside(self):
        inbox, later = [lead("Acme"), lead("Beta")], [{**lead("Parked"), "Why later": "No live product yet"}]
        applied = logic.apply_list_actions(inbox, [
            {"Key": "c:acme", "Action": "Skip", "Your note": "too small"}, {"Key": "c:beta", "Action": "", "Your note": "X only"},
            {"Key": "c:parked", "Action": "Sent: LinkedIn"},
        ], later)
        self.assertEqual(applied, 2)
        self.assertEqual((inbox[0]["Action"], inbox[0]["Your note"], inbox[1]["Action"], inbox[1]["Your note"]), ("Skip", "too small", "", "X only"))
        self.assertEqual((later, inbox[2]["Company"], inbox[2]["Action"]), ([], "Parked", "Sent: LinkedIn"))


if __name__ == "__main__":
    unittest.main()
