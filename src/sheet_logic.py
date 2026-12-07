"""What should change in the leads sheet on each run. Pure logic, no Google calls.

The sheet is laid out for a BDR's morning:
  Today        the 25 companies to reach out to today. Will works from here: Send or Skip on each.
  New leads    the full pool, best first. The same Send / Skip works here.
  In outreach  leads he chose to Send.
  Archive      leads he Skipped, and companies judged not a lead.
  Intake       companies he adds by hand; the next run judges them like any other.
Columns run from "what do I need to decide" on the left to "why the system thinks so" on the right.
Rows are dicts keyed by the header names below.
"""
from __future__ import annotations

import datetime as dt
import re
from urllib.parse import quote_plus

from . import attio
from .keys import row_key

NEW_HEADERS = [
    # decide
    "Action", "Company", "Priority", "Status", "Why now", "Funding", "Provider named", "Market", "Stage",
    "What it does", "Website", "Who to contact", "Find people", "Link", "Your note",
    # where it stands at Turnkey
    "Owner", "Last contacted", "Attio note",
    # why the system thinks so
    "Bucket", "Source", "Signal date", "Date found", "Signal", "Other signals", "Reason", "Headline", "Key",
]
OUTREACH_HEADERS = ["New signal since sent"] + NEW_HEADERS[1:] + ["Moved on"]
ARCHIVE_HEADERS = ["Why archived"] + NEW_HEADERS[1:] + ["Moved on"]
INTAKE_HEADERS = ["Company name or website", "Note", "Status (filled in by the script)"]
TODAY_HEADERS = [
    "Action", "#", "Company", "Priority", "Status", "Outreach", "Why now", "Funding", "Provider named", "Market",
    "What it does", "Who to contact", "Find people", "Website", "Link", "Your note", "Key",
]
TODAY_SIZE, TODAY_PERSONAL = 25, 10  # the daily list: 25 companies, at most 10 of them needing a personal email
WORKED_OUT = ("Status", "Why now", "Who to contact", "Find people", "Owner", "Last contacted", "Attio note")  # refreshed every run
LINK_COLUMNS = ("Website", "Find people", "Link")

# The last names are older buckets, kept so rows written before 2026-12-07 still sort correctly.
REJECT_BUCKETS = {
    "No use case", "Not a company", "Competitor", "Existing customer or partner",
    "Existing customer", "Has a provider or is a competitor",
}
FRESH_DAYS = 45
LEAD_BUCKETS = ("Good", "Good, uses a competitor")
BUCKET_ORDER = {"Good": 0, "Good, uses a competitor": 1, "Unsure": 2, "Unjudged": 3}


def candidate_to_row(c: dict) -> dict:
    row = {h: "" for h in NEW_HEADERS}
    row.update({
        "Company": c.get("company", ""),
        "Bucket": c.get("bucket", "Unjudged"),
        "Signal": c.get("signal", ""),
        "What it does": c.get("what_it_does", ""),
        "Link": c.get("link", ""),
        "Source": c.get("source", ""),
        "Signal date": c.get("signal_date", ""),
        "Date found": c.get("date_found", ""),
        "Reason": c.get("reason", ""),
        "Website": c.get("website", ""),
        "Provider named": c.get("provider_mentioned", ""),
        "Stage": c.get("stage") or "",
        "Market": c.get("market") or "",
        "Priority": c.get("priority") or "",
        "Funding": c.get("funding") or "",
        "Other signals": c.get("repeat_signal", "").removeprefix("yes: also ").strip(),
        "Headline": c.get("headline", ""),
        "Key": row_key(c.get("company", ""), c.get("link", "")),
    })
    return row


def status_base(row: dict) -> str:
    """The status without a person's name: "With AE: Jordan Lee" is "With AE"."""
    return str(row.get("Status", "")).split(":")[0].strip()


def group(row: dict) -> int:
    """0 free to work, 1 needs a look first, 2 lost too recently, 3 somebody else's or a customer."""
    base = status_base(row)
    if base in attio.OPEN or base in ("", attio.NOT_CHECKED):
        return 0
    if base == attio.UNSURE:
        return 1
    return 2 if base in attio.HOLD else 3


def decorate(row: dict, attio_index: dict | None, today: str) -> None:
    """Fill the columns that are worked out fresh on every run: where the company stands, why now, who to contact."""
    for column in WORKED_OUT:
        row[column] = ""
    found = attio.look_up(attio_index or {}, row.get("Company", ""), row.get("Website", ""))
    if not attio_index:
        row["Status"] = attio.NOT_CHECKED
    elif not found:
        row["Status"] = "Net new"
    else:
        status = found["attio_status"]
        # A short name matching on the name alone must not block a lead (Rain the insurer is not Rain the card company).
        if found["match"] == "name only" and len(row.get("Key", "")) < 9 and status in attio.BLOCKED + attio.HOLD:
            status = attio.UNSURE
        owner = found.get("owner", "")
        row["Status"] = f"{status}: {owner}" if status in attio.WITH_OWNER and owner else status
        row["Owner"] = owner
        row["Last contacted"] = str(attio.parse_date(found.get("last", "")) or "")
        row["Attio note"] = (found.get("note", "") or "")[:300]

    # Why now: the newest thing known about the company.
    when = str(row.get("Signal date", ""))[:10]
    later = [s.strip() for s in str(row.get("Other signals", "")).split("; ") if s.strip()]
    newest = next((s for s in reversed(later) if when and s[:4].isdigit()), "")
    why = re.sub(r"^\d{4}-\d{2}-\d{2}: ", "", newest) if newest else row.get("Signal", "")
    row["Why now"] = (f"{when}: " if when else "") + str(why)[:240]

    row["Who to contact"] = (
        "Head of Product or Payments; Head of Engineering" if row.get("Stage") in ("Growth", "Large") else "Founder or CTO"
    )
    if row.get("Company"):
        roles = "product OR payments OR engineering" if row.get("Stage") in ("Growth", "Large") else "founder OR CTO"
        row["Find people"] = "https://www.linkedin.com/search/results/people/?keywords=" + quote_plus(f"{row['Company']} {roles}")


