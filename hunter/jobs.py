#!/usr/bin/env python3
"""
jobs.py - Master Free Multi-Platform Job Scraper & Fitness Scorer.
Combines:
1. Playwright live scrapers across 7 portals (Naukri, LinkedIn, Indeed, Instahyre, Cutshort, Foundit, Wellfound)
2. Dynamic fitness scoring (0-98%), job age, experience, senior-title, location & conflict filtering
3. Optional python-jobspy Indeed API scraper + pre-filtered fresher browse links
Saves all extracted jobs to SQLite (data/hunter.db), job_tracker.csv, and multi_platform_search.json.
"""

import argparse
import json
import re
import ssl
import sys
import urllib.parse
import warnings
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus

import urllib3

ssl._create_default_https_context = ssl._create_unverified_context
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
warnings.filterwarnings("ignore", message="Unverified HTTPS request")

from config import TARGET_LOCATIONS
from config_loader import (
    SEARCH_CACHE_PATH,
    SESSIONS_DIR,
    expand_location_terms,
    load_pipeline_config,
    load_profile,
)
from rate_limiter import SafeRateLimiter, pick_user_agent
from tracker import _sync_jobs_to_csv, get_jobs, save_job, update_job_description

REMOTE_TERMS = ("remote", "work from home", "wfh")

_SENIOR_KEYWORDS = [
    r"\bsenior\b", r"\bsr\.?\b", r"\blead\b", r"\bprincipal\b", r"\bstaff\b",
    r"\barchitect\b", r"\bmanager\b", r"\bmanagement\b", r"\bdirector\b", r"\bvp\b",
    r"\bhead\b", r"\bavp\b", r"\bchief\b", r"\b[5-9]\+\s*yr", r"\b[1-9][0-9]\+\s*yr",
    r"\b[5-9]\+\s*year", r"\b[1-9][0-9]\+\s*year",
    r"5\s*[\-–]\s*[0-9]+\s*year", r"[5-9]\s*to\s*[0-9]+\s*year",
]
_SENIOR_RE = re.compile("|".join(_SENIOR_KEYWORDS), re.IGNORECASE)

FRESHER_ROLES = [
    "fresher software engineer",
    "junior python developer",
    "junior backend developer",
    "entry level software engineer",
    "software engineer",
    "backend developer",
    "python developer",
    "full stack developer",
]


def is_senior(title: str) -> bool:
    return bool(_SENIOR_RE.search(title or ""))


def filter_fresher(jobs: list[dict]) -> list[dict]:
    fresh = [j for j in jobs if not is_senior(j.get("title", ""))]
    removed = len(jobs) - len(fresh)
    if removed:
        print(f"  [filter] removed {removed} senior/experienced roles")
    return fresh


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _is_within_max_age(posted_text: str, max_days: int = 3) -> bool:
    txt = (posted_text or "").strip().lower()
    if not txt:
        return True
    if max_days <= 1:
        if any(w in txt for w in ["week", "month", "year ago", "years ago", "30+", "15+"]):
            return False
        if re.search(r"\b([2-9]|\d{2,})\s*\+?\s*days?\b", txt):
            return False

    day_m = re.search(r"\b(\d+)\s*\+?\s*days?\b", txt)
    if day_m and int(day_m.group(1)) > max_days:
        return False

    iso_m = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", txt)
    if iso_m:
        try:
            dt = datetime.strptime(iso_m.group(1), "%Y-%m-%d").date()
            return (datetime.now().date() - dt).days <= max_days
        except ValueError:
            pass
    return True


def _exceeds_max_experience(text: str, max_exp: float) -> bool:
    lower_text = (text or "").lower()
    for min_s, _ in re.findall(r"(\d+)\s*(?:-|to|–|—)?\s*(\d+)?\s*(?:\+)?\s*(?:years?|yrs?)", lower_text):
        try:
            if int(min_s) > max_exp + 1:
                return True
        except ValueError:
            pass
    return False


def _passes_common_filters(title: str, full_text: str, track: str, search_cfg: dict) -> bool:
    lower_text = full_text.lower()
    if search_cfg.get("exclude_remote", False) and any(r in lower_text for r in REMOTE_TERMS):
        return False

    for conflict in search_cfg.get("conflicting_skills", []):
        cs = str(conflict).strip().lower()
        if cs and re.search(rf"(?<![a-z0-9]){re.escape(cs)}(?![a-z0-9])", lower_text):
            return False

    if search_cfg.get("exclude_senior_titles", True):
        max_exp = float(search_cfg.get("max_experience_years", 3))
        if max_exp <= 4 and re.search(
            r"\b(sr\.?|senior|lead|principal|architect|manager|management|staff|director|vp|head|avp)\b",
            title,
            re.I,
        ):
            return False

    if track == "testing" and not re.search(
        r"\b(sdet|qa|sqa|test|tester|testing|quality\s*assurance|selenium|playwright|cypress)\b",
        title,
        re.I,
    ):
        return False

    non_target = (
        r"\b(video creator|video editor|animator|graphic designer|telecaller|"
        r"bpo|kpo|content writer|seo|digital marketing|civil|highway|site engineer"
        + ("" if track in ("testing", "all") else "|manual tester|qa tester")
        + r")\b"
    )
    if re.search(non_target, title, re.I):
        return False

    max_exp = float(search_cfg.get("max_experience_years", 3))
    if not any(w in lower_text for w in ["intern", "internship", "trainee", "fresher"]):
        if _exceeds_max_experience(lower_text, max_exp):
            return False
    return True


def _matches_location(loc_text: str, card_text: str, loc_terms: list, allow_remote: bool) -> bool:
    if not loc_terms:
        return True
    combined = f"{loc_text} {card_text}".lower()
    if allow_remote and "remote" in combined:
        return True
    return any(term in combined for term in loc_terms)


