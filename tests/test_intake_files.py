"""Offline check for the intake folder: a dropped CSV is read once, and again only if it changes."""
import pathlib
import tempfile
import unittest
from unittest import mock

from src import run


class IntakeFiles(unittest.TestCase):
    def test_a_file_is_read_once_and_again_when_it_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "intake").mkdir()
            f = root / "intake" / "2026-12-07-sales-navigator.csv"
            f.write_text('company,website,linkedin,note\nAcme Pay,acmepay.com,https://www.linkedin.com/company/acme-pay,"Saved search: stablecoin payments"\n,,,\n')
            state = {}
            with mock.patch.object(run, "ROOT", root):
                first = run.read_intake_files(state, "2026-12-07")
                again = run.read_intake_files(state, "2026-12-08")
                f.write_text(f.read_text() + "Beta Card,,,\n")
                changed = run.read_intake_files(state, "2026-12-09")
        self.assertEqual(len(first), 1)
        item = first[0]["items"][0]
        self.assertEqual((item["title"], item["source"], item["website"]), ("Acme Pay", "Sales Navigator", "https://acmepay.com"))
        self.assertEqual(item["url"], "https://www.linkedin.com/company/acme-pay")
        self.assertIn("Saved search: stablecoin payments", item["signal"])
        self.assertEqual(again, [])                                  # unchanged: not read again
        self.assertEqual([i["title"] for i in changed[0]["items"]], ["Acme Pay", "Beta Card"])  # changed: read again


if __name__ == "__main__":
    unittest.main()


class AlertFiles(unittest.TestCase):
    def test_an_alert_attaches_to_a_known_company_and_an_unknown_one_becomes_a_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "intake").mkdir()
            (root / "intake" / "2026-12-08-sales-navigator-alerts.csv").write_text(
                "company,alert,date,link\n"
                'Acme Pay,"Posted: launching stablecoin payouts in Brazil",2026-12-08,https://www.linkedin.com/posts/acme-1\n'
                'New Co,"Raised a $6M seed round",2026-12-07,\n')
            known = {"acmepay": {"company": "Acme Pay", "bucket": "Good", "priority": "A", "source": "X search", "signal": "X post: $4M seed",
                                 "link": "https://x.com/acme/status/1", "what_it_does": "Stablecoin payroll."}}
            state = {}
            with mock.patch.object(run, "ROOT", root), mock.patch.object(run, "_latest_rows", return_value=known):
                first = run.read_intake_files(state, "2026-12-08")
                (root / "intake" / "2026-12-09-sales-navigator-alerts.csv").write_text(
                    "company,alert,date,link\n" 'Acme Pay,"Posted: launching stablecoin payouts in Brazil",2026-12-08,\n')
                second = run.read_intake_files(state, "2026-12-09")
        signal = first[0]["signals"][0]
        self.assertEqual((signal["company"], signal["bucket"], signal["priority"]), ("Acme Pay", "Good", "A"))   # keeps its standing
        self.assertEqual((signal["source"], signal["signal_date"]), ("Sales Navigator alerts", "2026-12-08"))
        self.assertIn("stablecoin payouts in Brazil", signal["signal"])
        self.assertEqual([i["title"] for i in first[0]["items"]], ["New Co"])                                    # unknown: a new candidate
        self.assertEqual((second[0]["signals"], second[0]["items"]), ([], []))                                   # the same alert is not repeated
