"""Collectors: one function per source type.

Each collector returns (items, note). An item is a plain dict:
    kind     "article" (a headline that may name a lead) or "company" (a lead candidate itself)
    source   the source's name from config/sources.yaml
    title    headline or company name
    summary  short description
    url      link to the evidence
    date     ISO date of the signal, when known
    signal   one-line statement of what happened
    website  company website, when the source gives one
A collector raises on failure; run.py records that in the health report.
"""
from __future__ import annotations

import datetime as dt
import html
import re
import time
import xml.etree.ElementTree as ET
from urllib.parse import urljoin, urlparse

import feedparser
import requests
from bs4 import BeautifulSoup

from . import newssearch, xsearch

UA = "lead-signals/1.0 (prospecting research; contact wilwendt123@gmail.com)"
BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0 Safari/537.36"
)
TIMEOUT = 30
PAGE_SAMPLES: dict[str, str] = {}  # first page of each directory source, saved to out/samples


def now_utc() -> dt.datetime:
    """Current time in UTC, without a timezone attached (all dates here are plain UTC)."""
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def from_unix(seconds) -> dt.datetime:
    return dt.datetime.fromtimestamp(int(seconds), dt.timezone.utc).replace(tzinfo=None)


class FetchError(Exception):
    """Raised with the HTTP status and a sample of the body so health.md can show it."""

    def __init__(self, message: str, status: int | None = None, sample: str = ""):
        super().__init__(message)
        self.status = status
        self.sample = sample


