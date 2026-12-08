"""Re-file every company under the current rubric, using the notes already on file.

The cheap way to apply a rule change. rejudge.py reads every website again and searches the web
again, which costs tens of dollars once the list is large. This reads nothing new: for each row it
gives Claude what the company does and the notes written when its profile or website was read, and
asks for the bucket and stage under the rubric as it stands now.

Run with:  python -m src.refile            every company
           python -m src.refile missing    only good leads that have no priority yet
           python -m src.refile unsure     only the rows now filed as Unsure
           python -m src.refile market     only fill in Crypto / Fintech / Other where it is missing
           python -m src.refile facts      only fill in Product and On-chain today where missing, then apply the fintech rule
"""
from __future__ import annotations

import collections
import csv
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

from . import judge
from .keys import company_key
from .run import COLUMNS, OUT, ROOT, load_filters

BATCH = 15
HEADER = """You are sorting sales leads under a rubric that has just been rewritten. For each company you have
what it does, the signal that surfaced it, and notes an earlier reviewer wrote after reading its directory
profile or website under OLDER rules. Use those notes for facts (what the product does, a provider, size,
whether the site could be read). Ignore their conclusions: the rules they followed have been replaced.

Reply with a JSON array only, one object per company, in the same order:
{"n": <number>, "bucket": <one of %s>, "stage": "<Early, Growth, Large or Unknown>",
 "market": "<Crypto, Fintech or Other>",
 "priority": "<A, B or C for a good lead, else empty>", "funding": "<what the notes say about money raised, or 'not found'>",
 "provider": "<the wallet or custody provider it uses, 'in-house' if it built its own, or empty>",
 "reason": "<one or two plain sentences: the facts that decide it>"}

RUBRIC
%s
"""


MARKET_HEADER = """Say which market each company below belongs to. Reply with a JSON array only, one object per
company, in the same order: {"n": <number>, "market": "<Crypto, Fintech or Other>"}

%s
"""


FACTS_HEADER = """For each company below, answer two questions from the notes given. Reply with a JSON array only, one
object per company, in the same order: {"n": <number>, "product": "<Live, Not yet or Unknown>", "onchain": "<Yes, No or Unknown>"}

%s
"""


def fill_facts() -> int:
    """Give every company a Product and an On-chain today answer where it has none, from the notes on file."""
    all_file = OUT / "candidates_all.csv"
    with all_file.open(newline="") as f:
        rows = list(csv.DictReader(f))
    rubric = judge._rubric(ROOT / "config")
    definition = rubric[rubric.index("PRODUCT (a separate field"):rubric.index("FUNDING (a separate field)")]
    api_key = os.environ["ANTHROPIC_API_KEY"].strip()
    todo = [r for r in rows if r.get("company") and r.get("product") not in judge.PRODUCTS]

    def one(batch: list[dict]) -> int:
        lines = [
            f"{i}. {r['company']} ({r.get('market', '')}): {r['what_it_does'][:260]} | signal: {r['signal'][:160]} | notes: {r['reason'][:520]}"
            for i, r in enumerate(batch, 1)
        ]
        done = 0
        for a in judge._ask(api_key, FACTS_HEADER % definition + "\nCOMPANIES\n" + "\n".join(lines)):
            try:
                r = batch[int(a["n"]) - 1]
            except (KeyError, ValueError, IndexError, TypeError):
                continue
            if a.get("product") in judge.PRODUCTS and a.get("onchain") in judge.ONCHAIN:
                r["product"], r["onchain"], done = a["product"], a["onchain"], done + 1
        return done

    done = 0
    for size in (30, 10):
        left = [r for r in todo if r.get("product") not in judge.PRODUCTS]
        batches = [left[i : i + size] for i in range(0, len(left), size)]
        with ThreadPoolExecutor(max_workers=8) as pool:
            for future in [pool.submit(one, b) for b in batches]:
                try:
                    done += future.result()
                except Exception as exc:  # noqa: BLE001
                    print(f"batch failed: {type(exc).__name__}: {exc}")
    lowered = sum(judge.apply_fintech_rule(r) for r in rows)
    with all_file.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore", restval="")
        w.writeheader()
        w.writerows(rows)
    leads = [r for r in rows if r["bucket"] in judge.LEADS]
    print(f"{done} of {len(todo)} companies answered; {lowered} fintechs lowered to C.")
    print("  product (leads):", collections.Counter(r.get("product") or "none" for r in leads).most_common())
    print("  on-chain (leads):", collections.Counter((r.get("market"), r.get("onchain") or "none") for r in leads).most_common())
    return 0


