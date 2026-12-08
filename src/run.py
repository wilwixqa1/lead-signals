"""Daily run: collect -> drop what was seen before -> filter -> (judge) -> write results.

Run with:  python -m src.run            (from the repository root)
Options:   --only "Source name"          run a single source
           --dry-run                     do not save the seen list or results
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import os
import pathlib
import re
import sys
import traceback

import yaml

from . import judge, sheets
from .collectors import COLLECTORS, PAGE_SAMPLES, FetchError, now_utc
from .xsearch import NotConfigured
from .keys import company_key, url_key

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / "data" / "seen.json"
OUT = ROOT / "out"

COLUMNS = [
    "date_found", "bucket", "company", "what_it_does", "source", "signal", "signal_date",
    "link", "website", "provider_mentioned", "stage", "market", "priority", "funding", "product", "onchain", "reason", "headline", "kind", "backfill", "repeat_signal",
]

# How far back each source type looks the first time it runs (days).
FIRST_RUN_DAYS = {"rss": 3, "defillama": 30, "sec_form_d": 5, "yc": 365, "directory": 0, "page_watch": 0,
                  "x_search": 7, "grok_x_search": 7, "claude_news_search": 7}
COHORT_WORDS = ["cohort", "batch", "accelerator", "demo day", "announcing", "welcomes", "startups", "selected", "winners"]


# ------------------------------------------------------------------------- state
def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"last_run": None, "articles": {}, "companies": {}, "sources": {}}


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=1, sort_keys=True))


# ----------------------------------------------------------------------- filters
def has_word(text: str, words: list[str]) -> str:
    """Return the first listed word found in text, else ''. Longer words match as word starts."""
    low = text.lower()
    for w in words:
        w = w.lower()
        if not w:
            continue
        if len(w) <= 4:  # short words must stand alone, or "rwa" would match "Rwanda"
            if re.search(rf"\b{re.escape(w)}\b", low):
                return w
        elif re.search(rf"\b{re.escape(w)}", low):
            return w
    return ""


def triage_article(item: dict, src: dict, filters: dict) -> tuple[bool, str]:
    text = f"{item['title']} {item['summary']}"
    if src.get("cohort_source"):
        hit = has_word(item["title"], COHORT_WORDS)
        return (bool(hit), f"cohort announcement ({hit})" if hit else "not a cohort announcement")
    topic = has_word(text, filters.get("topic_words", []))
    event = has_word(text, filters.get("event_words", []))
    if topic and event:
        return True, f"matched '{topic}' + '{event}'"
    return False, "no topic word" if not topic else "no event word"


def triage_company(item: dict, filters: dict) -> tuple[bool, str]:
    key = company_key(item["title"])
    if not key:
        return False, "no company name"
    if key in {company_key(c) for c in filters.get("competitors", [])}:
        return False, "competitor or wallet provider"
    if key in {company_key(c) for c in filters.get("known_customers", [])}:
        return False, "existing customer"
    return True, ""


def read_intake_files(state: dict, today: str) -> list[dict]:
    """Read CSV files in the intake folder that are new or have changed. One health row per file.

    Two kinds of file, told apart by the header:
      a list of companies   company, website, linkedin, note, source
      a list of alerts      company, alert, date, link, source   (something that happened at a company)
    A company from a list is judged like any other. An alert about a company already on file is attached
    to that company as a fresh signal, without judging it again; an alert about an unknown company makes
    it a new candidate.
    """
    done = state.setdefault("intake_files", {})
    seen_alerts = state.setdefault("alerts_seen", {})
    known = _latest_rows()
    results = []
    for path in sorted((ROOT / "intake").glob("*.csv")):
        raw = path.read_bytes()
        mark = hashlib.sha256(raw).hexdigest()
        if done.get(path.name) == mark:
            continue
        row = {"source": f"Intake file: {path.name}", "priority": "", "status": "OK", "fetched": 0, "new": 0, "kept": 0,
               "note": "", "items": [], "signals": []}
        try:
            for line in csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))):
                line = {(k or "").strip().lower(): (v or "").strip() for k, v in line.items()}
                company = line.get("company") or line.get("name") or ""
                if not company:
                    continue
                website = line.get("website", "")
                if website and not website.startswith("http"):
                    website = "https://" + website
                alert = line.get("alert") or line.get("event") or ""
                if alert:
                    source = line.get("source") or "Sales Navigator alerts"
                    when = line.get("date", "")[:10]
                    when = when if re.fullmatch(r"\d{4}-\d{2}-\d{2}", when) else today
                    link = line.get("link") or line.get("linkedin") or ""
                    stamp = hashlib.sha256(f"{company_key(company)}|{alert.lower()}|{when}".encode()).hexdigest()[:16]
                    if stamp in seen_alerts:
                        continue
                    seen_alerts[stamp] = today
                    row["fetched"] += 1
                    before = known.get(company_key(company))
                    if before:  # already judged: carry its standing, add the new event
                        row["signals"].append({
                            **{c: before.get(c, "") for c in COLUMNS},
                            "date_found": today, "source": source, "signal": alert[:220], "signal_date": when,
                            "link": link or before.get("link", ""), "headline": "", "backfill": "",
                            "repeat_signal": f"yes: also {before.get('source', '')} ({before.get('signal', '')})",
                        })
                    else:
                        row["items"].append({
                            "kind": "company", "source": source, "title": company, "summary": alert[:400],
                            "url": link or website, "date": when, "signal": alert[:220], "website": website,
                        })
                    continue
                source = line.get("source") or "Sales Navigator"
                note = line.get("note", "")
                row["fetched"] += 1
                row["items"].append({
                    "kind": "company", "source": source, "title": company, "summary": note[:400],
                    "url": line.get("linkedin") or website, "date": "",
                    "signal": f"{source} list" + (f": {note}" if note else ""), "website": website,
                })
            done[path.name] = mark
            if row["signals"]:
                row["note"] = f"{len(row['signals'])} alerts attached to companies already on file"
        except Exception as exc:  # noqa: BLE001 - a badly formed file must not stop the run
            row["status"], row["note"], row["items"], row["signals"] = "FAILED", f"could not read the file: {type(exc).__name__}: {exc}", [], []
        results.append(row)
    return results


def _latest_rows() -> dict[str, dict]:
    """The most recent row on file for each company, by company key."""
    all_file = OUT / "candidates_all.csv"
    if not all_file.exists():
        return {}
    with all_file.open(newline="") as f:
        return {company_key(r["company"]): r for r in csv.DictReader(f) if r.get("company")}


def file_headline_companies(candidates: list[dict], state: dict, filters: dict, today: str) -> None:
    """Give companies found through a headline the same treatment as companies from any other source.

    The judge step turns a headline into the company behind it. Here that company is checked against
    the competitor and customer lists, entered in the seen list (so a later source naming it shows up
    as a second signal), and two headlines about the same company are merged into one row.
    """
    competitors = {company_key(c) for c in filters.get("competitors", [])}
    customers = {company_key(c) for c in filters.get("known_customers", [])}
    first_row: dict[str, dict] = {}
    for c in [c for c in candidates if c.get("_from_headline")]:
        key = company_key(c["company"])
        if not key:
            continue
        mine = f"{c['source']} ({c['headline']})"
        if key in first_row:  # a second headline about the same company in this run
            first = first_row[key]
            first["repeat_signal"] = (first["repeat_signal"] + "; " if first["repeat_signal"] else "yes: also ") + mine
            candidates.remove(c)
            continue
        first_row[key] = c
        if key in competitors:
            c["bucket"], c["reason"] = "Competitor", "On the competitor list."
        elif key in customers:
            c["bucket"], c["reason"] = "Existing customer or partner", "On the customer list."
        signal = {"source": c["source"], "signal": c["signal"], "date": c["signal_date"] or today, "url": c["link"]}
        known = state["companies"].get(key)
        if known:
            earlier = [s for s in known["signals"] if s["url"] != c["link"]]
            if earlier:
                c["repeat_signal"] = "yes: also " + "; ".join(f"{s['source']} ({s['signal']})" for s in earlier)
            if not any(s["url"] == c["link"] for s in known["signals"]):
                known["signals"].append(signal)
        else:
            state["companies"][key] = {"name": c["company"], "first_seen": today, "signals": [signal]}


def load_filters() -> dict:
    filters = yaml.safe_load((ROOT / "config" / "filters.yaml").read_text())
    # Customer names can also come from a secret, so they need not sit in a public file.
    filters["known_customers"] = (filters.get("known_customers") or []) + [
        n.strip() for n in os.environ.get("KNOWN_CUSTOMERS", "").split(",") if n.strip()
    ]
    return filters


# --------------------------------------------------------------------------- run
def run(only: str | None, dry_run: bool) -> int:
    sources = yaml.safe_load((ROOT / "config" / "sources.yaml").read_text())["sources"]
    filters = load_filters()
    state = load_state()
    now = now_utc()
    today = now.strftime("%Y-%m-%d")
    last_run = dt.datetime.fromisoformat(state["last_run"]) if state.get("last_run") else None

    name_words = [w.lower() for w in filters.get("name_words", [])]
    # With a Claude key, Claude reads every new headline. Without one, the word lists decide.
    claude_reads_headlines = judge.enabled()
    candidates: list[dict] = []
    dropped: list[dict] = []
    health: list[dict] = []
    samples: dict[str, str] = {}
    signal_rows: list[dict] = []  # events on companies already judged: listed, not judged again
    on_file = _latest_rows()

    def add_company(item: dict, source_name: str, backfill: bool, quiet: bool = False) -> str:
        """File one company. Returns "kept", "dropped", "repeat" (same source, seen before) or "held".

        A quiet source (the SEC list) gives a name and an amount but not what the company does.
        Its companies are remembered, and only listed when the name itself looks relevant or
        another source has already surfaced the same company. If another source names the
        company later, the filing shows up then as a second signal.
        """
        key = company_key(item["title"])
        keep, why = triage_company(item, filters)
        if not keep:
            dropped.append({"source": source_name, "title": item["title"], "why": why, "link": item["url"]})
            return "dropped"
        known = state["companies"].get(key)
        signal = {"source": source_name, "signal": item["signal"], "date": item["date"] or today, "url": item["url"]}
        if known:
            mine = [s for s in known["signals"] if s["source"] == source_name]
            if mine:
                # The same source naming the company again is a repeat, unless it reports something that
                # happened later (a new post, a new round). That is a fresh event on a company already
                # judged: it is listed with its standing, so the sheet can move it up, flag it in
                # Follow-ups, or bring it back from Later or Archive.
                when, before = str(item["date"] or "")[:10], on_file.get(key)
                newest = max(str(s.get("date", ""))[:10] for s in mine)
                if not when or when <= newest or not before or any(s["signal"] == item["signal"] for s in mine):
                    return "repeat"
                known["signals"].append(signal)
                signal_rows.append({
                    **{c: before.get(c, "") for c in COLUMNS},
                    "date_found": today, "source": source_name, "signal": item["signal"], "signal_date": when,
                    "link": item["url"] or before.get("link", ""), "headline": "", "backfill": "",
                    "repeat_signal": f"yes: also {before.get('source', '')} ({before.get('signal', '')})",
                })
                return "repeat"
            known["signals"].append(signal)
            listed_before = any(not s.get("held") for s in known["signals"][:-1])
            repeat = "yes: also " + "; ".join(f"{s['source']} ({s['signal']})" for s in known["signals"][:-1])
            if quiet and not listed_before and not any(w in key for w in name_words):
                signal["held"] = True
                return "held"
        else:
            state["companies"][key] = {"name": item["title"], "first_seen": today, "signals": [signal]}
            repeat = ""
            if quiet and not any(w in key for w in name_words):
                signal["held"] = True
                return "held"
        candidates.append(
            {
                "date_found": today, "bucket": "Unjudged", "company": item["title"],
                "what_it_does": item["summary"], "source": source_name, "signal": item["signal"],
                "signal_date": item["date"], "link": item["url"], "website": item["website"],
                "provider_mentioned": "", "reason": "", "headline": "", "kind": "company",
                "backfill": "yes" if backfill else "", "repeat_signal": repeat,
                "_summary": item["summary"],
            }
        )
        return "kept"

    for src in sources:
        if src.get("enabled") is False or (only and src["name"] != only):
            continue
        name, stype = src["name"], src["type"]
        first_time = name not in state["sources"]
        if first_time or last_run is None:
            since = now - dt.timedelta(days=FIRST_RUN_DAYS.get(stype, 3))
        else:
            since = last_run - dt.timedelta(hours=6)  # small overlap so nothing falls in a gap
        row = {"source": name, "priority": src.get("priority", ""), "status": "OK", "fetched": 0, "new": 0, "kept": 0, "note": ""}
        tally = state.setdefault("source_totals", {}).setdefault(name, {"since": today, "runs": 0, "failed": 0, "items": 0})
        tally["runs"] += 1
        try:
            items, note = COLLECTORS[stype](src, since, filters)
            row["fetched"], row["note"] = len(items), note
        except FetchError as exc:
            tally["failed"] += 1
            row["status"], row["note"] = "FAILED", str(exc)
            if exc.sample:
                samples[name] = exc.sample
            health.append(row)
            continue
        except NotConfigured as exc:  # not counted as a first run, so the look-back is kept for later
            tally["runs"] -= 1
            row["status"], row["note"] = "SKIPPED", str(exc)
            health.append(row)
            continue
        except Exception as exc:  # one broken source must never stop the others
            tally["failed"] += 1
            row["status"], row["note"] = "FAILED", f"{type(exc).__name__}: {exc}"
            samples[name] = traceback.format_exc()[-1500:]
            health.append(row)
            continue

        # A page being watched for the first time only sets the baseline: every
        # link on it is old news, so nothing is reported until something new appears.
        baseline_only = first_time and stype == "page_watch"
        held = 0
        backfill = first_time and stype in ("directory", "yc")

        for item in items:
            if item["kind"] == "article":
                key = url_key(item["url"])
                if not key or key in state["articles"]:
                    continue
                state["articles"][key] = today
                row["new"] += 1
                if baseline_only:
                    continue
                keep, why = triage_article(item, src, filters)
                if claude_reads_headlines and not src.get("cohort_source"):
                    keep, why = True, ""
                if not keep:
                    dropped.append({"source": name, "title": item["title"], "why": why, "link": item["url"]})
                    continue
                mention = has_word(item["title"], filters.get("competitor_mentions", []))
                candidates.append(
                    {
                        "date_found": today, "bucket": "Unjudged", "company": "", "what_it_does": "",
                        "source": name, "signal": item["signal"] or why, "signal_date": item["date"],
                        "link": item["url"], "website": "", "provider_mentioned": mention, "reason": "",
                        "headline": item["title"], "kind": "article", "backfill": "", "repeat_signal": "",
                        "_summary": item["summary"],
                    }
                )
                row["kept"] += 1
            else:
                outcome = add_company(item, name, backfill, quiet=bool(src.get("quiet")))
                row["new"] += outcome in ("kept", "held")
                row["kept"] += outcome == "kept"
                held += outcome == "held"
        if held:
            row["note"] += f"; {held} remembered as quiet signals, not listed"
        if baseline_only:
            row["note"] += "; first visit, baseline recorded"
        elif row["fetched"] and not row["new"]:
            row["status"] = "OK (nothing new)"
        tally["items"] += row["new"]
        state["sources"][name] = {"last_ok": today}
        health.append(row)

    # Lists dropped into the intake folder (Sales Navigator, Clay, anything) are judged like any other source.
    for file_row in read_intake_files(state, today):
        outcomes = [add_company(item, item["source"], False) for item in file_row.pop("items")]
        attached = file_row.pop("signals")
        signal_rows.extend(attached)
        file_row["new"] = sum(o in ("kept", "held") for o in outcomes) + len(attached)
        file_row["kept"] = sum(o == "kept" for o in outcomes) + len(attached)
        health.append(file_row)

    # Companies Will added by hand in the sheet's Intake tab are judged like any other.
    sheet, sheet_note = None, "skipped (no Google Sheet connected yet), results are in the out folder only"
    if not only:
        try:
            sheet = sheets.connect()
            if sheet and not dry_run:
                intake = sheet.read_intake(today)
                kept = sum(add_company(item, item["source"], False) == "kept" for item in intake)
                if intake:
                    health.append({"source": "Intake tab", "priority": "", "status": "OK", "fetched": len(intake), "new": len(intake), "kept": kept, "note": ""})
                # Companies set aside in Later are read again once a month, to see whether they now have a product.
                due = sheet.later_due(today)
                for r in due:
                    candidates.append({
                        "date_found": today, "bucket": "Unjudged", "company": r.get("Company", ""), "what_it_does": r.get("What it does", ""),
                        "source": r.get("Source", ""), "signal": "Checked again after a month in Later", "signal_date": "",
                        "link": r.get("Link", ""), "website": r.get("Website", ""), "provider_mentioned": r.get("Provider named", ""),
                        "reason": "", "headline": "", "kind": "company", "backfill": "", "repeat_signal": "",
                        "_summary": r.get("What it does", ""), "_recheck": True,
                    })
                if due:
                    health.append({"source": "Later tab (monthly check)", "priority": "", "status": "OK", "fetched": len(due), "new": len(due), "kept": len(due), "note": ""})
        except Exception as exc:  # the sheet is a display; a problem there must not lose the run
            sheet, sheet_note = None, f"FAILED to open the sheet: {type(exc).__name__}: {exc}"

    judged_note = judge.assess(candidates, ROOT / "config")
    file_headline_companies(candidates, state, filters, today)
    candidates.extend(signal_rows)
    # A headline the judge found irrelevant is noise, not a rejected lead: it goes to the
    # dropped list for auditing and never reaches the sheet. Rejected companies do reach the Archive tab.
    noise = [c for c in candidates if c["kind"] == "article" and c["bucket"] in ("No use case", "Not a company")]
    for c in noise:
        dropped.append({"source": c["source"], "title": c["headline"], "why": "judge: " + c["reason"], "link": c["link"]})
    candidates[:] = [c for c in candidates if c not in noise]

    if not dry_run:
        state["last_run"] = now.isoformat(timespec="seconds")
        save_state(state)
        if sheet:
            try:
                sheet_note, feedback = sheet.sync(candidates, today)
                if feedback:
                    with (ROOT / "config" / "rubric_feedback.md").open("a") as f:
                        f.write("\n".join(feedback) + "\n")
            except Exception as exc:
                sheet_note = f"FAILED to update the sheet: {type(exc).__name__}: {exc}"
        write_outputs(candidates, dropped, health, samples, today, f"{judged_note}\nSheet: {sheet_note}")
        (OUT / "source_status.json").write_text(json.dumps({h["source"]: h["status"] for h in health}, indent=1, sort_keys=True))
        if sheet:
            try:
                sheet.write_stats(today, state.get("source_totals", {}), health)
            except Exception as exc:  # the Stats tab is a report; never lose a run over it
                print(f"could not write the Stats tab: {type(exc).__name__}: {exc}")
    print_summary(candidates, health, f"{judged_note}. Sheet: {sheet_note}")
    return 0


# ----------------------------------------------------------------------- outputs
def write_outputs(candidates, dropped, health, samples, today, judged_note) -> None:
    OUT.mkdir(exist_ok=True)
    rows = [{c: r.get(c, "") for c in COLUMNS} for r in candidates]

    with (OUT / "candidates_latest.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)

    all_file = OUT / "candidates_all.csv"
    is_new = not all_file.exists()
    with all_file.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        if is_new:
            w.writeheader()
        w.writerows(rows)

    with (OUT / "dropped_latest.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["source", "title", "why", "link"])
        w.writeheader()
        w.writerows(dropped)

    ok = sum(1 for h in health if h["status"].startswith("OK"))
    lines = [
        f"# Source health, {today}",
        "",
        f"{ok} of {len(health)} sources answered. {len(candidates)} candidates kept, {len(dropped)} dropped as not relevant (by Claude when a key is set, otherwise by the word lists).",
        *("Judging: " + judged_note).split("\n"),
        "",
        "| Source | Priority | Status | Fetched | New | Kept | Note |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for h in sorted(health, key=lambda h: (h["status"].startswith("OK"), h["priority"], h["source"])):
        note = str(h["note"]).replace("|", "/")
        lines.append(f"| {h['source']} | {h['priority']} | {h['status']} | {h['fetched']} | {h['new']} | {h['kept']} | {note} |")
    (OUT / "health.md").write_text("\n".join(lines) + "\n")

    sample_dir = OUT / "samples"
    sample_dir.mkdir(exist_ok=True)
    for old in sample_dir.glob("*.txt"):
        old.unlink()
    for name, text in samples.items():
        (sample_dir / (re.sub(r"[^A-Za-z0-9]+", "_", name) + ".txt")).write_text(text)
    for old in sample_dir.glob("page_*.html"):
        old.unlink()
    for name, text in PAGE_SAMPLES.items():
        (sample_dir / ("page_" + re.sub(r"[^A-Za-z0-9]+", "_", name) + ".html")).write_text(text)


def print_summary(candidates, health, judged_note) -> None:
    print(f"\n{'Source':<34}{'Status':<20}{'Fetched':>8}{'New':>6}{'Kept':>6}  Note")
    for h in health:
        print(f"{h['source'][:33]:<34}{h['status'][:19]:<20}{h['fetched']:>8}{h['new']:>6}{h['kept']:>6}  {str(h['note'])[:90]}")
    failed = [h["source"] for h in health if h["status"] == "FAILED"]
    print(f"\n{len(candidates)} candidates. Judging: {judged_note}")
    if failed:
        print("FAILED: " + ", ".join(failed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--only")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    sys.exit(run(args.only, args.dry_run))
