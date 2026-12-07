"""Where each company stands with Turnkey, read from the sheet's Attio tabs. Pure logic, no network.

Attio data lives ONLY in the Google Sheet. Nothing in this module is ever written to a file in this
repository, which is public: the status is worked out in memory on each run and shown on the sheet.

Two tabs are understood, and either may be missing:
  "Attio"         one row per company, already summarised (the layout in the context file given to
                  Will's Turnkey Claude), with an "Attio status" column holding one of STATUSES
  "Attio export"  a raw export from Attio, whatever its columns are called. Companies or people.
                  The columns are found by name, and the status is worked out by Will's rules.
"""
from __future__ import annotations

import datetime as dt
import re
from urllib.parse import urlparse

from .keys import company_key

# One plain status per company, in words a BDR would use. Free to work comes first, best first.
OPEN = [
    "Mine, not started",        # one of Will's own accounts with no contact yet
    "Net new, signed up",       # created a Turnkey account and never used it: warm
    "Net new",                  # not in Attio at all: nobody at Turnkey is talking to them
    "In Attio, untouched",      # on file (the target list, a form fill) but never contacted
    "Gone quiet 6+ months",
    "Lost over a year ago",
    "Lost 6 to 12 months ago",
]
HOLD = ["Lost recently"]        # may be worked later; never on today's list
BLOCKED = ["Mine, in progress", "Another BDR", "With AE", "Self-serve user", "Customer"]
UNSURE = "Check match"          # a short name matched on the name alone
NOT_CHECKED = "Not checked"     # no Attio data on the sheet at all
STATUSES = OPEN + HOLD + BLOCKED + [UNSURE]
WITH_OWNER = ("Another BDR", "With AE")  # shown with the person's name, as "With AE: Jordan Lee"

# Names used before 2026-12-07 (and in the first context file given to Will's Turnkey Claude).
OLD_NAMES = {
    "never contacted": "In Attio, untouched", "gone quiet": "Gone quiet 6+ months",
    "closed lost, over 12 months": "Lost over a year ago", "closed lost, 6 to 12 months": "Lost 6 to 12 months ago",
    "closed lost, under 6 months": "Lost recently", "will is working it": "Mine, in progress",
    "another owner, active": "Another BDR", "open deal with ae": "With AE",
    "has a turnkey account": "Self-serve user", "customer": "Customer", "unsure match": "Check match",
}
ME = ("will wendt", "william wendt", "wendt")

# What a column may be called in an export. First match wins; matching ignores case and punctuation.
COLUMNS = {
    "company": ["company", "company name", "account", "account name", "record", "name", "organization", "companies"],
    "domain": ["domains", "domain", "website", "website url", "company domains", "company website", "url"],
    "status": ["attio status", "status", "lifecycle", "lifecycle stage", "customer status", "relationship", "type", "stage", "account status"],
    "deal_stage": ["deal stage", "deal status", "pipeline stage", "opportunity stage"],
    "owner": ["owner", "record owner", "account owner", "bdr", "bdr owner", "ae", "ae owner", "assigned to", "deal owner"],
    "last": ["last contacted", "last interaction", "last email interaction", "last contact", "last activity",
             "last calendar interaction", "last touch", "strongest connection last interaction"],
    "last_by": ["last contacted by", "last interaction by", "strongest connection", "strongest connection user"],
    "lost_on": ["closed lost on", "closed lost date", "lost date", "closed date", "close date"],
    "note": ["attio note", "note", "notes", "description", "summary", "next step"],
    "link": ["attio link", "record url", "attio url", "link"],
}


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text).lower()).strip()


def _pick(row: dict, field: str) -> str:
    wanted = COLUMNS[field]
    lookup = {_norm(k): v for k, v in row.items()}
    for name in wanted:
        if str(lookup.get(name, "")).strip():
            return str(lookup[name]).strip()
    return ""


def host(address: str) -> str:
    address = str(address).strip().lower()
    if not address:
        return ""
    if "//" not in address:
        address = "https://" + address
    return urlparse(address).netloc.removeprefix("www.")


