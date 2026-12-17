#!/usr/bin/env python3
"""
apply.py - Master Playwright Auto-Apply & Review Engine.
Supports:
- LinkedIn Easy Apply (multi-step modal filling + resume upload + review/submit)
- Naukri (one-click apply + chatbot drawer + external detection)
- Indeed (SmartApply popup/iframe + resume upload)
- Instahyre (one-click apply + confirmation)
- Greenhouse ATS API (direct POST submission)
Always captures screenshots in applications/ and updates hunter.db + job_tracker.csv.
"""

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

import requests

from config_loader import (
    APPLICATIONS_DIR,
    SESSIONS_DIR,
    find_resume_file,
    load_pipeline_config,
    load_profile,
)
from tracker import get_jobs, log, update_job_status


def _safe_attach_resume(container, resume_path: Path | None):
    if not resume_path or not resume_path.exists():
        return
    try:
        for finp in container.locator("input[type='file']").all():
            if not finp.input_value():
                finp.set_input_files(str(resume_path))
                print(f"    [Auto-Attach] Uploaded resume: {resume_path.name}")
    except Exception:
        pass


def _safe_slug(text: str, max_len: int = 32) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", (text or "item").strip()).strip("_")[:max_len] or "item"


def apply_instahyre(page, job_url: str, company: str, role: str, profile: dict, mode: str = "review") -> bool:
    target_url = job_url if "instahyre.com/job" in job_url else "https://www.instahyre.com/candidate/opportunities/?matching=true"
    page.goto(target_url, wait_until="domcontentloaded", timeout=45000)
    time.sleep(2.5)
    if "/login" in page.url.lower():
        print("[!] Instahyre login required. Run: python setup_auth.py --platform instahyre")
        return False
    if "opportunities" in page.url:
        card = page.locator(f".opportunity-card:has-text('{company}'), .job-card:has-text('{company}')").first
        if card.count() > 0 and card.is_visible():
            view_btn = card.locator("text='View job »'").first
            if view_btn.count() > 0 and view_btn.is_visible():
                view_btn.click()
                time.sleep(2)
    if "already applied" in page.content().lower():
        return True

    apply_button = None
    for sel in ("button:has-text('Apply')", "button:has-text('Interested')", "a:has-text('Apply')", ".btn-apply", "#apply-btn"):
        elem = page.locator(sel).first
        if elem.count() > 0 and elem.is_visible():
            apply_button = elem
            break
    if not apply_button:
        return False
    href = (apply_button.get_attribute("href") or "").lower()
    if href.startswith("http") and "instahyre.com" not in href:
        update_job_status(job_url, status="Ready to Apply (External)")
        return False

    safe_co = _safe_slug(company, 28)
    safe_ro = _safe_slug(role, 24)
    company_dir = APPLICATIONS_DIR / safe_co
    company_dir.mkdir(parents=True, exist_ok=True)

    apply_button.click()
    time.sleep(2)
    if any(tok in page.url.lower() for tok in ("/login", "/signup")) or page.locator("[ng-if='showSignupModal'], .application-modal-backdrop").count() > 0:
        print("[!] Instahyre signup/login modal detected — refresh session with: python setup_auth.py --platform instahyre")
        return False
    page.screenshot(path=str(company_dir / f"{safe_co}_{safe_ro}_instahyre_review.png"))
    if mode == "review":
        return True

    confirm_btn = page.locator("button:has-text('Send application'), button.btn-primary:has-text('Apply')").first
    if confirm_btn.count() > 0 and confirm_btn.is_visible():
        try:
            confirm_btn.click(timeout=5000)
            time.sleep(2.5)
        except Exception:
            pass
    page.screenshot(path=str(company_dir / f"{safe_co}_{safe_ro}_instahyre_submitted.png"))
    post_txt = (page.locator("body").inner_text() if page.locator("body").count() > 0 else "").lower()
    return any(tok in post_txt for tok in ("applied", "application sent", "already applied")) or (
        page.locator("#apply-btn, button:has-text('Apply')").count() == 0
    )


