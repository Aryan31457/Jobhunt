"""Generate LinkedIn people-search URLs (HR + Engineering) and career links from companies.csv and scraped jobs."""
import csv
import os
from urllib.parse import quote_plus

from config import TARGET_LOCATIONS, load_companies
from config_loader import LEADS_CSV_PATH
from tracker import get_jobs, get_leads, save_lead

LEADS_CSV = str(LEADS_CSV_PATH)


def _primary_location(raw: str) -> str:
    return (raw or "").split("/")[0].strip() or (TARGET_LOCATIONS[0] if TARGET_LOCATIONS else "India")


def _linkedin_search_url(company: str, role: str, location: str = "") -> str:
    q = quote_plus(f'"{company}" "{role}"' if not location else f'"{company}" "{role}" {location}')
    return f"https://www.linkedin.com/search/results/people/?keywords={q}"


def _roles_from_row(row: dict) -> list[str]:
    mapping = {
        "backend": "Backend Engineer",
        "sde": "Software Development Engineer",
        "software": "Software Engineer",
        "data": "Data Engineer",
        "platform": "Platform Engineer",
        "cloud": "Cloud Engineer",
        "research": "Research Engineer",
        "ai": "AI Engineer",
        "infra": "Backend Engineer",
        "db": "Backend Engineer",
        "qa": "QA Automation Engineer",
        "sdet": "SDET",
    }
    raw_roles = row.get("roles", "")
    result = ["HR Recruiter"]
    for part in raw_roles.replace(" ", "").split("/"):
        if not part:
            continue
        key = part.lower()
        matched = next((v for k, v in mapping.items() if k in key), "Software Engineer")
        if matched not in result:
            result.append(matched)
    return result[:3]


def generate_leads(categories: list[str] | None = None, include_scraped_jobs: bool = True, scraped_only: bool = False) -> list[dict]:
    companies = [] if scraped_only else load_companies(categories)
    rows = []
    seen_companies = set()

    if include_scraped_jobs and not categories:
        for job in get_jobs(unapplied_only=False):
            name = (job.get("company") or "").strip()
            if not name or name.lower() in ("company", "employer", "naukri", "linkedin", "indeed"):
                continue
            if name.lower() in seen_companies:
                continue
            seen_companies.add(name.lower())
            loc = _primary_location(job.get("location", ""))
            for role in ("HR Recruiter", job.get("title") or "Software Engineer"):
                rows.append({
                    "company": name,
                    "category": "Scraped Job Target",
                    "location": loc,
                    "role": role,
                    "search_url": _linkedin_search_url(name, role, loc),
                    "careers_url": job.get("url", ""),
                    "email": "",
                    "status": "not contacted",
                })

    for co in companies:
        name = (co.get("company") or "").strip()
        if not name or name.lower() in seen_companies:
            continue
        seen_companies.add(name.lower())
        loc = _primary_location(co.get("location", ""))
        for role in _roles_from_row(co):
            rows.append({
                "company": name,
                "category": co.get("category", ""),
                "location": loc,
                "role": role,
                "search_url": _linkedin_search_url(name, role, loc),
                "careers_url": co.get("website", ""),
                "email": co.get("email", ""),
                "status": "not contacted",
            })
    return rows


def save_leads(rows: list[dict]):
    os.makedirs(os.path.dirname(LEADS_CSV), exist_ok=True)
    fieldnames = ["company", "category", "location", "role", "search_url", "careers_url", "email", "status"]
    with open(LEADS_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    for r in rows:
        save_lead(
            company=r["company"],
            category=r.get("category", ""),
            location=r.get("location", ""),
            role=r.get("role", ""),
            search_url=r["search_url"],
            careers_url=r.get("careers_url", ""),
            email=r.get("email", ""),
            status=r.get("status", "not contacted"),
        )
    print(f"[leads] saved {len(rows)} leads -> {LEADS_CSV} & hunter.db")


def load_leads() -> list[dict]:
    db_leads = get_leads()
    if db_leads:
        return db_leads
    if not os.path.exists(LEADS_CSV):
        return []
    with open(LEADS_CSV, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def run(categories: list[str] | None = None, include_scraped_jobs: bool = True, scraped_only: bool = False) -> list[dict]:
    rows = generate_leads(categories=categories, include_scraped_jobs=include_scraped_jobs, scraped_only=scraped_only)
    save_leads(rows)
    return rows
