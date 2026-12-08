"""What should change in the leads sheet on each run. Pure logic, no Google calls.

The sheet is laid out for a BDR's morning:
  Today       the 25 companies to reach out to today. Will marks each one: Sent (by channel), Later or Skip.
  Follow-ups  everyone he has sent to: which message of 4 is next and when it is due.
  New leads   the full pool, best first. The same marks work here.
  B batch     the best B leads, for a weekly run through an automated tool.
  Later       companies set aside until they have a product, or until Will wants to look again.
  Archive     leads he skipped, sequences that ended, and companies judged not a lead.
  Intake      companies he adds by hand; the next run judges them like any other.
Nothing is parked for ever: a company in Later or Archive comes back when something new happens to it.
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
    "Bucket", "Product", "Source", "Signal date", "Date found", "Signal", "Other signals", "Reason", "Headline", "Key",
]
_FOLLOW_FRONT = [
    "Action", "Due", "Company", "Next message", "Channel", "Last sent", "Status", "Why now", "New signal since sent",
    "Who to contact", "Find people", "Website", "Link", "Your note", "Priority", "Funding", "Provider named", "Market",
    "What it does", "State", "Messages sent", "First sent", "Next due",
]
FOLLOW_HEADERS = _FOLLOW_FRONT + [h for h in NEW_HEADERS if h not in _FOLLOW_FRONT and h != "Key"] + ["Moved on", "Key"]
LATER_HEADERS = ["Why later", "Next check"] + NEW_HEADERS[1:] + ["Moved on"]
ARCHIVE_HEADERS = ["Why archived"] + NEW_HEADERS[1:] + ["Moved on"]
INTAKE_HEADERS = ["Company name or website", "Note", "Status (filled in by the script)"]
TODAY_HEADERS = [
    "Action", "#", "Company", "Priority", "Status", "Why now", "Funding", "Provider named", "Market",
    "What it does", "Who to contact", "Find people", "Website", "Link", "Your note", "Key",
]
TODAY_SIZE, BATCH_SIZE = 25, 40
WORKED_OUT = ("Status", "Why now", "Who to contact", "Find people", "Owner", "Last contacted", "Attio note")  # refreshed every run
LINK_COLUMNS = ("Website", "Find people", "Link")

CHANNELS = ["Email", "LinkedIn", "X", "Telegram"]
LEAD_ACTIONS = [f"Sent: {c}" for c in CHANNELS] + ["Later", "Skip"]
FOLLOW_ACTIONS = [f"Sent: {c}" for c in CHANNELS] + ["Replied", "Meeting booked", "Stop"]
MESSAGES, GAP_DAYS = 4, 3        # four messages in all, three days apart
RECHECK_DAYS = 30                # a company in Later has its website read again this often
COOL_OFF_DAYS = 30               # a parked company returns on any new event once this long has passed...
BIG_EVENT = re.compile(           # ...and at once when it raises money or launches
    r"\b(rais\w+|funding|round|seed|series [a-e]|valuation|acquir\w+|launch\w*|goes live|went live|now live|mainnet)\b", re.I
)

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
        "Product": c.get("product") or "",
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


def parse_action(text) -> tuple[str, str]:
    """("sent", "Email") / ("later", "") / ("skip", "") / ("replied", "") / ("meeting", "") / ("stop", "") / ("", "")."""
    text = str(text or "").strip().lower()
    if text in ("send", "sent"):
        return "sent", ""
    if text.startswith("sent:"):
        wanted = text.split(":", 1)[1].strip()
        return "sent", next((c for c in CHANNELS if c.lower() == wanted), wanted.title())
    return {"later": "later", "skip": "skip", "replied": "replied", "meeting booked": "meeting", "stop": "stop"}.get(text, ""), ""


def add_days(day: str, days: int) -> str:
    """The date `days` after `day`. A date that lands on a weekend moves to the Monday."""
    when = dt.date.fromisoformat(day[:10]) + dt.timedelta(days=days)
    when += dt.timedelta(days={5: 2, 6: 1}.get(when.weekday(), 0))
    return when.isoformat()


def _due_text(row: dict, today: str) -> str:
    if row.get("State") != "Active":
        return row.get("State", "")
    try:
        gap = (dt.date.fromisoformat(str(row.get("Next due", ""))[:10]) - dt.date.fromisoformat(today[:10])).days
    except ValueError:
        return ""
    sent = int(row.get("Messages sent") or 0)
    if sent >= MESSAGES:
        return "Waiting for a reply"
    if gap < 0:
        return f"Overdue {-gap} day{'s' if gap < -1 else ''}"
    return "Due today" if gap == 0 else dt.date.fromisoformat(row["Next due"][:10]).strftime("%a %b %-d")


def advance_followups(followups: list[dict], today: str, marked_on: str) -> tuple[list[dict], list[dict]]:
    """Carry out what Will marked on the Follow-ups tab. Returns (rows that stay, rows for Archive)."""
    stay, done = [], []
    for row in followups:
        kind, channel = parse_action(row.get("Action"))
        row["Action"] = ""
        sent = int(row.get("Messages sent") or 0)
        note = str(row.get("Your note", "")).strip()
        if kind == "sent":
            sent += 1
            row.update({"Messages sent": sent, "Last sent": marked_on, "Next due": add_days(marked_on, GAP_DAYS), "State": "Active"})
            if channel:
                row["Channel"] = channel
        elif kind == "replied":
            row.update({"State": "Replied", "Next due": ""})
        elif kind == "meeting":
            row.update({"State": "Meeting booked", "Next due": ""})
        elif kind == "stop":
            done.append({**row, "Why archived": "Stopped" + (f": {note}" if note else ""), "Moved on": today})
            continue
        if row.get("State", "Active") == "Active" and sent >= MESSAGES and str(row.get("Next due", "")) <= today:
            done.append({**row, "Why archived": f"No reply after {MESSAGES} messages", "Moved on": today})
            continue
        stay.append(row)
    return stay, done


def start_followup(lead: dict, channel: str, marked_on: str, today: str) -> dict:
    return {
        **{h: "" for h in FOLLOW_HEADERS}, **{h: lead.get(h, "") for h in NEW_HEADERS[1:]},
        "Channel": channel, "State": "Active", "Messages sent": 1, "First sent": marked_on, "Last sent": marked_on,
        "Next due": add_days(marked_on, GAP_DAYS), "Moved on": today,
    }


def _comes_back(parked: dict, row: dict, recheck: bool, today: str) -> str:
    """Why a parked company returns to the list now, or "" if it stays parked."""
    if row.get("Bucket") not in LEAD_BUCKETS:
        return ""
    if recheck:
        return "" if row.get("Product") == "Not yet" else "checked again and it now has a live product"
    since = str(parked.get("Moved on", ""))[:10]
    when = str(row.get("Signal date", ""))[:10] or str(row.get("Date found", ""))[:10]
    if not since or when <= since:
        return ""  # old news about it, not a new event
    if BIG_EVENT.search(str(row.get("Signal", ""))):
        return "a raise or launch since then"
    waited = (dt.date.fromisoformat(today[:10]) - dt.date.fromisoformat(since)).days
    return "a new event since then" if waited >= COOL_OFF_DAYS else ""


def plan_sync(new_leads: list[dict], candidates: list[dict], today: str, attio_index: dict | None = None,
              followups: list[dict] | None = None, later: list[dict] | None = None, archive: list[dict] | None = None,
              marked_on: str | None = None, returns: bool = True) -> dict:
    """Decide what moves where.

    `marked_on` is the day Will's marks were made: the day the sheet was last updated, since he works
    from that list until the next run. Returns a dict with:
      new_leads   the full New leads tab as it should now read, best first
      followups   the full Follow-ups tab, what is due first
      later       the full Later tab
      archive     the full Archive tab
      feedback    plain-text lines about what Will skipped and why, for the rubric
      counts      how many were sent, set aside, skipped, archived and brought back in this run
    """
    marked_on = marked_on or today
    counts = {"sent": 0, "later": 0, "skipped": 0, "ended": 0, "back": 0, "judged out": 0, "no product": 0}
    followups, ended = advance_followups([dict(r) for r in followups or []], today, marked_on)
    later = [dict(r) for r in later or []]
    archive = [dict(r) for r in archive or []] + ended
    counts["ended"] = len(ended)

    kept, feedback = [], []
    for row in new_leads:
        kind, channel = parse_action(row.get("Action"))
        moved = {h: row.get(h, "") for h in NEW_HEADERS[1:]}
        note = str(row.get("Your note", "")).strip()
        if kind == "sent":
            if not any(f.get("Key") == row.get("Key") for f in followups):  # a half-finished run may have filed it already
                followups.append(start_followup(moved, channel, marked_on, today))
                counts["sent"] += 1
        elif kind == "later":
            later.append({"Why later": "You chose Later", "Next check": add_days(today, RECHECK_DAYS), **moved, "Moved on": today})
            counts["later"] += 1
        elif kind == "skip":
            archive.append({"Why archived": "Skipped" + (f": {note}" if note else ""), **moved, "Moved on": today})
            counts["skipped"] += 1
            if note:
                label = row.get("Company") or row.get("Headline") or row.get("Link")
                feedback.append(f"- {today}: skipped {label} ({row.get('What it does', '')}). Reason given: {note}")
        else:
            kept.append({h: row.get(h, "") for h in NEW_HEADERS})

    by_key = {r["Key"]: r for r in kept if r.get("Key")}
    following = {r.get("Key", ""): r for r in followups}
    # Parked by Will or by a finished sequence. Rows the judge rejected are not parked: a new sighting is judged afresh.
    parked = {r.get("Key", ""): ("Later", r) for r in later}
    parked.update({r.get("Key", ""): ("Archive", r) for r in archive if not str(r.get("Why archived", "")).startswith("Judge:")})
    for c in candidates:
        row = candidate_to_row(c)
        key = row["Key"]
        recheck = bool(c.get("_recheck"))
        fresh = f"{row['Date found']}: {row['Source']} ({row['Signal']})"
        if key in following:
            if not recheck:
                following[key]["New signal since sent"] = fresh  # already being worked: flag it there, do not re-list it
        elif key in parked:
            where, old = parked[key]
            why = _comes_back(old, row, recheck, today) if returns else ""
            if why:
                was = old.get("Why later") or old.get("Why archived") or "set aside"
                before = str(old.get("Your note", "")).strip()
                row["Your note"] = f"Back {today}: {why}. Was: {was} on {str(old.get('Moved on', ''))[:10]}." + (f" {before}" if before else "")
                if not recheck:
                    row["Other signals"] = "; ".join(x for x in [old.get("Other signals", ""), fresh] if x)
                (later if where == "Later" else archive).remove(old)
                del parked[key]
                kept.append(row)
                by_key[key] = row
                counts["back"] += 1
            elif recheck:
                old["Next check"] = add_days(today, RECHECK_DAYS)  # still nothing to use: look again in a month
        elif row["Bucket"] in REJECT_BUCKETS:
            archive.append({"Why archived": f"Judge: {row['Bucket']}", **{h: row[h] for h in NEW_HEADERS[1:]}, "Moved on": today})
            counts["judged out"] += 1
        elif key in by_key:
            existing = by_key[key]
            existing["Other signals"] = "; ".join(x for x in [existing.get("Other signals", ""), fresh] if x)
            if str(row.get("Signal date", "")) > str(existing.get("Signal date", "")):
                existing["Signal date"] = row["Signal date"]  # a fresh event moves the lead up the list
        elif row["Bucket"] in LEAD_BUCKETS and row["Product"] == "Not yet":
            # Nothing to integrate into yet. Set aside and read its website again in a month.
            parked_row = {"Why later": "No live product yet", "Next check": add_days(today, RECHECK_DAYS),
                          **{h: row[h] for h in NEW_HEADERS[1:]}, "Moved on": today}
            later.append(parked_row)
            parked[key] = ("Later", parked_row)
            counts["no product"] += 1
        else:
            kept.append(row)
            by_key[key] = row

    for row in kept + followups:
        note = row.get("Your note", "")
        decorate(row, attio_index, today)
        row["Your note"] = note
    for row in followups:
        sent = int(row.get("Messages sent") or 0)
        row["Next message"] = f"{min(sent + 1, MESSAGES)} of {MESSAGES}" if row.get("State") == "Active" and sent < MESSAGES else ""
        row["Due"] = _due_text(row, today)
    followups.sort(key=lambda r: (
        {"Active": 0, "Replied": 1, "Meeting booked": 2}.get(r.get("State"), 0), str(r.get("Next due", "")) or "9999", str(r.get("Company", "")),
    ))
    later.sort(key=lambda r: (str(r.get("Next check", "")), str(r.get("Company", ""))))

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
    return {"new_leads": kept, "followups": followups, "later": later, "archive": archive, "feedback": feedback, "counts": counts}


def later_due(later: list[dict], today: str) -> list[dict]:
    """Companies in Later whose website should be read again today."""
    return [r for r in later if r.get("Company") and str(r.get("Next check", ""))[:10] <= today[:10]]


def apply_list_actions(new_leads: list[dict], list_rows: list[dict], later: list[dict] | None = None) -> int:
    """Carry a mark made on the Today or B batch tab over to the same company on New leads.

    A company that has since been set aside in Later is taken back out of it when Will marks it,
    so a message he sent is never lost.
    """
    by_key = {r.get("Key", ""): r for r in new_leads if r.get("Key")}
    set_aside = {r.get("Key", ""): r for r in later or []}
    applied = 0
    for row in list_rows:
        key, marked = row.get("Key", ""), parse_action(row.get("Action"))[0] in ("sent", "later", "skip")
        lead = by_key.get(key)
        if lead is None and marked and key in set_aside:
            lead = {h: set_aside[key].get(h, "") for h in NEW_HEADERS}
            later.remove(set_aside.pop(key))
            new_leads.append(lead)
            by_key[key] = lead
        if lead is None:
            continue
        if str(row.get("Your note", "")).strip():
            lead["Your note"] = row["Your note"]  # a note typed on the list is kept even with no mark
        if marked:
            lead["Action"] = str(row["Action"]).strip()
            applied += 1
    return applied


def marked_on(today_rows: list[dict], today: str) -> str:
    """The day the Today tab was last written, read from its footer. Will's marks were made on that day."""
    for row in today_rows:
        found = re.match(r"Updated (\d{4}-\d{2}-\d{2})", str(row.get("Action", "")))
        if found:
            return min(found[1], today[:10])
    return today[:10]


