"""Offline check: every collector and the run loop, fed canned responses instead of the internet.

Run with:  python -m unittest tests.test_offline -v
"""
import csv
import datetime as dt
import json
import pathlib
import tempfile
import time
import unittest
from unittest import mock

from src import collectors, run as run_mod

NOW = collectors.now_utc()
# The SEC publishes an index on weekdays only; the canned one answers for the latest weekday.
LAST_WEEKDAY = NOW.date()
while LAST_WEEKDAY.weekday() >= 5:
    LAST_WEEKDAY -= dt.timedelta(days=1)
RECENT = int(time.time()) - 3600
RFC = (NOW - dt.timedelta(hours=2)).strftime("%a, %d %b %Y %H:%M:%S +0000")
OLD_RFC = (NOW - dt.timedelta(days=30)).strftime("%a, %d %b %Y %H:%M:%S +0000")

RSS = f"""<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>Payroll startup Acme raises $4M seed to add stablecoin payouts</title><link>https://news.example/a?utm=1</link>
<description>&lt;p&gt;Acme will launch wallets.&lt;/p&gt;</description><pubDate>{RFC}</pubDate></item>
<item><title>Bitcoin price slips below key level</title><link>https://news.example/b</link>
<description>Markets.</description><pubDate>{RFC}</pubDate></item>
<item><title>Privy launches new embedded wallet feature</title><link>https://news.example/c</link>
<description>Wallets.</description><pubDate>{RFC}</pubDate></item>
<item><title>Old startup raises seed for stablecoin wallet</title><link>https://news.example/old</link>
<description>x</description><pubDate>{OLD_RFC}</pubDate></item>
</channel></rss>"""

DEFILLAMA = {"raises": [
    {"date": RECENT, "name": "Acme", "round": "Seed", "amount": 4, "category": "Payments", "sector": "Payroll",
     "source": "https://x.example/acme", "leadInvestors": ["Good VC"]},
    {"date": RECENT, "name": "BigCo", "round": "Series C", "amount": 200, "category": "CeFi", "source": "https://x.example/big"},
    {"date": RECENT, "name": "Privy", "round": "Seed", "amount": 1, "category": "Infra", "source": "https://x.example/privy"},
    {"date": 1500000000, "name": "Ancient", "round": "Seed", "amount": 1, "source": "https://x.example/old"},
]}

YC = [
    {"name": "Acme Inc.", "slug": "acme", "website": "https://acme.example", "one_liner": "Stablecoin payroll",
     "batch": "Fall 2026", "industry": "Fintech", "tags": ["Payments"], "team_size": 4, "status": "Active", "launched_at": RECENT},
    {"name": "Robotics Co", "slug": "robo", "one_liner": "Robots", "batch": "Fall 2026", "industry": "Industrials",
     "tags": ["Hardware"], "status": "Active", "launched_at": RECENT},
    {"name": "OldPay", "slug": "oldpay", "one_liner": "Payments", "industry": "Fintech", "tags": [], "status": "Active", "launched_at": 1500000000},
]

SEC_INDEX = """Description: Daily Index
Form Type   Company Name                 CIK         Date Filed  File Name
---------------------------------------------------------------------------
D                 Ledgerly Inc                                 1111111     20261203    edgar/data/1111111/0001111111-26-000001.txt
D                 Big Fund LP                                  2222222     20261203    edgar/data/2222222/0002222222-26-000002.txt
D                 Nimbus Works Inc                             5555555     20261203    edgar/data/5555555/0005555555-26-000005.txt
D/A               Amended Co                                   3333333     20261203    edgar/data/3333333/0003333333-26-000003.txt
10-K              Other Corp                                   4444444     20261203    edgar/data/4444444/0004444444-26-000004.txt
"""