def calculate_fitness(text: str, track: str, profile: dict, search_cfg: dict) -> int:
    text_lower = (text or "").lower()
    if not _passes_common_filters(text, text, track, search_cfg):
        return 0
    if track == "all":
        return max(
            calculate_fitness(text, "swe", profile, search_cfg),
            calculate_fitness(text, "testing", profile, search_cfg),
        )

    user_skills = [str(s).lower() for s in profile.get("skills", []) if str(s).strip()]
    user_keywords = [str(k).lower() for k in profile.get("search_strategy", {}).get("keywords", []) if str(k).strip()]
    user_roles = [str(r).lower() for r in profile.get("search_strategy", {}).get("target_roles", []) if str(r).strip()]

    score = 40
    matched_skills = 0
    for sk in set(user_skills + user_keywords):
        if sk and re.search(rf"\b{re.escape(sk)}\b", text_lower):
            matched_skills += 1
    score += min(matched_skills * 10, 40)

    if any(r in text_lower for r in user_roles):
        score += 12

    if track == "testing":
        testing_terms = ["sdet", "qa", "sqa", "testing", "selenium", "playwright", "cypress", "pytest", "api testing"]
        if any(t in text_lower for t in testing_terms):
            score += 10
        elif matched_skills == 0:
            return 0
    else:
        if any(w in text_lower for w in ["software", "developer", "engineer", "backend", "full stack", "fullstack", "frontend"]):
            score += 8

    return min(score, 98) if matched_skills > 0 or any(r in text_lower for r in user_roles) else 0


def _launch_chrome_context(p, session_filename: str | None = None, headless: bool = True):
    launch_args = ["--disable-blink-features=AutomationControlled", "--no-sandbox"]
    try:
        browser = p.chromium.launch(channel="chrome", headless=headless, args=launch_args)
    except Exception:
        browser = p.chromium.launch(headless=headless, args=launch_args)

    storage_state = None
    if session_filename:
        sf = SESSIONS_DIR / session_filename
        if sf.exists():
            try:
                storage_state = json.loads(sf.read_text(encoding="utf-8"))
            except Exception:
                pass
    context = browser.new_context(
        storage_state=storage_state,
        user_agent=pick_user_agent(),
        viewport={"width": 1280, "height": 800},
    )
    return browser, context


def _get_role_terms(profile: dict, track: str) -> list:
    if track == "testing":
        return ["SDET", "QA Automation Engineer", "Software Test Engineer"]
    roles = profile.get("search_strategy", {}).get("target_roles") or []
    return roles[:4] if roles else ["Software Engineer", "Backend Developer", "Full Stack Developer"]


def _get_primary_city(profile: dict, search_cfg: dict) -> str:
    locs = search_cfg.get("target_locations") or profile.get("target_locations") or []
    for l in locs:
        if str(l).strip().lower() != "remote":
            return str(l).strip()
    return profile.get("current_city") or "Bangalore"


def _existing_urls() -> set[str]:
    return {(j.get("url") or "").strip() for j in get_jobs(unapplied_only=False) if j.get("url")}


def search_naukri(p, target_count: int, track: str, profile: dict, search_cfg: dict, limiter: SafeRateLimiter | None = None) -> list[dict]:
    limiter = limiter or SafeRateLimiter()
    target_count = limiter.cap_job_target(target_count)
    print(f"[*] Searching Naukri (safe target {target_count}, track '{track}')...")
    results, seen = [], set()
    tracked_urls = _existing_urls()
    browser, context = _launch_chrome_context(p, "naukri_state.json", headless=True)
    page = context.new_page()

    custom = search_cfg.get("custom_queries", {}).get("naukri") or []
    city_slug = _slugify(_get_primary_city(profile, search_cfg))
    exp_int = max(0, int(round(float(profile.get("total_experience_years", 1)))))
    cfg_age = max(1, int(search_cfg.get("max_job_age_days", 3)))
    age_passes = [cfg_age] if cfg_age >= 3 else [cfg_age, 3, 7]

    loc_terms = expand_location_terms(search_cfg.get("target_locations") or profile.get("target_locations"))
    allow_remote = not search_cfg.get("exclude_remote", False)
    min_fit = int(search_cfg.get("minimum_fitness_score", 50))

    for pass_age in age_passes:
        if len(results) >= target_count or not limiter.can_request("naukri"):
            break
        queries = custom or [
            f"https://www.naukri.com/{_slugify(role)}-jobs-in-{city_slug}?experience={exp_int}&jobAge={pass_age}"
            for role in _get_role_terms(profile, track)
        ]

        for b_url in queries:
            if len(results) >= target_count or not limiter.before_request("naukri"):
                break
            try:
                page.goto(b_url, wait_until="domcontentloaded", timeout=35000)
                if not limiter.check_page("naukri", page):
                    break
                try:
                    page.wait_for_selector(".srp-jobtuple-wrapper, .cust-job-tuple", timeout=7000)
                except Exception:
                    pass
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                page.wait_for_timeout(1200)

                for t in page.locator(".srp-jobtuple-wrapper, .cust-job-tuple").all():
                    if len(results) >= target_count:
                        break
                    try:
                        day_elem = t.locator(".job-post-day").first
                        day_text = day_elem.inner_text().strip() if day_elem.count() > 0 else ""
                        if not _is_within_max_age(day_text, pass_age):
                            continue
                        title_elem = t.locator("a.title").first
                        title = title_elem.inner_text().strip()
                        direct_url = title_elem.get_attribute("href")
                        comp = t.locator("a.comp-name").first.inner_text().strip()
                        exp = t.locator(".exp-wrap").first.inner_text().strip() if t.locator(".exp-wrap").count() > 0 else ""
                        loc = t.locator(".loc-wrap").first.inner_text().strip() if t.locator(".loc-wrap").count() > 0 else ""
                        desc = t.locator(".job-desc").first.inner_text().strip() if t.locator(".job-desc").count() > 0 else ""
                        tags = [x.inner_text().strip() for x in t.locator(".tags-gt li").all()]

                        if not direct_url or "job-listings" not in direct_url:
                            continue
                        clean_url = direct_url.split("?")[0]
                        if clean_url in seen or clean_url in tracked_urls:
                            continue
                        if not _matches_location(loc, f"{title} {desc} {' '.join(tags)}", loc_terms, allow_remote):
                            continue

                        fit = calculate_fitness(f"{title} {exp} {desc} {' '.join(tags)}", track, profile, search_cfg)
                        if fit >= min_fit:
                            seen.add(clean_url)
                            results.append({
                                "platform": "Naukri", "company": comp, "role": title, "url": clean_url,
                                "location": loc or _get_primary_city(profile, search_cfg), "exp": exp,
                                "posted": day_text or f"Within {pass_age} day(s)", "fitness_score": fit,
                                "fitness": f"{fit}% Fit", "tags": tags[:4],
                                "description": f"{title} | {exp} | {desc} | {' '.join(tags)}".strip(" |"),
                            })
                    except Exception:
                        continue
            except Exception as e:
                print(f"[!] Naukri warning: {e}")
        if custom:
            break

    browser.close()
    print(f"[+] Naukri: {len(results)} qualifying jobs")
    return results


