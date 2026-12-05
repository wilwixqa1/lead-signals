"""Offline check of the website-reading helpers.

Run with:  python -m unittest tests.test_enrich -v
"""
import unittest
from unittest import mock

from src import enrich

DIRECTORY_PAGE = """<html><body>
<a href="/">Circle Alliance Directory</a><a href="https://www.usdc.com/?utm_source=x">Get USDC</a>
<a href="https://www.linkedin.com/company/blindpay">LinkedIn</a>
<h1>BlindPay</h1><p>Stablecoin API for global payments. Founded 2024.</p>
<a href="https://www.blindpay.com/?utm_source=circle">Visit website</a>
</body></html>"""

HOME = """<html><head><title>BlindPay</title><meta name="description" content="Send and receive stablecoins worldwide."></head>
<body><nav>Menu</nav><h1>Global payouts on stablecoins</h1><p>Every customer gets a wallet created by us.</p><p>Pay contractors and suppliers in more than ninety countries, settle in minutes, and reconcile every payout from one dashboard built for finance teams.</p>
<a href="https://app.blindpay.com/login">Sign in</a><script src="/static/app.js"></script></body></html>"""

APP = """<html><head><script src="https://cdn.example/npm/@privy-io/react-auth.js"></script></head><body>Loading</body></html>"""

DAPP = """<html><body><h1>Swap</h1><script>import('@rainbow-me/rainbowkit')</script></body></html>"""


class EnrichHelpers(unittest.TestCase):
    def test_company_site_skips_the_directory_and_social_links(self):
        self.assertEqual(enrich.find_company_site(DIRECTORY_PAGE, "https://partners.circle.com/partner/blindpay", "BlindPay"), "https://www.blindpay.com")

    def test_a_pitch_deck_or_video_link_is_not_the_company_site(self):
        page = '<a href="https://docsend.com/view/abc">Our deck</a><a href="https://youtu.be/xyz">Demo</a><a href="https://cointelegraph.com/news/stableport-raises">Press</a>'
        self.assertEqual(enrich.find_company_site(page, "https://partners.circle.com/partner/stableport", "Stableport"), "")

    def test_text_keeps_title_and_description_and_drops_menus(self):
        text = enrich.page_text(HOME)
        self.assertTrue(text.startswith("BlindPay | Send and receive stablecoins worldwide."))
        self.assertIn("Every customer gets a wallet", text)
        self.assertNotIn("Menu", text)

    def test_provider_names_and_connect_your_own_wallet(self):
        self.assertEqual(enrich.provider_marks(APP), (["Privy"], False))
        self.assertEqual(enrich.provider_marks(DAPP), ([], True))
        self.assertEqual(enrich.provider_marks(HOME), ([], False))

    def test_full_read_follows_directory_to_site_to_app(self):
        pages = {
            "https://partners.circle.com/partner/blindpay": DIRECTORY_PAGE,
            "https://www.blindpay.com": HOME,
            "https://app.blindpay.com": APP,
        }
        c = {"kind": "company", "company": "BlindPay", "website": "", "link": "https://partners.circle.com/partner/blindpay"}
        with mock.patch.object(enrich, "_get", side_effect=lambda url: pages[url]):
            enrich.enrich_one(c)
        self.assertEqual(c["_site_status"], "website read")
        self.assertEqual(c["website"], "https://www.blindpay.com")
        self.assertEqual(c["_providers"], ["Privy"])          # found on the product page, not the marketing page
        self.assertIn("Directory profile: ", c["_evidence"])
        self.assertIn("Stablecoin API for global payments. Founded 2024.", c["_evidence"])
        self.assertIn("Website: BlindPay | Send and receive", c["_evidence"])

    def test_a_dead_site_is_recorded_not_fatal(self):
        c = {"kind": "company", "company": "Gone", "website": "https://gone.example", "link": ""}
        with mock.patch.object(enrich, "_get", side_effect=ConnectionError("no route")):
            enrich.enrich_one(c)
        self.assertEqual(c["_site_status"], "website not reachable (ConnectionError)")
        self.assertEqual(c["_providers"], [])

    def test_a_directory_with_no_site_link_still_gives_a_profile(self):
        # Circle's real member pages link only to Circle's own sites.
        page = """<html><body><a href="https://www.usdc.com/">Get USDC</a><a href="https://www.circle.com/en/legal">Legal</a>
        <h1>1Konto</h1><p>What We Do: stablecoin on/off-ramps.</p><p>Category: Payments. Blockchains Supported: Base.</p>
        <h2>Ready to connect with 1Konto?</h2><p>Legal boilerplate for Texas customers.</p></body></html>"""
        c = {"kind": "company", "company": "1Konto", "website": "", "link": "https://partners.circle.com/partner/1konto"}
        with mock.patch.object(enrich, "_get", side_effect=lambda url: page), mock.patch.object(enrich.time, "sleep", lambda s: None):
            enrich.enrich_one(c)
        self.assertEqual(c["website"], "")
        self.assertEqual(c["_site_status"], "directory profile read, its own website not read")
        self.assertIn("Blockchains Supported: Base", c["_evidence"])
        self.assertNotIn("Texas", c["_evidence"])


if __name__ == "__main__":
    unittest.main()
