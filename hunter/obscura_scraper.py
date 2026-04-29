"""
Obscura-powered scrapers for JS-rendered sites.
Uses bin/obscura (headless browser) + JS eval to extract jobs and contacts.

Confirmed working:
  - Indeed India  (JS-rendered, stealth mode bypasses bot detection)
  - Company career pages (job link extraction)

Does NOT work (blocked):
  - LinkedIn (anti-bot returns empty page)
  - Naukri   (256MB DOM crashes obscura's V8 engine)
"""
import subprocess
import json
import os
import sys
from urllib.parse import urljoin, quote_plus
from tracker import save_job

OBSCURA = os.path.join(os.path.dirname(__file__), "bin", "obscura")

# ── JS payloads ────────────────────────────────────────────────────────────

_INDEED_JS = """
(function(){
    var seen = new Set();
    var out = [];
    var cards = document.querySelectorAll('[data-jk],[class*="job_seen_beacon"],[class*="jobCard"]');
    if(!cards.length) cards = document.querySelectorAll('[class*="result"],[class*="cardOutline"]');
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
    return JSON.stringify(out);
})()
"""

_CAREERS_JS = """
(function(){
    var seen = new Set();
    var links = [];
    document.querySelectorAll('a').forEach(function(a){
        var h = (a.href||'').toLowerCase();
        var t = (a.innerText||'').trim();
        if(t.length < 4 || t.length > 90) return;
        if(seen.has(h)) return;
        seen.add(h);
        var rel = ['job','career','opening','position','role','engineer','developer','vacancy'];
        if(rel.some(function(k){return h.includes(k)||t.toLowerCase().includes(k);}))
            links.push({text: t, href: a.href});
    });
    return JSON.stringify(links.slice(0,20));
})()
"""


# ── Core fetch ─────────────────────────────────────────────────────────────

def _fetch_eval(url: str, js: str, wait: int = 7) -> list[dict]:
    """Run obscura fetch with JS eval, return parsed JSON list."""
    try:
        result = subprocess.run(
            [OBSCURA, "fetch", url,
             "--stealth", "--wait", str(wait),
             "--quiet", "--eval", js],
            capture_output=True, text=True, timeout=30,
        )
        out = result.stdout.strip()
        if out and out.startswith("["):
            return json.loads(out)
    except subprocess.TimeoutExpired:
        print(f"[obscura] timeout: {url}")
    except json.JSONDecodeError:
        pass
    except Exception as e:
        print(f"[obscura] error on {url}: {e}")
    return []


# ── Indeed India scraper ───────────────────────────────────────────────────

def scrape_indeed(keyword: str, location: str = "Delhi NCR", limit_pages: int = 2) -> list[dict]:
    """Scrape Indeed India for fresher jobs using obscura JS eval."""
    from jobs import is_senior
    loc_enc = quote_plus(location)
    kw_enc  = quote_plus(keyword)
    jobs = []
    seen = set()

    for page in range(limit_pages):
        start = page * 10
        # explvl=ENTRY_LEVEL + fromage=7 (last 7 days) baked into every URL
        url = (
            f"https://in.indeed.com/jobs?q={kw_enc}&l={loc_enc}"
            f"&explvl=ENTRY_LEVEL&sort=date&fromage=7&start={start}"
        )
        print(f"  [obscura→indeed] {keyword} @ {location} (page {page+1})")
        rows = _fetch_eval(url, _INDEED_JS, wait=8)

        for r in rows:
            title   = r.get("title", "").strip()
            company = r.get("company", "").strip()
            loc     = r.get("location", location).strip()
            href    = r.get("href", "")

            if not title or not company:
                continue
            # make URL absolute
            if href and not href.startswith("http"):
                href = urljoin("https://in.indeed.com", href)

            if is_senior(title):
                continue

            key = (title.lower(), company.lower())
            if key in seen:
                continue
            seen.add(key)

            jobs.append({"company": company, "title": title, "location": loc, "url": href, "source": "indeed-obscura"})
            save_job(company, title, loc, href, "indeed-obscura")

    return jobs


# ── Company career page link extractor ────────────────────────────────────

def scrape_career_page(company: str, url: str) -> list[dict]:
    """Extract job listing links from a company's career page."""
    print(f"  [obscura→careers] {company}")
    rows = _fetch_eval(url, _CAREERS_JS, wait=6)
    jobs = []
    for r in rows:
        text = r.get("text", "").strip()
        href = r.get("href", "").strip()
        if not href or href == url:
            continue
        jobs.append({"company": company, "title": text, "location": "India", "url": href, "source": "career-page"})
        save_job(company, text, "India", href, "career-page")
    return jobs


# ── Batch runners ──────────────────────────────────────────────────────────

INDEED_ROLES = [
    "fresher software engineer",
    "junior python developer",
    "entry level backend developer",
    "associate software engineer",
    "junior SDE",
    "backend developer",
    "python developer",
    "software engineer",
    "django developer",
    "fastapi developer",
]
INDEED_LOCATIONS = ["Delhi NCR", "Gurugram", "Noida"]

CAREER_PAGES = {
    "LambdaTest":   "https://www.lambdatest.com/careers",
    "BrowserStack": "https://www.browserstack.com/careers",
    "Nagarro":      "https://www.nagarro.com/en/careers",
    "ThoughtWorks": "https://www.thoughtworks.com/en-in/careers",
    "Policybazaar": "https://www.policybazaar.com/careers/",
    "Cars24":       "https://www.cars24.com/careers/",
    "RateGain":     "https://rategain.com/careers/",
    "FarEye":       "https://fareye.com/careers/",
    "Innovaccer":   "https://innovaccer.com/careers/",
    "GreyOrange":   "https://www.greyorange.com/careers/",
}


def run_indeed(roles: list[str] | None = None, locations: list[str] | None = None) -> int:
    roles     = roles     or INDEED_ROLES[:3]
    locations = locations or INDEED_LOCATIONS[:2]
    total = []
    for role in roles:
        for loc in locations:
            jobs = scrape_indeed(role, loc, limit_pages=2)
            total.extend(jobs)
    print(f"[obscura] Indeed: {len(total)} jobs scraped")
    return len(total)


def run_career_pages(companies: dict | None = None) -> int:
    companies = companies or CAREER_PAGES
    total = []
    for company, url in companies.items():
        jobs = scrape_career_page(company, url)
        total.extend(jobs)
    print(f"[obscura] Career pages: {len(total)} job links extracted")
    return len(total)


def run_all() -> dict:
    print("[obscura] Starting Indeed India scrape…")
    n_indeed = run_indeed()

    print("[obscura] Scraping company career pages…")
    n_careers = run_career_pages()

    return {"indeed_obscura": n_indeed, "career_pages": n_careers}


if __name__ == "__main__":
    counts = run_all()
    print("\nResults:", counts)