def _parse_linkedin_card_lines(card_text: str, default_city: str) -> tuple[str, str, str, str]:
    lines = [re.sub(r"\s*\(Verified job\)\s*$", "", l.strip(), flags=re.I).strip() for l in card_text.splitlines() if l.strip()]
    cleaned = []
    for ln in lines:
        if ln in ("·", "•") or ln.lower().startswith("be an early applicant") or ln.lower().startswith("promoted") or ln.lower().startswith("posted "):
            continue
        if cleaned and ln == cleaned[0]:
            continue
        cleaned.append(ln)
    title = cleaned[0] if cleaned else "Software Engineer"
    comp = cleaned[1] if len(cleaned) > 1 else "Company"
    loc = cleaned[2] if len(cleaned) > 2 else default_city
    if re.search(r"(\d+\s*(?:hours?|days?|minutes?|weeks?)\s+ago|INR|LPA|\$|actively reviewing)", loc, re.I):
        loc = default_city
    posted_m = re.search(r"(\d+\s*\+?\s*(?:minutes?|hours?|days?|weeks?|months?)\s+ago)", card_text, re.I)
    return title, comp, loc, (posted_m.group(1) if posted_m else "")


def search_linkedin(p, target_count: int, track: str, profile: dict, search_cfg: dict, limiter: SafeRateLimiter | None = None) -> list[dict]:
    limiter = limiter or SafeRateLimiter()
    target_count = limiter.cap_job_target(target_count)
    print(f"[*] Searching LinkedIn (safe target {target_count}, track '{track}')...")
    results, seen = [], set()
    tracked_urls = _existing_urls()
    browser, context = _launch_chrome_context(p, "linkedin_state.json", headless=True)
    page = context.new_page()

    custom = search_cfg.get("custom_queries", {}).get("linkedin") or []
    city_primary = _get_primary_city(profile, search_cfg)
    city_q = urllib.parse.quote(f"{city_primary}, India" if "india" not in city_primary.lower() else city_primary)
    cfg_age = max(1, int(search_cfg.get("max_job_age_days", 3)))
    age_passes = [cfg_age] if cfg_age >= 3 else [cfg_age, 3]
    wt_param = "&f_WT=1%2C3" if search_cfg.get("exclude_remote", False) else ""

    loc_terms = expand_location_terms(search_cfg.get("target_locations") or profile.get("target_locations"))
    allow_remote = not search_cfg.get("exclude_remote", False)
    min_fit = int(search_cfg.get("minimum_fitness_score", 50))

    for pass_age in age_passes:
        if len(results) >= target_count or not limiter.can_request("linkedin"):
            break
        max_age_sec = pass_age * 86400
        queries = custom or [
            f"https://www.linkedin.com/jobs/search/?keywords={urllib.parse.quote(role)}&location={city_q}&f_TPR=r{max_age_sec}{wt_param}"
            for role in _get_role_terms(profile, track)[:3]
        ]

        for q_url in queries:
            if len(results) >= target_count or not limiter.before_request("linkedin"):
                break
            try:
                page.goto(q_url, wait_until="domcontentloaded", timeout=35000)
                if not limiter.check_page("linkedin", page):
                    break
                page.wait_for_timeout(2000)
                page.mouse.wheel(0, 1500)
                page.wait_for_timeout(1000)

                ck_items = page.evaluate("""() => {
                    return Array.from(document.querySelectorAll("div[role='button'][componentkey*='job-card']")).map(el => ({
                        ck: el.getAttribute("componentkey") || "",
                        text: (el.innerText || "").trim()
                    }));
                }""")
                if ck_items:
                    clicks_done = 0
                    for item in ck_items:
                        if len(results) >= target_count or clicks_done >= target_count * 3:
                            break
                        try:
                            ck = item.get("ck") or ""
                            m = re.search(r"(\d{9,})", ck)
                            if not m:
                                continue
                            jid = m.group(1)
                            view_url = f"https://www.linkedin.com/jobs/view/{jid}/"
                            search_url = f"https://www.linkedin.com/jobs/search/?currentJobId={jid}"
                            if view_url in seen or view_url in tracked_urls or search_url in tracked_urls:
                                continue
                            card_text = item.get("text") or ""
                            title, comp, loc, posted = _parse_linkedin_card_lines(card_text, city_primary)
                            if not _matches_location(loc, card_text, loc_terms, allow_remote):
                                continue
                            if posted and not _is_within_max_age(posted, pass_age):
                                continue
                            if not _passes_common_filters(title, f"{title} {card_text}", track, search_cfg):
                                continue

                            fit_card = calculate_fitness(f"{title} {comp} {card_text}", track, profile, search_cfg)
                            jd_text, apply_type = "", "LinkedIn"
                            if (fit_card < min_fit or clicks_done < target_count) and clicks_done < target_count * 2:
                                clicks_done += 1
                                try:
                                    page.evaluate(
                                        """(key) => {
                                            const el = document.querySelector(`div[componentkey="${key}"]`);
                                            if (el) el.click();
                                        }""",
                                        ck,
                                    )
                                    page.wait_for_timeout(600)
                                    pane = page.evaluate("""() => {
                                        const ea = document.querySelector("button[aria-label*='Easy Apply'], a[aria-label*='Easy Apply']");
                                        const jd = document.querySelector("#job-details, .jobs-description__content, .jobs-box__html-content, [class*='job-details']");
                                        return {easy: !!ea, jd: jd ? (jd.innerText || "").slice(0, 2500) : ""};
                                    }""")
                                    jd_text = pane.get("jd", "")
                                    if not jd_text:
                                        jd_text = page.evaluate("""() => {
                                            const el = document.querySelector("#job-details, .jobs-description__content, .jobs-box__html-content, [data-testid='expandable-text-box'], .description__text, [class*='job-details']");
                                            return el ? (el.innerText || "").slice(0, 3500) : "";
                                        }""") or ""
                                    if pane.get("easy"):
                                        apply_type = "Easy Apply"
                                except Exception:
                                    pass

                            fit = max(fit_card, calculate_fitness(f"{title} {comp} {card_text} {jd_text}", track, profile, search_cfg))
                            if fit >= min_fit:
                                seen.add(view_url)
                                tags = [sk for sk in profile.get("skills", []) if sk.lower() in f"{title} {jd_text}".lower()][:4]
                                if apply_type == "Easy Apply" and "Easy Apply" not in tags:
                                    tags.insert(0, "Easy Apply")
                                results.append({
                                    "platform": "LinkedIn", "company": comp, "role": title, "url": view_url,
                                    "location": loc, "exp": "", "posted": posted or f"Within {pass_age} day(s)",
                                    "fitness_score": fit, "fitness": f"{fit}% Fit", "tags": tags or profile.get("skills", [])[:3],
                                    "description": jd_text or f"{title} at {comp} ({card_text[:400]})",
                                })
                        except Exception:
                            continue
                else:
                    for a in page.locator("a[href*='/jobs/view/']").all():
                        if len(results) >= target_count:
                            break
                        try:
                            m = re.search(r"(\d{9,})", a.get_attribute("href") or "")
                            if not m:
                                continue
                            jid = m.group(1)
                            view_url = f"https://www.linkedin.com/jobs/view/{jid}/"
                            search_url = f"https://www.linkedin.com/jobs/search/?currentJobId={jid}"
                            if view_url in seen or view_url in tracked_urls or search_url in tracked_urls:
                                continue
                            card = a.locator("xpath=ancestor::li[1]")
                            text = card.first.inner_text().strip() if card.count() > 0 else a.inner_text().strip()
                            title, comp, loc, posted = _parse_linkedin_card_lines(text, city_primary)
                            if card.count() > 0:
                                comp_el = card.first.locator(".base-search-card__subtitle, .artdeco-entity-lockup__subtitle, a[href*='/company/']").first
                                if comp_el.count() > 0 and comp_el.inner_text().strip():
                                    comp = comp_el.inner_text().strip()
                            if not _matches_location(loc, text, loc_terms, allow_remote):
                                continue
                            if posted and not _is_within_max_age(posted, pass_age):
                                continue
                            fit = calculate_fitness(f"{title} {comp} {text}", track, profile, search_cfg)
                            if fit >= min_fit:
                                seen.add(view_url)
                                results.append({
                                    "platform": "LinkedIn", "company": comp, "role": title, "url": view_url,
                                    "location": loc, "exp": "", "posted": posted or f"Within {pass_age} day(s)",
                                    "fitness_score": fit, "fitness": f"{fit}% Fit", "tags": profile.get("skills", [])[:3],
                                    "description": f"{title} at {comp} ({text[:400]})",
                                })
                        except Exception:
                            continue
            except Exception as e:
                print(f"[!] LinkedIn warning: {e}")
        if custom:
            break

    browser.close()
    print(f"[+] LinkedIn: {len(results)} qualifying jobs")
    return results


