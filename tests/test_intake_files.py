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
