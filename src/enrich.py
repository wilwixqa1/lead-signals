"""Enrichment: before the final judgment, read what each company says about itself.

For every candidate that survived the first pass this step
  1. finds the company's website (given by the source, or taken from its directory page),
  2. reads the homepage text,
  3. looks through the site's code for the names of wallet providers,
and for a news headline it reads the article instead.

Everything it gathers is evidence for the judge. It decides nothing itself.
"""
from __future__ import annotations

import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from .collectors import BROWSER_UA

TIMEOUT = 15
WORKERS = 12
TEXT_LIMIT = 2500

# What a provider's name looks like inside a website's code. A hit means the
# site loads or links that provider's software, which is strong evidence the
# company already uses it.
PROVIDER_MARKS = {
    "Turnkey": ["turnkey.com", "@turnkey/", "turnkey-sdk"],
    "Privy": ["privy.io", "privy-io", "@privy-io"],
    "Fireblocks": ["fireblocks"],
    "Dynamic": ["dynamic.xyz", "dynamic-labs", "dynamicauth"],
    "Web3Auth": ["web3auth"],
    "Magic": ["magic.link", "magic-sdk"],
    "Crossmint": ["crossmint"],
    "thirdweb": ["thirdweb"],
    "Coinbase developer wallets": ["cdp.coinbase", "coinbase.com/developer-platform", "@coinbase/cdp", "onchainkit"],
    "Circle wallets": ["circle.com/wallets", "programmable-wallets", "w3s-pw-web-sdk"],
    "Para": ["getpara.com", "usecapsule", "@getpara"],
    "Dfns": ["dfns.co", "@dfns/"],
    "Fordefi": ["fordefi"],
    "BitGo": ["bitgo"],
    "Utila": ["utila.io"],
    "Openfort": ["openfort"],
    "Alchemy smart wallets": ["account-kit", "alchemy.com/smart-wallets", "@account-kit"],
    "Safe": ["safe.global", "@safe-global"],
}
# These are not providers. They mean visitors connect a wallet they already own.
BRING_YOUR_OWN_MARKS = ["rainbowkit", "web3modal", "walletconnect", "connectkit", "wallet-adapter", "reown"]

NOT_A_COMPANY_SITE = (
    "circle.com", "usdc.com", "partnerpage.io", "googletagmanager.com", "linkedin.com", "twitter.com", "x.com", "facebook.com", "youtube.com",
    "instagram.com", "github.com", "t.me", "telegram.org", "discord.gg", "discord.com", "medium.com", "google.com",
    "apple.com", "ycombinator.com", "tiktok.com", "wa.me", "whatsapp.com", "calendly.com", "notion.site",
)


# A directory serves hundreds of member pages from one host. Asking for a dozen at once got
# most requests refused on the first full run, so these hosts are read two at a time, with retries.
POLITE_HOSTS = {"partners.circle.com": threading.Semaphore(2)}


def _get(url: str) -> str:
    gate = POLITE_HOSTS.get(urlparse(url).netloc.lower())
    headers = {"User-Agent": BROWSER_UA, "Accept-Language": "en-US,en;q=0.8"}
    if gate is None:
        resp = requests.get(url, headers=headers, timeout=TIMEOUT)
        resp.raise_for_status()
        return resp.text[:600_000]
    for wait in (0, 4, 10, 25):
        with gate:
            time.sleep(wait or 0.25)
            resp = requests.get(url, headers=headers, timeout=TIMEOUT)
        if resp.status_code not in (403, 429, 500, 502, 503):
            break
    resp.raise_for_status()
    return resp.text[:600_000]


def find_company_site(page_html: str, page_url: str, company: str) -> str:
    """On a directory's page about one member, return the member's own website, if the page links to it.

    A member's page can also link to a pitch deck, a video or a news story. Reading one of those as
    "the company's website" poisons the judgment, so a link only counts when its address contains
    the start of the company's name. Anything else is left for the web-search lookup.
    """
    here = urlparse(page_url).netloc
    name = re.sub(r"[^a-z0-9]", "", company.lower())[:5]
    if len(name) < 3:
        return ""
    for a in BeautifulSoup(page_html, "html.parser").find_all("a", href=True):
        href = urljoin(page_url, a["href"])
        host = urlparse(href).netloc.lower().removeprefix("www.")
        if not href.startswith("http") or not host or host == here:
            continue
        if any(host == d or host.endswith("." + d) for d in NOT_A_COMPANY_SITE):
            continue
        if name in re.sub(r"[^a-z0-9]", "", host):
            return f"{urlparse(href).scheme}://{urlparse(href).netloc}"
    return ""


