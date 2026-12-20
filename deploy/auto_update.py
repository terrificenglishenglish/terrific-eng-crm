#!/usr/bin/env python3
"""Safely update ONLY the TERRIFIC.ENG CRM server-side HTML from GitHub.

Preserves the server-only authentication/synchronization UI extension,
database, personal records, and Nginx configuration. Never runs code
downloaded from GitHub; downloaded content is treated strictly as HTML.
"""
import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request

SITE = Path("/opt/terrific-crm/app/index.html")
REPO_HTML = "https://raw.githubusercontent.com/terrificenglishenglish/terrific-eng-crm/main/index.html"
SERVICE = Path("/etc/systemd/system/terrific-crm-ui-update.service")
TIMER = Path("/etc/systemd/system/terrific-crm-ui-update.timer")
SYNC_MARKER = "// TERRIFIC_SERVER_SYNC_V1:"
SAVE_ANCHOR = "localStorage.setItem(KEY,JSON.stringify(data));render()},toast="
SYNC_SAVE = "localStorage.setItem(KEY,JSON.stringify(data));render();syncSchedule()},toast="
END_MARKER = "document.addEventListener('keydown',e=>{if(e.key==='Escape')close()});render();"


def unique(source, needle, label):
    if source.count(needle) != 1:
        raise RuntimeError(f"Unexpected {label}: need exactly one match, got {source.count(needle)}")


def update():
    if not SITE.is_file():
        raise RuntimeError("Server interface not found; no changes made")
    existing = SITE.read_text(encoding="utf-8")
    unique(existing, SYNC_MARKER, "installed synchronization marker")
    unique(existing, SYNC_SAVE, "installed synchronization save hook")
    start = existing.index(SYNC_MARKER)
    end = existing.find("\n})();", start)
    if end == -1:
        raise RuntimeError("Cannot safely locate end of synchronized interface")
    addon = existing[start:end]
    if "syncInit();" not in addon or "function syncSchedule()" not in addon:
        raise RuntimeError("Synchronization extension looks incomplete")
    unique(addon, SYNC_MARKER, "sync addon marker")

    req = urllib.request.Request(REPO_HTML, headers={"User-Agent": "terrific-crm-ui-updater/1.0"})
    with urllib.request.urlopen(req, timeout=20) as response:
        raw = response.read(500_001)
    if len(raw) >= 500_001:
        raise RuntimeError("Unusually large HTML update rejected")
    upstream = raw.decode("utf-8")
    unique(upstream, SAVE_ANCHOR, "upstream save hook")
    unique(upstream, END_MARKER, "upstream init hook")
    if SYNC_MARKER in upstream:
        raise RuntimeError("Unexpected sync marker in public source; refusing to overwrite")

    new_html = upstream.replace(SAVE_ANCHOR, SYNC_SAVE, 1)
    new_html = new_html.replace(END_MARKER, END_MARKER + "\n" + addon, 1)

    if new_html == existing:
        print("TERRIFIC CRM: UI already up to date; student database untouched")
        return

    # Atomic replacement; retain a timestamped rollback copy and file mode.
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    backup = SITE.with_name("index.html.before-auto-update-" + stamp)
    shutil.copy2(SITE, backup)
    tmp = SITE.with_name(".index.html.update-" + str(os.getpid()))
    try:
        tmp.write_text(new_html, encoding="utf-8")
        os.chmod(tmp, SITE.stat().st_mode & 0o777)
        os.replace(tmp, SITE)
    finally:
        if tmp.exists():
            tmp.unlink()
    print("TERRIFIC CRM: UI updated; old UI backup:", backup)
    print("Student data and server configuration were NOT changed.")


def install():
    if os.geteuid() != 0:
        raise RuntimeError("Initial installation needs root in FirstVDS Shell client")
    script = Path(__file__).resolve()
    if script != Path("/opt/terrific-crm/auto_update.py"):
        raise RuntimeError("Install the script at /opt/terrific-crm/auto_update.py")
    # Do a full trial update first. If it fails, do not enable scheduled updates.
    update()
    SERVICE.write_text(
        "[Unit]\nDescription=TERRIFIC.ENG safe HTML-only GitHub update\n"
        "After=network-online.target\nWants=network-online.target\n\n"
        "[Service]\nType=oneshot\nUser=root\nNoNewPrivileges=true\n"
        "ExecStart=/usr/bin/python3 /opt/terrific-crm/auto_update.py --once\n"
        "ProtectSystem=strict\nReadWritePaths=/opt/terrific-crm/app\n"
        "PrivateTmp=true\n\n", encoding="utf-8")
    TIMER.write_text(
        "[Unit]\nDescription=Check TERRIFIC.ENG CRM interface updates every 5 minutes\n\n"
        "[Timer]\nOnBootSec=2min\nOnUnitActiveSec=5min\n"
        "RandomizedDelaySec=30s\nUnit=terrific-crm-ui-update.service\n\n"
        "[Install]\nWantedBy=timers.target\n", encoding="utf-8")
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "enable", "--now", "terrific-crm-ui-update.timer"], check=True)
    print("Automatic UI updates enabled (about every 5 minutes).")
    print("API, SQLite records, student names and HTTPS configuration remain untouched.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="Update UI now")
    parser.add_argument("--install", action="store_true", help="Apply UI update and install systemd timer")
    args = parser.parse_args()
    if args.install:
        install()
    elif args.once:
        update()
    else:
        parser.error("Use --once or --install")