def sec_xml(name, group):
    return f"""<?xml version="1.0"?><edgarSubmission><primaryIssuer><entityName>{name}</entityName>
<issuerAddress><stateOrCountryDescription>DELAWARE</stateOrCountryDescription></issuerAddress>
<yearOfInc><value>2025</value></yearOfInc></primaryIssuer>
<offeringData><industryGroup><industryGroupType>{group}</industryGroupType></industryGroup>
<offeringSalesAmounts><totalOfferingAmount>3000000</totalOfferingAmount><totalAmountSold>2500000</totalAmountSold>
</offeringSalesAmounts></offeringData></edgarSubmission>""".encode()


DIRECTORY = """<html><body><nav><h3>Menu heading</h3></nav><main>
<div class="card"><a href="/m/blindpay"><h3>BlindPay</h3><p>Stablecoin API for Global Payments</p></a></div>
<div class="card"><a href="/m/fireblocks"><h3>Fireblocks</h3><p>Custody platform</p></a></div>
</main></body></html>"""

PAGE_V1 = '<html><body><a href="/posts/one">Announcing the spring cohort of startups</a><a href="/about">About</a></body></html>'
PAGE_V2 = PAGE_V1.replace("</body>", '<a href="/posts/two">Announcing the CSX fall cohort in New York</a><a href="/posts/three">Our thoughts on market structure rules</a></body>')


class FakeResp:
    def __init__(self, body):
        self.status_code = 200
        self.content = body if isinstance(body, bytes) else (json.dumps(body).encode() if not isinstance(body, str) else body.encode())
        self.text = self.content.decode()

    def json(self):
        return json.loads(self.text)


