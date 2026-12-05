"""Judge step: Claude reads each candidate against config/rubric.md and assigns a bucket.

Runs only when the ANTHROPIC_API_KEY secret is set. Without it every candidate
stays "Unjudged" and the run still completes. A failure here never stops the run.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
from concurrent.futures import ThreadPoolExecutor

import requests

API_URL = "https://api.anthropic.com/v1/messages"
MODEL = os.environ.get("JUDGE_MODEL", "claude-sonnet-5-5")
BATCH = 20
WORKERS = 4
BUCKETS = ["Good", "Unsure", "No use case", "Has a provider or is a competitor"]

INSTRUCTIONS = """You are screening sales leads. Apply the rubric below to each numbered candidate.
Candidates are either a company (name, description, signal) or a news headline that may name a company.

Reply with a JSON array only, one object per candidate, in the same order:
{"n": <number>, "bucket": <one of %s>, "company": "<the company that is the lead, or empty if the headline names none>",
 "what_it_does": "<one plain sentence>", "provider": "<wallet or custody provider named, or empty>", "reason": "<one sentence>"}

Use only what the candidate text says. If it is not enough to decide, the bucket is "Unsure".

RUBRIC
%s
"""


def enabled() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())


def _ask(api_key: str, prompt: str) -> list[dict]:
    resp = requests.post(
        API_URL,
        headers={"x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json={"model": MODEL, "max_tokens": 4000, "messages": [{"role": "user", "content": prompt}]},
        timeout=120,
    )
    resp.raise_for_status()
    text = "".join(part.get("text", "") for part in resp.json().get("content", []))
    match = re.search(r"\[.*\]", text, re.S)
    return json.loads(match.group(0)) if match else []


def judge_candidates(candidates: list[dict], config_dir: pathlib.Path) -> str:
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        return "skipped (no Claude API key set yet), all candidates left as Unjudged"
    if not candidates:
        return "nothing to judge"
    rubric = (config_dir / "rubric.md").read_text()
    feedback_file = config_dir / "rubric_feedback.md"
    if feedback_file.exists() and feedback_file.read_text().strip():
        # Will's own Skip reasons from the sheet: the most direct evidence of what he does not want.
        rubric += "\n\nLeads Will rejected, with his reasons. Treat similar companies the same way:\n" + feedback_file.read_text()[-6000:]
    header = INSTRUCTIONS % (json.dumps(BUCKETS), rubric)
    batches = [candidates[i : i + BATCH] for i in range(0, len(candidates), BATCH)]

    def judge_batch(batch: list[dict]) -> int:
        lines = []
        for i, c in enumerate(batch, 1):
            if c["kind"] == "company":
                lines.append(f"{i}. COMPANY: {c['company']} | {c.get('_summary', '')} | signal: {c['signal']} | source: {c['source']}")
            else:
                lines.append(f"{i}. HEADLINE: {c['headline']} | {c.get('_summary', '')} | source: {c['source']}")
        answers = _ask(api_key, header + "\nCANDIDATES\n" + "\n".join(lines))
        done = 0
        for a in answers:
            try:
                c = batch[int(a["n"]) - 1]
            except (KeyError, ValueError, IndexError, TypeError):
                continue
            if a.get("bucket") in BUCKETS:
                c["bucket"] = a["bucket"]
            c["company"] = c["company"] or str(a.get("company", ""))
            c["what_it_does"] = str(a.get("what_it_does", "")) or c["what_it_does"]
            c["provider_mentioned"] = c["provider_mentioned"] or str(a.get("provider", ""))
            c["reason"] = str(a.get("reason", ""))
            done += 1
        return done

    judged, failed_batches = 0, 0
    # A few batches at a time: a first-day backfill can be over a thousand candidates.
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for future in [pool.submit(judge_batch, b) for b in batches]:
            try:
                judged += future.result()
            except Exception as exc:  # noqa: BLE001 - judging is optional; keep the run alive
                failed_batches += 1
                print(f"judge batch failed: {type(exc).__name__}: {exc}")
    note = f"{judged} of {len(candidates)} judged by {MODEL}"
    if failed_batches:
        note += f", {failed_batches} batches failed"
    return note