def search_indeed(p, target_count: int, track: str, profile: dict, search_cfg: dict, limiter: SafeRateLimiter | None = None) -> list[dict]:
    limiter = limiter or SafeRateLimiter()
    target_count = limiter.cap_job_target(target_count)
    print(f"[*] Searching Indeed (safe target {target_count}, track '{track}')...")
    results, seen = [], set()
    tracked_urls = _existing_urls()

    custom = search_cfg.get("custom_queries", {}).get("indeed") or []
    if custom:
        queries = custom
    else:
        city_q = urllib.parse.quote(_get_primary_city(profile, search_cfg))
        fromage = max(3, int(search_cfg.get("max_job_age_days", 3)))
        queries = [
            f"https://in.indeed.com/jobs?q={urllib.parse.quote(role)}&l={city_q}&fromage={fromage}"
            for role in _get_role_terms(profile, track)[:2]
        ]

    min_fit = int(search_cfg.get("minimum_fitness_score", 50))
    for is_headless in (True, False):
        if len(results) >= target_count or not limiter.can_request("indeed"):
            break
        browser, context = _launch_chrome_context(p, "indeed_state.json", headless=is_headless)
        page = context.new_page()
        cf_blocked = False
        for q_url in queries:
            if len(results) >= target_count or not limiter.before_request("indeed"):
                break
            try:
                page.goto(q_url, wait_until="domcontentloaded", timeout=35000)
                page.wait_for_timeout(1800)
                if "just a moment" in (page.title() or "").lower() or "additional verification" in page.locator("body").inner_text().lower():
                    cf_blocked = True
                    if not is_headless:
                        limiter.trip("indeed", "Cloudflare verification")
                    break
                for c in page.locator(".cardOutline, .job_seen_beacon").all():
                    if len(results) >= target_count:
                        break
                    try:
                        title_elem = c.locator("a.jcs-JobTitle, h2.jobTitle a").first
                        if title_elem.count() == 0:
                            continue
                        title = title_elem.inner_text().strip()
                        jk = title_elem.get_attribute("data-jk")
                        if not jk:
                            m = re.search(r"jk=([a-zA-Z0-9]+)", title_elem.get_attribute("href") or "")
                            jk = m.group(1) if m else None
                        if not jk:
                            continue
                        direct_url = f"https://in.indeed.com/viewjob?jk={jk}"
                        if direct_url in seen or direct_url in tracked_urls:
                            continue
                        comp_el = c.locator("[data-testid='company-name'], .companyName").first
                        comp = comp_el.inner_text().strip() if comp_el.count() > 0 else "Employer"
                        loc_el = c.locator("[data-testid='text-location'], .companyLocation").first
                        loc = loc_el.inner_text().strip() if loc_el.count() > 0 else _get_primary_city(profile, search_cfg)

                        card_full = c.inner_text()
                        fit = calculate_fitness(f"{title} {card_full}", track, profile, search_cfg)
                        if fit >= min_fit:
                            seen.add(direct_url)
                            results.append({
                                "platform": "Indeed", "company": comp, "role": title, "url": direct_url,
                                "location": loc, "exp": "", "posted": "Recent",
                                "fitness_score": fit, "fitness": f"{fit}% Fit", "tags": [loc],
                                "description": card_full[:1500],
                            })
                    except Exception:
                        continue
            except Exception as e:
                print(f"[!] Indeed warning: {e}")
        browser.close()
        if not cf_blocked:
            break

    print(f"[+] Indeed: {len(results)} qualifying jobs")
    return results