def apply_naukri(page, job_url: str, company: str, role: str, profile: dict, mode: str = "review", track: str = "all") -> bool:
    page.goto(job_url, wait_until="domcontentloaded", timeout=45000)
    time.sleep(2.5)
    body_low = page.content().lower()
    if "already applied" in body_low:
        return True
    apply_btn = page.locator("#apply-button, button:has-text('Apply'), a:has-text('Apply on company site')").first
    if apply_btn.count() == 0 or not apply_btn.is_visible():
        return False
    btn_txt = (apply_btn.inner_text() or "").lower()
    if "company site" in btn_txt or "external" in btn_txt:
        update_job_status(job_url, status="Ready to Apply (External)")
        return False

    safe_co = _safe_slug(company, 28)
    safe_ro = _safe_slug(role, 24)
    company_dir = APPLICATIONS_DIR / safe_co
    company_dir.mkdir(parents=True, exist_ok=True)
    if mode == "review":
        page.screenshot(path=str(company_dir / f"{safe_co}_{safe_ro}_naukri_review.png"))
        return True

    pages_before = len(page.context.pages)
    apply_btn.click()
    time.sleep(3.5)

    # If clicking Apply opened an external company tab, skip & mark external
    if len(page.context.pages) > pages_before:
        new_pg = page.context.pages[-1]
        new_url = (new_pg.url or "").lower()
        if "naukri.com" not in new_url:
            try:
                new_pg.close()
            except Exception:
                pass
            update_job_status(job_url, status="Ready to Apply (External)")
            return False

    drawer = page.locator("._chatBotContainer, .chatbot_Overlay, .apply-drawer").first
    if drawer.count() > 0 and drawer.is_visible():
        chat_input = drawer.locator("input[placeholder*='Type message'], input[type='text']").first
        if chat_input.count() > 0 and chat_input.is_visible():
            reason = (
                "Looking for QA automation and SDET engineering opportunities."
                if track == "testing"
                else f"Looking for impactful {profile.get('current_role', 'software engineering')} opportunities."
            )
            chat_input.fill(reason)
            chat_input.press("Enter")
            time.sleep(1.5)
        save_btn = drawer.locator("button:has-text('Save'), button:has-text('Save and Apply'), button:has-text('Submit'), .save-btn").first
        if save_btn.count() > 0 and save_btn.is_visible():
            save_btn.click()
            time.sleep(3)

    page.screenshot(path=str(company_dir / f"{safe_co}_{safe_ro}_naukri_submitted.png"))
    post_txt = (page.locator("body").inner_text() if page.locator("body").count() > 0 else "").lower()
    if any(tok in post_txt for tok in ("applied", "application submitted", "already applied", "you have applied")):
        return True
    # Also succeed if #apply-button disappeared after direct click
    return page.locator("#apply-button").count() == 0 or not page.locator("#apply-button").first.is_visible()


def _fill_linkedin_modal_fields(modal, profile: dict, resume_path: Path | None):
    _safe_attach_resume(modal, resume_path)
    full_name = (profile.get("name") or "").strip()
    first_name = full_name.split()[0] if full_name else ""
    last_name = full_name.split()[-1] if len(full_name.split()) > 1 else ""
    city = profile.get("current_city") or (profile.get("target_locations") or [""])[0]
    phone = str(profile.get("phone", "")).replace("+91-", "").replace("+91", "").strip()

    for inp in modal.locator("input[type='text'], input[type='tel'], input[type='number'], input:not([type])").all():
        try:
            if inp.input_value().strip():
                continue
            inp_id = inp.get_attribute("id") or ""
            label_text = ""
            if inp_id:
                lbl = modal.locator(f"label[for='{inp_id}']").first
                if lbl.count() > 0:
                    label_text = lbl.inner_text().strip().lower()
            if not label_text:
                label_text = inp.locator("xpath=..").first.inner_text().strip().lower()

            if any(w in label_text for w in ("current salary", "current ctc")):
                inp.fill(str(profile.get("current_ctc_lpa", 0)))
            elif any(w in label_text for w in ("expected salary", "expected ctc", "salary", "ctc", "compensation")):
                inp.fill(str(profile.get("expected_ctc_lpa", 0)))
            elif "notice" in label_text:
                inp.fill(str(profile.get("notice_period_days", 30)))
            elif any(w in label_text for w in ("experience", "years")):
                inp.fill(str(profile.get("total_experience_years", 0)))
            elif any(w in label_text for w in ("phone", "mobile")) and phone:
                inp.fill(phone)
            elif any(w in label_text for w in ("city", "location", "address")) and city:
                inp.fill(city)
            elif "first name" in label_text and first_name:
                inp.fill(first_name)
            elif "last name" in label_text and last_name:
                inp.fill(last_name)
            else:
                inp.fill("1")
        except Exception:
            continue

    for sel in modal.locator("select").all():
        try:
            curr = sel.input_value()
            if not curr or curr == "Select an option":
                opt_texts = [o.inner_text().strip() for o in sel.locator("option").all()]
                chosen = next((o for o in opt_texts if o.lower() in ("yes", "30 days", "immediate", "1 month", "0-30 days")), None)
                if not chosen:
                    chosen = next((o for o in opt_texts[1:] if o and "select" not in o.lower()), None)
                if chosen:
                    sel.select_option(label=chosen)
        except Exception:
            continue

    for fieldset in modal.locator("fieldset").all():
        try:
            legend = fieldset.locator("legend").first
            leg_text = legend.inner_text().strip().lower() if legend.count() > 0 else ""
            if any(w in leg_text for w in ("authorized", "commute", "relocate", "on-site", "bachelor", "degree", "comfortable", "hybrid")):
                yes_btn = fieldset.locator("label:has-text('Yes'), input[value='Yes']").first
                if yes_btn.count() > 0:
                    yes_btn.click()
            elif "sponsorship" in leg_text:
                no_btn = fieldset.locator("label:has-text('No'), input[value='No']").first
                if no_btn.count() > 0:
                    no_btn.click()
        except Exception:
            continue


