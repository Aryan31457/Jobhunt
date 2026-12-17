#!/usr/bin/env python3
"""
obscura_scraper.py - Cross-platform deep career-page & Indeed India scraper.
Uses Playwright natively on Windows/macOS/Linux (and falls back cleanly without failing
on the macOS-only bin/obscura binary).
"""

import json
import os
import subprocess
import sys
from urllib.parse import quote_plus, urljoin

from config import load_companies
from config_loader import load_pipeline_config
from jobs import is_senior
from rate_limiter import SafeRateLimiter, pick_user_agent
from tracker import _sync_jobs_to_csv, save_job

OBSCURA = os.path.join(os.path.dirname(__file__), "bin", "obscura")

_INDEED_JS = """
(() => {
    var seen = new Set();
    var out = [];
    var cards = document.querySelectorAll('[data-jk],[class*="job_seen_beacon"],[class*="jobCard"],.cardOutline');
    cards.forEach(function(c){
        var a = c.querySelector('h2 a, [class*="jcs-JobTitle"], [class*="jobTitle"] a');
        if(!a) return;
        var key = a.href || a.innerText;
        if(seen.has(key)) return;
        seen.add(key);
        var company = c.querySelector('[class*="companyName"],[data-testid="company-name"]');
        var loc     = c.querySelector('[class*="companyLocation"],[data-testid="text-location"]');
        out.push({
            title:   (a.innerText||'').trim(),
            company: (company ? company.innerText : '').trim(),
            location:(loc     ? loc.innerText     : '').trim(),
            href:    a.href || ''
        });
    });
    return out;
})()
"""

_CAREERS_JS = """
(() => {
    var seen = new Set();
    var links = [];
    document.querySelectorAll('a').forEach(function(a){
        var h = (a.href||'').toLowerCase();
        var t = (a.innerText||'').trim();
        if(t.length < 4 || t.length > 90) return;
        if(seen.has(h)) return;
        seen.add(h);
        var rel = ['job','career','opening','position','role','engineer','developer','vacancy','sde'];
        if(rel.some(function(k){return h.includes(k)||t.toLowerCase().includes(k);}))
            links.push({text: t, href: a.href});
    });
    return links.slice(0, 20);
})()
"""

INDEED_ROLES = [
    "fresher software engineer",
    "junior python developer",
    "backend developer",
]
INDEED_LOCATIONS = ["Delhi NCR", "Gurugram", "Noida"]

CAREER_PAGES = {
    "LambdaTest": "https://www.lambdatest.com/careers",
    "BrowserStack": "https://www.browserstack.com/careers",
    "Nagarro": "https://www.nagarro.com/en/careers",
    "ThoughtWorks": "https://www.thoughtworks.com/en-in/careers",
    "Policybazaar": "https://www.policybazaar.com/careers/",
    "Cars24": "https://www.cars24.com/careers/",
    "RateGain": "https://rategain.com/careers/",
    "FarEye": "https://fareye.com/careers/",
    "Innovaccer": "https://innovaccer.com/careers/",
    "GreyOrange": "https://www.greyorange.com/careers/",
}


def _can_run_obscura_binary() -> bool:
    return not sys.platform.startswith("win") and os.path.exists(OBSCURA) and os.access(OBSCURA, os.X_OK)


def _fetch_eval_playwright(page, url: str, js_fn: str, wait_ms: int = 2000) -> list[dict]:
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(wait_ms)
        res = page.evaluate(js_fn)
        return res if isinstance(res, list) else []
    except Exception as e:
        print(f"[deep-scraper] error on {url}: {e}")
        return []


