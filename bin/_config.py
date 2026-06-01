"""Shared configuration for Paper Radar.

Everything is resolved RELATIVE TO THE REPOSITORY so the whole system is portable:
clone the repo anywhere, on macOS or Windows, and the paths just work. No machine-
specific absolute paths live in the code.

Layout (all under the repo root):
    profile.md          <- you edit this: what you want surfaced (drives ranking)
    feeds.opml          <- your feed list (newest *.opml wins; Manage-feeds writes here)
    dashboard.html      <- the UI (open in a browser / served by server.py)
    data.js             <- generated; what the dashboard reads          (git-ignored)
    data/feeds.db       <- SQLite store                                  (git-ignored)
    data/logs/          <- per-run logs                                  (git-ignored)
"""

import glob
import os
import sys
from pathlib import Path

# Repo root = parent of this bin/ directory.
ROOT = Path(__file__).resolve().parents[1]

DATA_DIR = ROOT / "data"
LOG_DIR = DATA_DIR / "logs"
DB_PATH = str(DATA_DIR / "feeds.db")

DASHBOARD = ROOT / "dashboard.html"
DATA_JS = str(ROOT / "data.js")
PROFILE_PATH = str(ROOT / "profile.md")

# Where the PDF button saves open-access papers.
DOWNLOADS = str(Path.home() / "Downloads")


def newest_opml():
    """Path to the newest *.opml in the repo root (your feed list)."""
    files = glob.glob(str(ROOT / "*.opml"))
    if not files:
        sys.exit(f"No .opml file found in {ROOT}. Add your feed list as feeds.opml "
                 f"(export OPML from your RSS reader) and try again.")
    return max(files, key=os.path.getmtime)


def ensure_dirs():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)


def venv_python():
    """Absolute path to this repo's virtualenv interpreter, OS-aware.

    Used by the scheduler installer so launchd / Task Scheduler call the right Python.
    """
    if os.name == "nt":
        return str(ROOT / ".venv" / "Scripts" / "python.exe")
    return str(ROOT / ".venv" / "bin" / "python")
