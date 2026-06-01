#!/usr/bin/env python3
"""Local Paper Radar server: serves the dashboard from the repo folder AND exposes a
small JSON API the dashboard uses to (a) manage feeds in the OPML and (b) download
open-access PDFs to your Downloads folder.

Design choices:
- Binds to 127.0.0.1 only — never exposed off-machine.
- PDF resolution is OPEN-ACCESS ONLY (Unpaywall + known preprint hosts). We never scrape
  paywalled publishers: if there's no legal OA PDF we say so and the dashboard opens the
  publisher page instead.
- The newest *.opml in the repo is the single source of truth; edits are written back
  atomically to that same file.

Usage:  python bin/server.py [port]      (default 8137; use the venv python)
"""

import json
import os
import re
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from xml.etree import ElementTree as ET

import feedparser
import requests

import _config

WEB_DIR = str(_config.ROOT)
DOWNLOADS = _config.DOWNLOADS
# Unpaywall just wants a contact email; set RSS_UNPAYWALL_EMAIL to your own to be polite.
EMAIL = os.environ.get("RSS_UNPAYWALL_EMAIL", "paper-radar@example.com")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) PaperRadar/1.0"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8137
MAX_PDF_BYTES = 80 * 1024 * 1024


def log(msg):
    print(f"[server] {msg}", flush=True)


# ---------------------------------------------------------------- OPML helpers
def _tree():
    path = _config.newest_opml()
    return path, ET.parse(path)


def _body(tree):
    return tree.getroot().find("body")


def _is_feed(o):
    return o.get("xmlUrl")


def _label(o):
    return o.get("title") or o.get("text") or ""


def read_feeds():
    """Return {folders:[{name, feeds:[{title,xmlUrl,htmlUrl}]}]} mirroring the OPML."""
    _, tree = _tree()
    folders = []
    for node in _body(tree).findall("outline"):
        if _is_feed(node):
            folders.append({"name": "", "feeds": [_feed_dict(node)]})
            continue
        feeds = [_feed_dict(c) for c in node.findall("outline") if _is_feed(c)]
        folders.append({"name": _label(node), "feeds": feeds})
    return {"folders": folders}


def _feed_dict(o):
    return {"title": _label(o), "xmlUrl": o.get("xmlUrl"), "htmlUrl": o.get("htmlUrl", "")}


def _write(path, tree):
    ET.indent(tree, space="    ")
    tmp = path + ".tmp"
    tree.write(tmp, encoding="utf-8", xml_declaration=True)
    os.replace(tmp, path)


def _find_folder(body, name, create=False):
    for node in body.findall("outline"):
        if not _is_feed(node) and _label(node) == name:
            return node
    if create:
        node = ET.SubElement(body, "outline")
        node.set("text", name); node.set("title", name)
        return node
    return None


def add_feed(folder, title, xml_url, html_url=""):
    path, tree = _tree()
    body = _body(tree)
    for o in body.iter("outline"):
        if o.get("xmlUrl") == xml_url:
            return {"ok": False, "reason": "Feed already present."}
    fold = _find_folder(body, folder, create=True)
    el = ET.SubElement(fold, "outline")
    el.set("type", "rss"); el.set("text", title); el.set("title", title)
    el.set("xmlUrl", xml_url)
    if html_url:
        el.set("htmlUrl", html_url)
    _write(path, tree)
    return {"ok": True}


def remove_feed(xml_url):
    path, tree = _tree()
    body = _body(tree)
    for parent in [body] + list(body.findall("outline")):
        for child in list(parent.findall("outline")):
            if child.get("xmlUrl") == xml_url:
                parent.remove(child)
                _write(path, tree)
                return {"ok": True}
    return {"ok": False, "reason": "Feed not found."}


def move_feed(xml_url, to_folder, index=None):
    path, tree = _tree()
    body = _body(tree)
    found = None
    for parent in [body] + list(body.findall("outline")):
        for child in list(parent.findall("outline")):
            if child.get("xmlUrl") == xml_url:
                found = child
                parent.remove(child)
                break
        if found is not None:
            break
    if found is None:
        return {"ok": False, "reason": "Feed not found."}
    dest = _find_folder(body, to_folder, create=True)
    kids = [c for c in dest.findall("outline")]
    if index is None or index >= len(kids):
        dest.append(found)
    else:
        dest.insert(list(dest).index(kids[max(0, index)]), found)
    _write(path, tree)
    return {"ok": True}


def rename_folder(old, new):
    if not new:
        return {"ok": False, "reason": "New name required."}
    path, tree = _tree()
    body = _body(tree)
    fold = _find_folder(body, old)
    if fold is None:
        return {"ok": False, "reason": "Folder not found."}
    if new != old and _find_folder(body, new) is not None:
        return {"ok": False, "reason": "A folder with that name already exists."}
    fold.set("text", new); fold.set("title", new)
    _write(path, tree)
    return {"ok": True}


def delete_folder(name):
    path, tree = _tree()
    body = _body(tree)
    fold = _find_folder(body, name)
    if fold is None:
        return {"ok": False, "reason": "Folder not found."}
    n = len([c for c in fold.findall("outline") if _is_feed(c)])
    body.remove(fold)
    _write(path, tree)
    return {"ok": True, "removedFeeds": n}