def apply_linkedin_playwright(page, job_url: str, company: str, role: str, profile: dict, resume_path: Path | None, mode: str = "review") -> bool:
    m_id = re.search(r"currentJobId=(\d{9,})", job_url)
    if m_id:
        job_url = f"https://www.linkedin.com/jobs/view/{m_id.group(1)}/"
    page.goto(job_url, wait_until="domcontentloaded", timeout=45000)
    time.sleep(2.5)
    if any(p in page.url.lower() for p in ["/login", "/authwall", "/checkpoint"]):
        print("[!] LinkedIn login required. Run: python setup_auth.py --platform linkedin")
        return False

    body_text = page.locator("body").inner_text().lower()
    if "application submitted" in body_text or ("applied" in body_text and "view resume" in body_text):
        return True

    sel = (
        "a[aria-label*='Easy Apply to this job'], button[aria-label*='Easy Apply to this job'], "
        ".jobs-apply-button--top-card button, .jobs-s-apply button[aria-label*='Easy Apply'], a.jobs-apply-button"
    )
    easy_apply = None
    try:
        page.wait_for_selector(sel, timeout=6000)
        easy_apply = page.locator(sel).first
    except Exception:
        pass
    if not easy_apply or not easy_apply.is_visible():
        ext = page.locator("a[aria-label*='Apply on company website'], button[aria-label*='Apply on company website']").first
        if ext.count() > 0 and ext.is_visible():
            update_job_status(job_url, status="Ready to Apply (External)")
        return False

    easy_apply.click()
    time.sleep(2.5)
    company_dir = APPLICATIONS_DIR / re.sub(r"[^A-Za-z0-9_-]+", "_", company)
    company_dir.mkdir(parents=True, exist_ok=True)
    modal = page.locator("div[role='dialog'], dialog, .jobs-easy-apply-modal, .artdeco-modal").first
    try:
        modal.wait_for(state="visible", timeout=6000)
    except Exception:
        pass
    if not modal.is_visible():
        return False

    for _ in range(10):
        time.sleep(1.5)
        if not modal.is_visible():
            return True
        _fill_linkedin_modal_fields(modal, profile, resume_path)
        submit_btn = modal.locator("button:has-text('Submit application'), button[aria-label*='Submit application']").first
        review_btn = modal.locator("button:has-text('Review'), button[aria-label*='Review your application']").first
        next_btn = modal.locator("button:has-text('Next'), button[aria-label*='Continue to next step']").first

        if submit_btn.count() > 0 and submit_btn.is_visible():
            safe_co = _safe_slug(company, 28)
            safe_ro = _safe_slug(role, 24)
            page.screenshot(path=str(company_dir / f"{safe_co}_{safe_ro}_linkedin_review.png"))
            if mode == "review":
                return True
            submit_btn.click()
            time.sleep(3.5)
            page.screenshot(path=str(company_dir / f"{safe_co}_{safe_ro}_linkedin_submitted.png"))
            post_low = (page.locator("body").inner_text() if page.locator("body").count() > 0 else "").lower()
            return (not modal.is_visible()) or ("application submitted" in post_low) or ("your application was sent" in post_low)
        elif review_btn.count() > 0 and review_btn.is_visible():
            review_btn.click()
        elif next_btn.count() > 0 and next_btn.is_visible():
            next_btn.click()
        else:
            time.sleep(1.5)
            if not modal.is_visible():
                return True
    return False


