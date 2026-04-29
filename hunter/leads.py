"""Generate LinkedIn people-search URLs and careers-page links for every company."""
import csv
import os
from urllib.parse import quote_plus
from config import load_companies, TARGET_ROLES

LEADS_CSV = os.path.join(os.path.dirname(__file__), "data", "leads.csv")


def _primary_location(raw: str) -> str:
    """Take the first location from a slash-separated string."""
    return raw.split("/")[0].strip()


def _linkedin_search_url(company: str, role: str, location: str) -> str:
    q   = quote_plus(f'"{company}" "{role}"')
    loc = quote_plus(location)
    return f"https://www.linkedin.com/search/results/people/?keywords={q}&geoUrn={loc}"


def _roles_from_row(row: dict) -> list[str]:
    """Split 'Backend/Data' → ['Backend Engineer', 'Data Engineer'], map to real titles."""
    mapping = {
        "backend":   "Backend Engineer",
        "sde":       "Software Development Engineer",
        "software":  "Software Engineer",
        "data":      "Data Engineer",
        "platform":  "Platform Engineer",
        "cloud":     "Cloud Engineer",
        "research":  "Research Engineer",
        "ai":        "AI Engineer",
        "infra":     "Backend Engineer",
        "db":        "Backend Engineer",
    }
    raw_roles = row.get("roles", "")
    result = []
    for part in raw_roles.replace(" ", "").split("/"):
        key = part.lower()
        matched = next((v for k, v in mapping.items() if k in key), "Software Engineer")
        if matched not in result:
            result.append(matched)
    return result or ["Software Engineer"]


def generate_leads(categories: list[str] | None = None) -> list[dict]:
    companies = load_companies(categories)
    rows = []
    for co in companies:
        loc = _primary_location(co["location"])
        roles = _roles_from_row(co)
        for role in roles[:2]:          # max 2 roles per company keeps list focused
            rows.append({
                "company":    co["company"],
                "category":   co["category"],
                "location":   loc,
                "role":       role,
                "search_url": _linkedin_search_url(co["company"], role, loc),
                "careers_url": co["website"],
                "email":      co["email"],
                "status":     "not contacted",
            })
    return rows


def save_leads(rows: list[dict]):
    os.makedirs(os.path.dirname(LEADS_CSV), exist_ok=True)
    fieldnames = ["company", "category", "location", "role", "search_url", "careers_url", "email", "status"]
    with open(LEADS_CSV, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    print(f"[leads] saved {len(rows)} leads → {LEADS_CSV}")


def load_leads() -> list[dict]:
    if not os.path.exists(LEADS_CSV):
        return []
    with open(LEADS_CSV, newline="") as f:
        return list(csv.DictReader(f))


def run(categories: list[str] | None = None):
    rows = generate_leads(categories)
    save_leads(rows)
    return rows