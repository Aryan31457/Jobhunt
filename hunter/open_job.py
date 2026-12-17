#!/usr/bin/env python3
"""
open_job.py - Opens tracked jobs in your logged-in Google Chrome profile.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from config_loader import load_pipeline_config
from tracker import get_jobs


def detect_chrome_binary():
    if sys.platform.startswith("win"):
        for c in (
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        ):
            if os.path.exists(c):
                return c
    elif sys.platform == "darwin":
        mac_path = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        if os.path.exists(mac_path):
            return mac_path
    else:
        for cmd in ("google-chrome", "chromium", "chromium-browser"):
            found = shutil.which(cmd)
            if found:
                return found
    return None


def format_url_for_member(url: str, platform: str) -> str:
    url = (url or "").strip()
    if "linkedin" in (platform or "").lower() or "linkedin.com" in url.lower():
        m = re.search(r"(\d{9,})", url)
        if m:
            return f"https://www.linkedin.com/jobs/search/?currentJobId={m.group(1)}"
    return url


def open_in_chrome(url: str, profile_name: str = "Default"):
    chrome_bin = detect_chrome_binary()
    if not chrome_bin:
        webbrowser.open(url)
        return
    subprocess.Popen([chrome_bin, f"--profile-directory={profile_name}", url])


def main():
    cfg = load_pipeline_config()
    default_profile = cfg.get("pipeline", {}).get("chrome_profile", "Default")

    parser = argparse.ArgumentParser(description="Open tracked jobs in Chrome.")
    parser.add_argument("index", nargs="?", type=int, help="Job index from --list")
    parser.add_argument("--id", type=str, help="Job ID")
    parser.add_argument("--all", action="store_true", help="Open all unapplied jobs")
    parser.add_argument("--profile", type=str, default=default_profile)
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()

    jobs = get_jobs(unapplied_only=False)
    if not jobs:
        print("[!] No jobs found.")
        return

    if args.list:
        for idx, j in enumerate(jobs[:50], 1):
            print(f"[{idx:2d}] {j.get('source',''):<12} | {j.get('company',''):<20} | {j.get('title','')[:30]} | {j.get('status','')}")
        return

    if args.all:
        targets = [j for j in jobs if not j.get("applied")][:15]
    elif args.id:
        targets = [j for j in jobs if j.get("job_id") == args.id]
    elif args.index is not None and 1 <= args.index <= len(jobs):
        targets = [jobs[args.index - 1]]
    else:
        targets = [jobs[0]]

    for idx, j in enumerate(targets, 1):
        u = format_url_for_member(j.get("url", ""), j.get("source", ""))
        if u:
            open_in_chrome(u, profile_name=args.profile)
            if idx % 10 == 0 and idx < len(targets):
                time.sleep(2)


if __name__ == "__main__":
    main()
