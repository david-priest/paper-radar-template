#!/usr/bin/env python3
"""Rank unranked items by relevance to YOUR research profile using headless Claude Code.

Selects items with no ai_score, batches them, and asks `claude -p` to return strict
JSON [{id, score, topic, why}]. Writes results back to the DB. Fail-safe: a failed
batch is bisected so one weird item never sinks the rest; a single unscorable item is
marked and skipped. Uses your Claude Code subscription — no API key, no per-item cost."""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone

import _config

DB_PATH = _config.DB_PATH
PROFILE_PATH = _config.PROFILE_PATH
MODEL = os.environ.get("RSS_RANK_MODEL", "sonnet")
BATCH = int(os.environ.get("RSS_RANK_BATCH", "60"))
MAX_ITEMS = int(os.environ.get("RSS_RANK_MAX", "400"))  # cap per run (backlog guard)
ABSTRACT_CHARS = 600
BUDGET = os.environ.get("RSS_RANK_BUDGET", "2.00")

# Field-AGNOSTIC rubric: the model learns what matters entirely from the profile below,
# so this template works for any discipline. Keep your specifics in profile.md.
RUBRIC = """You are a research librarian for the scientist whose interests are described
in the PROFILE below. Score each item 0-100 for how relevant it is to THAT person.
Be discriminating: most items in a general journal/preprint feed are NOT relevant to
this specific person.

Scoring guide:
  90-100 : squarely within their stated core interests. A must-read for them.
  70-89  : clearly relevant adjacent work, or a method/tool they could directly use.
  40-69  : tangentially relevant (same broad field, loosely related topics).
  0-39   : off-topic for this person (different field, unrelated disease/organism,
           pure news, items far outside the profile).

Judge ONLY by the profile, not by general prestige or how interesting the paper is in
the abstract. If the profile says to down-weight or exclude something, honour that.

Return ONLY a JSON array, no prose, no markdown fences. One object per input item:
[{"id": <int>, "score": <int 0-100>, "topic": "<2-4 word tag>", "why": "<one sentence, <=20 words>"}]
Every input id must appear exactly once."""

# Fallback only if profile.md is missing — real config belongs in profile.md.
DEFAULT_PROFILE = """# Research interest profile

(This is a placeholder. Edit profile.md in the repo root to describe, in plain prose,
the papers you want surfaced and the ones to ignore — your field, key topics, methods,
organisms, and explicit exclusions. The ranker reads it on every run.)
"""


def log(msg):
    print(f"[rank] {msg}", flush=True)


def load_profile():
    if os.path.exists(PROFILE_PATH):
        text = open(PROFILE_PATH, encoding="utf-8").read().strip()
        if text:
            return text
    log("WARNING: profile.md missing or empty — using a generic placeholder. "
        "Edit profile.md to get useful picks.")
    return DEFAULT_PROFILE


def resolve_claude():
    """Find the Claude Code CLI cross-platform (claude / claude.cmd on PATH)."""
    exe = shutil.which("claude")
    if not exe:
        sys.exit(
            "Could not find the 'claude' command on your PATH.\n"
            "Paper Radar ranks papers with your Claude Code subscription, so Claude Code "
            "must be installed and logged in.\n"
            "Install it from https://claude.com/claude-code , run `claude` once to log in, "
            "then re-run this.")
    return exe


def select_items(con):
    return con.execute("""
        SELECT id, title, authors, source_feed, summary
        FROM items WHERE ai_score IS NULL
        ORDER BY COALESCE(published, first_seen) DESC
        LIMIT ?""", (MAX_ITEMS,)).fetchall()


def build_prompt(profile, batch):
    items = [{
        "id": r[0],
        "title": r[1],
        "authors": (r[2] or "")[:120],
        "journal": r[3],
        "abstract": (r[4] or "")[:ABSTRACT_CHARS],
    } for r in batch]
    return (f"{RUBRIC}\n\n=== RESEARCHER PROFILE ===\n{profile}\n\n"
            f"=== ITEMS TO SCORE ({len(items)}) ===\n{json.dumps(items, ensure_ascii=False)}")


RETRIES = int(os.environ.get("RSS_RANK_RETRIES", "3"))
CLAUDE = None  # resolved in main()


