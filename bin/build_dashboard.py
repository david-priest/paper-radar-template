#!/usr/bin/env python3
"""Export the DB to data.js (window.FEED_DATA) next to dashboard.html."""

import json
import os
import sqlite3
from datetime import datetime, timezone

import _config

DB_PATH = _config.DB_PATH
DATA_JS = _config.DATA_JS
PROFILE_PATH = _config.PROFILE_PATH

PICK_THRESHOLD = float(os.environ.get("RSS_PICK_THRESHOLD", "70"))
PICK_LIMIT = int(os.environ.get("RSS_PICK_LIMIT", "1000"))    # retained for weekly pick history
BROWSE_PER_FEED = int(os.environ.get("RSS_BROWSE_PER_FEED", "60"))


def log(msg):
    print(f"[build] {msg}", flush=True)


def row_to_item(r):
    return {
        "key": r["dedup_key"], "title": r["title"], "authors": r["authors"],
        "link": r["link"], "journal": r["source_feed"], "folder": r["folder"],
        "published": (r["published"] or "")[:10],
        # Full-resolution timestamp for relative-age display: prefer the release
        # time, fall back to when we first saw it. Keeps hour-granular ages ("13h").
        "ts": r["published"] or r["first_seen"] or "",
        # When this paper first entered the system (fetch time). Drives the green
        # "new" tag in the dashboard, which persists for 7 days after entry.
        "first_seen": r["first_seen"] or "",
        "doi": r["doi"],
        "summary": r["summary"] or "",
        "score": r["ai_score"], "topic": r["ai_topic"], "why": r["ai_reason"],
    }


def main():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row

    last_rank = con.execute("SELECT value FROM meta WHERE key='last_rank'").fetchone()
    last_rank = last_rank[0] if last_rank else None

    # Keep a substantial chronological pick history. The dashboard groups this into
    # weeks and initially displays the most recent six; older weeks stay available on
    # demand instead of being displaced by a later ranking run.
    picks = [row_to_item(r) for r in con.execute(
        """SELECT * FROM items
           WHERE ai_score >= ? AND is_read = 0
           ORDER BY COALESCE(published, first_seen) DESC, ai_score DESC
           LIMIT ?""", (PICK_THRESHOLD, PICK_LIMIT))]

    # Full browser, grouped by folder -> feed.
    by_folder = {}
    for r in con.execute(
        """SELECT * FROM items
           ORDER BY folder, source_feed, COALESCE(published, first_seen) DESC"""):
        it = row_to_item(r)
        fo = by_folder.setdefault(it["folder"], {})
        feed = fo.setdefault(it["journal"], [])
        if len(feed) < BROWSE_PER_FEED:
            feed.append(it)

    feeds_status = [dict(r) for r in con.execute(
        "SELECT title, folder, last_status, item_count FROM feeds ORDER BY folder, title")]

    stats = {
        "total": con.execute("SELECT COUNT(*) FROM items").fetchone()[0],
        "ranked": con.execute("SELECT COUNT(*) FROM items WHERE ai_score IS NOT NULL").fetchone()[0],
        "picks_available": con.execute(
            "SELECT COUNT(*) FROM items WHERE ai_score >= ?", (PICK_THRESHOLD,)).fetchone()[0],
        "last_fetch": (con.execute("SELECT value FROM meta WHERE key='last_fetch'").fetchone() or [None])[0],
        "last_rank": last_rank,
    }

    try:
        profile_text = open(PROFILE_PATH, encoding="utf-8").read()
    except OSError:
        profile_text = ""

    data = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "threshold": PICK_THRESHOLD,
        "ai_picks": picks,
        "by_folder": by_folder,
        "feeds_status": feeds_status,
        "stats": stats,
        "profile": profile_text,
    }
    with open(DATA_JS, "w", encoding="utf-8") as f:
        f.write("window.FEED_DATA = ")
        json.dump(data, f, ensure_ascii=False)
        f.write(";\n")
    log(f"wrote {DATA_JS} | {len(picks)} picks | {stats['total']} items | "
        f"{stats['ranked']} ranked")
    con.close()


if __name__ == "__main__":
    main()