def apply_indeed_playwright(page, job_url: str, company: str, role: str, profile: dict, resume_path: Path | None, mode: str = "review") -> bool:
    page.goto(job_url, wait_until="domcontentloaded", timeout=45000)
    time.sleep(2.5)
    if any(t in page.title().lower() or t in page.url.lower() for t in ("sign in", "/auth", "/login")):
        print("[i] Indeed auth required. Run: python setup_auth.py --platform indeed")
        return False

    body_text = page.locator("body").inner_text().lower()
    if any(w in body_text for w in ("you have applied", "application submitted", "applied on indeed", "you applied")):
        return True

    ext = page.locator("a:has-text('Apply on company site'), button:has-text('Apply on company site')").first
    if ext.count() > 0 and ext.is_visible():
        update_job_status(job_url, status="Ready to Apply (External)")
        return False

    apply_btn = page.locator("#indeedApplyButton, button#indeedApplyButton, button:has-text('Apply now'), button:has-text('Easily apply')").first
    if apply_btn.count() == 0 or not apply_btn.is_visible():
        return False

    company_dir = APPLICATIONS_DIR / re.sub(r"[^A-Za-z0-9_-]+", "_", company)
    company_dir.mkdir(parents=True, exist_ok=True)
    target_page = page
    try:
        with page.expect_popup(timeout=4000) as popup_info:
            apply_btn.click()
        target_page = popup_info.value
        target_page.wait_for_load_state("domcontentloaded")
    except Exception:
        pass

    city = profile.get("current_city") or (profile.get("target_locations") or [""])[0]
    for _ in range(10):
        time.sleep(1.8)
        ctx = target_page
        for f in target_page.frames:
            if any(w in (f.url or "").lower() or w in (f.name or "").lower() for w in ("indeedapply", "smartapply", "apply")):
                ctx = f
                break
        if any(w in target_page.locator("body").inner_text().lower() for w in ("application submitted", "successfully applied", "thank you for applying")):
            target_page.screenshot(path=str(company_dir / f"{company}_indeed_submitted.png"))
            return True
        _safe_attach_resume(ctx, resume_path)

        submit_btn = ctx.locator("button:has-text('Submit your application'), button:has-text('Submit application'), button:has-text('Submit')").first
        if submit_btn.count() > 0 and submit_btn.is_visible():
            if mode == "review":
                target_page.screenshot(path=str(company_dir / f"{company}_indeed_review.png"))
                return True
            submit_btn.click()
            time.sleep(3)
            target_page.screenshot(path=str(company_dir / f"{company}_indeed_submitted.png"))
            return True

        for inp in ctx.locator("input[type='text'], input[type='number'], input[type='tel']").all():
            try:
                if not inp.is_visible() or inp.input_value().strip():
                    continue
                lbl = (inp.get_attribute("aria-label") or inp.get_attribute("name") or "").lower()
                if "name" in lbl and profile.get("name"):
                    inp.fill(profile["name"])
                elif "phone" in lbl and profile.get("phone"):
                    inp.fill(str(profile["phone"]))
                elif "experience" in lbl or "years" in lbl:
                    inp.fill(str(profile.get("total_experience_years", 0)))
                elif "notice" in lbl:
                    inp.fill(str(profile.get("notice_period_days", 30)))
                elif "ctc" in lbl or "salary" in lbl:
                    inp.fill(str(profile.get("expected_ctc_lpa", 0)))
                elif ("city" in lbl or "location" in lbl) and city:
                    inp.fill(city)
            except Exception:
                continue

        review_btn = ctx.locator("button:has-text('Review your application'), button:has-text('Review')").first
        continue_btn = ctx.locator("button:has-text('Continue'), button:has-text('Next')").first
        if review_btn.count() > 0 and review_btn.is_visible():
            review_btn.click()
        elif continue_btn.count() > 0 and continue_btn.is_visible():
            continue_btn.click()
    return False


