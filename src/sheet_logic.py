"""What should change in the leads sheet on each run. Pure logic, no Google calls.

The sheet has four tabs:
  New leads    the inbox: leads Will has not acted on. Column A is a Send / Skip dropdown.
  In outreach  leads he chose to Send.
  Archive      leads he Skipped, and leads the judge rejected.
  Intake       companies he adds by hand; the next run judges them like any other.
Rows are dicts keyed by the header names below.
"""
from __future__ import annotations

import datetime as dt
import re

from . import attio
from .keys import row_key

NEW_HEADERS = [
    "Action", "Company", "Priority", "Bucket", "Attio status", "Owner", "Last contacted", "Provider named", "Stage", "Funding",
    "Signal", "What it does", "Link", "Website", "Your note", "Attio note",
    "Source", "Signal date", "Date found", "Reason", "Other signals", "Headline", "Key",
]
OUTREACH_HEADERS = ["New signal since sent"] + NEW_HEADERS[1:] + ["Moved on"]
ARCHIVE_HEADERS = ["Why archived"] + NEW_HEADERS[1:] + ["Moved on"]
INTAKE_HEADERS = ["Company name or website", "Note", "Status (filled in by the script)"]
TODAY_HEADERS = [
    "#", "Company", "Priority", "Outreach", "Why today", "What it does", "Funding", "Provider named", "Attio status",
    "Attio note", "Who to contact", "Website", "Link", "Key",
]
TODAY_SIZE, TODAY_PERSONAL = 25, 10  # the daily list: 25 companies, at most 10 of them needing a personal email
ATTIO_COLUMNS = ("Attio status", "Owner", "Last contacted", "Attio note")

# The last name is the old combined bucket, kept so rows written before 2026-12-07 still sort correctly.
REJECT_BUCKETS = {
    "No use case", "Not a company", "Competitor", "Existing customer or partner",
    "Existing customer", "Has a provider or is a competitor",  # names used before 2026-12-07
}
FRESH_DAYS = 45
BUCKET_ORDER = {"Good": 0, "Good, uses a competitor": 1, "Unsure": 2, "Unjudged": 3}


def candidate_to_row(c: dict) -> dict:
    return {
        "Action": "",
        "Company": c.get("company", ""),
        "Bucket": c.get("bucket", "Unjudged"),
        "Signal": c.get("signal", ""),
        "What it does": c.get("what_it_does", ""),
        "Link": c.get("link", ""),
        "Your note": "",
        "Source": c.get("source", ""),
        "Signal date": c.get("signal_date", ""),
        "Date found": c.get("date_found", ""),
        "Reason": c.get("reason", ""),
        "Website": c.get("website", ""),
        "Provider named": c.get("provider_mentioned", ""),
        "Stage": c.get("stage") or "",
        "Priority": c.get("priority") or "",
        "Attio status": "", "Owner": "", "Last contacted": "", "Attio note": "",
        "Funding": c.get("funding") or "",
        "Other signals": c.get("repeat_signal", "").removeprefix("yes: also ").strip(),
        "Headline": c.get("headline", ""),
        "Key": row_key(c.get("company", ""), c.get("link", "")),
    }


