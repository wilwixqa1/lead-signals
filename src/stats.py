"""The Stats tab: what each source has turned up, so weak sources can be dropped and strong ones fed.

One line per source. Feeds from the same outlet are counted together (the three Cointelegraph feeds
are one line) through the `group` setting in config/sources.yaml. A company surfaced by two sources
counts once for each, because each of them did find it.
"""
from __future__ import annotations

import collections
import csv
import datetime as dt

import pathlib

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "out"

HEADERS = [
    "Source", "Kind", "Status", "Companies found", "Priority A", "Priority B", "Priority C",
    "Of those, using a competitor", "Unsure", "Not a lead", "Existing customers",
    "Sent to outreach", "Skipped by Will", "Found in last 30 days", "A or B in last 30 days",
    "Last company found", "Items read since tracking began", "Runs", "Runs that failed",
    "Good leads: crypto", "Good leads: fintech",
]
MARKETS = ["Crypto", "Fintech", "Other"]
KINDS = {
    "rss": "News", "yc": "Accelerator", "directory": "Directory", "page_watch": "Accelerator page",
    "sec_form_d": "Funding filings", "defillama": "Funding list", "x_search": "X", "grok_x_search": "X", "claude_news_search": "News search",
}
LEADS = ("Good", "Good, uses a competitor")
NOT_A_LEAD = ("No use case", "Not a company", "Competitor")


def build(today: str, totals: dict, health: list[dict] | None = None, outreach: list[dict] | None = None,
          archive: list[dict] | None = None) -> list[list]:
    sources = yaml.safe_load((ROOT / "config" / "sources.yaml").read_text())["sources"]
    group_of = {s["name"]: s.get("group") or s["name"] for s in sources}
    group_of["Intake (added by hand)"] = "Added by hand (Intake tab)"
    status_now = {h["source"]: h["status"] for h in health or []}
    month_ago = (dt.date.fromisoformat(today) - dt.timedelta(days=30)).isoformat()

    rows = []
    all_file = OUT / "candidates_all.csv"
    if all_file.exists():
        with all_file.open(newline="") as f:
            rows = [r for r in csv.DictReader(f) if r.get("company")]

    line = collections.defaultdict(lambda: collections.Counter())
    by_market = collections.defaultdict(lambda: collections.Counter())
    last_found: dict[str, str] = {}
    for r in rows:
        g = group_of.get(r["source"], r["source"])
        c, recent = line[g], r["date_found"] >= month_ago
        c["found"] += 1
        c["recent"] += recent
        last_found[g] = max(last_found.get(g, ""), r["date_found"])
        market = r.get("market") if r.get("market") in MARKETS else "Not set"
        m = by_market[market]
        m["found"] += 1
        m["recent"] += recent
        if r["bucket"] in LEADS:
            m[r.get("priority") or "B"] += 1
            m["competitor"] += r["bucket"] == "Good, uses a competitor"
            m["recent_ab"] += recent and (r.get("priority") or "B") in ("A", "B")
            c["good_" + market] += 1
        elif r["bucket"] == "Unsure":
            m["unsure"] += 1
        elif r["bucket"] in NOT_A_LEAD:
            m["no"] += 1
        elif r["bucket"].startswith("Existing customer"):
            m["customer"] += 1
        if r["bucket"] in LEADS:
            c[r.get("priority") or "B"] += 1
            c["competitor"] += r["bucket"] == "Good, uses a competitor"
            c["recent_ab"] += recent and (r.get("priority") or "B") in ("A", "B")
        elif r["bucket"] == "Unsure":
            c["unsure"] += 1
        elif r["bucket"] in NOT_A_LEAD:
            c["no"] += 1
        elif r["bucket"].startswith("Existing customer"):
            c["customer"] += 1
    for r in outreach or []:
        line[group_of.get(r.get("Source", ""), r.get("Source", ""))]["sent"] += 1
    for r in archive or []:
        if str(r.get("Why archived", "")).startswith("Skipped"):
            line[group_of.get(r.get("Source", ""), r.get("Source", ""))]["skipped"] += 1

    table, seen = [], set()

    def add(group: str, kind: str, status: str, members: list[str]) -> None:
        c = line[group]
        t = [totals.get(m, {}) for m in members]
        table.append([
            group, kind, status, c["found"], c["A"], c["B"], c["C"], c["competitor"], c["unsure"], c["no"], c["customer"],
            c["sent"], c["skipped"], c["recent"], c["recent_ab"], last_found.get(group, ""),
            sum(x.get("items", 0) for x in t), max([x.get("runs", 0) for x in t] or [0]), sum(x.get("failed", 0) for x in t),
            c["good_Crypto"], c["good_Fintech"],
        ])
        seen.add(group)

    for s in sources:
        g = group_of[s["name"]]
        if g in seen:
            continue
        members = [x["name"] for x in sources if group_of[x["name"]] == g]
        states = [("Off" if x.get("enabled") is False else status_now.get(x["name"], "")) for x in sources if x["name"] in members]
        if all(st == "Off" for st in states):
            status = "Switched off"
        elif any(st == "FAILED" for st in states):
            failing = [m for m, st in zip(members, states) if st == "FAILED"]
            status = "Blocked" if len(failing) == len(members) else f"Partly blocked ({len(failing)} of {len(members)})"
        elif any(st == "SKIPPED" for st in states):
            status = "Waiting for a key"
        else:
            status = "OK" if any(states) else ""
        add(g, KINDS.get(s["type"], s["type"]), status, members)
    for g in sorted(set(line) - seen):  # sources no longer in the settings, and hand-added companies
        add(g, "", "", [])

    table.sort(key=lambda t: (-t[4], -t[5], -t[3], t[0]))
    total = ["ALL SOURCES", "", ""] + [sum(t[i] for t in table) for i in range(3, 15)] + [max([t[15] for t in table] or [""])]
    total += [sum(t[16] for t in table), max([t[17] for t in table] or [0]), sum(t[18] for t in table), sum(t[19] for t in table), sum(t[20] for t in table)]

    # Crypto versus fintech, under the same column headings. Each company row is counted once here.
    markets = []
    for name in MARKETS + ["Not set"]:
        m = by_market.get(name)
        if not m:
            continue
        markets.append([f"MARKET: {name}", "", "", m["found"], m["A"], m["B"], m["C"], m["competitor"], m["unsure"], m["no"], m["customer"],
                        "", "", m["recent"], m["recent_ab"], "", "", "", "", "", ""])
    note = [f"Updated {today}. The MARKET lines split every company into crypto and fintech: 'Companies found' is the total, "
            "and Priority A, B and C are the good leads. A company found by two sources is counted under both sources. "
            "'Items read' and 'Runs' count from 2026-12-07, when tracking began."]
    return [HEADERS, total] + markets + [[""]] + table + [[""], note]
