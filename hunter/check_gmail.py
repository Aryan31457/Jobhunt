#!/usr/bin/env python3
"""
check_gmail.py - Automated application outcome & reply detector.
Scans Gmail (OAuth2 REST API or IMAP App Password) and Instahyre portal
for responses/interviews from companies in hunter.db.
"""

import imaplib
import json
import os
import re
import sys

from config_loader import (
    BASE_DIR,
    PLACEHOLDER_EMAILS,
    PLACEHOLDER_PASSWORDS,
    SESSIONS_DIR,
    load_env_files,
    load_pipeline_config,
)
from tracker import get_jobs, log

load_env_files()


def _pick_first_valid(candidates, placeholders):
    for val in candidates:
        cleaned = (val or "").strip()
        if cleaned and cleaned not in placeholders:
            return cleaned
    return ""


def get_gmail_accounts(cfg: dict) -> list[dict]:
    accounts = []
    u1 = _pick_first_valid([os.getenv("GMAIL_USER"), cfg.get("candidate", {}).get("gmail_sender")], PLACEHOLDER_EMAILS)
    p1 = _pick_first_valid([os.getenv("GMAIL_APP_PASSWORD")], PLACEHOLDER_PASSWORDS)
    if u1 and p1:
        accounts.append({"email": u1, "password": p1})
    u2 = _pick_first_valid([os.getenv("GMAIL_USER_2"), cfg.get("candidate", {}).get("secondary_gmail")], PLACEHOLDER_EMAILS)
    p2 = _pick_first_valid([os.getenv("GMAIL_APP_PASSWORD_2")], PLACEHOLDER_PASSWORDS)
    if u2 and p2 and not any(a["email"] == u2 for a in accounts):
        accounts.append({"email": u2, "password": p2})
    return accounts


def get_watch_terms(cfg: dict) -> list[str]:
    scanner_cfg = cfg.get("gmail_scanner", {})
    terms, seen = [], set()
    if scanner_cfg.get("scan_from_tracker", True):
        max_co = int(scanner_cfg.get("max_companies_to_scan", 25))
        for j in get_jobs(unapplied_only=False):
            comp = (j.get("company") or "").strip()
            if comp and comp.lower() not in ("company", "employer", "unknown") and comp.lower() not in seen:
                seen.add(comp.lower())
                terms.append(comp)
                if len(terms) >= max_co:
                    break
    for kw in scanner_cfg.get("extra_watch_keywords", []):
        kws = str(kw).strip()
        if kws and kws.lower() not in seen:
            seen.add(kws.lower())
            terms.append(kws)
    return terms


def check_instahyre_status() -> list[str]:
    sf = SESSIONS_DIR / "instahyre_state.json"
    if not sf.exists():
        return []
    updates = []
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            launch_args = ["--disable-blink-features=AutomationControlled", "--no-sandbox"]
            try:
                browser = p.chromium.launch(channel="chrome", headless=True, args=launch_args)
            except Exception:
                browser = p.chromium.launch(headless=True, args=launch_args)
            ctx = browser.new_context(storage_state=json.loads(sf.read_text(encoding="utf-8")))
            page = ctx.new_page()
            page.goto("https://www.instahyre.com/candidate/activity/", wait_until="domcontentloaded", timeout=25000)
            body = page.locator("body").inner_text()
            for label in ("Contacted", "Viewed"):
                m = re.search(rf"{label}\s*\((\d+)\)", body)
                if m:
                    updates.append(f"Instahyre {label}: {m.group(1)}")
            browser.close()
    except Exception as e:
        updates.append(f"Instahyre check skipped: {e}")
    return updates


def check_gmail_outcomes() -> dict:
    cfg = load_pipeline_config()
    terms = get_watch_terms(cfg)
    results = {"instahyre": check_instahyre_status(), "gmail_hits": []}

    token_file = BASE_DIR / "token.json"
    if token_file.exists():
        try:
            from gmail_client import scan_gmail_api
            hits = scan_gmail_api(terms, max_results=20)
            results["gmail_hits"].extend(hits)
        except Exception as e:
            print(f"[!] Gmail OAuth scan error: {e}")

    for acc in get_gmail_accounts(cfg):
        try:
            mail = imaplib.IMAP4_SSL("imap.gmail.com", timeout=15)
            mail.login(acc["email"], acc["password"])
            mail.select("inbox")
            for term in terms[:15]:
                typ, data = mail.search(None, f'(SUBJECT "{term}")')
                if typ == "OK" and data and data[0]:
                    ids = data[0].split()[-2:]
                    for mid in ids:
                        _, msg_data = mail.fetch(mid, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
                        hdr = msg_data[0][1].decode("utf-8", errors="ignore") if msg_data and msg_data[0] else ""
                        subj_m = re.search(r"Subject:\s*(.+)", hdr, re.I)
                        from_m = re.search(r"From:\s*(.+)", hdr, re.I)
                        subj = subj_m.group(1).strip() if subj_m else term
                        frm = from_m.group(1).strip() if from_m else ""
                        results["gmail_hits"].append({"subject": subj, "from": frm, "term": term})
                        if any(k in subj.lower() for k in ("interview", "shortlist", "assessment", "offer")):
                            log(term, "Reply Received", frm, subj)
            mail.logout()
        except Exception as e:
            print(f"[!] Gmail IMAP error ({acc['email']}): {e}")

    print(f"[status] Instahyre: {results['instahyre']} | Gmail hits: {len(results['gmail_hits'])}")
    return results


if __name__ == "__main__":
    print(json.dumps(check_gmail_outcomes(), indent=2))