def apply_greenhouse(job_id: str, board_token: str, confirm: bool = False) -> bool:
    profile = load_profile(exit_on_missing=False)
    resume = find_resume_file(profile)
    if not resume or not resume.exists():
        print("[apply->greenhouse] Resume not found.")
        return False
    r = requests.get(f"https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs/{job_id}", timeout=10)
    if r.status_code != 200:
        return False
    name = (profile.get("name") or "Candidate").strip()
    if not confirm:
        print(f"[dry run] Ready to submit Greenhouse application for {r.json().get('title')}")
        return True
    with open(resume, "rb") as fh:
        resp = requests.post(
            f"https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs/{job_id}",
            files={"resume": fh},
            data={
                "first_name": name.split()[0],
                "last_name": " ".join(name.split()[1:]) or ".",
                "email": profile.get("email", ""),
                "phone": profile.get("phone", ""),
            },
            timeout=20,
        )
    return resp.status_code in (200, 201)


def apply_indeed(job_url: str, confirm: bool = False) -> bool:
    return run_single_url(job_url, mode="auto" if confirm else "review")


def apply_linkedin(job_url: str, confirm: bool = False) -> bool:
    return run_single_url(job_url, mode="auto" if confirm else "review")


def _resolve_job_resume(job: dict | None, fallback: Path | None) -> Path | None:
    if job:
        tr = (job.get("tailored_resume_path") or "").strip()
        if tr and Path(tr).exists():
            return Path(tr)
        try:
            from resume_customizer import customize_resume_for_job
            meta = customize_resume_for_job(job, persist_db=True)
            if meta.get("pdf_path") and Path(meta["pdf_path"]).exists():
                return Path(meta["pdf_path"])
        except Exception:
            pass
    return fallback


