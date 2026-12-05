"""Re-judge everything collected so far with the current rubric.

Use after config/rubric.md changes, so the whole list reflects the new rules.
Reads out/candidates_all.csv, runs the same two passes as the daily run
(quick pass, read websites, final pass) and rewrites that file in place.

Run with:  python -m src.rejudge        (or change rejudge-now.txt on GitHub)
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
    blocked = {company_key(c) for c in filters.get("competitors", []) + filters.get("known_customers", [])}

    # Only some sources state a company's website (YC does). For the rest, a website saved by an
    # earlier run is this script's own finding and may be wrong, so it is found again from scratch.
    sources = yaml.safe_load((ROOT / "config" / "sources.yaml").read_text())["sources"]
    gives_website = {s["name"] for s in sources if s["type"] == "yc"}

    before = collections.Counter(r["bucket"] for r in rows)
    for r in rows:
        if r["source"] not in gives_website:
            r["website"] = ""
        # The source's own description was saved in what_it_does when the row was first written.
        r.setdefault("_summary", r["what_it_does"] if r["kind"] == "company" else "")
        r["bucket"], r["reason"] = "Unjudged", ""
    to_judge = [r for r in rows if not (r["kind"] == "company" and company_key(r["company"]) in blocked)]
    for r in rows:
        if r not in to_judge:
            r["bucket"], r["reason"] = "Has a provider or is a competitor", "On the competitor or customer list."

    note = judge.assess(to_judge, ROOT / "config")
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
