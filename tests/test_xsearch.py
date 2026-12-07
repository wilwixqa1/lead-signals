"""Offline checks for the two X sources. No network: X, Grok and Claude are replaced by fakes."""
import datetime as dt
import os
import unittest
from unittest import mock

from src import xsearch

SINCE = dt.datetime(2026, 12, 1)
ACME = {"id": "1", "name": "Acme Pay", "username": "acmepay", "description": "Stablecoin payouts for marketplaces",
        "entities": {"url": {"urls": [{"expanded_url": "https://acmepay.com"}]}}}
FAN = {"id": "2", "name": "Fan", "username": "fan", "description": "gm", "entities": {"url": {"urls": [{"expanded_url": "https://linktr.ee/fan"}]}}}
PRIVY = {"id": "3", "name": "Privy", "username": "privy_io", "description": "wallets"}


def fake_search(path, params):
    return {
        "data": [
            {"id": "100", "text": "We raised $4M to bring stablecoin payouts to marketplaces", "author_id": "1", "created_at": "2026-12-03T10:00:00Z"},
            {"id": "101", "text": "We raised $4M to bring stablecoin payouts to marketplaces!", "author_id": "2", "created_at": "2026-12-03T11:00:00Z"},
            {"id": "102", "text": "Introducing our new wallet", "author_id": "3", "created_at": "2026-12-03T12:00:00Z"},
        ],
        "includes": {"users": [ACME, FAN, PRIVY]},
    }


class XSearch(unittest.TestCase):
    SRC = {"name": "X search", "searches": [{"name": "raises", "query": '"we raised" stablecoin'}]}
    FILTERS = {"x_exclude_accounts": ["privy_io"]}

    def test_missing_key_is_a_skip_not_an_error(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(xsearch.NotConfigured):
                xsearch.collect_x_search(self.SRC, SINCE, self.FILTERS)
            with self.assertRaises(xsearch.NotConfigured):
                xsearch.collect_grok_x_search({"name": "Grok X search"}, SINCE, self.FILTERS)

    def test_copies_and_excluded_accounts_are_dropped_and_claude_names_the_company(self):
        seen = {}

        def fake_reader(posts):
            seen["posts"] = posts
            return [{"n": 1, "company": "Acme Pay", "handle": "@AcmePay", "what": "Pays marketplace sellers in stablecoins.", "event": "$4M seed"}]

        with mock.patch.dict(os.environ, {"X_BEARER_TOKEN": "t", "ANTHROPIC_API_KEY": "k"}, clear=True), \
                mock.patch.object(xsearch, "_x_get", fake_search), \
                mock.patch.object(xsearch, "_read_posts_with_claude", fake_reader):
            items, note = xsearch.collect_x_search(self.SRC, SINCE, self.FILTERS)
        self.assertEqual([p["id"] for p in seen["posts"]], ["100"])  # the copy and the competitor are gone
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual((item["kind"], item["title"], item["website"]), ("company", "Acme Pay", "https://acmepay.com"))
        self.assertEqual(item["url"], "https://x.com/acmepay/status/2128874326841585803")
        self.assertIn("$4M seed", item["signal"])
        self.assertIn("3 posts read", note)

    def test_query_stays_inside_the_length_limit(self):
        query = xsearch._build_query("x" * 450, ["a" * 15] * 30)
        self.assertLessEqual(len(query), xsearch.QUERY_LIMIT)
        self.assertIn("-is:retweet", query)

    def test_link_pages_are_not_taken_as_the_company_website(self):
        self.assertEqual(xsearch._profile_site(FAN), "")
        self.assertEqual(xsearch._profile_site(ACME), "https://acmepay.com")


class GrokSearch(unittest.TestCase):
    SRC = {"name": "Grok X search", "questions": [{"name": "raises", "ask": "find raises"}, {"name": "launches", "ask": "find launches"}],
           "max_cost_usd": 0.30}

    def test_made_up_posts_are_dropped_and_the_cost_limit_stops_further_questions(self):
        answer = ('[{"company": "Acme Pay", "handle": "@acmepay", "what": "Payouts.", "event": "raise, $4M", '
                  '"post_url": "https://x.com/acmepay/status/2128874326841585803", "date": "2026-12-03"},'
                  '{"company": "Ghost Co", "handle": "@ghost", "what": "Nothing.", "event": "launch", '
                  '"post_url": "https://x.com/ghost/status/2128874326841585999", "date": "2026-12-03"},'
                  '{"company": "No Link Inc", "handle": "", "what": "x", "event": "launch", "post_url": "", "date": ""}]')
        calls = []

        def fake_post(url, **kwargs):
            calls.append(kwargs["json"])
            response = mock.Mock(status_code=200)
            response.json.return_value = {
                "usage": {"cost_in_usd_ticks": 3_500_000_000},
                "output": [{"type": "message", "content": [{"text": answer}]}],
            }
            return response

        def fake_lookup(path, params):
            return {"data": [{"id": "2128874326841585803", "author_id": "1", "created_at": "2026-12-03T10:00:00Z"}], "includes": {"users": [ACME]}}

        with mock.patch.dict(os.environ, {"XAI_API_KEY": "x", "X_BEARER_TOKEN": "t"}, clear=True), \
                mock.patch.object(xsearch.requests, "post", fake_post), mock.patch.object(xsearch, "_x_get", fake_lookup):
            items, note = xsearch.collect_grok_x_search(self.SRC, SINCE, {"x_exclude_accounts": ["privy_io"]})
        self.assertEqual(len(calls), 1)  # $0.35 spent, limit $0.30: the second question is not asked
        self.assertEqual(calls[0]["tools"][0]["excluded_x_handles"], ["privy_io"])
        self.assertEqual([i["title"] for i in items], ["Acme Pay"])
        self.assertEqual(items[0]["website"], "https://acmepay.com")
        self.assertIn("1 dropped because the post does not exist on X", note)
        self.assertIn("1 dropped for having no post link", note)


if __name__ == "__main__":
    unittest.main()