def _days_old(row: dict, today: str) -> int:
    try:
        return (dt.date.fromisoformat(today[:10]) - dt.date.fromisoformat(str(row.get("Signal date", ""))[:10])).days
    except ValueError:
        return 10_000  # no date: a listing, not an event


def _funding_known(row: dict) -> int:
    text = str(row.get("Funding", "")).strip().lower()
    return 0 if text and not text.startswith("not found") else 1


def _freedom(row: dict) -> int:
    base = status_base(row)
    return attio.OPEN.index(base) if base in attio.OPEN else len(attio.OPEN)


def plan_sync(new_leads: list[dict], candidates: list[dict], outreach_keys: set[str], today: str,
              attio_index: dict | None = None) -> dict:
    """Decide what moves where.

    Returns a dict with:
      new_leads   the full New leads tab as it should now read, best first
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

    for row in kept:
        decorate(row, attio_index, today)

    # Best first. What Will can work comes before what he cannot. Inside that: priority A, B, C, then
    # Unsure; a fresh event (a raise, launch or news in the last FRESH_DAYS days) before a plain listing;
    # known funding before unknown; the freer status first; then the newest.
    def level(row: dict) -> float:
        if row.get("Bucket") in LEAD_BUCKETS:
            return {"A": 0, "B": 1, "C": 2}.get(str(row.get("Priority", "")).strip(), 1.5)
        return 3 if row.get("Bucket") == "Unsure" else 4

    kept.sort(key=lambda r: str(r.get("Signal date", "") or r.get("Date found", "")), reverse=True)
    kept.sort(key=lambda r: (
        group(r), level(r), 0 if _days_old(r, today) <= FRESH_DAYS else 1, _funding_known(r), _freedom(r),
        0 if r.get("Other signals") else 1,
    ))
    return {"new_leads": kept, "to_outreach": to_outreach, "to_archive": to_archive, "flags": flags, "feedback": feedback}


def apply_today_actions(new_leads: list[dict], today_rows: list[dict]) -> int:
    """Carry a Send or Skip chosen on the Today tab over to the same company on New leads."""
    by_key = {r.get("Key", ""): r for r in new_leads if r.get("Key")}
    applied = 0
    for row in today_rows:
        action = str(row.get("Action", "")).strip()
        lead = by_key.get(row.get("Key", ""))
        if lead is None or action.lower() not in ("send", "skip"):
            continue
        lead["Action"] = action
        if str(row.get("Your note", "")).strip():
            lead["Your note"] = row["Your note"]
        applied += 1
    return applied


def build_today(new_leads: list[dict], today: str) -> list[dict]:
    """The daily list: the companies to reach out to today, best first.

    Eligible: a good lead of priority A or B that Will is free to work and has not acted on.
    Ranked: a fresh event first (the last 14 days, newest first), then known funding, then the freer
    status, then no provider before one that uses a competitor. At most TODAY_PERSONAL of them are
    priority A (a personal email each); the rest are priority B (automated).
    """
    eligible = [
        r for r in new_leads
        if r.get("Bucket") in LEAD_BUCKETS and r.get("Priority") in ("A", "B")
        and not str(r.get("Action", "")).strip() and group(r) == 0
    ]
    eligible.sort(key=lambda r: (
        0 if _days_old(r, today) <= 14 else 1, _days_old(r, today) if _days_old(r, today) <= 14 else 0,
        _funding_known(r), _freedom(r), 0 if r.get("Bucket") == "Good" else 1,
    ))
    # One company can sit on two rows under slightly different names; keep the better-ranked one.
    seen_sites, unique = set(), []
    for r in eligible:
        site = attio.host(r.get("Website", ""))
        if site and site in seen_sites:
            continue
        seen_sites.add(site)
        unique.append(r)
    personal = [r for r in unique if r["Priority"] == "A"][:TODAY_PERSONAL]
    automated = [r for r in unique if r["Priority"] == "B"][:TODAY_SIZE - len(personal)]
    spare = [r for r in unique if r["Priority"] == "A"][TODAY_PERSONAL:TODAY_PERSONAL + TODAY_SIZE - len(personal) - len(automated)]

    rows = []
    for number, r in enumerate(personal + spare + automated, 1):
        rows.append({
            **{h: r.get(h, "") for h in TODAY_HEADERS}, "Action": "", "#": number, "Your note": "",
            "Outreach": "Personal email" if r.get("Priority") == "A" else "Automated",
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