def fill_market() -> int:
    """Give every company a market where it has none. Small answers, so large batches."""
    all_file = OUT / "candidates_all.csv"
    with all_file.open(newline="") as f:
        rows = list(csv.DictReader(f))
    rubric = judge._rubric(ROOT / "config")
    definition = rubric[rubric.index("MARKET (a separate field"):rubric.index("FUNDING (a separate field)")]
    api_key = os.environ["ANTHROPIC_API_KEY"].strip()
    todo = [r for r in rows if r.get("company") and r.get("market") not in judge.MARKETS]

    def one(batch: list[dict]) -> int:
        lines = [f"{i}. {r['company']}: {r['what_it_does'][:220]}" for i, r in enumerate(batch, 1)]
        done = 0
        for a in judge._ask(api_key, MARKET_HEADER % definition + "\nCOMPANIES\n" + "\n".join(lines)):
            try:
                r = batch[int(a["n"]) - 1]
            except (KeyError, ValueError, IndexError, TypeError):
                continue
            if a.get("market") in judge.MARKETS:
                r["market"], done = a["market"], done + 1
        return done

    done = 0
    for size in (60, 20):
        left = [r for r in todo if r.get("market") not in judge.MARKETS]
        batches = [left[i : i + size] for i in range(0, len(left), size)]
        with ThreadPoolExecutor(max_workers=8) as pool:
            for future in [pool.submit(one, b) for b in batches]:
                try:
                    done += future.result()
                except Exception as exc:  # noqa: BLE001
                    print(f"batch failed: {type(exc).__name__}: {exc}")
    with all_file.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore", restval="")
        w.writeheader()
        w.writerows(rows)
    print(f"{done} of {len(todo)} companies given a market:", collections.Counter(r.get("market") or "none" for r in rows if r.get("company")).most_common())
    return 0


def main(only_missing: bool = False, only_unsure: bool = False) -> int:
    all_file = OUT / "candidates_all.csv"
    with all_file.open(newline="") as f:
        rows = list(csv.DictReader(f))
    filters = load_filters()
    competitors = {company_key(c) for c in filters.get("competitors", [])}
    customers = {company_key(c) for c in filters.get("known_customers", [])}
    before = collections.Counter(r["bucket"] for r in rows)

    todo = []
    for r in rows:
        for field in ("stage", "market", "priority", "funding"):
            r[field] = r.get(field) or ""
        key = company_key(r["company"]) if r["company"] else ""
        if key and key in customers:
            r["bucket"], r["reason"] = "Existing customer or partner", "On the customer list."
        elif key and key in competitors:
            r["bucket"], r["reason"] = "Competitor", "On the competitor list."
        elif r["company"]:
            todo.append(r)
    if only_missing:
        todo = [r for r in todo if r["bucket"] in judge.LEADS and not r["priority"]]
    if only_unsure:
        todo = [r for r in todo if r["bucket"] in ("Unsure", "Unjudged")]

    header = HEADER % (json.dumps(judge.BUCKETS), judge._rubric(ROOT / "config"))
    api_key = os.environ["ANTHROPIC_API_KEY"].strip()

    def refile(batch: list[dict]) -> int:
        lines = [
            f"{i}. {r['company']}\n   what it does: {r['what_it_does'][:320]}\n   signal: {r['signal'][:160]} ({r['source']})"
            f"\n   provider noted: {r['provider_mentioned'] or 'none'}\n   earlier notes: {r['reason'][:650]}"
            for i, r in enumerate(batch, 1)
        ]
        done = 0
        for a in judge._ask(api_key, header + "\nCOMPANIES\n" + "\n".join(lines)):
            try:
                r = batch[int(a["n"]) - 1]
            except (KeyError, ValueError, IndexError, TypeError):
                continue
            if a.get("bucket") not in judge.BUCKETS:
                continue
            earlier = r["reason"].split(" | Earlier notes: ")[0]
            r["bucket"] = a["bucket"]
            r["stage"] = a["stage"] if a.get("stage") in judge.STAGES else "Unknown"
            r["priority"] = a["priority"] if a.get("priority") in judge.PRIORITIES and r["bucket"] in judge.LEADS else ""
            r["funding"] = str(a.get("funding") or "").strip() or "not found"
            if a.get("market") in judge.MARKETS:
                r["market"] = a["market"]
            r["provider_mentioned"] = str(a.get("provider") or "").strip() or r["provider_mentioned"]
            r["reason"] = str(a.get("reason") or "").strip() + (f" | Earlier notes: {earlier[:260]}" if earlier else "")
            r["_done"] = True
            done += 1
        return done

    done, failed = 0, 0
    # A long answer can be cut off, which loses the whole batch. Whatever is missed goes round
    # again in smaller batches.
    for size in (BATCH, 6, 3):
        for r in todo:
            r.pop("_done", None)
        batches = [todo[i : i + size] for i in range(0, len(todo), size)]
        with ThreadPoolExecutor(max_workers=8) as pool:
            for future in [pool.submit(refile, b) for b in batches]:
                try:
                    done += future.result()
                except Exception as exc:  # noqa: BLE001 - a failed batch keeps its old buckets
                    failed += 1
                    print(f"batch failed: {type(exc).__name__}: {exc}")
        todo = [r for r in todo if not r.get("_done")]
        if not todo:
            break

    with all_file.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore", restval="")
        w.writeheader()
        w.writerows(rows)
    after = collections.Counter(r["bucket"] for r in rows)
    print(f"{len(rows)} rows, {done} re-filed by Claude, {failed} batches failed")
    for bucket in sorted(set(before) | set(after), key=lambda b: -after.get(b, 0)):
        print(f"  {bucket:<32} before {before.get(bucket, 0):>5}   after {after.get(bucket, 0):>5}")
    print("  priority:", collections.Counter(r.get("priority", "") for r in rows if r["bucket"] in judge.LEADS).most_common())
    print("  stage:", collections.Counter(r.get("stage", "") for r in rows if r["bucket"] in judge.LEADS).most_common())
    return 0


if __name__ == "__main__":
    if "facts" in sys.argv[1:]:
        sys.exit(fill_facts())
    if "market" in sys.argv[1:]:
        sys.exit(fill_market())
    sys.exit(main(only_missing="missing" in sys.argv[1:], only_unsure="unsure" in sys.argv[1:]))
