#!/usr/bin/env python3
"""
linkedin_outreach.py - Automated LinkedIn Connection & Message Template Engine.
Reads extracted HR & employee contacts from hunter.db / company_contacts.csv,
renders personalized templates, and connects/messages on LinkedIn in review or auto mode.
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path

from config_loader import (
    OUTREACH_DIR,
    SESSIONS_DIR,
    load_pipeline_config,
    load_profile,
)
from rate_limiter import SafeRateLimiter, pick_user_agent
from tracker import get_contacts, get_jobs, log, update_contact_outreach


def _safe_filename(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_\-]+", "_", (text or "contact").strip()).strip("_")[:50] or "contact"


def truncate_note(text: str, max_chars: int = 280) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if len(cleaned) <= max_chars:
        return cleaned
    if max_chars <= 3:
        return cleaned[:max_chars]
    cut = cleaned[: max_chars - 3].rsplit(" ", 1)[0].strip() or cleaned[: max_chars - 3]
    return cut + "..."


def render_message_template(template: str, contact: dict, profile: dict, max_chars: int | None = None) -> str:
    contact_name = (contact.get("name") or contact.get("Contact Name") or "").strip()
    first_name = contact_name.split()[0] if contact_name and "company" not in contact_name.lower() else "there"

    cand_name = (profile.get("name") or "Candidate").strip()
    skills_list = [str(s).strip() for s in (profile.get("skills") or []) if str(s).strip()]
    top_skills = ", ".join(skills_list[:3]) or "Software Development"
    all_skills = ", ".join(skills_list[:5]) or top_skills

    values = {
        "contact_name": contact_name or "there",
        "contact_first_name": first_name,
        "contact_role": (contact.get("position") or contact.get("Contact Title") or "").strip() or "your team",
        "contact_title": (contact.get("position") or contact.get("Contact Title") or "").strip() or "your team",
        "company": (contact.get("company") or contact.get("Company") or "").strip() or "your company",
        "job_role": (contact.get("job_role") or contact.get("Job Role") or "").strip() or (profile.get("current_role") or "Software Engineer"),
        "job_url": (contact.get("job_url") or contact.get("Job URL") or "").strip(),
        "candidate_name": cand_name,
        "candidate_first_name": cand_name.split()[0] if cand_name else "Candidate",
        "candidate_role": (profile.get("current_role") or "Software Engineer").strip(),
        "experience_years": str(profile.get("total_experience_years", "")),
        "skills": all_skills,
        "top_skills": top_skills,
        "candidate_email": (profile.get("email") or "").strip(),
        "candidate_phone": (profile.get("phone") or "").strip(),
        "linkedin_url": (profile.get("linkedin_url") or "").strip(),
        "github_url": (profile.get("github_url") or "").strip(),
    }
    rendered = re.sub(r"\{([a-zA-Z0-9_]+)\}", lambda m: values.get(m.group(1), m.group(0)), template or "")
    rendered = re.sub(r"\n{3,}", "\n\n", rendered).strip()
    if max_chars is not None:
        rendered = truncate_note(rendered, max_chars=max_chars)
    return rendered


def _select_template(contact: dict, action_type: str, outreach_cfg: dict, custom_template: str | None = None) -> str:
    templates = outreach_cfg.get("templates", {})
    if custom_template:
        return templates.get(custom_template, custom_template)
    cat = (contact.get("category") or contact.get("Contact Category") or "").strip().lower()
    is_hr = cat in ("hr", "hiring manager")
    if action_type == "connect":
        return templates.get("hr_connect_note" if is_hr else "employee_connect_note", "")
    return templates.get("hr_message_template" if is_hr else "employee_message_template", "")


def _click_first_visible(locator_list) -> bool:
    for loc in locator_list:
        try:
            elem = loc.first
            if elem.count() > 0 and elem.is_visible():
                elem.click()
                return True
        except Exception:
            continue
    return False


def _send_linkedin_message(page, contact: dict, message_text: str, mode: str) -> str:
    OUTREACH_DIR.mkdir(parents=True, exist_ok=True)
    msg_btn = page.locator("main button:has-text('Message'), main a:has-text('Message'), button[aria-label^='Message ']").first
    if msg_btn.count() == 0 or not msg_btn.is_visible():
        return "Failed"
    msg_btn.click()
    time.sleep(2)

    subject_inp = page.locator("input[name='subject'], input[placeholder*='Subject']").first
    if subject_inp.count() > 0 and subject_inp.is_visible():
        subject_inp.fill(f"{contact.get('job_role') or 'Opportunity'} at {contact.get('company')}"[:100])

    box = page.locator("div.msg-form__contenteditable[contenteditable='true'], div[role='textbox'][contenteditable='true']").first
    if box.count() == 0 or not box.is_visible():
        return "Failed"
    box.click()
    box.fill(message_text)
    time.sleep(1)

    base = f"{_safe_filename(contact.get('company'))}_{_safe_filename(contact.get('name'))}"
    if mode == "review":
        page.screenshot(path=str(OUTREACH_DIR / f"{base}_message_review.png"))
        return "Message Previewed"

    send_btn = page.locator("button.msg-form__send-button, button[type='submit']:has-text('Send')").first
    if send_btn.count() == 0 or not send_btn.is_visible():
        return "Failed"
    send_btn.click()
    time.sleep(2.5)
    page.screenshot(path=str(OUTREACH_DIR / f"{base}_message_sent.png"))
    return "Message Sent"


def _visible_invite_root(page):
    """Return the visible LinkedIn invitation modal (skipping hidden video-js dialogs) or page if on /preload/custom-invite/."""
    if "/custom-invite/" in (page.url or "").lower():
        return page
    for sel in (
        "[role='dialog']:has(button:has-text('Add a note'))",
        "[role='dialog']:has(button:has-text('Send without a note'))",
        "[role='dialog']:has(button:has-text('Send'))",
        "[role='dialog']:has(textarea)",
        ".artdeco-modal:has(button:has-text('Add a note'))",
        ".artdeco-modal:has(button:has-text('Send'))",
    ):
        loc = page.locator(sel).first
        try:
            if loc.count() > 0 and loc.is_visible():
                return loc
        except Exception:
            continue
    return None


def _is_top_card_pending(top_card) -> bool:
    try:
        pend = top_card.locator("button:text-is('Pending'), a:text-is('Pending'), [aria-label^='Pending']").first
        return pend.count() > 0 and pend.is_visible()
    except Exception:
        return False


def _send_linkedin_connection(page, contact: dict, note_text: str, send_note: bool, mode: str) -> str:
    OUTREACH_DIR.mkdir(parents=True, exist_ok=True)
    profile_url = (contact.get("linkedin_url") or page.url or "").strip()
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(500)

    main_section = page.locator("main").first
    top_card = main_section.locator("section").first
    if top_card.count() == 0:
        top_card = main_section

    if _is_top_card_pending(top_card):
        return "Already Pending"

    first_name = (contact.get("name") or "").strip().split()[0] if (contact.get("name") or "").strip() else ""
    connect_locators = []
    if first_name and len(first_name) >= 2:
        connect_locators.extend([
            top_card.locator(f"button[aria-label^='Invite {first_name}'][aria-label*='to connect']"),
            top_card.locator(f"a[aria-label^='Invite {first_name}'][aria-label*='to connect']"),
        ])
    connect_locators.extend([
        top_card.locator("button[aria-label^='Invite '][aria-label*='to connect']"),
        top_card.locator("a[aria-label^='Invite '][aria-label*='to connect']"),
        top_card.locator("a[href*='/preload/custom-invite/']"),
        top_card.locator("button:text-is('Connect')"),
        top_card.locator("a:text-is('Connect')"),
    ])

    invite_href = ""
    clicked = False
    for loc in connect_locators:
        try:
            el = loc.first
            if el.count() > 0 and el.is_visible():
                invite_href = (el.get_attribute("href") or "").strip()
                if invite_href and "/custom-invite/" in invite_href:
                    target_invite = ("https://www.linkedin.com" + invite_href) if invite_href.startswith("/") else invite_href
                    page.goto(target_invite, wait_until="domcontentloaded", timeout=25000)
                    time.sleep(1.5)
                else:
                    el.click()
                clicked = True
                break
        except Exception:
            continue

    if not clicked:
        more_btn = top_card.locator("button[aria-label='More'], button[aria-label='More actions'], button:text-is('More')").first
        if more_btn.count() > 0 and more_btn.is_visible():
            more_btn.click()
            time.sleep(1.0)
            dd_selectors = [
                "[role='menu']:visible a[href*='/custom-invite/']",
                "[role='menu']:visible [aria-label^='Invite '][aria-label*='to connect']",
                "[role='menu']:visible [role='menuitem']:has-text('Connect')",
                "[role='menu']:visible a:text-is('Connect')",
                "[role='menu']:visible button:text-is('Connect')",
                "div.artdeco-dropdown__content:visible [role='button']:has-text('Connect')",
                "div.artdeco-dropdown__content:visible li:has-text('Connect')",
            ]
            if first_name and len(first_name) >= 2:
                dd_selectors.insert(0, f"[role='menu']:visible [aria-label^='Invite {first_name}'][aria-label*='to connect']")
            for sel in dd_selectors:
                try:
                    el = page.locator(sel).first
                    if el.count() > 0 and el.is_visible():
                        invite_href = (el.get_attribute("href") or "").strip()
                        if invite_href and "/custom-invite/" in invite_href:
                            target_invite = ("https://www.linkedin.com" + invite_href) if invite_href.startswith("/") else invite_href
                            page.goto(target_invite, wait_until="domcontentloaded", timeout=25000)
                            time.sleep(1.5)
                        else:
                            el.click()
                        clicked = True
                        break
                except Exception:
                    continue

    if not clicked:
        return "Failed"

    time.sleep(1.5)
    invite_root = _visible_invite_root(page)
    if invite_root is None and invite_href and "/custom-invite/" in invite_href:
        target_invite = ("https://www.linkedin.com" + invite_href) if invite_href.startswith("/") else invite_href
        page.goto(target_invite, wait_until="domcontentloaded", timeout=25000)
        time.sleep(1.5)
        invite_root = _visible_invite_root(page)

    base = f"{_safe_filename(contact.get('company'))}_{_safe_filename(contact.get('name'))}"

    if invite_root is not None:
        if send_note and note_text:
            capped_note = truncate_note(note_text, max_chars=195)
            add_note = invite_root.locator("button:has-text('Add a note'), button[aria-label*='Add a note']").first
            if add_note.count() > 0 and add_note.is_visible():
                add_note.click()
                time.sleep(1.0)
                body_now = (page.locator("body").inner_text() if page.locator("body").count() > 0 else "").lower()
                ta = invite_root.locator("textarea[name='message'], textarea#custom-message, textarea:visible").first
                if "0 personalized invitations remaining" in body_now or ta.count() == 0 or not ta.is_visible():
                    cancel_btn = invite_root.locator("button[aria-label='Cancel adding a note'], button:has-text('Cancel')").first
                    if cancel_btn.count() > 0 and cancel_btn.is_visible():
                        cancel_btn.click()
                        time.sleep(0.8)
                else:
                    ta.fill(capped_note)
                    time.sleep(0.8)
                    send_with_note = invite_root.locator("button[aria-label*='Send invitation'], button:has-text('Send'):not(:has-text('without'))").first
                    if send_with_note.count() > 0 and send_with_note.is_disabled():
                        cancel_btn = invite_root.locator("button[aria-label='Cancel adding a note'], button:has-text('Cancel')").first
                        if cancel_btn.count() > 0 and cancel_btn.is_visible():
                            cancel_btn.click()
                            time.sleep(0.8)

        if mode == "review":
            page.screenshot(path=str(OUTREACH_DIR / f"{base}_connect_review.png"))
            dismiss = invite_root.locator("button[aria-label='Dismiss'], button:has-text('Cancel')").first
            if dismiss.count() > 0 and dismiss.is_visible():
                dismiss.click()
            return "Connection Previewed"

        sent = _click_first_visible([
            invite_root.locator("button[aria-label*='Send invitation']:not([disabled])"),
            invite_root.locator("button:has-text('Send'):not(:has-text('without')):not([disabled])"),
            invite_root.locator("button:has-text('Send without a note'):not([disabled])"),
            invite_root.locator("button:has-text('Send now'):not([disabled])"),
        ])
        if not sent:
            return "Failed"
        time.sleep(2.5)
        email_inp = page.locator("input[name='email']:visible, input[type='email']:visible").first
        if email_inp.count() > 0 and email_inp.is_visible():
            return "Failed"
        # Verify on target profile that Pending now appears
        if profile_url and "/in/" in profile_url:
            page.goto(profile_url, wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(1500)
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_timeout(500)
        top_after = page.locator("main section").first
        if _is_top_card_pending(top_after):
            page.screenshot(path=str(OUTREACH_DIR / f"{base}_connect_sent.png"))
            return "Connection Sent"
        page.screenshot(path=str(OUTREACH_DIR / f"{base}_connect_review.png"))
        return "Failed"

    # Direct connect without modal: verify top_card actually transitioned to Pending
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(800)
    if mode != "review" and _is_top_card_pending(top_card):
        page.screenshot(path=str(OUTREACH_DIR / f"{base}_connect_sent.png"))
        return "Connection Sent"
    page.screenshot(path=str(OUTREACH_DIR / f"{base}_connect_review.png"))
    return "Connection Previewed" if mode == "review" else "Failed"


def run_outreach(
    mode: str | None = None,
    action: str = "all",
    category: str = "all",
    company: str | None = None,
    limit: int | None = None,
    custom_template: str | None = None,
    headless: bool | None = None,
) -> dict:
    from playwright.sync_api import sync_playwright

    profile = load_profile(exit_on_missing=False)
    cfg = load_pipeline_config()
    outreach_cfg = cfg.get("linkedin_outreach", {})
    eff_mode = mode or outreach_cfg.get("mode", "review")
    eff_headless = outreach_cfg.get("headless", True) if headless is None else headless
    max_connect = limit if limit is not None else int(outreach_cfg.get("max_connect_per_run", 10))
    max_messages = limit if limit is not None else int(outreach_cfg.get("max_messages_per_run", 10))
    delay_sec = int(outreach_cfg.get("delay_between_actions_seconds", 8))
    send_note = bool(outreach_cfg.get("send_note_with_connect", True))
    max_note_chars = min(int(outreach_cfg.get("max_note_chars", 195)), 195)
    allowed_cats = {c.lower() for c in outreach_cfg.get("target_categories", ["HR", "Hiring Manager", "Employee"])}

    sf = SESSIONS_DIR / "linkedin_state.json"
    if not sf.exists():
        print("[!] LinkedIn session not found. Run: python setup_auth.py --platform linkedin")
        return {"connected": 0, "messaged": 0, "previewed": 0, "skipped": 0, "failed": 0}

    # Backfill job role/url lookup
    comp_jobs = {}
    for j in get_jobs(unapplied_only=False):
        co_l = (j.get("company") or "").strip().lower()
        if co_l and co_l not in comp_jobs:
            comp_jobs[co_l] = j

    candidates = []
    for c in get_contacts(company=company):
        li_url = (c.get("linkedin_url") or "").strip()
        if "/in/" not in li_url:
            continue
        cat_l = (c.get("category") or "employee").strip().lower()
        if category == "hr" and cat_l not in ("hr", "hiring manager"):
            continue
        if category == "employee" and cat_l != "employee":
            continue
        if category == "all" and allowed_cats and cat_l not in allowed_cats:
            continue
        status = (c.get("outreach_status") or "").strip()
        if action == "connect" and status in ("Connection Sent", "Already Pending", "Connected", "Message Sent"):
            continue
        if action == "message" and status == "Message Sent":
            continue
        if action == "all" and status in ("Connection Sent", "Already Pending", "Message Sent"):
            continue
        if not c.get("job_role") and c.get("company", "").lower() in comp_jobs:
            c["job_role"] = comp_jobs[c["company"].lower()].get("title", "")
            c["job_url"] = comp_jobs[c["company"].lower()].get("url", "")
        candidates.append(c)

    if not candidates:
        print("[i] No eligible LinkedIn contacts pending outreach.")
        return {"connected": 0, "messaged": 0, "previewed": 0, "skipped": 0, "failed": 0}

    stats = {"connected": 0, "messaged": 0, "previewed": 0, "skipped": 0, "failed": 0}
    storage_state = json.loads(sf.read_text(encoding="utf-8"))
    limiter = SafeRateLimiter(cfg.get("safety", {}))

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome", headless=eff_headless, args=["--disable-blink-features=AutomationControlled", "--no-sandbox"])
        except Exception:
            browser = p.chromium.launch(headless=eff_headless, args=["--disable-blink-features=AutomationControlled", "--no-sandbox"])
        ctx = browser.new_context(storage_state=storage_state, user_agent=pick_user_agent(), viewport={"width": 1280, "height": 800})
        page = ctx.new_page()

        for c in candidates:
            if stats["connected"] >= max_connect and stats["messaged"] >= max_messages:
                break
            if not limiter.before_request("linkedin_outreach"):
                break
            li_url = c["linkedin_url"].strip()
            print(f"[linkedin-outreach] {c.get('name')} ({c.get('category')}) @ {c.get('company')}")
            try:
                page.goto(li_url, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(1600)
                if not limiter.check_page("linkedin_outreach", page):
                    break
            except Exception:
                stats["failed"] += 1
                continue

            if any(tok in page.url.lower() for tok in ("/login", "/authwall", "/checkpoint")):
                print("[!] LinkedIn session expired. Run: python setup_auth.py --platform linkedin")
                break

            main_text = page.locator("main").first.inner_text() if page.locator("main").count() > 0 else ""
            is_first = bool(re.search(r"\b1st\b", main_text[:800]))
            new_status, used_msg = "", ""

            if is_first and action in ("message", "all"):
                if stats["messaged"] >= max_messages:
                    stats["skipped"] += 1
                    continue
                tmpl = _select_template(c, "message", outreach_cfg, custom_template=custom_template)
                used_msg = render_message_template(tmpl, c, profile)
                new_status = _send_linkedin_message(page, c, used_msg, eff_mode)
                if new_status == "Message Sent":
                    stats["messaged"] += 1
                    log(c["company"], "DM Sent", c["name"], "LinkedIn message", li_url)
                elif new_status == "Message Previewed":
                    stats["previewed"] += 1
                else:
                    stats["failed"] += 1
            elif is_first and action == "connect":
                new_status = "Connected"
                stats["skipped"] += 1
            elif action == "message":
                stats["skipped"] += 1
                continue
            else:
                if stats["connected"] >= max_connect:
                    stats["skipped"] += 1
                    continue
                tmpl = _select_template(c, "connect", outreach_cfg, custom_template=custom_template)
                used_msg = render_message_template(tmpl, c, profile, max_chars=max_note_chars) if send_note else ""
                new_status = _send_linkedin_connection(page, c, used_msg, send_note, eff_mode)
                if new_status == "Connection Sent":
                    stats["connected"] += 1
                    log(c["company"], "Connection Sent", c["name"], used_msg[:80], li_url)
                elif new_status == "Connection Previewed":
                    stats["previewed"] += 1
                elif new_status == "Already Pending":
                    stats["skipped"] += 1
                else:
                    stats["failed"] += 1

            if new_status and c.get("id"):
                update_contact_outreach(
                    c["id"],
                    outreach_status=new_status,
                    message_used=used_msg,
                    connection_degree="1st" if is_first else c.get("connection_degree", ""),
                    dm_sent=(new_status in ("Message Sent", "Connection Sent")),
                )
            time.sleep(delay_sec)

        browser.close()

    print(f"[linkedin-outreach] Finished: {stats}")
    return stats


if __name__ == "__main__":
    cfg = load_pipeline_config().get("linkedin_outreach", {})
    parser = argparse.ArgumentParser(description="LinkedIn connection & message template automation.")
    parser.add_argument("--mode", choices=["review", "auto"], default=cfg.get("mode", "review"))
    parser.add_argument("--action", choices=["connect", "message", "all"], default="all")
    parser.add_argument("--category", choices=["all", "hr", "employee"], default="all")
    parser.add_argument("--company", default=None)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--template", default=None)
    parser.add_argument("--visible", action="store_true")
    args = parser.parse_args()
    run_outreach(
        mode=args.mode, action=args.action, category=args.category,
        company=args.company, limit=args.limit, custom_template=args.template,
        headless=False if args.visible else None,
    )