def search_instahyre(p, target_count: int, track: str, profile: dict, search_cfg: dict, limiter: SafeRateLimiter | None = None) -> list[dict]:
    limiter = limiter or SafeRateLimiter()
    target_count = limiter.cap_job_target(target_count)
    print(f"[*] Searching Instahyre (safe target {target_count}, track '{track}')...")
    results, seen = [], set()
    tracked_urls = _existing_urls()
    browser, context = _launch_chrome_context(p, "instahyre_state.json", headless=True)
    page = context.new_page()

    loc_terms = expand_location_terms(search_cfg.get("target_locations") or profile.get("target_locations"))
    allow_remote = not search_cfg.get("exclude_remote", False)
    min_fit = int(search_cfg.get("minimum_fitness_score", 50))
    city_slug = _slugify(_get_primary_city(profile, search_cfg))

    skill_slugs = []
    for sk in (profile.get("search_strategy", {}).get("keywords") or profile.get("skills") or ["python"])[:4]:
        s = _slugify(sk)
        if s and s not in skill_slugs:
            skill_slugs.append(s)
    if track == "testing":
        skill_slugs = ["qa", "testing", "selenium"]

    candidate_urls = ["https://www.instahyre.com/candidate/opportunities/?matching=true"] + [
        f"https://www.instahyre.com/{sk}-jobs-in-{city_slug}/" for sk in skill_slugs[:3]
    ]
    for u in candidate_urls:
        if len(results) >= target_count or not limiter.before_request("instahyre"):
            break
        try:
            page.goto(u, wait_until="domcontentloaded", timeout=30000)
            if not limiter.check_page("instahyre", page):
                break
            page.wait_for_timeout(1600)
            if "/login" in page.url.lower():
                continue
            for a in page.locator("a[href*='/job-']").all():
                if len(results) >= target_count:
                    break
                try:
                    href = a.get_attribute("href") or ""
                    direct_url = ("https://www.instahyre.com" + href if href.startswith("/") else href).split("?")[0]
                    if not direct_url or direct_url in seen or direct_url in tracked_urls:
                        continue
                    card_text = a.inner_text().strip()
                    parent = a.locator("xpath=ancestor::div[contains(@class,'employer') or contains(@class,'job')][1]")
                    full_text = parent.first.inner_text().strip() if parent.count() > 0 else card_text
                    first_line = card_text.splitlines()[0].strip() if card_text else ""
                    if " - " in first_line:
                        comp, title = [x.strip() for x in first_line.split(" - ", 1)]
                    else:
                        comp, title = "Instahyre Employer", first_line
                    if not title or len(title) < 3:
                        continue
                    if not _matches_location(full_text, full_text, loc_terms, allow_remote):
                        continue
                    fit = calculate_fitness(f"{title} {full_text}", track, profile, search_cfg)
                    if fit >= min_fit:
                        seen.add(direct_url)
                        results.append({
                            "platform": "Instahyre", "company": comp, "role": title, "url": direct_url,
                            "location": _get_primary_city(profile, search_cfg), "exp": "", "posted": "Recent",
                            "fitness_score": fit, "fitness": f"{fit}% Fit", "tags": profile.get("skills", [])[:3],
                            "description": full_text[:1500],
                        })
                except Exception:
                    continue
        except Exception as e:
            print(f"[!] Instahyre warning ({u}): {e}")

    browser.close()
    print(f"[+] Instahyre: {len(results)} qualifying jobs")
    return results


