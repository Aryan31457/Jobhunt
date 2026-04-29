"""Job scraper: jobspy (Indeed) + Naukri/LinkedIn fresher-filtered search URL generators."""
import ssl
import urllib3
import warnings
import re

ssl._create_default_https_context = ssl._create_unverified_context
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
warnings.filterwarnings("ignore", message="Unverified HTTPS request")

from urllib.parse import quote_plus
from config import TARGET_ROLES, TARGET_LOCATIONS
from tracker import save_job

# ── Fresher filter ─────────────────────────────────────────────────────────

# Titles containing these → skip (definitely senior / too experienced)
_SENIOR_KEYWORDS = [
    r"\bsenior\b", r"\bsr\b", r"\blead\b", r"\bprincipal\b", r"\bstaff\b",
    r"\barchitect\b", r"\bmanager\b", r"\bdirector\b", r"\bvp\b",
    r"\bhead\b", r"\bchief\b", r"\b[5-9]\+\s*yr", r"\b[1-9][0-9]\+\s*yr",
    r"\b[5-9]\+\s*year", r"\b[1-9][0-9]\+\s*year",
    r"5\s*[\-–]\s*[0-9]+\s*year", r"[5-9]\s*to\s*[0-9]+\s*year",
]
_SENIOR_RE = re.compile("|".join(_SENIOR_KEYWORDS), re.IGNORECASE)

# Fresher-friendly search terms — these get better results than generic "backend developer"
FRESHER_ROLES = [
    # fresher-specific (better signal, less noise)
    "fresher software engineer",
    "junior python developer",
    "junior backend developer",
    "entry level software engineer",
    "graduate engineer trainee",
    "software engineer 0 1 year",
    "python developer fresher",
    "junior SDE",
    "associate software engineer",
    "software engineer intern full time",
    # generic (kept — post-scrape filter removes senior results)
    "backend developer",
    "python developer",
    "software engineer",
    "django developer",
    "fastapi developer",
]

def is_senior(title: str) -> bool:
    return bool(_SENIOR_RE.search(title))


def filter_fresher(jobs: list[dict]) -> list[dict]:
    """Remove listings with senior/experienced titles."""
    fresh = [j for j in jobs if not is_senior(j.get("title", ""))]
    removed = len(jobs) - len(fresh)
    if removed:
        print(f"  [filter] removed {removed} senior/experienced roles")
    return fresh


# ── jobspy (Indeed) ────────────────────────────────────────────────────────

def scrape_live(keyword: str = "fresher software engineer",
                location: str = "Delhi NCR, India",
                limit: int = 20) -> list[dict]:
    try:
        from jobspy import scrape_jobs
    except ImportError:
        print("[jobs] run: pip3 install python-jobspy")
        return []

    try:
        df = scrape_jobs(
            site_name=["indeed"],
            search_term=keyword,
            location=location,
            results_wanted=limit,
            hours_old=72,
            country_indeed="India",
            verbose=0,
        )
    except Exception as e:
        print(f"[jobs] scrape failed '{keyword}' @ {location}: {e}")
        return []

    jobs = []
    for _, row in df.iterrows():
        company = str(row.get("company") or "").strip()
        title   = str(row.get("title")   or "").strip()
        loc     = str(row.get("location") or location).strip()
        url     = str(row.get("job_url") or "").strip()
        source  = str(row.get("site")    or "indeed").strip()
        if title and company and not is_senior(title):
            jobs.append({"company": company, "title": title,
                         "location": loc, "url": url, "source": source})
            save_job(company, title, loc, url, source)

    return jobs


def run_scraper(roles: list[str] | None = None,
                locations: list[str] | None = None) -> dict:
    roles     = roles     or FRESHER_ROLES[:4]
    locations = locations or ["Delhi NCR, India", "Gurugram, India"]

    total: dict[str, int] = {}
    for role in roles:
        for loc in locations:
            print(f"  [jobspy] {role} @ {loc.split(',')[0]}")
            jobs = scrape_live(keyword=role, location=loc, limit=15)
            for j in jobs:
                total[j["source"]] = total.get(j["source"], 0) + 1

    return total


