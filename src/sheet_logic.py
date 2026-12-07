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

from .keys import row_key

NEW_HEADERS = [
    "Action", "Company", "Priority", "Bucket", "Provider named", "Stage", "Funding", "Signal", "What it does", "Link", "Website", "Your note",
    "Source", "Signal date", "Date found", "Reason", "Other signals", "Headline", "Key",
]
OUTREACH_HEADERS = ["New signal since sent"] + NEW_HEADERS[1:] + ["Moved on"]
ARCHIVE_HEADERS = ["Why archived"] + NEW_HEADERS[1:] + ["Moved on"]
INTAKE_HEADERS = ["Company name or website", "Note", "Status (filled in by the script)"]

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
        "Funding": c.get("funding") or "",
        "Other signals": c.get("repeat_signal", "").removeprefix("yes: also ").strip(),
        "Headline": c.get("headline", ""),
        "Key": row_key(c.get("company", ""), c.get("link", "")),
    }


def plan_sync(new_leads: list[dict], candidates: list[dict], outreach_keys: set[str], today: str) -> dict:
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
    def level(row: dict) -> float:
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
