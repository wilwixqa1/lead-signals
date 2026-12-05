"""Find a company's own website when the source does not give one.

Circle's directory, for example, has a page per member but no link to the member's site.
Claude looks the company up with a web search and returns the address. This costs a
search per company, so judge.py only calls it for companies that already look like leads.
"""
from __future__ import annotations

import json
import os
import re
from concurrent.futures import ThreadPoolExecutor

import requests

API_URL = "https://api.anthropic.com/v1/messages"
MODEL = os.environ.get("SITE_FINDER_MODEL", "claude-haiku-5-5")
BATCH = 4
WORKERS = 4

PROMPT = """Find the official website of each company below. Each line gives the company's name and what it does,
so you can tell it apart from other companies with a similar name.
Reply with JSON only: [{"n": 1, "website": "https://..."}, ...]
Give the home page address. Use an empty string when you cannot confirm which site is theirs.

"""


def _find_batch(api_key: str, batch: list[dict]) -> int:
    lines = [f"{i}. {c['company']}: {c.get('_summary') or c.get('what_it_does', '')}" for i, c in enumerate(batch, 1)]
    resp = requests.post(
        API_URL,
        headers={"x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json={
            "model": MODEL,
            "max_tokens": 800,
            "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": len(batch) + 1}],
            "messages": [{"role": "user", "content": PROMPT + "\n".join(lines)}],
        },
        timeout=180,
    )
    resp.raise_for_status()
    text = "".join(part.get("text", "") for part in resp.json().get("content", []) if part.get("type") == "text")
    match = re.search(r"\[.*\]", text, re.S)
    found = 0
    for a in json.loads(match.group(0)) if match else []:
        try:
            c = batch[int(a["n"]) - 1]
        except (KeyError, ValueError, IndexError, TypeError):
            continue
        site = str(a.get("website", "")).strip()
        if site.startswith("http"):
            c["website"] = site
            found += 1
    return found


def find_sites(candidates: list[dict]) -> str:
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not api_key or not candidates:
        return "no website lookups"
    batches = [candidates[i : i + BATCH] for i in range(0, len(candidates), BATCH)]
    found, failed = 0, 0
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for future in [pool.submit(_find_batch, api_key, b) for b in batches]:
            try:
                found += future.result()
            except Exception as exc:  # noqa: BLE001 - a failed lookup leaves the company without a site, nothing more
                failed += 1
                print(f"website lookup batch failed: {type(exc).__name__}: {exc}")
    return f"looked up websites for {len(candidates)} companies and found {found}" + (f" ({failed} lookups failed)" if failed else "")
