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


# ------------------------------------------------------------------ provider check
# Sonnet, not Haiku: in a six-company test Haiku missed a provider that a published case study names.
PROVIDER_MODEL = os.environ.get("PROVIDER_CHECK_MODEL", "claude-sonnet-5-5")

PROVIDER_PROMPT = """For each company below, find out which wallet, key-management or custody infrastructure provider
it uses, if any. Examples of providers: Privy, Turnkey, Fireblocks, Dynamic, Magic, Web3Auth, Para, Crossmint,
Coinbase developer wallets (CDP), Circle Programmable Wallets, BitGo, Fordefi, Dfns, Utila, Openfort, thirdweb,
Alchemy smart wallets, Safe.

Search for the company together with those names. Good evidence is the provider's own customer story or
case study, the company's help centre or docs, or a launch article that names the provider.
Report only what a source states. Do not guess from the product's features.

Reply with JSON only, one object per company:
[{"n": 1, "provider": "<provider name, or empty if no source names one>", "evidence": "<who says it, in one short sentence>", "url": "<the source>"}]

"""


def _provider_batch(api_key: str, batch: list[dict]) -> int:
    lines = [f"{i}. {c['company']} ({c.get('website', '')}): {c.get('what_it_does', '')}" for i, c in enumerate(batch, 1)]
    resp = requests.post(
        API_URL,
        headers={"x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json={
            "model": PROVIDER_MODEL,
            "max_tokens": 1200,
            "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": 2 * len(batch)}],
            "messages": [{"role": "user", "content": PROVIDER_PROMPT + "\n".join(lines)}],
        },
        timeout=240,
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
        c["_provider_checked"] = True
        provider = str(a.get("provider", "")).strip()
        if provider:
            c["_provider_found"] = provider
            c["_provider_evidence"] = f"{str(a.get('evidence', '')).strip()} ({str(a.get('url', '')).strip()})"
            found += 1
    return found


def check_providers(candidates: list[dict]) -> str:
    """Search the web for a named wallet provider for each finalist. The site's code alone misses
    most of them: a mobile app's provider never shows up on its marketing page."""
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not api_key or not candidates:
        return "no provider checks"
    batches = [candidates[i : i + 3] for i in range(0, len(candidates), 3)]
    found, failed = 0, 0
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for future in [pool.submit(_provider_batch, api_key, b) for b in batches]:
            try:
                found += future.result()
            except Exception as exc:  # noqa: BLE001 - an unchecked lead is flagged as unchecked, not lost
                failed += 1
                print(f"provider check batch failed: {type(exc).__name__}: {exc}")
    checked = sum(bool(c.get("_provider_checked")) for c in candidates)
    return f"searched the web for a wallet provider for {checked} of {len(candidates)} finalists and found one for {found}" + (
        f" ({failed} checks failed)" if failed else ""
    )
