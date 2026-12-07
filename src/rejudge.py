"""Re-judge everything collected so far with the current rubric.

Use after config/rubric.md changes, so the whole list reflects the new rules.
Reads out/candidates_all.csv, runs the same two passes as the daily run
(quick pass, read websites, final pass) and rewrites that file in place.

Run with:  python -m src.rejudge        (or change rejudge-now.txt on GitHub)
If rejudge-now.txt starts with the word "headlines", only rows that came from a news headline
are judged again; if it starts with "x", only rows from the X sources. Every other row is left
exactly as it is.
"""
from __future__ import annotations

import collections
import csv
import sys

import yaml

from . import judge
from .collectors import now_utc
from .keys import company_key
from .run import COLUMNS, OUT, ROOT, load_filters


def main() -> int:
    all_file = OUT / "candidates_all.csv"
    with all_file.open(newline="") as f:
        rows = list(csv.DictReader(f))
    filters = load_filters()
    competitors = {company_key(c) for c in filters.get("competitors", [])}
    customers = {company_key(c) for c in filters.get("known_customers", [])}
    blocked = competitors | customers

    # Only some sources state a company's website (YC does). For the rest, a website saved by an
    # earlier run is this script's own finding and may be wrong, so it is found again from scratch.
    sources = yaml.safe_load((ROOT / "config" / "sources.yaml").read_text())["sources"]
    x_sources = {s["name"] for s in sources if s["type"] in ("x_search", "grok_x_search")}
    gives_website = {s["name"] for s in sources if s["type"] == "yc"} | x_sources

    before = collections.Counter(r["bucket"] for r in rows)
    trigger = ROOT / "rejudge-now.txt"
    scope = (trigger.read_text().split() or [""])[0].lower() if trigger.exists() else ""
    headlines_only, x_only = scope == "headlines", scope == "x"
    untouched = {id(r) for r in rows if (headlines_only and not r["headline"]) or (x_only and r["source"] not in x_sources)}
    for r in rows:
        if id(r) in untouched:
            continue
        if r["headline"]:
            # Start again from the headline, so the company behind it is looked up afresh.
            r["kind"], r["company"], r["what_it_does"], r["website"], r["provider_mentioned"] = "article", "", "", "", ""
        if r["source"] not in gives_website:
            r["website"] = ""
        # The source's own description was saved in what_it_does when the row was first written.
        r.setdefault("_summary", r["what_it_does"] if r["kind"] == "company" else "")
        r["bucket"], r["reason"] = "Unjudged", ""
    to_judge = [r for r in rows if id(r) not in untouched and not (r["kind"] == "company" and company_key(r["company"]) in blocked)]
    judged_ids = {id(r) for r in to_judge}
    for r in rows:
        if id(r) not in untouched and id(r) not in judged_ids:
            if company_key(r["company"]) in customers:
                r["bucket"], r["reason"] = "Existing customer or partner", "On the customer list."
            else:
                r["bucket"], r["reason"] = "Competitor", "On the competitor list."

    note = judge.assess(to_judge, ROOT / "config")
    known = {id(r) for r in rows}
    rows.extend(r for r in to_judge if id(r) not in known)  # a round-up article adds a row per company
    if headlines_only or x_only:
        note = ("Headlines only. " if headlines_only else "X sources only. ") + note
    after = collections.Counter(r["bucket"] for r in rows)

    with all_file.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    lines = [
        f"# Re-judge report, {now_utc():%Y-%m-%d %H:%M} UTC",
        "",
        f"{len(rows)} rows. {note}",
        "",
        "| Bucket | Before | After |",
        "| --- | --- | --- |",
    ]
    for bucket in sorted(set(before) | set(after)):
        lines.append(f"| {bucket} | {before.get(bucket, 0)} | {after.get(bucket, 0)} |")
    by_source = collections.Counter((r["source"], r["bucket"]) for r in rows)
    lines += ["", "| Source | Bucket | Rows |", "| --- | --- | --- |"]
    lines += [f"| {s} | {b} | {n} |" for (s, b), n in sorted(by_source.items())]
    (OUT / "rejudge_report.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines[:12]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