# ── Naukri browse links — 0–1 yr experience filter ────────────────────────

_NAUKRI_ROLES = [
    "backend-developer",
    "python-developer",
    "software-engineer",
    "junior-software-engineer",
    "associate-software-engineer",
]
_NAUKRI_LOCS = ["delhi-ncr", "gurugram", "noida"]


def naukri_links(roles: list[str] | None = None,
                 locations: list[str] | None = None) -> list[dict]:
    roles     = roles     or _NAUKRI_ROLES
    locations = locations or _NAUKRI_LOCS
    links = []
    for role in roles:
        for loc in locations:
            # experienceParam=0to1 → 0–1 years experience filter
            url = (f"https://www.naukri.com/{role}-jobs-in-{loc}"
                   f"?experienceParam=0to1&jobAge=7")
            links.append({"role": role, "location": loc,
                          "url": url, "source": "naukri-fresher"})
            save_job("Naukri", f"{role} (fresher)", loc, url, "naukri-fresher")
    return links


# ── LinkedIn job links — entry level filter (f_E=1,2) ─────────────────────

_LI_ROLES = [
    "Software Engineer",
    "Backend Engineer",
    "Python Developer",
    "Junior Software Developer",
    "Associate Engineer",
]

def linkedin_job_links(roles: list[str] | None = None,
                       locations: list[str] | None = None) -> list[dict]:
    roles     = roles     or _LI_ROLES
    locations = locations or TARGET_LOCATIONS[:3]
    links = []
    for role in roles:
        for loc in locations:
            url = (
                f"https://www.linkedin.com/jobs/search/"
                f"?keywords={quote_plus(role)}"
                f"&location={quote_plus(loc)}"
                f"&f_E=1&f_E=2"          # Entry Level + Associate
                f"&f_TPR=r604800"        # posted in last 7 days
                f"&sortBy=DD"            # most recent first
            )
            links.append({"role": role, "location": loc,
                          "url": url, "source": "linkedin-fresher"})
            save_job("LinkedIn", role, loc, url, "linkedin-fresher")
    return links


# ── Indeed India browse links — ENTRY_LEVEL filter ────────────────────────

_INDEED_ROLES = [
    "backend developer", "python developer", "software engineer",
    "junior developer", "associate engineer",
]
_INDEED_LOCS = ["Delhi NCR", "Gurugram", "Noida"]

def indeed_links(roles: list[str] | None = None,
                 locations: list[str] | None = None) -> list[dict]:
    roles     = roles     or _INDEED_ROLES
    locations = locations or _INDEED_LOCS
    links = []
    for role in roles:
        for loc in locations:
            url = (
                f"https://in.indeed.com/jobs"
                f"?q={quote_plus(role)}"
                f"&l={quote_plus(loc)}"
                f"&explvl=ENTRY_LEVEL"   # Indeed experience filter
                f"&sort=date"
                f"&fromage=7"            # posted last 7 days
            )
            links.append({"role": role, "location": loc,
                          "url": url, "source": "indeed-fresher"})
            save_job("Indeed", role, loc, url, "indeed-fresher")
    return links


# ── Main runner ────────────────────────────────────────────────────────────

def run_all_scrapers() -> dict:
    print("[jobs] Scraping fresher listings (jobspy → Indeed)…")
    counts = run_scraper()

    print("[jobs] Generating Naukri fresher browse links (0–1 yr filter)…")
    n = naukri_links()
    counts["naukri-fresher"] = len(n)

    print("[jobs] Generating LinkedIn fresher links (entry level filter)…")
    li = linkedin_job_links()
    counts["linkedin-fresher"] = len(li)

    print("[jobs] Generating Indeed fresher browse links (ENTRY_LEVEL filter)…")
    ind = indeed_links()
    counts["indeed-fresher"] = len(ind)

    return counts