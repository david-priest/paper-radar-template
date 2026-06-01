#!/usr/bin/env python3
"""Daily orchestrator: fetch feeds -> AI rank -> build dashboard -> notify.

Cross-platform (macOS / Windows / Linux). Invoked by the scheduler (launchd or Task
Scheduler), or run by hand any time:

    python bin/run_daily.py

Each step runs as a subprocess with this same Python, so it works identically whether
launched from a terminal or a background scheduler. Output is teed to data/logs/.
"""

import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone

import _config

BIN = _config.ROOT / "bin"
PICK_THRESHOLD = float(os.environ.get("RSS_PICK_THRESHOLD", "70"))


def run_step(name, logfile):
    """Run bin/<name> with the current interpreter, tee output to console + log."""
    logfile.write(f"\n--- {name} ---\n")
    logfile.flush()
    proc = subprocess.Popen([sys.executable, str(BIN / name)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for line in proc.stdout:
        sys.stdout.write(line)
        logfile.write(line)
        logfile.flush()
    code = proc.wait()
    if code != 0:
        msg = f"WARN {name} exited {code}\n"
        sys.stdout.write(msg)
        logfile.write(msg)
    return code


def fresh_pick_count():
    try:
        con = sqlite3.connect(_config.DB_PATH)
        lr = (con.execute("SELECT value FROM meta WHERE key='last_rank'").fetchone()
              or [None])[0]
        n = con.execute(
            "SELECT COUNT(*) FROM items WHERE ranked_at=? AND ai_score>=? AND is_read=0",
            (lr, PICK_THRESHOLD)).fetchone()[0]
        con.close()
        return n
    except sqlite3.Error:
        return 0


def notify(n):
    """Best-effort desktop notification. macOS uses osascript; elsewhere we just log."""
    if n <= 0:
        return
    msg = f"{n} new must-read paper(s) - open Paper Radar"
    try:
        if sys.platform == "darwin":
            subprocess.run(
                ["osascript", "-e",
                 f'display notification "{msg}" with title "Paper Radar" sound name "Glass"'],
                check=False, timeout=10)
        elif os.name == "nt":
            # Lightweight, dependency-free toast via PowerShell balloon tip.
            ps = (
                "[reflection.assembly]::LoadWithPartialName('System.Windows.Forms')>$null;"
                "$n=New-Object System.Windows.Forms.NotifyIcon;"
                "$n.Icon=[System.Drawing.SystemIcons]::Information;$n.Visible=$true;"
                f"$n.ShowBalloonTip(8000,'Paper Radar','{msg}',"
                "[System.Windows.Forms.ToolTipIcon]::Info);Start-Sleep -Seconds 9;"
                "$n.Dispose()")
            subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                           check=False, timeout=20)
    except Exception:  # noqa: BLE001 - notification is never critical
        pass


def main():
    _config.ensure_dirs()
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    logpath = _config.LOG_DIR / f"run-{stamp}.log"
    with open(logpath, "a", encoding="utf-8") as logfile:
        header = f"===== run {datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S} UTC =====\n"
        sys.stdout.write(header)
        logfile.write(header)
        run_step("fetch_feeds.py", logfile)
        run_step("rank.py", logfile)
        run_step("build_dashboard.py", logfile)
        n = fresh_pick_count()
        line = f"fresh must-reads: {n}\n"
        sys.stdout.write(line)
        logfile.write(line)
        notify(n)
        footer = f"===== done {datetime.now(timezone.utc):%H:%M:%S} UTC =====\n"
        sys.stdout.write(footer)
        logfile.write(footer)


if __name__ == "__main__":
    main()
