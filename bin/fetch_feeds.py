#!/usr/bin/env python3
"""Fetch all feeds listed in the newest *.opml in the repo, normalize entries, dedup
across feeds, and upsert into SQLite. Deterministic; no AI here."""

import concurrent.futures as cf
import html
import os
import re
import sqlite3
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree as ET

import feedparser
import requests

import _config

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 PaperRadar/1.0")
TIMEOUT = 25
WORKERS = 8
TAG_RE = re.compile(r"<[^>]+>")
DOI_RE = re.compile(r"10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.I)
WS_RE = re.compile(r"\s+")


def log(msg):
    print(f"[fetch] {msg}", flush=True)


def parse_opml(path):
    """Return list of (folder, title, xml_url). Nested <outline> -> parent text is folder."""
    tree = ET.parse(path)
    body = tree.getroot().find("body")
    feeds = []

    def walk(node, folder):
        for child in node.findall("outline"):
            xml_url = child.get("xmlUrl")
            title = child.get("title") or child.get("text") or xml_url
            if xml_url:
                feeds.append((folder, title, xml_url))
            else:
                walk(child, child.get("title") or child.get("text") or folder)

    walk(body, "Uncategorized")
    return feeds


def clean_text(s):
    if not s:
        return ""
    s = TAG_RE.sub(" ", s)
    s = html.unescape(s)
    return WS_RE.sub(" ", s).strip()


def extract_doi(*candidates):
    for c in candidates:
        if not c:
            continue
        m = DOI_RE.search(c)
        if m:
            return m.group(0).rstrip(".").lower()
    return ""


def to_iso(entry):
    for key in ("published", "updated", "created"):
        val = entry.get(key)
        if val:
            try:
                dt = parsedate_to_datetime(val)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc).isoformat()
            except (TypeError, ValueError):
                pass
    for key in ("published_parsed", "updated_parsed"):
        st = entry.get(key)
        if st:
            try:
                return datetime(*st[:6], tzinfo=timezone.utc).isoformat()
            except (TypeError, ValueError):
                pass
    return ""


def norm_link(url):
    if not url:
        return ""
    return url.split("?")[0].split("#")[0].rstrip("/").lower()


def dedup_key(doi, link, title):
    if doi:
        return f"doi:{doi}"
    nl = norm_link(link)
    if nl:
        return f"url:{nl}"
    return "title:" + WS_RE.sub(" ", (title or "").lower()).strip()[:200]


def authors_of(entry):
    if entry.get("authors"):
        names = [a.get("name", "").strip() for a in entry["authors"] if a.get("name")]
        if names:
            return ", ".join(names)
    return clean_text(entry.get("author", ""))


def fetch_one(folder, title, xml_url):
    """Return (feed_record, [item_dicts])."""
    status = "ok"
    items = []
    try:
        resp = requests.get(xml_url, headers={"User-Agent": UA}, timeout=TIMEOUT)
        status = str(resp.status_code)
        parsed = feedparser.parse(resp.content)
        for e in parsed.entries:
            link = e.get("link", "")
            doi = extract_doi(e.get("id", ""), e.get("dc_identifier", ""), link,
                              e.get("prism_doi", ""))
            summary = clean_text(e.get("summary", "") or e.get("description", ""))
            if e.get("content"):
                c = clean_text(e["content"][0].get("value", ""))
                if len(c) > len(summary):
                    summary = c
            items.append({
                "title": clean_text(e.get("title", "")),
                "authors": authors_of(e),
                "summary": summary[:4000],
                "link": link,
                "doi": doi,
                "source_feed": title,
                "folder": folder,
                "published": to_iso(e),
                "dedup_key": dedup_key(doi, link, e.get("title", "")),
            })
    except Exception as exc:  # noqa: BLE001 - record, don't crash the whole run
        status = f"error: {type(exc).__name__}"
    return ({"xml_url": xml_url, "title": title, "folder": folder,
             "last_status": status, "item_count": len(items)}, items)


def init_db(con):
    con.executescript("""
    CREATE TABLE IF NOT EXISTS items(
      id INTEGER PRIMARY KEY,
      dedup_key TEXT UNIQUE,
      title TEXT, authors TEXT, summary TEXT, link TEXT, doi TEXT,
      source_feed TEXT, folder TEXT, published TEXT, first_seen TEXT,
      is_read INTEGER DEFAULT 0,
      ai_score REAL, ai_reason TEXT, ai_topic TEXT, ranked_at TEXT
    );
    CREATE TABLE IF NOT EXISTS feeds(
      xml_url TEXT PRIMARY KEY, title TEXT, folder TEXT,
      last_status TEXT, last_fetch TEXT, item_count INTEGER
    );
    CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
    CREATE INDEX IF NOT EXISTS idx_items_firstseen ON items(first_seen);
    CREATE INDEX IF NOT EXISTS idx_items_score ON items(ai_score);
    """)


def main():
    _config.ensure_dirs()
    now = datetime.now(timezone.utc).isoformat()
    opml = _config.newest_opml()
    feeds = parse_opml(opml)
    log(f"OPML: {os.path.basename(opml)} -> {len(feeds)} feeds")

    con = sqlite3.connect(_config.DB_PATH)
    init_db(con)

    new_count = 0
    seen_feedrecs = []
    with cf.ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futures = [ex.submit(fetch_one, f, t, u) for f, t, u in feeds]
        for fut in cf.as_completed(futures):
            feedrec, items = fut.result()
            seen_feedrecs.append(feedrec)
            for it in items:
                if not it["title"] and not it["link"]:
                    continue
                cur = con.execute("SELECT id FROM items WHERE dedup_key=?",
                                  (it["dedup_key"],))
                if cur.fetchone():
                    continue  # already known; keep original first_seen
                con.execute("""INSERT INTO items
                    (dedup_key,title,authors,summary,link,doi,source_feed,folder,
                     published,first_seen)
                    VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (it["dedup_key"], it["title"], it["authors"], it["summary"],
                     it["link"], it["doi"], it["source_feed"], it["folder"],
                     it["published"], now))
                new_count += 1

    for fr in seen_feedrecs:
        con.execute("""INSERT INTO feeds(xml_url,title,folder,last_status,last_fetch,item_count)
            VALUES(?,?,?,?,?,?)
            ON CONFLICT(xml_url) DO UPDATE SET
              title=excluded.title, folder=excluded.folder,
              last_status=excluded.last_status, last_fetch=excluded.last_fetch,
              item_count=excluded.item_count""",
            (fr["xml_url"], fr["title"], fr["folder"], fr["last_status"], now,
             fr["item_count"]))

    con.execute("INSERT INTO meta(key,value) VALUES('last_fetch',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (now,))
    con.commit()

    total = con.execute("SELECT COUNT(*) FROM items").fetchone()[0]
    errs = [fr for fr in seen_feedrecs if not fr["last_status"].startswith(("2", "ok"))]
    log(f"new items: {new_count} | total in db: {total} | feeds with issues: {len(errs)}")
    for fr in errs:
        log(f"  ! {fr['title']}: {fr['last_status']}")
    con.close()


if __name__ == "__main__":
    t0 = time.time()
    main()
    log(f"done in {time.time()-t0:.1f}s")
