#!/usr/bin/env python3
"""
setup_auth.py - Interactive authentication session manager for Hunter Master Suite.
Saves authenticated Playwright browser state for LinkedIn, Naukri, Instahyre,
Indeed, and Gmail OAuth2 locally in .sessions/.
"""

import argparse
import sys
import time
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from config_loader import SESSIONS_DIR

PLATFORMS = {
    "instahyre": {
        "name": "Instahyre",
        "url": "https://www.instahyre.com/login/",
        "session_file": SESSIONS_DIR / "instahyre_state.json",
    },
    "linkedin": {
        "name": "LinkedIn",
        "url": "https://www.linkedin.com/login",
        "session_file": SESSIONS_DIR / "linkedin_state.json",
    },
    "naukri": {
        "name": "Naukri",
        "url": "https://www.naukri.com/nlogin/login",
        "session_file": SESSIONS_DIR / "naukri_state.json",
    },
    "indeed": {
        "name": "Indeed India",
        "url": "https://secure.indeed.com/auth?continue=https%3A%2F%2Fin.indeed.com%2F",
        "session_file": SESSIONS_DIR / "indeed_state.json",
    },
    "gmail": {
        "name": "Gmail REST API",
        "url": "https://accounts.google.com/o/oauth2/auth",
        "session_file": BASE_DIR / "token.json",
    },
}


def get_auth_status() -> dict[str, dict]:
    status = {}
    for key, cfg in PLATFORMS.items():
        exists = cfg["session_file"].exists()
        status[key] = {
            "name": cfg["name"],
            "authenticated": exists,
            "path": str(cfg["session_file"]),
            "size": cfg["session_file"].stat().st_size if exists else 0,
        }
    return status


def authenticate_platform(platform_key: str, wait_seconds: int = 90) -> bool:
    from playwright.sync_api import sync_playwright

    cfg = PLATFORMS[platform_key]
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    print(f"\n{'='*60}")
    print(f"Launching browser to authenticate on {cfg['name']}...")
    print(f"URL: {cfg['url']}")
    print(f"{'='*60}")
    print("Log in using your credentials / OTP / 2FA in the opened window.")

    with sync_playwright() as p:
        launch_args = ["--disable-blink-features=AutomationControlled", "--no-sandbox", "--disable-infobars"]
        try:
            browser = p.chromium.launch(channel="chrome", headless=False, args=launch_args)
        except Exception:
            browser = p.chromium.launch(headless=False, args=launch_args)

        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 800},
        )
        context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
        )
        page = context.new_page()
        page.goto(cfg["url"], wait_until="domcontentloaded")

        try:
            input("\n>>> Press [ENTER] in this terminal once logged in: ")
        except EOFError:
            print(f"[*] Non-interactive mode: waiting {wait_seconds}s for login...")
            time.sleep(wait_seconds)

        context.storage_state(path=str(cfg["session_file"]))
        print(f"[+] Saved {cfg['name']} session to {cfg['session_file']}")
        browser.close()
    return True


def authenticate_gmail():
    from gmail_client import get_gmail_service
    svc = get_gmail_service(interactive=True)
    if svc:
        prof = svc.users().getProfile(userId="me").execute()
        print(f"[+] Connected Gmail OAuth: {prof.get('emailAddress')}")


def print_status():
    print(f"\n{'='*50}\n Authentication Sessions Status\n{'='*50}")
    for key, info in get_auth_status().items():
        mark = "[+]" if info["authenticated"] else "[x]"
        detail = f"Authenticated ({info['size']} bytes)" if info["authenticated"] else f"Not setup (python setup_auth.py --platform {key})"
        print(f"  {mark} {info['name']:<14} : {detail}")
    print("=" * 50)


def main():
    parser = argparse.ArgumentParser(description="Authenticate job platform sessions.")
    parser.add_argument(
        "--platform",
        choices=["all", "instahyre", "linkedin", "naukri", "indeed", "gmail", "status"],
        default="status",
    )
    args = parser.parse_args()

    if args.platform == "status":
        print_status()
    elif args.platform == "gmail":
        authenticate_gmail()
        print_status()
    elif args.platform == "all":
        for p in ("linkedin", "naukri", "instahyre", "indeed"):
            authenticate_platform(p)
        authenticate_gmail()
        print_status()
    else:
        authenticate_platform(args.platform)
        print_status()


if __name__ == "__main__":
    main()