def plan_sync(new_leads: list[dict], candidates: list[dict], outreach_keys: set[str], today: str,
              attio_index: dict | None = None) -> dict:
    """Decide what moves where.

    Returns a dict with:
      new_leads   the full New leads tab as it should now read, strongest first
      to_outreach rows to append to In outreach
      to_archive  rows to append to Archive
      flags       {key: text} for In outreach rows that got a fresh signal
      feedback    plain-text lines about what Will skipped and why, for the rubric
    """
    kept, to_outreach, to_archive, feedback = [], [], [], []
    for row in new_leads:
        action = str(row.get("Action", "")).strip().lower()
        if action == "send":
            moved = {h: row.get(h, "") for h in NEW_HEADERS[1:]}
            to_outreach.append({"New signal since sent": "", **moved, "Moved on": today})
        elif action == "skip":
            note = str(row.get("Your note", "")).strip()
            moved = {h: row.get(h, "") for h in NEW_HEADERS[1:]}
            to_archive.append({"Why archived": "Skipped" + (f": {note}" if note else ""), **moved, "Moved on": today})
            if note:
                label = row.get("Company") or row.get("Headline") or row.get("Link")
                feedback.append(f"- {today}: skipped {label} ({row.get('What it does', '')}). Reason given: {note}")
        else:
            kept.append({h: row.get(h, "") for h in NEW_HEADERS})

    by_key = {r["Key"]: r for r in kept if r.get("Key")}
    sent_now = {r["Key"]: r for r in to_outreach}
    flags: dict[str, str] = {}
    for c in candidates:
        row = candidate_to_row(c)
        key = row["Key"]
        fresh = f"{row['Date found']}: {row['Source']} ({row['Signal']})"
        if key in sent_now:
            sent_now[key]["New signal since sent"] = fresh  # sent this very run: the flag travels with the row
        elif key in outreach_keys:
            flags[key] = fresh  # already being worked: flag the row there instead of re-listing it
        elif row["Bucket"] in REJECT_BUCKETS:
            moved = {h: row[h] for h in NEW_HEADERS[1:]}
            to_archive.append({"Why archived": f"Judge: {row['Bucket']}", **moved, "Moved on": today})
        elif key in by_key:
            existing = by_key[key]
            existing["Other signals"] = "; ".join(x for x in [existing.get("Other signals", ""), fresh] if x)
            if str(row.get("Signal date", "")) > str(existing.get("Signal date", "")):
                existing["Signal date"] = row["Signal date"]  # a fresh event moves the lead up the list
        else:
            kept.append(row)
            by_key[key] = row

    # Best first. Good leads by priority (A, then B, then C), then Unsure. Inside each level: leads with
    # more than one signal, then leads with a fresh event (a raise, launch or news in the last
    # FRESH_DAYS days) before plain directory listings, then the newest.
    for row in kept:
        annotate(row, attio_index)

    def level(row: dict) -> float:
        if row.get("Attio status") in attio.BLOCKED:
            return 5  # a customer or somebody else's account: shown, but below everything Will can work
        if row.get("Bucket") in BUCKET_ORDER and BUCKET_ORDER[row["Bucket"]] <= 1:
            return {"A": 0, "B": 1, "C": 2}.get(str(row.get("Priority", "")).strip(), 1.5)
        return 3 if row.get("Bucket") == "Unsure" else 4

    def fresh(row: dict) -> int:
        when = str(row.get("Signal date", ""))[:10]
        try:
            age = (dt.date.fromisoformat(today[:10]) - dt.date.fromisoformat(when)).days
        except ValueError:
            return 1  # no date: a listing, not an event
        return 0 if age <= FRESH_DAYS else 1

    kept.sort(key=lambda r: str(r.get("Signal date", "") or r.get("Date found", "")), reverse=True)
    kept.sort(key=lambda r: (level(r), 0 if r.get("Other signals") else 1, fresh(r), BUCKET_ORDER.get(r.get("Bucket", ""), 4)))
    return {"new_leads": kept, "to_outreach": to_outreach, "to_archive": to_archive, "flags": flags, "feedback": feedback}


def annotate(row: dict, attio_index: dict | None) -> None:
    """Fill the four Attio columns of a row from what the sheet's Attio tabs say. Blank when unknown."""
    for column in ATTIO_COLUMNS:
        row[column] = ""
    found = attio.look_up(attio_index or {}, row.get("Company", ""), row.get("Website", ""))
    if not found:
        return
    status = found["attio_status"]
    # A name-only match is trusted for good news about nobody; a block needs the website to agree,
    # unless the name is long enough to be unlikely to be a coincidence.
    if found["match"] == "name only" and len(row.get("Key", "")) < 9 and status in attio.BLOCKED:
        status = "Unsure match"
    row["Attio status"] = status
    row["Owner"] = found.get("owner", "")
    row["Last contacted"] = str(attio.parse_date(found.get("last", "")) or "")
    row["Attio note"] = (found.get("note", "") or "")[:300]