def fetch(url: str, *, ua: str = BROWSER_UA, accept: str | None = None) -> requests.Response:
    headers = {"User-Agent": ua, "Accept-Language": "en-US,en;q=0.8"}
    if accept:
        headers["Accept"] = accept
    try:
        resp = requests.get(url, headers=headers, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise FetchError(f"could not connect: {type(exc).__name__}") from exc
    if resp.status_code != 200:
        raise FetchError(f"HTTP {resp.status_code}", resp.status_code, resp.text[:1500])
    return resp


def clean_text(raw: str | None, limit: int = 400) -> str:
    if not raw:
        return ""
    text = BeautifulSoup(html.unescape(raw), "html.parser").get_text(" ")
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def _iso(d: dt.datetime | dt.date | None) -> str:
    return d.strftime("%Y-%m-%d") if d else ""


# --------------------------------------------------------------------------- rss
def collect_rss(src: dict, since: dt.datetime, filters: dict):
    # A source may list several addresses; the first one that answers with entries is used.
    addresses = src.get("urls") or [src["url"]]
    parsed, last_error = None, None
    for address in addresses:
        try:
            resp = fetch(address, accept="application/rss+xml, application/atom+xml, application/xml, text/xml, */*")
            candidate = feedparser.parse(resp.content)
            if candidate.entries:
                parsed, used = candidate, address
                break
            last_error = FetchError("answered, but no feed entries were found", 200, resp.text[:1500])
        except FetchError as exc:
            last_error = exc
    if parsed is None:
        raise last_error
    items, undated, newest = [], 0, None
    for e in parsed.entries:
        stamp = e.get("published_parsed") or e.get("updated_parsed")
        when = dt.datetime(*stamp[:6]) if stamp else None
        if when and (newest is None or when > newest):
            newest = when
        if when is None:
            undated += 1
        elif when < since:
            continue
        items.append(
            {
                "kind": "article",
                "source": src["name"],
                "title": clean_text(e.get("title"), 300),
                "summary": clean_text(e.get("summary") or e.get("description")),
                "url": e.get("link", ""),
                "date": _iso(when),
                "signal": "",
                "website": "",
            }
        )
    note = f"{len(parsed.entries)} entries in feed, newest {_iso(newest) or 'undated'}"
    if undated:
        note += f", {undated} without a date"
    if len(addresses) > 1:
        note += f"; address that worked: {used}"
    return items, note


# --------------------------------------------------------------------- defillama
def collect_defillama(src: dict, since: dt.datetime, filters: dict):
    data = fetch(src["url"], ua=UA, accept="application/json").json()
    raises = data.get("raises", data) if isinstance(data, dict) else data
    early = {r.lower() for r in filters.get("early_rounds", [])}
    items, skipped_stage = [], 0
    for r in raises:
        try:
            when = from_unix(r.get("date", 0))
        except (TypeError, ValueError):
            continue
        if when < since:
            continue
        stage = (r.get("round") or "").strip()
        if stage.lower() not in early:
            skipped_stage += 1
            continue
        amount = r.get("amount")
        amount_txt = f"${amount:g}M" if isinstance(amount, (int, float)) and amount else "undisclosed amount"
        leads = ", ".join(r.get("leadInvestors") or [])
        category = r.get("category") or r.get("sector") or ""
        items.append(
            {
                "kind": "company",
                "source": src["name"],
                "title": (r.get("name") or "").strip(),
                "summary": clean_text(f"{category}. {r.get('sector') or ''}"),
                "url": r.get("source") or "https://defillama.com/raises",
                "date": _iso(when),
                "signal": f"Raised {amount_txt} {stage or 'round'}" + (f", led by {leads}" if leads else ""),
                "website": "",
            }
        )
    return items, f"{len(raises)} rounds in the full list, {skipped_stage} recent ones skipped as later-stage"


# ---------------------------------------------------------------------------- yc
def collect_yc(src: dict, since: dt.datetime, filters: dict):
    companies = fetch(src["url"], ua=UA, accept="application/json").json()
    words = [w.lower() for w in filters.get("yc_words", [])]
    # YC lists a company when it launches publicly, which can be months after the batch.
    cutoff = now_utc() - dt.timedelta(days=int(src.get("lookback_days", 365)))
    items = []
    for c in companies:
        launched = c.get("launched_at")
        try:
            when = from_unix(launched) if launched else None
        except (TypeError, ValueError):
            when = None
        if when is None or when < cutoff:
            continue
        if (c.get("status") or "").lower() not in ("active", ""):
            continue
        haystack = " ".join(
            [c.get("industry") or "", c.get("subindustry") or "", " ".join(c.get("tags") or []), " ".join(c.get("industries") or [])]
        ).lower()
        if not any(w in haystack for w in words):
            continue
        items.append(
            {
                "kind": "company",
                "source": src["name"],
                "title": (c.get("name") or "").strip(),
                "summary": clean_text(c.get("one_liner") or c.get("long_description")),
                "url": c.get("url") or f"https://www.ycombinator.com/companies/{c.get('slug', '')}",
                "date": _iso(when),
                "signal": f"YC {c.get('batch') or 'batch'}, team of {c.get('team_size') or '?'}",
                "website": c.get("website") or "",
            }
        )
    return items, f"{len(companies)} companies in the directory"


# -------------------------------------------------------------------- sec form d
SEC_BASE = "https://www.sec.gov/Archives/"


def _sec_daily_index(day: dt.date) -> list[tuple[str, str, str]]:
    """Return (company, cik, path) for each new Form D filed on `day`."""
    quarter = (day.month - 1) // 3 + 1
    url = f"{SEC_BASE}edgar/daily-index/{day.year}/QTR{quarter}/form.{day:%Y%m%d}.idx"
    try:
        text = fetch(url, ua=UA).text
    except FetchError as exc:
        if exc.status in (403, 404):  # weekends, holidays, or today's index not posted yet
            return []
        raise
    rows = []
    for line in text.splitlines():
        if not line.startswith("D "):
            continue  # "D/A" amendments and every other form are skipped
        parts = re.split(r"\s{2,}", line.strip())
        if len(parts) >= 5:
            rows.append((parts[1], parts[2], parts[4]))
    return rows


def _xml_text(root: ET.Element, tag: str) -> str:
    for el in root.iter():
        if el.tag.split("}")[-1] == tag and el.text:
            return el.text.strip()
    return ""


def collect_sec_form_d(src: dict, since: dt.datetime, filters: dict):
    keep_groups = set(filters.get("sec_industry_groups", []))
    max_filings = int(src.get("max_filings", 800))
    today = now_utc().date()
    day = max(since.date(), today - dt.timedelta(days=7))
    filings = []
    while day <= today:
        if day.weekday() < 5:
            filings += [(day, *row) for row in _sec_daily_index(day)]
            time.sleep(0.2)
        day += dt.timedelta(days=1)
    filings.sort(key=lambda f: f[0], reverse=True)  # newest first, so the cap only ever trims the oldest
    items, funds, other_industry, unreadable = [], 0, 0, 0
    for day, company, cik, path in filings[:max_filings]:
        accession = path.rsplit("/", 1)[-1].replace(".txt", "")
        folder = f"{SEC_BASE}edgar/data/{cik}/{accession.replace('-', '')}/"
        try:
            root = ET.fromstring(fetch(folder + "primary_doc.xml", ua=UA).content)
        except (FetchError, ET.ParseError):
            unreadable += 1
            continue
        finally:
            time.sleep(0.15)  # the SEC asks for no more than 10 requests a second
        group = _xml_text(root, "industryGroupType")
        if group == "Pooled Investment Fund":
            funds += 1
            continue
        if keep_groups and group not in keep_groups:
            other_industry += 1
            continue
        sold = _xml_text(root, "totalAmountSold")
        offered = _xml_text(root, "totalOfferingAmount")
        amount = f"${int(sold):,} sold" if sold.isdigit() and int(sold) else "amount not stated"
        if offered.isdigit():
            amount += f" of ${int(offered):,} offered"
        year = ""
        for el in root.iter():
            if el.tag.split("}")[-1] == "yearOfInc":
                year = "".join(t.strip() for t in el.itertext() if t.strip().isdigit())[:4]
        items.append(
            {
                "kind": "company",
                "source": src["name"],
                "title": (_xml_text(root, "entityName") or company).strip(),
                "summary": f"{group}. {_xml_text(root, 'stateOrCountryDescription') or _xml_text(root, 'stateOrCountry')}"
                + (f". Incorporated {year}" if year else ""),
                "url": folder,
                "date": _iso(day),
                "signal": f"Filed Form D: {amount}",
                "website": "",
            }
        )
    note = (
        f"{len(filings)} new Form D filings; dropped {funds} investment funds, "
        f"{other_industry} in other industries, {unreadable} unreadable"
    )
    return items, note


# --------------------------------------------------------------------- directory
def parse_directory_page(page_html: str, base_url: str) -> list[dict]:
    """Pull (name, description) pairs out of a directory page.

    Works on the common layout where each member is a heading followed by a
    paragraph. If a directory uses another layout this returns little or
    nothing, and health.md will show a sample of the page to adjust this.
    """
    soup = BeautifulSoup(page_html, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header", "noscript"]):
        tag.decompose()
    found = []
    # Circle's directory (built on PartnerPage) marks each member card explicitly.
    for title in soup.select("[data-test-title]"):
        card = title.find_parent("a")
        headline = card.select_one("[data-test-headline]") if card else None
        found.append(
            {
                "name": title.get_text(" ", strip=True),
                "desc": headline.get_text(" ", strip=True) if headline else "",
                "href": urljoin(base_url, card["href"]) if card and card.get("href") else base_url,
            }
        )
    if found:
        return [m for m in found if m["name"]]
    for heading in soup.find_all(["h2", "h3", "h4", "h5"]):
        name = heading.get_text(" ", strip=True)
        if not (1 < len(name) <= 60):
            continue
        desc_el = heading.find_next(["p", "div", "span"])
        desc = desc_el.get_text(" ", strip=True) if desc_el else ""
        if desc == name or len(desc) > 600:
            desc = ""
        link = heading.find_parent("a") or heading.find("a") or (heading.parent.find("a") if heading.parent else None)
        href = urljoin(base_url, link["href"]) if link and link.get("href") else base_url
        found.append({"name": name, "desc": desc, "href": href})
    return found


def collect_directory(src: dict, since: dt.datetime, filters: dict):
    items, seen_names, pages_read = [], set(), 0
    sample = ""
    for page in range(1, int(src.get("max_pages", 1)) + 1):
        url = src["url"].format(page=page)
        resp = fetch(url)
        if page == 1:
            sample = resp.text[:3000]
            PAGE_SAMPLES[src["name"]] = resp.text[:150000]  # kept so the reader can be checked against the real page
        members = [m for m in parse_directory_page(resp.text, url) if m["name"].lower() not in seen_names]
        pages_read += 1
        if not members:
            break
        for m in members:
            seen_names.add(m["name"].lower())
            items.append(
                {
                    "kind": "company",
                    "source": src["name"],
                    "title": m["name"],
                    "summary": clean_text(m["desc"]),
                    "url": m["href"],
                    "date": "",
                    "signal": f"Listed in {src['name']}",
                    "website": "",
                }
            )
        if "{page}" not in src["url"]:
            break
        time.sleep(0.5)
    if not items:
        raise FetchError("page answered, but no members could be read from it", 200, sample)
    return items, f"{pages_read} pages read"


# -------------------------------------------------------------------- page_watch
def collect_page_watch(src: dict, since: dt.datetime, filters: dict):
    """Report the links on a page. run.py keeps only links it has not seen before."""
    resp = fetch(src["url"])
    soup = BeautifulSoup(resp.text, "html.parser")
    host = urlparse(src["url"]).netloc
    items, seen = [], set()
    for a in soup.find_all("a", href=True):
        text = a.get_text(" ", strip=True)
        href = urljoin(src["url"], a["href"]).split("#")[0]
        if len(text) < 25 or href in seen or urlparse(href).netloc != host:
            continue  # short link text is menu chrome, not a post title
        seen.add(href)
        items.append(
            {
                "kind": "article",
                "source": src["name"],
                "title": text[:300],
                "summary": "",
                "url": href,
                "date": "",
                "signal": "",
                "website": "",
            }
        )
    if not items:
        raise FetchError("page answered, but no post links were found (it may need a browser to load)", 200, resp.text[:1500])
    return items, f"{len(items)} links on the page"


COLLECTORS = {
    "rss": collect_rss,
    "defillama": collect_defillama,
    "yc": collect_yc,
    "sec_form_d": collect_sec_form_d,
    "directory": collect_directory,
    "page_watch": collect_page_watch,
    "x_search": xsearch.collect_x_search,
    "grok_x_search": xsearch.collect_grok_x_search,
    "claude_news_search": newssearch.collect_news_search,
}