def _fetch_eval(url: str, js: str, wait: int = 7, page=None) -> list[dict]:
    if page is not None:
        return _fetch_eval_playwright(page, url, js, wait_ms=2000)
    if _can_run_obscura_binary():
        try:
            result = subprocess.run(
                [OBSCURA, "fetch", url, "--stealth", "--wait", str(wait), "--quiet", "--eval", js],
                capture_output=True, text=True, timeout=30,
            )
            out = result.stdout.strip()
            if out and out.startswith("["):
                return json.loads(out)
        except Exception:
            pass
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled", "--no-sandbox"])
        ctx = browser.new_context(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/128.0.0.0 Safari/537.36")
        pg = ctx.new_page()
        rows = _fetch_eval_playwright(pg, url, js, wait_ms=2000)
        browser.close()
        return rows


def scrape_indeed(keyword: str, location: str = "Delhi NCR", limit_pages: int = 1, page=None, limiter: SafeRateLimiter | None = None) -> list[dict]:
    loc_enc = quote_plus(location)
    kw_enc = quote_plus(keyword)
    jobs, seen = [], set()
    for pg_idx in range(limit_pages):
        if limiter and not limiter.before_request("indeed-deep"):
            break
        url = f"https://in.indeed.com/jobs?q={kw_enc}&l={loc_enc}&explvl=ENTRY_LEVEL&sort=date&fromage=7&start={pg_idx * 10}"
        print(f"  [deep->indeed] {keyword} @ {location}")
        rows = _fetch_eval(url, _INDEED_JS, page=page)
        if page is not None and limiter and not limiter.check_page("indeed-deep", page):
            break
        for r in rows:
            title = (r.get("title") or "").strip()
            company = (r.get("company") or "").strip()
            loc = (r.get("location") or location).strip()
            href = (r.get("href") or "").strip()
            if not title or not company or is_senior(title):
                continue
            if href and not href.startswith("http"):
                href = urljoin("https://in.indeed.com", href)
            key = (title.lower(), company.lower())
            if key in seen:
                continue
            seen.add(key)
            jobs.append({"company": company, "title": title, "location": loc, "url": href, "source": "indeed-deep"})
            save_job(company, title, loc, href, "indeed-deep", sync_csv=False)
    return jobs


def scrape_career_page(company: str, url: str, page=None, limiter: SafeRateLimiter | None = None) -> list[dict]:
    if limiter and not limiter.before_request("career-page"):
        return []
    print(f"  [deep->careers] {company}")
    jobs = []
    for r in _fetch_eval(url, _CAREERS_JS, page=page):
        text = (r.get("text") or "").strip()
        href = (r.get("href") or "").strip()
        if not href or href == url or is_senior(text):
            continue
        jobs.append({"company": company, "title": text, "location": "India", "url": href, "source": "career-page"})
        save_job(company, text, "India", href, "career-page", sync_csv=False)
    return jobs


def run_all(max_career_pages: int | None = None) -> dict:
    from playwright.sync_api import sync_playwright

    cfg = load_pipeline_config()
    limiter = SafeRateLimiter(cfg.get("safety", {}))
    cap = max_career_pages or limiter.max_companies_crawl

    career_targets = dict(CAREER_PAGES)
    for row in load_companies():
        co = (row.get("company") or "").strip()
        web = (row.get("website") or "").strip()
        if co and web and co not in career_targets:
            career_targets[co] = web

    n_indeed = 0
    n_careers = 0
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome", headless=True, args=["--disable-blink-features=AutomationControlled", "--no-sandbox"])
        except Exception:
            browser = p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled", "--no-sandbox"])
        ctx = browser.new_context(user_agent=pick_user_agent())
        page = ctx.new_page()

        for role in INDEED_ROLES[:2]:
            for loc in INDEED_LOCATIONS[:2]:
                if not limiter.can_request("indeed-deep"):
                    break
                n_indeed += len(scrape_indeed(role, loc, limit_pages=1, page=page, limiter=limiter))

        for company, url in list(career_targets.items())[:cap]:
            if not limiter.can_request("career-page"):
                break
            n_careers += len(scrape_career_page(company, url, page=page, limiter=limiter))

        browser.close()

    _sync_jobs_to_csv()
    print(f"[deep-scraper] Indeed={n_indeed}, CareerPages={n_careers}")
    return {"indeed_deep": n_indeed, "career_pages": n_careers}


if __name__ == "__main__":
    print(run_all())
