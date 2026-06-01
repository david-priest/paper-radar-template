#!/usr/bin/env python3
"""Install (or remove) a weekday-morning schedule that runs the pipeline automatically.

    python bin/install_schedule.py            # install: weekdays at 07:00 local time
    python bin/install_schedule.py --remove   # uninstall

macOS  -> a launchd LaunchAgent (com.paper-radar.daily)
Windows-> a Task Scheduler task (PaperRadarDaily)
Linux  -> prints a crontab line to add (no standard per-user scheduler to script safely)
"""

import os
import subprocess
import sys

import _config

LAUNCHD_LABEL = "com.paper-radar.daily"
WIN_TASK = "PaperRadarDaily"
HOUR = 7
MINUTE = 0


def run_daily_path():
    return str(_config.ROOT / "bin" / "run_daily.py")


# ----------------------------------------------------------------- macOS (launchd)
def _plist_path():
    return os.path.expanduser(f"~/Library/LaunchAgents/{LAUNCHD_LABEL}.plist")


def _plist_xml():
    vpy = _config.venv_python()
    run_daily = run_daily_path()
    log_out = str(_config.LOG_DIR / "launchd.out.log")
    log_err = str(_config.LOG_DIR / "launchd.err.log")
    days = "".join(
        f"""    <dict>
      <key>Weekday</key><integer>{d}</integer>
      <key>Hour</key><integer>{HOUR}</integer>
      <key>Minute</key><integer>{MINUTE}</integer>
    </dict>
""" for d in (1, 2, 3, 4, 5))
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>{LAUNCHD_LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>{vpy}</string>
    <string>{run_daily}</string>
  </array>
  <key>WorkingDirectory</key><string>{_config.ROOT}</string>
  <key>StartCalendarInterval</key>
  <array>
{days}  </array>
  <key>StandardOutPath</key><string>{log_out}</string>
  <key>StandardErrorPath</key><string>{log_err}</string>
</dict>
</plist>
"""


def install_mac():
    _config.ensure_dirs()
    path = _plist_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(_plist_xml())
    subprocess.run(["launchctl", "unload", path], capture_output=True)
    r = subprocess.run(["launchctl", "load", path], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"launchctl load failed: {r.stderr.strip()}")
    print(f"Installed launchd agent: {path}")
    print(f"Runs weekdays at {HOUR:02d}:{MINUTE:02d} local time.")
    print("Status:  launchctl list | grep paper-radar")


def remove_mac():
    path = _plist_path()
    if os.path.exists(path):
        subprocess.run(["launchctl", "unload", path], capture_output=True)
        os.remove(path)
        print(f"Removed launchd agent: {path}")
    else:
        print("No launchd agent installed.")


# ----------------------------------------------------------------- Windows (schtasks)
def install_windows():
    _config.ensure_dirs()
    vpy = _config.venv_python()
    tr = f'"{vpy}" "{run_daily_path()}"'
    cmd = ["schtasks", "/Create", "/F", "/TN", WIN_TASK, "/TR", tr,
           "/SC", "WEEKLY", "/D", "MON,TUE,WED,THU,FRI",
           "/ST", f"{HOUR:02d}:{MINUTE:02d}"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"schtasks failed: {(r.stderr or r.stdout).strip()}")
    print(f"Installed scheduled task: {WIN_TASK}")
    print(f"Runs weekdays at {HOUR:02d}:{MINUTE:02d} local time.")
    print(f"Status:  schtasks /Query /TN {WIN_TASK}")


def remove_windows():
    r = subprocess.run(["schtasks", "/Delete", "/F", "/TN", WIN_TASK],
                       capture_output=True, text=True)
    print(r.stdout.strip() or r.stderr.strip() or f"Removed task {WIN_TASK}")


# ----------------------------------------------------------------- Linux (cron hint)
def install_linux():
    vpy = _config.venv_python()
    print("No per-user scheduler is scripted for Linux. Add this to your crontab")
    print("(`crontab -e`) to run weekdays at 07:00:\n")
    print(f"  0 {HOUR} * * 1-5  cd {_config.ROOT} && {vpy} {run_daily_path()}\n")


def main():
    remove = "--remove" in sys.argv or "--uninstall" in sys.argv
    if sys.platform == "darwin":
        remove_mac() if remove else install_mac()
    elif os.name == "nt":
        remove_windows() if remove else install_windows()
    else:
        if remove:
            print("Remove the crontab line you added manually (`crontab -e`).")
        else:
            install_linux()


if __name__ == "__main__":
    main()