class OfflineRun(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        (self.tmp / "config").mkdir()
        real = pathlib.Path(run_mod.__file__).resolve().parent.parent
        (self.tmp / "config" / "filters.yaml").write_text((real / "config" / "filters.yaml").read_text())
        (self.tmp / "config" / "sources.yaml").write_text("""sources:
  - {name: Feed, type: rss, url: 'https://feed.example/rss', priority: P0}
  - {name: Broken, type: rss, url: 'https://broken.example/rss', priority: P0}
  - {name: Raises, type: defillama, url: 'https://raises.example', priority: P0}
  - {name: YC, type: yc, url: 'https://yc.example', priority: P0}
  - {name: SEC, type: sec_form_d, priority: P0, quiet: true}
  - {name: Dir, type: directory, url: 'https://dir.example/?page={page}', max_pages: 5, priority: P0}
  - {name: Cohorts, type: page_watch, url: 'https://acc.example/posts', priority: P1, cohort_source: true}
""")
        self.page = PAGE_V1
        self.patches = [
            mock.patch.object(run_mod, "ROOT", self.tmp),
            mock.patch.object(run_mod, "STATE_FILE", self.tmp / "data" / "seen.json"),
            mock.patch.object(run_mod, "OUT", self.tmp / "out"),
            mock.patch.object(collectors, "fetch", side_effect=self.fake_fetch),
            mock.patch.object(collectors.time, "sleep", lambda s: None),
            mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": ""}),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def fake_fetch(self, url, **kw):
        if "broken.example" in url:
            raise collectors.FetchError("HTTP 403", 403, "<html>blocked</html>")
        if "feed.example" in url:
            return FakeResp(RSS)
        if "raises.example" in url:
            return FakeResp(getattr(self, "raises", DEFILLAMA))
        if "yc.example" in url:
            return FakeResp(YC)
        if "daily-index" in url:
            if url.endswith(f"form.{LAST_WEEKDAY:%Y%m%d}.idx"):
                return FakeResp(SEC_INDEX)
            raise collectors.FetchError("HTTP 403", 403)
        if "1111111" in url:
            return FakeResp(sec_xml("Ledgerly Inc", "Other Technology"))
        if "5555555" in url:
            return FakeResp(sec_xml("Nimbus Works Inc", "Other Technology"))
        if "2222222" in url:
            return FakeResp(sec_xml("Big Fund LP", "Pooled Investment Fund"))
        if "dir.example" in url:
            return FakeResp(DIRECTORY)
        if "acc.example" in url:
            return FakeResp(self.page)
        raise AssertionError("unexpected url " + url)

    def rows(self):
        with (self.tmp / "out" / "candidates_latest.csv").open() as f:
            return list(csv.DictReader(f))

    def test_two_runs(self):
        run_mod.run(None, False)
        rows = self.rows()
        by_source = {}
        for r in rows:
            by_source.setdefault(r["source"], []).append(r)

        # News: one real lead headline kept, price article and 30-day-old article gone,
        # the competitor's own launch kept but tagged.
        heads = {r["headline"]: r for r in by_source["Feed"]}
        self.assertIn("Payroll startup Acme raises $4M seed to add stablecoin payouts", heads)
        self.assertNotIn("Bitcoin price slips below key level", heads)
        self.assertNotIn("Old startup raises seed for stablecoin wallet", heads)
        self.assertEqual(heads["Privy launches new embedded wallet feature"]["provider_mentioned"], "privy")

        # Funding: early round kept, Series C, competitor and ancient round dropped.
        self.assertEqual([r["company"] for r in by_source["Raises"]], ["Acme"])
        self.assertIn("Raised $4M Seed, led by Good VC", by_source["Raises"][0]["signal"])

        # YC: "Acme Inc." is the same company as DefiLlama's "Acme", so it is a second signal.
        self.assertEqual(len(by_source["YC"]), 1)
        self.assertTrue(by_source["YC"][0]["repeat_signal"].startswith("yes: also Raises"))
        self.assertEqual(by_source["YC"][0]["backfill"], "yes")

        # SEC: operating company kept, fund and amendment dropped.
        self.assertEqual([r["company"] for r in by_source["SEC"]], ["Ledgerly Inc"])
        self.assertIn("$2,500,000 sold of $3,000,000 offered", by_source["SEC"][0]["signal"])
        self.assertIn("Incorporated 2025", by_source["SEC"][0]["what_it_does"])
        # "Nimbus Works" says nothing about what it does: remembered, not listed.
        state = json.loads((self.tmp / "data" / "seen.json").read_text())
        self.assertTrue(state["companies"]["nimbusworks"]["signals"][0]["held"])
        self.assertIn("1 remembered as quiet signals", (self.tmp / "out" / "health.md").read_text())

        # Directory: member kept, competitor dropped, menu heading ignored.
        self.assertEqual([r["company"] for r in by_source["Dir"]], ["BlindPay"])

        # Cohort page: first visit only records the baseline.
        self.assertNotIn("Cohorts", by_source)
        health = (self.tmp / "out" / "health.md").read_text()
        self.assertIn("| Broken | P0 | FAILED |", health)
        self.assertTrue((self.tmp / "out" / "samples" / "Broken.txt").exists())

        # Second run: nothing repeats, and only the new cohort post is reported.
        self.page = PAGE_V2
        run_mod.run(None, False)
        rows = self.rows()
        self.assertEqual([r["headline"] for r in rows], ["Announcing the CSX fall cohort in New York"])
        with (self.tmp / "out" / "candidates_all.csv").open() as f:
            self.assertEqual(len(list(csv.DictReader(f))), sum(len(v) for v in by_source.values()) + 1)

        # Third run: the same source reports something that happened to Acme later. It is listed as a
        # fresh event carrying Acme's standing, without being judged again.
        later = dict(DEFILLAMA["raises"][0], date=RECENT + 2 * 86400, amount=9)
        self.raises = {"raises": [later]}
        run_mod.run(None, False)
        again = [r for r in self.rows() if r["company"].startswith("Acme")]
        self.assertEqual([(r["source"], r["bucket"]) for r in again], [("Raises", "Unjudged")])
        self.assertIn("Raised $9M Seed", again[0]["signal"])
        self.assertTrue(again[0]["repeat_signal"].startswith("yes: also"))
        run_mod.run(None, False)  # and it is not reported twice
        self.assertEqual([r for r in self.rows() if r["company"].startswith("Acme")], [])


if __name__ == "__main__":
    unittest.main()