def run_single_url(job_url: str, mode: str = "review") -> bool:
    from playwright.sync_api import sync_playwright

    profile = load_profile(exit_on_missing=False)
    job = next((j for j in get_jobs(unapplied_only=False) if (j.get("url") or "").strip() == job_url.strip()), None)
    company = (job or {}).get("company") or "Company"
    role = (job or {}).get("title") or "Role"
    resume_path = _resolve_job_resume(job, find_resume_file(profile))
    low = job_url.lower()
    platform = "linkedin" if "linkedin" in low else ("naukri" if "naukri" in low else ("instahyre" if "instahyre" in low else "indeed"))
    session_file = SESSIONS_DIR / f"{platform}_state.json"
    storage_state = json.loads(session_file.read_text(encoding="utf-8")) if session_file.exists() else None

    with sync_playwright() as p:
        is_headless = False if platform in ("naukri", "indeed") else True
        try:
            browser = p.chromium.launch(channel="chrome", headless=is_headless, args=["--disable-blink-features=AutomationControlled", "--no-sandbox"])
        except Exception:
            browser = p.chromium.launch(headless=is_headless, args=["--disable-blink-features=AutomationControlled", "--no-sandbox"])
        ctx = browser.new_context(storage_state=storage_state, user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/128.0.0.0 Safari/537.36", viewport={"width": 1280, "height": 800})
        page = ctx.new_page()

        ok = False
        if platform == "linkedin":
            ok = apply_linkedin_playwright(page, job_url, company, role, profile, resume_path, mode=mode)
        elif platform == "naukri":
            ok = apply_naukri(page, job_url, company, role, profile, mode=mode)
        elif platform == "instahyre":
            ok = apply_instahyre(page, job_url, company, role, profile, mode=mode)
        else:
            ok = apply_indeed_playwright(page, job_url, company, role, profile, resume_path, mode=mode)
        browser.close()

    if ok and mode == "auto":
        update_job_status(job_url, status="Applied")
        log(company, "Applied", "", f"Direct Auto-Apply ({platform}) | role={role} | resume={resume_path.name if resume_path else 'default'}", job_url)
    return ok


def batch_apply(source_filter: str | None = None, limit: int = 10, confirm: bool = False, track: str = "all") -> dict:
    from playwright.sync_api import sync_playwright

    profile = load_profile(exit_on_missing=False)
    cfg = load_pipeline_config()
    resume_path = find_resume_file(profile)
    mode = "auto" if confirm else "review"
    delay_sec = int(cfg.get("pipeline", {}).get("delay_between_applications_seconds", 5))

    jobs = get_jobs(unapplied_only=True)
    applicable = []
    for j in jobs:
        u = (j.get("url") or "").strip()
        src = (j.get("source") or "").lower()
        st = (j.get("status") or "").lower()
        if not u.startswith("http") or "external" in st or "expired" in st:
            continue
        if "search" in u and "currentJobId=" not in u:
            continue
        if source_filter and source_filter.lower() not in src and source_filter.lower() not in u.lower():
            continue
        role_str = f"{j.get('title', '')} {j.get('tags', '')}".lower()
        if track == "testing" and not any(tk in role_str for tk in ("sdet", "qa", "test", "testing")):
            continue
        if track == "swe" and any(dk in role_str for dk in ("sdet", "qa tester", "qa automation")):
            continue
        applicable.append(j)
    applicable = applicable[:limit]

    if not applicable:
        print("[apply] No eligible unapplied jobs found.")
        return {"attempted": 0, "success": 0, "skipped": 0}

    results = {"attempted": 0, "success": 0, "skipped": 0}
    with sync_playwright() as p:
        for job in applicable:
            url = job["url"]
            co = job.get("company", "Company")
            title = job.get("title", "Role")
            low = url.lower()
            plat = "linkedin" if "linkedin" in low else ("naukri" if "naukri" in low else ("instahyre" if "instahyre" in low else ("indeed" if "indeed" in low else "")))
            if not plat:
                results["skipped"] += 1
                continue

            sf = SESSIONS_DIR / f"{plat}_state.json"
            if not sf.exists():
                print(f"[i] Skipping {plat} ({co}): run setup_auth.py --platform {plat}")
                results["skipped"] += 1
                continue

            storage_state = json.loads(sf.read_text(encoding="utf-8"))
            is_headless = False if plat in ("naukri", "indeed") else True
            try:
                browser = p.chromium.launch(channel="chrome", headless=is_headless, args=["--disable-blink-features=AutomationControlled", "--no-sandbox"])
            except Exception:
                browser = p.chromium.launch(headless=is_headless, args=["--disable-blink-features=AutomationControlled", "--no-sandbox"])
            ctx = browser.new_context(storage_state=storage_state, user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/128.0.0.0 Safari/537.36", viewport={"width": 1280, "height": 800})
            page = ctx.new_page()

            results["attempted"] += 1
            job_resume = _resolve_job_resume(job, resume_path)
            print(f"[apply->{plat}] {title} @ {co} ({mode}) | resume={job_resume.name if job_resume else 'default'}")
            ok = False
            try:
                if plat == "linkedin":
                    ok = apply_linkedin_playwright(page, url, co, title, profile, job_resume, mode=mode)
                elif plat == "naukri":
                    ok = apply_naukri(page, url, co, title, profile, mode=mode, track=track)
                elif plat == "instahyre":
                    ok = apply_instahyre(page, url, co, title, profile, mode=mode)
                elif plat == "indeed":
                    ok = apply_indeed_playwright(page, url, co, title, profile, job_resume, mode=mode)
            except Exception as e:
                print(f"[!] Apply error ({plat} / {co}): {e}")
                ok = False
            finally:
                browser.close()

            if ok:
                results["success"] += 1
                if mode == "auto":
                    update_job_status(url, status="Applied")
                    log(co, "Applied", "", f"Direct Auto-Apply ({plat}) | role={title} | resume={job_resume.name if job_resume else 'default'}", url)
            time.sleep(delay_sec)

    print(f"[apply] Done: {results}")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Playwright Auto-Apply Engine.")
    parser.add_argument("--platform", default=None, help="linkedin, naukri, indeed, instahyre")
    parser.add_argument("--mode", choices=["review", "auto"], default="review")
    parser.add_argument("--track", choices=["all", "swe", "testing"], default="all")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--url", default=None)
    args = parser.parse_args()
    if args.url:
        run_single_url(args.url, mode=args.mode)
    else:
        batch_apply(source_filter=args.platform, limit=args.limit, confirm=(args.mode == "auto"), track=args.track)