def build_today(new_leads: list[dict], today: str, checked: bool) -> list[dict]:
    """The daily list: the companies to reach out to today, best first.

    Eligible: a good lead of priority A or B, free to contact by Attio (or not in Attio at all), and
    not yet acted on. Ranked: A before B, a fresh event first, then how free it is in Attio, then
    no provider before one that uses a competitor.
    """
    day = dt.date.fromisoformat(today[:10])

    def days_old(row: dict) -> int:
        try:
            return (day - dt.date.fromisoformat(str(row.get("Signal date", ""))[:10])).days
        except ValueError:
            return 10_000

    def freedom(row: dict) -> int:
        status = row.get("Attio status", "")
        return attio.OPEN.index(status) if status in attio.OPEN else 0  # not in Attio at all: never contacted

    eligible = [
        r for r in new_leads
        if r.get("Bucket") in ("Good", "Good, uses a competitor") and r.get("Priority") in ("A", "B")
        and not str(r.get("Action", "")).strip()
        and (not r.get("Attio status") or r.get("Attio status") in attio.OPEN)
    ]
    eligible.sort(key=lambda r: (
        0 if days_old(r) <= 14 else 1, days_old(r) if days_old(r) <= 14 else 0, freedom(r),
        0 if r.get("Bucket") == "Good" else 1,
    ))
    # One company can sit on two rows under slightly different names; keep the better-ranked one.
    seen_sites, unique = set(), []
    for r in eligible:
        site = attio.host(r.get("Website", ""))
        if site and site in seen_sites:
            continue
        seen_sites.add(site)
        unique.append(r)
    eligible = unique
    personal = [r for r in eligible if r["Priority"] == "A"][:TODAY_PERSONAL]
    automated = [r for r in eligible if r["Priority"] == "B"][:TODAY_SIZE - len(personal)]
    spare = [r for r in eligible if r["Priority"] == "A"][TODAY_PERSONAL:TODAY_PERSONAL + TODAY_SIZE - len(personal) - len(automated)]

    def latest_signal(row: dict) -> str:
        """The newest thing known about the company: the last later signal if there is one."""
        later = [s.strip() for s in str(row.get("Other signals", "")).split("; ") if s.strip()]
        dated = [s for s in later if s[:10] == str(row.get("Signal date", ""))[:10] or s[:4].isdigit()]
        return dated[-1] if dated and str(row.get("Signal date", "")) else row.get("Signal", "")

    def who(row: dict) -> str:
        if row.get("Stage") in ("Growth", "Large"):
            return "Head of Product or Payments; Head of Engineering"
        return "Founder or CTO"

    rows = []
    for number, r in enumerate(personal + spare + automated, 1):
        when = str(r.get("Signal date", ""))[:10]
        rows.append({
            "#": number, "Company": r.get("Company", ""), "Priority": r.get("Priority", ""),
            "Outreach": "Personal email" if r.get("Priority") == "A" else "Automated",
            "Why today": (latest_signal(r) + (f" ({when})" if when else ""))[:260],
            "What it does": r.get("What it does", ""), "Funding": r.get("Funding", ""), "Provider named": r.get("Provider named", ""),
            "Attio status": r.get("Attio status", "") or ("Not in Attio" if checked else "Attio not checked yet"),
            "Attio note": r.get("Attio note", ""), "Who to contact": who(r), "Website": r.get("Website", ""),
            "Link": r.get("Link", ""), "Key": r.get("Key", ""),
        })
    return rows


def read_intake(intake_rows: list[dict], today: str) -> tuple[list[dict], list[int]]:
    """Turn unprocessed Intake rows into company items. Returns (items, row numbers to mark)."""
    items, marks = [], []
    name_col, note_col, status_col = INTAKE_HEADERS
    for i, row in enumerate(intake_rows):
        entry = str(row.get(name_col, "")).strip()
        if not entry or str(row.get(status_col, "")).strip():
            continue
        website, name = "", entry
        if re.match(r"^(https?://)?[\w.-]+\.[a-z]{2,}(/\S*)?$", entry, re.I) and " " not in entry:
            website = entry if entry.startswith("http") else "https://" + entry
            host = re.sub(r"^https?://(www\.)?", "", website).split("/")[0]
            name = host.rsplit(".", 1)[0].replace("-", " ").title()
        items.append(
            {
                "kind": "company", "source": "Intake (added by hand)", "title": name,
                "summary": str(row.get(note_col, "")).strip(), "url": website, "date": today,
                "signal": "Added by hand", "website": website,
            }
        )
        marks.append(i + 2)  # sheet rows start at 1 and row 1 is the header
    return items, marks