def parse_date(text: str) -> dt.date | None:
    text = str(text).strip()
    if not text:
        return None
    match = re.search(r"(\d{4})-(\d{2})-(\d{2})", text)
    if match:
        return dt.date(int(match[1]), int(match[2]), int(match[3]))
    for pattern in ("%m/%d/%Y", "%d/%m/%Y", "%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d %B %Y", "%m/%d/%y"):
        try:
            return dt.datetime.strptime(text.split(" at ")[0].strip(), pattern).date()
        except ValueError:
            continue
    return None


def _months(since: dt.date | None, today: dt.date) -> float | None:
    return None if since is None else (today - since).days / 30.44


def work_out_status(record: dict, today: dt.date) -> str:
    """Will's rules. `record` holds status, deal_stage, owner, last, last_by, lost_on as plain text."""
    given = record.get("status", "")
    for known in STATUSES:
        if _norm(given) == _norm(known):
            return known
    for old_name, known in OLD_NAMES.items():
        if _norm(given) == _norm(old_name):
            return known
    stage = _norm(f"{given} {record.get('deal_stage', '')}")
    mine = any(name in _norm(f"{record.get('owner', '')} {record.get('last_by', '')}") for name in ME)
    last = parse_date(record.get("last", ""))
    quiet_for = _months(last, today)

    if re.search(r"\b(customer|client|closed won|won|live|onboard\w*|paying)\b", stage) and "lost" not in stage and "churn" not in stage:
        return "Customer"
    if "lost" in stage or "churn" in stage or "disqualif" in stage:
        since = _months(parse_date(record.get("lost_on", "")) or last, today)
        if since is None or since < 6:
            return "Lost recently"  # no date recorded is treated as recent, to be safe
        return "Lost 6 to 12 months ago" if since < 12 else "Lost over a year ago"
    if _norm(record.get("deal_stage", "")):  # a deal that is neither won nor lost is open
        if mine:
            return "Mine, in progress"
        return "Another BDR" if _norm(record.get("deal_stage", "")) == "qualification" else "With AE"
    if quiet_for is None:
        owner = _norm(record.get("owner", ""))
        if mine:
            return "Mine, not started"
        return "Another BDR" if owner else "In Attio, untouched"
    if quiet_for < 6:
        return "Mine, in progress" if mine else "Another BDR"
    return "Gone quiet 6+ months"


def build_index(summary_rows: list[dict], export_rows: list[dict], today: str) -> dict:
    """Return {"by_domain": {...}, "by_name": {...}} of per-company records with a worked-out status."""
    day = dt.date.fromisoformat(today[:10])
    companies: dict[str, dict] = {}
    for row in export_rows + summary_rows:  # the summary tab, when present, has the last word
        name = _pick(row, "company")
        if not name:
            continue
        domains = [host(d) for d in re.split(r"[,;\s]+", _pick(row, "domain")) if host(d)]
        key = company_key(name) or (domains[0] if domains else "")
        if not key:
            continue
        record = {f: _pick(row, f) for f in ("status", "deal_stage", "owner", "last", "last_by", "lost_on", "note", "link")}
        before = companies.get(key)
        if before:  # several rows for one company (an export of people): keep the most recent contact
            newer = (parse_date(record["last"]) or dt.date.min) >= (parse_date(before["last"]) or dt.date.min)
            merged = {f: (record[f] if newer and record[f] else before[f]) or record[f] for f in record}
            merged["domains"] = sorted(set(before["domains"]) | set(domains))
            # a customer or lost stage on any row describes the whole company
            if re.search(r"customer|client|won|lost", _norm(before["status"] + " " + before["deal_stage"])) and not newer:
                merged["status"], merged["deal_stage"] = before["status"], before["deal_stage"]
            record = merged
        else:
            record["domains"] = domains
        record["name"] = name
        companies[key] = record

    by_domain, by_name = {}, {}
    for key, record in companies.items():
        record["attio_status"] = work_out_status(record, day)
        by_name[key] = record
        for d in record["domains"]:
            by_domain[d] = record
    return {"by_domain": by_domain, "by_name": by_name}


def look_up(index: dict, company: str, website: str) -> dict | None:
    """Domain first, then name. A name-only match is weaker and is marked so."""
    if not index:
        return None
    found = index["by_domain"].get(host(website)) if host(website) else None
    if found:
        return {**found, "match": "website"}
    found = index["by_name"].get(company_key(company))
    return {**found, "match": "name only"} if found else None
