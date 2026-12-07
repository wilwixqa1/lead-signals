"""Offline checks for the news fix: a headline becomes the company behind it. No network."""
import os
import unittest
from unittest import mock

from src import run, sitefinder


def headline(text, source="CoinDesk", link="https://news.example/a"):
    return {"kind": "article", "bucket": "Unsure", "company": "", "what_it_does": "", "source": source, "signal": "",
            "signal_date": "2026-12-06", "date_found": "2026-12-07", "link": link, "website": "", "provider_mentioned": "",
            "reason": "", "headline": text, "repeat_signal": "", "_summary": ""}


class HeadlineResearch(unittest.TestCase):
    def test_a_headline_becomes_a_company_and_market_news_is_dropped(self):
        rows = [headline("Acme Pay raises $4M for stablecoin payroll"), headline("Bitcoin slides as rates rise", link="https://news.example/b")]
        answer = ('[{"n": 1, "company": "Acme Pay", "website": "https://acmepay.com", "what": "Stablecoin payroll.", '
                  '"stage": "Seed, $4M", "onchain": "Pays workers in USDC from wallets it creates.", "provider": "Privy"},'
                  '{"n": 2, "company": "", "website": "", "what": "", "stage": "", "onchain": "", "provider": ""}]')
        response = mock.Mock()
        response.json.return_value = {"content": [{"type": "text", "text": answer}]}
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "k"}), mock.patch.object(sitefinder.requests, "post", return_value=response):
            note, extras = sitefinder.research_headlines(rows)
        self.assertIn("found 1 companies behind them", note)
        self.assertEqual(extras, [])
        first, second = rows
        self.assertEqual((first["kind"], first["company"], first["website"]), ("company", "Acme Pay", "https://acmepay.com"))
        self.assertEqual(first["provider_mentioned"], "Privy")
        self.assertTrue(first["signal"].startswith("In the news: Acme Pay raises"))
        self.assertIn("Seed, $4M", first["_evidence"])
        self.assertEqual((second["kind"], second["bucket"]), ("article", "No use case"))

    def test_a_round_up_gives_one_row_per_company(self):
        rows = [headline("Fintech funding round-up: Acme Pay, Beta Bank and more")]
        answer = ('[{"n": 1, "companies": ['
                  '{"company": "Acme Pay", "website": "https://acmepay.com", "what": "Stablecoin payroll.", "stage": "Seed, $4M", "onchain": "yes", "provider": ""},'
                  '{"company": "Beta Coin Card", "website": "", "what": "A crypto card.", "stage": "Series A, $12M", "onchain": "yes", "provider": "Privy"}]}]')
        response = mock.Mock()
        response.json.return_value = {"content": [{"type": "text", "text": answer}]}
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "k"}), mock.patch.object(sitefinder.requests, "post", return_value=response):
            note, extras = sitefinder.research_headlines(rows)
        self.assertEqual(rows[0]["company"], "Acme Pay")
        self.assertEqual([(e["company"], e["kind"], e["provider_mentioned"]) for e in extras], [("Beta Coin Card", "company", "Privy")])
        self.assertEqual(extras[0]["headline"], rows[0]["headline"])  # both rows keep the article as their signal
        self.assertIn("1 of them from round-ups", note)

    def test_headline_companies_are_merged_remembered_and_checked_against_the_lists(self):
        def found(company, source, link):
            row = headline(f"{company} in the news", source, link)
            row.update(kind="company", company=company, signal=f"In the news: {company}", _from_headline=True, bucket="Good")
            return row

        candidates = [
            found("Rain", "Finextra", "https://news.example/1"), found("Rain", "Fintech Futures", "https://news.example/2"),
            found("Privy", "CoinDesk", "https://news.example/3"), found("Old Friend", "CoinDesk", "https://news.example/4"),
            found("Seen Before", "CoinDesk", "https://news.example/5"),
        ]
        state = {"companies": {"seenbefore": {"name": "Seen Before", "first_seen": "2026-12-01", "signals": [
            {"source": "Y Combinator directory", "signal": "YC W26", "date": "2026-12-01", "url": "https://yc.example/seen"}]}}}
        run.file_headline_companies(candidates, state, {"competitors": ["privy"], "known_customers": ["Old Friend"]}, "2026-12-07")
        by_name = {c["company"]: c for c in candidates}
        self.assertEqual(len(candidates), 4)  # the two Rain headlines are one row
        self.assertIn("Fintech Futures", by_name["Rain"]["repeat_signal"])
        self.assertEqual(by_name["Privy"]["bucket"], "Competitor")
        self.assertEqual(by_name["Old Friend"]["bucket"], "Existing customer or partner")
        self.assertIn("Y Combinator directory", by_name["Seen Before"]["repeat_signal"])
        self.assertIn("rain", state["companies"])
        self.assertEqual(len(state["companies"]["seenbefore"]["signals"]), 2)


if __name__ == "__main__":
    unittest.main()