def validate_feed(xml_url):
    """Fetch + parse a candidate feed; return (ok, title, reason)."""
    try:
        r = requests.get(xml_url, headers={"User-Agent": UA}, timeout=15)
    except requests.RequestException as e:
        return False, "", f"Could not fetch: {type(e).__name__}"
    if r.status_code >= 400:
        return False, "", f"HTTP {r.status_code}"
    parsed = feedparser.parse(r.content)
    if not parsed.entries and not parsed.feed.get("title"):
        return False, "", "Not a readable RSS/Atom feed."
    return True, parsed.feed.get("title", ""), ""


# ---------------------------------------------------------------- PDF download
def _sanitize(name):
    name = re.sub(r"\s+", " ", (name or "").strip())
    name = re.sub(r'[/\\:*?"<>|]', "", name)
    return name[:120] or "paper"


def _unique_path(directory, base, ext=".pdf"):
    cand = os.path.join(directory, base + ext)
    i = 2
    while os.path.exists(cand):
        cand = os.path.join(directory, f"{base} ({i}){ext}")
        i += 1
    return cand


def resolve_oa_pdf(doi, url):
    """Return a direct OA PDF URL or None. Open-access sources only."""
    if doi:
        doi = doi.strip().lower().replace("https://doi.org/", "")
        try:
            r = requests.get(f"https://api.unpaywall.org/v2/{doi}",
                             params={"email": EMAIL}, headers={"User-Agent": UA}, timeout=15)
            if r.ok:
                j = r.json()
                loc = j.get("best_oa_location") or {}
                pdf = loc.get("url_for_pdf")
                if pdf:
                    return pdf
                for loc in (j.get("oa_locations") or []):
                    if loc.get("url_for_pdf"):
                        return loc["url_for_pdf"]
        except (requests.RequestException, ValueError):
            pass
    u = (url or "").lower()
    if "biorxiv.org" in u or "medrxiv.org" in u:
        return url.split("?")[0].rstrip("/") + ".full.pdf"
    if "arxiv.org/abs/" in u:
        return url.replace("/abs/", "/pdf/")
    return None


def download_pdf(doi, url, title):
    pdf_url = resolve_oa_pdf(doi, url)
    if not pdf_url:
        return {"ok": False, "reason": "No open-access PDF found (likely paywalled)."}
    try:
        r = requests.get(pdf_url, headers={"User-Agent": UA}, timeout=40, stream=True,
                         allow_redirects=True)
    except requests.RequestException as e:
        return {"ok": False, "reason": f"Download failed: {type(e).__name__}"}
    if not r.ok:
        return {"ok": False, "reason": f"Source returned HTTP {r.status_code}"}
    ctype = r.headers.get("Content-Type", "").lower()
    first = next(r.iter_content(8192), b"")
    if b"%PDF" not in first[:1024] and "pdf" not in ctype:
        return {"ok": False, "reason": "Resolved link was not a PDF."}
    os.makedirs(DOWNLOADS, exist_ok=True)
    dest = _unique_path(DOWNLOADS, _sanitize(title))
    size = 0
    with open(dest, "wb") as f:
        f.write(first); size += len(first)
        for chunk in r.iter_content(65536):
            f.write(chunk); size += len(chunk)
            if size > MAX_PDF_BYTES:
                f.close(); os.remove(dest)
                return {"ok": False, "reason": "PDF exceeded size cap."}
    return {"ok": True, "filename": os.path.basename(dest), "path": dest}


# ---------------------------------------------------------------- HTTP handler
class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=WEB_DIR, **k)

    def log_message(self, fmt, *args):  # quieter
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        n = int(self.headers.get("Content-Length", 0))
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return {}

    def do_GET(self):
        route = urlparse(self.path).path
        if route == "/api/ping":
            return self._json({"ok": True, "service": "paper-radar"})
        if route == "/api/feeds":
            try:
                return self._json(read_feeds())
            except Exception as e:  # noqa: BLE001
                return self._json({"ok": False, "reason": str(e)}, 500)
        return super().do_GET()

    def do_POST(self):
        route = urlparse(self.path).path
        data = self._read_json()
        try:
            if route == "/api/feeds/add":
                title, xml = (data.get("title") or "").strip(), (data.get("xmlUrl") or "").strip()
                if not xml:
                    return self._json({"ok": False, "reason": "Feed URL required."}, 400)
                ok, detected, reason = validate_feed(xml)
                if not ok:
                    return self._json({"ok": False, "reason": reason}, 400)
                return self._json(add_feed(data.get("folder") or "Uncategorized",
                                           title or detected or xml, xml,
                                           data.get("htmlUrl", "")))
            if route == "/api/feeds/remove":
                return self._json(remove_feed((data.get("xmlUrl") or "").strip()))
            if route == "/api/feeds/move":
                return self._json(move_feed((data.get("xmlUrl") or "").strip(),
                                            data.get("toFolder") or "Uncategorized",
                                            data.get("index")))
            if route == "/api/folders/rename":
                return self._json(rename_folder((data.get("name") or "").strip(),
                                                (data.get("newName") or "").strip()))
            if route == "/api/folders/delete":
                return self._json(delete_folder((data.get("name") or "").strip()))
            if route == "/api/pdf":
                return self._json(download_pdf(data.get("doi", ""), data.get("url", ""),
                                               data.get("title", "")))
        except Exception as e:  # noqa: BLE001
            return self._json({"ok": False, "reason": str(e)}, 500)
        return self._json({"ok": False, "reason": "Unknown endpoint."}, 404)


def main():
    os.chdir(WEB_DIR)
    httpd = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    log(f"serving {WEB_DIR} on http://127.0.0.1:{PORT}  (api: /api/feeds, /api/pdf)")
    log(f"open  http://localhost:{PORT}/dashboard.html")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