def _workable(new_leads: list[dict]) -> list[dict]:
    return [
        r for r in new_leads
        if r.get("Bucket") in LEAD_BUCKETS and not str(r.get("Action", "")).strip() and group(r) == 0 and r.get("Product") != "Not yet"
    ]


def _best_first(rows: list[dict], today: str, funding_first: bool = False) -> list[dict]:
    def fresh(r: dict) -> tuple:
        age = _days_old(r, today)
        return (0, age) if age <= 14 else (1, 0)

    def rank(r: dict) -> tuple:
        rest = (_freedom(r), 0 if r.get("Bucket") == "Good" else 1)
        return (_funding_known(r), *fresh(r), *rest) if funding_first else (*fresh(r), _funding_known(r), *rest)

    return sorted(rows, key=rank)


def _one_per_company(rows: list[dict], taken: set[str] | None = None) -> list[dict]:
    """One company can sit on two rows under slightly different names; keep the better-ranked one."""
    seen, unique = set(taken or ()), []
    for r in rows:
        site = attio.host(r.get("Website", "")) or r.get("Key", "")
        if site in seen:
            continue
        seen.add(site)
        unique.append(r)
    return unique


def _as_list(rows: list[dict]) -> list[dict]:
    return [{**{h: r.get(h, "") for h in TODAY_HEADERS}, "Action": "", "#": number} for number, r in enumerate(rows, 1)]


def build_today(new_leads: list[dict], today: str) -> list[dict]:
    """The daily list: the 25 companies to reach out to today, all worked by hand.

    Priority A first: a fresh event (the last 14 days, newest first), then known funding, then the freer
    status. Only when the A's run out does a B appear, and only a B with known funding.
    """
    pool = _workable(new_leads)
    a = _best_first([r for r in pool if r.get("Priority") == "A"], today)
    b = _best_first([r for r in pool if r.get("Priority") == "B" and _funding_known(r) == 0], today)
    return _as_list(_one_per_company(a + b)[:TODAY_SIZE])


def build_b_batch(new_leads: list[dict], today: str, on_today: list[dict]) -> list[dict]:
    """The best B leads that are not on today's list, for a weekly automated run. Known funding first."""
    taken = {attio.host(r.get("Website", "")) or r.get("Key", "") for r in on_today}
    b = _best_first([r for r in _workable(new_leads) if r.get("Priority") == "B"], today, funding_first=True)
    return _as_list(_one_per_company(b, taken)[:BATCH_SIZE])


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