def _one_call(prompt):
    cmd = [CLAUDE, "-p", "--output-format", "json", "--model", MODEL,
           "--max-budget-usd", BUDGET]
    # Strip nested-session guard vars so this runs from a Claude session OR a scheduler.
    env = {k: v for k, v in os.environ.items()
           if k not in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")}
    proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True,
                          timeout=600, env=env)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()[:400]
        raise RuntimeError(f"claude exit {proc.returncode}: {detail or '(no output)'}")
    payload = json.loads(proc.stdout)
    if isinstance(payload, dict) and payload.get("is_error"):
        raise RuntimeError(f"claude is_error: {str(payload.get('result'))[:300]}")
    text = payload.get("result", "") if isinstance(payload, dict) else str(payload)
    start, end = text.find("["), text.rfind("]")  # tolerant JSON-array extraction
    if start == -1 or end == -1:
        raise ValueError(f"no JSON array in model output: {text[:200]}")
    return json.loads(text[start:end + 1])


def _is_refusal(exc):
    s = str(exc)
    return "Usage Policy" in s or "unable to respond" in s


def call_claude(prompt):
    last = None
    for attempt in range(1, RETRIES + 1):
        try:
            return _one_call(prompt)
        except Exception as exc:  # noqa: BLE001
            last = exc
            if _is_refusal(exc):
                raise  # deterministic content refusal — don't retry, let caller bisect
            if attempt < RETRIES:
                wait = 5 * attempt
                log(f"    attempt {attempt} failed ({exc}); retrying in {wait}s")
                time.sleep(wait)
    raise last


def main():
    global CLAUDE
    CLAUDE = resolve_claude()
    con = sqlite3.connect(DB_PATH)
    profile = load_profile()
    rows = select_items(con)
    if not rows:
        log("nothing to rank.")
        return
    log(f"ranking {len(rows)} items in batches of {BATCH} (model={MODEL})")

    now = datetime.now(timezone.utc).isoformat()

    def write_results(results, ids):
        n = 0
        for obj in results:
            try:
                rid = int(obj["id"])
            except (KeyError, ValueError, TypeError):
                continue
            if rid not in ids:
                continue
            con.execute("""UPDATE items SET ai_score=?, ai_topic=?, ai_reason=?, ranked_at=?
                           WHERE id=?""",
                        (float(obj.get("score", 0)), str(obj.get("topic", ""))[:40],
                         str(obj.get("why", ""))[:300], now, rid))
            n += 1
        con.commit()
        return n

    def score_batch(batch):
        """Score a batch; on a content-policy refusal, bisect to isolate the offending
        item so the rest still gets scored. Returns count scored."""
        if not batch:
            return 0
        ids = {r[0] for r in batch}
        try:
            return write_results(call_claude(build_prompt(profile, batch)), ids)
        except Exception as exc:  # noqa: BLE001
            if len(batch) > 1:
                mid = len(batch) // 2
                log(f"    splitting {len(batch)} items (reason: {str(exc)[:70]})")
                return score_batch(batch[:mid]) + score_batch(batch[mid:])
            con.execute("""UPDATE items SET ai_score=-1, ai_topic='unscored',
                           ai_reason='Auto-scorer skipped (content filter or error).',
                           ranked_at=? WHERE id=?""", (now, batch[0][0]))
            con.commit()
            log(f"    item {batch[0][0]} unscorable: {batch[0][1][:60]!r}")
            return 0

    ranked = 0
    for i in range(0, len(rows), BATCH):
        batch = rows[i:i + BATCH]
        ranked += score_batch(batch)
        log(f"  batch {i//BATCH+1}/{(len(rows)+BATCH-1)//BATCH} done (cum scored {ranked})")

    con.execute("INSERT INTO meta(key,value) VALUES('last_rank',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (now,))
    con.commit()
    top = con.execute("SELECT COUNT(*) FROM items WHERE ai_score>=70").fetchone()[0]
    log(f"done: {ranked} items scored | {top} at score>=70")
    con.close()


if __name__ == "__main__":
    t0 = time.time()
    main()
    log(f"finished in {time.time()-t0:.1f}s")