def search_foundit(p, target_count: int, track: str, profile: dict, search_cfg: dict, limiter: SafeRateLimiter | None = None) -> list[dict]:
    limiter = limiter or SafeRateLimiter()
    target_count = limiter.cap_job_target(target_count)
    print(f"[*] Searching Foundit (safe target {target_count}, track '{track}')...")
    results, seen = [], set()
    tracked_urls = _existing_urls()
    browser, context = _launch_chrome_context(p, None, headless=True)
    page = context.new_page()

    city_q = urllib.parse.quote(_get_primary_city(profile, search_cfg))
    min_fit = int(search_cfg.get("minimum_fitness_score", 50))
    for role in _get_role_terms(profile, track)[:2]:
        if len(results) >= target_count or not limiter.before_request("foundit"):
            break
        q_url = f"https://www.foundit.in/srp/results?sort=1&limit=20&query={urllib.parse.quote(role)}&locations={city_q}"
        try:
            page.goto(q_url, wait_until="domcontentloaded", timeout=30000)
            if not limiter.check_page("foundit", page):
                break
            page.wait_for_timeout(1600)
            for c in page.locator(".srpResultCardContainer").all():
                if len(results) >= target_count:
                    break
                try:
                    card_inner = c.locator(".cardContainer[id]").first
                    jid = card_inner.get_attribute("id") if card_inner.count() > 0 else ""
                    link = c.locator("a[href*='/job/']").first
                    direct_url = link.get_attribute("href") if link.count() > 0 else (f"https://www.foundit.in/job/{jid}" if jid else "")
                    if direct_url.startswith("/"):
                        direct_url = "https://www.foundit.in" + direct_url
                    direct_url = direct_url.split("?")[0]
                    if not direct_url or direct_url in seen or direct_url in tracked_urls:
                        continue
                    title_el = c.locator("#jobCardTitle, .jobTitle").first
                    title = title_el.inner_text().strip() if title_el.count() > 0 else ""
                    comp_img = c.locator(".companyLogo img[alt]").first
                    comp = (comp_img.get_attribute("alt") or "").strip() if comp_img.count() > 0 else "Foundit Employer"
                    if not title:
                        continue
                    card_full = c.inner_text()
                    fit = calculate_fitness(f"{title} {card_full}", track, profile, search_cfg)
                    if fit >= min_fit:
                        seen.add(direct_url)
                        results.append({
                            "platform": "Foundit", "company": comp or "Foundit Employer", "role": title,
                            "url": direct_url, "location": _get_primary_city(profile, search_cfg),
                            "exp": "", "posted": "Recent", "fitness_score": fit, "fitness": f"{fit}% Fit", "tags": [],
                            "description": card_full[:1500],
                        })
                except Exception:
                    continue
        except Exception as e:
            print(f"[!] Foundit warning: {e}")

    browser.close()
    print(f"[+] Foundit: {len(results)} qualifying jobs")
    return results


def _collect_cutshort_jobs_from_json(node, out: list):
    if isinstance(node, dict):
        if ("headline" in node or "title" in node) and ("publicUrl" in node or "slug" in node or "_id" in node):
            out.append(node)
            return
        for v in node.values():
            _collect_cutshort_jobs_from_json(v, out)
    elif isinstance(node, list):
        for item in node:
            _collect_cutshort_jobs_from_json(item, out)


def search_cutshort_or_wellfound(platform_name: str, p, target_count: int, track: str, profile: dict, search_cfg: dict, limiter: SafeRateLimiter | None = None) -> list[dict]:
    limiter = limiter or SafeRateLimiter()
    target_count = limiter.cap_job_target(target_count)
    print(f"[*] Searching {platform_name} (safe target {target_count}, track '{track}')...")
    results, seen = [], set()
    tracked_urls = _existing_urls()
    browser, context = _launch_chrome_context(p, None, headless=True)
    page = context.new_page()

    min_fit = int(search_cfg.get("minimum_fitness_score", 50))
    loc_terms = expand_location_terms(search_cfg.get("target_locations") or profile.get("target_locations"))
    allow_remote = not search_cfg.get("exclude_remote", False)

    if platform_name == "Cutshort":
        primary_skill = _slugify((profile.get("skills") or ["python"])[0])
        for q_url in (f"https://cutshort.io/jobs/{primary_skill}-jobs", "https://cutshort.io/jobs/backend-developer-jobs"):
            if len(results) >= target_count or not limiter.before_request("cutshort"):
                break
            try:
                page.goto(q_url, wait_until="domcontentloaded", timeout=30000)
                if not limiter.check_page("cutshort", page):
                    break
                page.wait_for_timeout(1500)
                nd_el = page.locator("#__NEXT_DATA__").first
                if nd_el.count() > 0:
                    raw_jobs = []
                    _collect_cutshort_jobs_from_json(json.loads(nd_el.inner_text()), raw_jobs)
                    for rj in raw_jobs:
                        if len(results) >= target_count:
                            break
                        slug = rj.get("publicUrl") or rj.get("slug") or rj.get("_id") or ""
                        if not slug:
                            continue
                        direct_url = slug if str(slug).startswith("http") else f"https://cutshort.io/job/{slug}"
                        if direct_url in seen or direct_url in tracked_urls:
                            continue
                        title = (rj.get("headline") or rj.get("title") or "").strip()
                        comp_obj = rj.get("companyDetails") or rj.get("company") or {}
                        comp = comp_obj.get("name", "Cutshort Startup") if isinstance(comp_obj, dict) else str(comp_obj or "Cutshort Startup")
                        locs = ", ".join(rj.get("locations", [])) if isinstance(rj.get("locations"), list) else str(rj.get("location", ""))
                        skills = rj.get("skills") or []
                        if not _matches_location(locs, f"{title} {locs}", loc_terms, allow_remote):
                            continue
                        fit = calculate_fitness(f"{title} {' '.join(map(str, skills))}", track, profile, search_cfg)
                        if fit >= min_fit:
                            seen.add(direct_url)
                            results.append({
                                "platform": "Cutshort", "company": comp, "role": title, "url": direct_url,
                                "location": locs or _get_primary_city(profile, search_cfg), "exp": "", "posted": "Recent",
                                "fitness_score": fit, "fitness": f"{fit}% Fit", "tags": [str(s) for s in skills[:4]],
                                "description": f"{title} at {comp}. Skills: {', '.join(map(str, skills))}. {str(rj.get('description') or '')[:800]}",
                            })
            except Exception as e:
                print(f"[!] Cutshort warning: {e}")
    else:
        role_slugs = ["software-engineer", "backend-engineer"] if track != "testing" else ["qa-engineer", "sdet"]
        for r_slug in role_slugs:
            if len(results) >= target_count or not limiter.before_request("wellfound"):
                break
            try:
                page.goto(f"https://wellfound.com/role/{r_slug}", wait_until="domcontentloaded", timeout=30000)
                if not limiter.check_page("wellfound", page):
                    break
                page.wait_for_timeout(1500)
                for a in page.locator("a[href*='/jobs/']").all():
                    if len(results) >= target_count:
                        break
                    try:
                        href = a.get_attribute("href") or ""
                        direct_url = ("https://wellfound.com" + href if href.startswith("/") else href).split("?")[0]
                        if not direct_url or direct_url.rstrip("/") == "https://wellfound.com/jobs" or direct_url in seen or direct_url in tracked_urls:
                            continue
                        title = a.inner_text().strip().split("\n")[0]
                        if len(title) < 4:
                            continue
                        fit = calculate_fitness(title, track, profile, search_cfg)
                        if fit >= min_fit:
                            seen.add(direct_url)
                            results.append({
                                "platform": "Wellfound", "company": "Wellfound Startup", "role": title,
                                "url": direct_url, "location": _get_primary_city(profile, search_cfg),
                                "exp": "", "posted": "Recent", "fitness_score": fit, "fitness": f"{fit}% Fit", "tags": [],
                            })
                    except Exception:
                        continue
            except Exception as e:
                print(f"[!] Wellfound warning: {e}")

    browser.close()
    print(f"[+] {platform_name}: {len(results)} qualifying jobs")
    return results


