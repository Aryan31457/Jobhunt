"""Dynamic configuration bridge for Hunter Master Suite."""
import csv
import os
from config_loader import (
    COMPANIES_CSV_PATH,
    PLACEHOLDER_EMAILS,
    PLACEHOLDER_PASSWORDS,
    find_resume_file,
    load_env_files,
    load_pipeline_config,
    load_profile,
)

load_env_files()

_profile = load_profile(exit_on_missing=False)
_cfg = load_pipeline_config()

YOUR_NAME = _profile.get("name") or "Candidate"
YOUR_ROLE = _profile.get("current_role") or "Software Engineer"
YOUR_LINKEDIN = _profile.get("linkedin_url") or ""
YOUR_GITHUB = _profile.get("github_url") or ""
YOUR_COLLEGE = _profile.get("college") or ""
YOUR_CGPA = _profile.get("cgpa") or ""
YOUR_DSA = _profile.get("dsa_summary") or ""
YOUR_INTERNSHIP = _profile.get("experience_summary") or ""
YOUR_HACKATHONS = _profile.get("achievements") or ""
YOUR_STACK = ", ".join(_profile.get("skills") or ["Python", "SQL", "Git"])

_raw_email = (_profile.get("email") or os.getenv("GMAIL_USER") or "").strip()
YOUR_EMAIL = "" if _raw_email in PLACEHOLDER_EMAILS else _raw_email
YOUR_PHONE = (_profile.get("phone") or "").strip()

_resume = find_resume_file(_profile)
RESUME_PDF = str(_resume) if _resume else ""

# Optional free-tier API keys (loaded from .env; never hardcoded)
HUNTER_API_KEY = os.getenv("HUNTER_API_KEY", "").strip()
APOLLO_API_KEY = os.getenv("APOLLO_API_KEY", "").strip()
SNOV_CLIENT_ID = os.getenv("SNOV_CLIENT_ID", "").strip()
SNOV_CLIENT_SECRET = os.getenv("SNOV_CLIENT_SECRET", "").strip()

# Gmail SMTP (App password from .env)
_gmail_addr = (
    os.getenv("GMAIL_USER")
    or _cfg.get("candidate", {}).get("gmail_sender")
    or YOUR_EMAIL
).strip()
GMAIL_ADDRESS = "" if _gmail_addr in PLACEHOLDER_EMAILS else _gmail_addr

_gmail_pw = (os.getenv("GMAIL_APP_PASSWORD") or "").strip()
GMAIL_APP_PASSWORD = "" if _gmail_pw in PLACEHOLDER_PASSWORDS else _gmail_pw

_CSV = str(COMPANIES_CSV_PATH)


def load_companies(categories: list[str] | None = None) -> list[dict]:
    if not os.path.exists(_CSV):
        return []
    with open(_CSV, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if categories:
        cats = {c.lower() for c in categories}
        rows = [r for r in rows if r.get("category", "").lower() in cats]
    return rows


def company_names(categories: list[str] | None = None) -> list[str]:
    return [r["company"] for r in load_companies(categories) if r.get("company")]


TARGET_COMPANIES = company_names()
TARGET_ROLES = (
    _profile.get("search_strategy", {}).get("target_roles")
    or [
        "Software Engineer",
        "Backend Engineer",
        "Python Developer",
        "Full Stack Developer",
    ]
)
TARGET_LOCATIONS = (
    _cfg.get("search", {}).get("target_locations")
    or _profile.get("target_locations")
    or ["Delhi-NCR", "Gurgaon", "Noida", "Bangalore"]
)
FOLLOWUP_AFTER_DAYS = 3
PRIORITY_CATEGORIES = ["Startup", "Product", "Product Engineering", "Fintech"]
