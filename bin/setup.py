#!/usr/bin/env python3
"""One-time environment bootstrap for Paper Radar. Cross-platform.

Run with your system Python:

    python bin/setup.py            (macOS/Linux)
    py bin\\setup.py               (Windows)

It will:
  1. check your Python version,
  2. create a local virtualenv at .venv,
  3. install dependencies into it,
  4. check that the Claude Code CLI is installed (needed for ranking),
  5. create the data/ directories.

Idempotent — safe to run again.
"""

import os
import shutil
import subprocess
import sys

import _config

REQUIREMENTS = _config.ROOT / "requirements.txt"


def step(msg):
    print(f"\n==> {msg}")


def main():
    print("Paper Radar setup")
    print(f"Repo: {_config.ROOT}")

    # 1. Python version
    step("Checking Python version")
    if sys.version_info < (3, 9):
        sys.exit(f"Python 3.9+ required; you have {sys.version.split()[0]}.")
    print(f"OK: Python {sys.version.split()[0]}")

    # 2. virtualenv
    step("Creating virtualenv (.venv)")
    venv_dir = _config.ROOT / ".venv"
    vpy = _config.venv_python()
    if os.path.exists(vpy):
        print("OK: .venv already exists")
    else:
        subprocess.run([sys.executable, "-m", "venv", str(venv_dir)], check=True)
        print(f"OK: created {venv_dir}")

    # 3. dependencies
    step("Installing dependencies")
    subprocess.run([vpy, "-m", "pip", "install", "--upgrade", "pip"], check=True)
    subprocess.run([vpy, "-m", "pip", "install", "-r", str(REQUIREMENTS)], check=True)
    print("OK: dependencies installed")

    # 4. Claude Code CLI
    step("Checking for Claude Code CLI (used for ranking)")
    if shutil.which("claude"):
        print("OK: 'claude' found on PATH")
    else:
        print("MISSING: 'claude' is not on your PATH.")
        print("  Paper Radar ranks papers using your Claude Code subscription.")
        print("  Install it from https://claude.com/claude-code , run `claude` once to")
        print("  log in, then you're set. (Fetch/build work without it; ranking won't.)")

    # 5. data dirs
    step("Creating data directories")
    _config.ensure_dirs()
    print(f"OK: {_config.DATA_DIR}")

    # next steps
    run_py = "bin\\run_daily.py" if os.name == "nt" else "bin/run_daily.py"
    serve_py = "bin\\server.py" if os.name == "nt" else "bin/server.py"
    print("\n" + "=" * 64)
    print("Setup complete. Next steps:")
    print("  1. Edit profile.md to describe what you want surfaced.")
    print("  2. Replace feeds.opml with your own (export OPML from your RSS reader),")
    print("     or keep the starter list for now.")
    print(f"  3. Run the pipeline once:   {vpy} {run_py}")
    print(f"  4. Start the dashboard:     {vpy} {serve_py}")
    print("     then open http://localhost:8137/dashboard.html")
    print("  5. (Optional) install the daily schedule:")
    print(f"       {vpy} {'bin\\install_schedule.py' if os.name == 'nt' else 'bin/install_schedule.py'}")
    print("=" * 64)


if __name__ == "__main__":
    main()