def _extract_jd_from_page(page, url: str, source: str) -> str:
    """Extract clean full job description text from a job detail page."""
    src_l = (source or "").lower()
    if "linkedin" in src_l or "linkedin.com" in url.lower():
        try:
            see_more = page.locator("button[aria-label*='more'], button.jobs-description__footer-button, button:has-text('Show more')").first
            if see_more.count() > 0 and see_more.is_visible():
                see_more.click(timeout=2000)
                page.wait_for_timeout(400)
        except Exception:
            pass
    selectors = [
        "#job-details",
        ".jobs-description__content",
        ".jobs-box__html-content",
        "[data-testid='expandable-text-box']",
        ".description__text",
        "[class*='styles_JDC__dang-inner-html']",
        "section.styles_job-desc-container__txpYf",
        ".job-desc",
        "#jobDescriptionText",
        ".jobsearch-jobDescriptionText",
        "#job-description",
        ".job-description",
        "[data-test='JobDescription']",
        "main",
    ]
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if loc.count() > 0:
                txt = (loc.inner_text() or "").strip()
                if len(txt) >= 180:
                    return re.sub(r"\n{3,}", "\n\n", txt)[:4000]
        except Exception:
            continue
    return ""


def enrich_job_descriptions(jobs_list: list[dict] | None = None, limit: int = 30, min_chars: int = 350) -> int:
    """Fetch full job description text for scraped jobs missing detailed JDs, safely within rate limits."""
    from playwright.sync_api import sync_playwright

    cfg = load_pipeline_config()
    limiter = SafeRateLimiter(cfg.get("safety", {}))
    all_jobs = jobs_list if jobs_list is not None else get_jobs(unapplied_only=False)
    targets = [
        j for j in all_jobs
        if (j.get("url") or "").startswith("http") and len((j.get("description") or "").strip()) < min_chars
    ][:limit]
    if not targets:
        return 0

    by_plat: dict[str, list[dict]] = {}
    for j in targets:
        u_l = (j.get("url") or "").lower()
        plat = (
            "linkedin" if "linkedin.com" in u_l else
            "naukri" if "naukri.com" in u_l else
            "instahyre" if "instahyre.com" in u_l else
            "indeed" if "indeed." in u_l else
            "foundit" if "foundit." in u_l else
            "wellfound" if "wellfound.com" in u_l else "other"
        )
        by_plat.setdefault(plat, []).append(j)

    updated = 0
    with sync_playwright() as p:
        for plat, items in by_plat.items():
            sess_file = f"{plat}_state.json" if plat in ("linkedin", "naukri", "instahyre", "indeed") else None
            browser, ctx = _launch_chrome_context(p, sess_file, headless=True)
            page = ctx.new_page()
            try:
                for j in items:
                    if not limiter.before_request(f"jd_{plat}", scale=0.6):
                        break
                    url = j["url"].strip()
                    if "linkedin.com" in url:
                        m = re.search(r"currentJobId=(\d{9,})", url)
                        if m:
                            url = f"https://www.linkedin.com/jobs/view/{m.group(1)}/"
                    try:
                        page.goto(url, wait_until="domcontentloaded", timeout=25000)
                        page.wait_for_timeout(1200)
                        if not limiter.check_page(f"jd_{plat}", page):
                            break
                        desc = _extract_jd_from_page(page, url, j.get("source", ""))
                        if desc and len(desc) > len((j.get("description") or "").strip()):
                            update_job_description(j["url"], desc)
                            j["description"] = desc
                            updated += 1
                    except Exception:
                        continue
            finally:
                browser.close()

    if updated:
        _sync_jobs_to_csv()
    print(f"[jobs] Enriched full JD text for {updated}/{len(targets)} job(s)")
    return updated