def page_text(page_html: str, limit: int = TEXT_LIMIT) -> str:
    soup = BeautifulSoup(page_html, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    meta = soup.find("meta", attrs={"name": "description"}) or soup.find("meta", attrs={"property": "og:description"})
    description = meta.get("content", "").strip() if meta else ""
    for tag in soup(["script", "style", "noscript", "svg", "nav", "footer", "form"]):
        tag.decompose()
    body = re.sub(r"\s+", " ", soup.get_text(" ")).strip()
    return " | ".join(x for x in [title, description, body] if x)[:limit]


def provider_marks(page_html: str) -> tuple[list[str], bool]:
    """Return (providers named in the site's code, whether it uses a connect-your-own-wallet kit)."""
    low = page_html.lower()
    found = [name for name, marks in PROVIDER_MARKS.items() if any(m in low for m in marks)]
    return found, any(m in low for m in BRING_YOUR_OWN_MARKS)


def _app_link(page_html: str, site: str) -> str:
    """A link from the marketing page to the product itself (app.example.com), where the wallet code lives."""
    root = ".".join(urlparse(site).netloc.split(".")[-2:])
    for a in BeautifulSoup(page_html, "html.parser").find_all("a", href=True):
        host = urlparse(urljoin(site, a["href"])).netloc.lower()
        if host.endswith(root) and host.split(".")[0] in ("app", "dashboard", "my", "web", "wallet", "portal", "trade"):
            return f"https://{host}"
    return ""


def read_site(c: dict) -> None:
    """Read the company's own website into the evidence, and look for provider names in its code."""
    site = c["website"]
    try:
        home = _get(site)
        providers, own_wallet = provider_marks(home)
        text = page_text(home)
        app = _app_link(home, site)
        if app:
            try:
                more, own2 = provider_marks(_get(app))
                providers = sorted(set(providers) | set(more))
                own_wallet = own_wallet or own2
            except Exception:  # noqa: BLE001 - the product page is a bonus, not required
                pass
        c["_evidence"] = c.get("_evidence", "") + "Website: " + text
        c["_providers"], c["_own_wallet"] = providers, own_wallet
        c["_site_status"] = "website read" if len(text) > 200 else "website nearly empty (may need a browser to load)"
    except Exception as exc:  # noqa: BLE001 - one dead website must not stop the rest
        c["_site_status"] = f"website not reachable ({type(exc).__name__})"


def enrich_one(c: dict) -> None:
    c.setdefault("_evidence", "")
    c.setdefault("_providers", [])
    c.setdefault("_own_wallet", False)
    try:
        if c["kind"] == "article":
            c["_evidence"] = page_text(_get(c["link"]), 3000)
            c["_site_status"] = "article read"
            return
        if not c.get("website") and c.get("link") and not c.get("_from_headline") and not c.get("_from_post"):
            # A directory's page about the member: categories, chains, what it does. Useful by itself,
            # and sometimes it links to the member's site (Circle's does not).
            directory_page = _get(c["link"])
            profile = page_text(directory_page, 2200).split("Ready to connect with")[0]
            c["_evidence"] = "Directory profile: " + profile + " || "
            c["website"] = find_company_site(directory_page, c["link"], c.get("company", ""))
            c["_site_status"] = "directory profile read, its own website not read"
    except Exception as exc:  # noqa: BLE001
        c["_site_status"] = f"page not reachable ({type(exc).__name__})"
    if c.get("website"):
        read_site(c)
    elif "_site_status" not in c:
        c["_site_status"] = "no website known"


def enrich(candidates: list[dict]) -> str:
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        list(pool.map(enrich_one, candidates))
    status = [c.get("_site_status", "") for c in candidates]
    with_provider = sum(bool(c.get("_providers")) for c in candidates)
    return (
        f"Of {len(candidates)}: {sum(s == 'website read' for s in status)} websites read, "
        f"{sum(s == 'article read' for s in status)} articles read, "
        f"{sum(s.startswith('directory profile read') for s in status)} directory profiles read (no website yet), "
        f"{sum('not reachable' in s for s in status)} not reachable, "
        f"{sum(s.startswith('website nearly empty') for s in status)} nearly empty; "
        f"a provider's name found in the code of {with_provider}"
    )


def read_sites(candidates: list[dict]) -> str:
    """Read the websites of candidates whose site was only just found."""
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        list(pool.map(read_site, candidates))
    status = [c.get("_site_status", "") for c in candidates]
    return (
        f"{sum(s == 'website read' for s in status)} of {len(candidates)} of those websites read, "
        f"a provider's name found in the code of {sum(bool(c.get('_providers')) for c in candidates)}"
    )