def run_multi_search(
    track: str | None = None,
    platforms: list[str] | None = None,
    counts_override: dict[str, int] | None = None,
) -> list[dict]:
    from playwright.sync_api import sync_playwright

    profile = load_profile(exit_on_missing=False)
    cfg = load_pipeline_config()
    search_cfg = cfg.get("search", {})
    limiter = SafeRateLimiter(cfg.get("safety", {}))
    dist = search_cfg.get("distribution", {})
    track = track or cfg.get("pipeline", {}).get("default_track", "swe")
    allowed = {p.lower() for p in platforms} if platforms else None

    counts = {k: int((counts_override or {}).get(k, dist.get(k, 5))) for k in ("naukri", "linkedin", "indeed", "instahyre", "foundit", "cutshort", "wellfound")}

    print(f"\n{'='*60}\n Multi-Platform Search [{track.upper()}] (Safer Limits: {limiter.enabled})\n{'='*60}")
    combined = []
    with sync_playwright() as p:
        runners = [
            ("naukri", lambda c: search_naukri(p, c, track, profile, search_cfg, limiter=limiter)),
            ("linkedin", lambda c: search_linkedin(p, c, track, profile, search_cfg, limiter=limiter)),
            ("indeed", lambda c: search_indeed(p, c, track, profile, search_cfg, limiter=limiter)),
            ("instahyre", lambda c: search_instahyre(p, c, track, profile, search_cfg, limiter=limiter)),
            ("foundit", lambda c: search_foundit(p, c, track, profile, search_cfg, limiter=limiter)),
            ("cutshort", lambda c: search_cutshort_or_wellfound("Cutshort", p, c, track, profile, search_cfg, limiter=limiter)),
            ("wellfound", lambda c: search_cutshort_or_wellfound("Wellfound", p, c, track, profile, search_cfg, limiter=limiter)),
        ]
        for label, fn in runners:
            if allowed is not None and label not in allowed:
                continue
            cnt = counts.get(label, 0)
            if cnt > 0:
                try:
                    combined.extend(fn(cnt))
                except Exception as e:
                    print(f"[!] Error querying {label}: {e}")

    SEARCH_CACHE_PATH.write_text(json.dumps(combined, indent=2), encoding="utf-8")
    for j in combined:
        save_job(
            company=j.get("company", "Company"),
            title=j.get("role", "Software Engineer"),
            location=j.get("location", ""),
            url=j.get("url", ""),
            source=j.get("platform", "Job"),
            fitness_score=int(j.get("fitness_score", 0)),
            posted_date=j.get("posted", ""),
            tags=", ".join(j.get("tags", [])),
            description=j.get("description", ""),
            sync_csv=False,
        )
    _sync_jobs_to_csv()
    print(f"[+] Saved {len(combined)} job(s) to hunter.db & job_tracker.csv | Safety: {limiter.summary()}")
    return combined


def scrape_live(keyword: str = "fresher software engineer", location: str = "Delhi NCR, India", limit: int = 20) -> list[dict]:
    try:
        from jobspy import scrape_jobs
    except ImportError:
        return []
    try:
        df = scrape_jobs(site_name=["indeed"], search_term=keyword, location=location, results_wanted=limit, hours_old=72, country_indeed="India", verbose=0)
    except Exception:
        return []
    jobs = []
    for _, row in df.iterrows():
        company = str(row.get("company") or "").strip()
        title = str(row.get("title") or "").strip()
        loc = str(row.get("location") or location).strip()
        url = str(row.get("job_url") or "").strip()
        source = str(row.get("site") or "indeed").strip()
        if title and company and not is_senior(title):
            jobs.append({"company": company, "title": title, "location": loc, "url": url, "source": source})
            save_job(company, title, loc, url, source, sync_csv=False)
    _sync_jobs_to_csv()
    return jobs


def naukri_links(roles=None, locations=None) -> list[dict]:
    roles = roles or ["backend-developer", "python-developer", "software-engineer", "junior-software-engineer"]
    locations = locations or ["delhi-ncr", "gurugram", "noida"]
    links = []
    for role in roles:
        for loc in locations:
            url = f"https://www.naukri.com/{role}-jobs-in-{loc}?experienceParam=0to1&jobAge=7"
            links.append({"role": role, "location": loc, "url": url, "source": "naukri-fresher"})
            save_job("Naukri", f"{role} (fresher)", loc, url, "naukri-fresher", sync_csv=False)
    _sync_jobs_to_csv()
    return links


def linkedin_job_links(roles=None, locations=None) -> list[dict]:
    roles = roles or ["Software Engineer", "Backend Engineer", "Python Developer", "Junior Software Developer"]
    locations = locations or TARGET_LOCATIONS[:3]
    links = []
    for role in roles:
        for loc in locations:
            url = f"https://www.linkedin.com/jobs/search/?keywords={quote_plus(role)}&location={quote_plus(loc)}&f_E=1&f_E=2&f_TPR=r604800&sortBy=DD"
            links.append({"role": role, "location": loc, "url": url, "source": "linkedin-fresher"})
            save_job("LinkedIn", role, loc, url, "linkedin-fresher", sync_csv=False)
    _sync_jobs_to_csv()
    return links


def indeed_links(roles=None, locations=None) -> list[dict]:
    roles = roles or ["backend developer", "python developer", "software engineer", "junior developer"]
    locations = locations or ["Delhi NCR", "Gurugram", "Noida"]
    links = []
    for role in roles:
        for loc in locations:
            url = f"https://in.indeed.com/jobs?q={quote_plus(role)}&l={quote_plus(loc)}&explvl=ENTRY_LEVEL&sort=date&fromage=7"
            links.append({"role": role, "location": loc, "url": url, "source": "indeed-fresher"})
            save_job("Indeed", role, loc, url, "indeed-fresher", sync_csv=False)
    _sync_jobs_to_csv()
    return links


def run_all_scrapers(track: str | None = None, platforms: list[str] | None = None, include_links: bool = False) -> dict:
    counts = {}
    scraped = run_multi_search(track=track, platforms=platforms)
    for j in scraped:
        plat = j.get("platform", "Job")
        counts[plat] = counts.get(plat, 0) + 1

    if include_links:
        counts["naukri-fresher"] = len(naukri_links())
        counts["linkedin-fresher"] = len(linkedin_job_links())
        counts["indeed-fresher"] = len(indeed_links())
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Multi-platform job scraper & fitness scorer.")
    parser.add_argument("--track", choices=["swe", "testing", "all"], default=None)
    parser.add_argument("--platforms", default="", help="Comma-separated platforms (naukri,linkedin,indeed,instahyre,foundit,cutshort,wellfound)")
    parser.add_argument("--with-links", action="store_true", help="Also generate fresher search links")
    args = parser.parse_args()
    plats = [p.strip().lower() for p in args.platforms.split(",") if p.strip()] or None
    print(run_all_scrapers(track=args.track, platforms=plats, include_links=args.with_links))
