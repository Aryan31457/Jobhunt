#!/usr/bin/env python3
"""
config_loader.py - Shared dynamic configuration loader for Hunter Master Suite.
Reads user_profile.json, pipeline_config.json, .env, and locates the user's resume
in resource/ or project root with zero forced hardcoded personal details.
"""

import json
import os
import sys
from copy import deepcopy
from pathlib import Path
try:
    from dotenv import dotenv_values, load_dotenv
except ImportError:
    def dotenv_values(path):
        vals = {}
        try:
            for line in Path(path).read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip().strip('"').strip("'")
        except Exception:
            pass
        return vals

    def load_dotenv(path, override=False):
        for k, v in dotenv_values(path).items():
            if override or k not in os.environ:
                os.environ[k] = v

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
RESOURCE_DIR = BASE_DIR / "resource"
SESSIONS_DIR = BASE_DIR / ".sessions"
APPLICATIONS_DIR = BASE_DIR / "applications"
OUTREACH_DIR = APPLICATIONS_DIR / "outreach"
TAILORED_RESUMES_DIR = APPLICATIONS_DIR / "tailored_resumes"

PROFILE_PATH = BASE_DIR / "user_profile.json"
PROFILE_EXAMPLE_PATH = BASE_DIR / "user_profile.example.json"
PIPELINE_CONFIG_PATH = BASE_DIR / "pipeline_config.json"
PIPELINE_CONFIG_EXAMPLE_PATH = BASE_DIR / "pipeline_config.example.json"

TRACKER_PATH = BASE_DIR / "job_tracker.csv"
CONTACTS_CSV_PATH = BASE_DIR / "company_contacts.csv"
CONTACTS_JSON_PATH = BASE_DIR / "company_contacts.json"
SEARCH_CACHE_PATH = BASE_DIR / "multi_platform_search.json"
DB_PATH = DATA_DIR / "hunter.db"
COMPANIES_CSV_PATH = DATA_DIR / "companies.csv"
LEADS_CSV_PATH = DATA_DIR / "leads.csv"

ENV_PATH = BASE_DIR / ".env"
PARENT_ENV_PATH = BASE_DIR.parent / ".env"

PLACEHOLDER_EMAILS = {"", "your_email@gmail.com", "your.email@gmail.com"}
PLACEHOLDER_PASSWORDS = {"", "your_16_digit_app_password"}


def _clean_env_val(val: str | None, placeholders: set[str]) -> str:
    cleaned = (val or "").strip()
    return "" if cleaned in placeholders else cleaned


def load_env_files() -> None:
    """Load project .env and backfill missing/placeholder Gmail keys from parent .env if present."""
    if ENV_PATH.exists():
        load_dotenv(ENV_PATH, override=False)

    if PARENT_ENV_PATH.exists():
        parent_vals = dotenv_values(PARENT_ENV_PATH)
        for key, placeholders in (
            ("GMAIL_USER", PLACEHOLDER_EMAILS),
            ("GMAIL_APP_PASSWORD", PLACEHOLDER_PASSWORDS),
            ("GMAIL_USER_2", PLACEHOLDER_EMAILS),
            ("GMAIL_APP_PASSWORD_2", PLACEHOLDER_PASSWORDS),
        ):
            cur = _clean_env_val(os.getenv(key), placeholders)
            fallback = _clean_env_val(parent_vals.get(key), placeholders)
            if not cur and fallback:
                os.environ[key] = fallback


load_env_files()

CITY_ALIASES = {
    "delhi-ncr": ["delhi", "new delhi", "ncr", "delhi-ncr", "delhi ncr", "noida", "gurgaon", "gurugram", "faridabad", "ghaziabad"],
    "delhi": ["delhi", "new delhi", "ncr", "noida", "gurgaon", "gurugram"],
    "ncr": ["ncr", "delhi", "new delhi", "noida", "gurgaon", "gurugram", "faridabad", "ghaziabad"],
    "bangalore": ["bangalore", "bengaluru"],
    "bengaluru": ["bengaluru", "bangalore"],
    "mumbai": ["mumbai", "navi mumbai", "thane"],
    "hyderabad": ["hyderabad", "secunderabad"],
    "pune": ["pune", "pimpri", "chinchwad"],
    "chennai": ["chennai"],
    "kolkata": ["kolkata", "calcutta"],
    "ahmedabad": ["ahmedabad", "gandhinagar"],
    "gurgaon": ["gurgaon", "gurugram"],
    "gurugram": ["gurugram", "gurgaon"],
}

DEFAULT_PIPELINE_CONFIG = {
    "candidate": {
        "report_owner_name": "",
        "report_recipient": "",
        "gmail_sender": "",
        "secondary_gmail": "",
    },
    "pipeline": {
        "default_track": "swe",
        "apply_mode": "review",
        "auto_apply_platforms": ["naukri", "linkedin"],
        "queue_only_platforms": ["indeed", "instahyre", "cutshort", "foundit", "wellfound"],
        "max_apply_per_execution": {
            "naukri": 30,
            "linkedin": 20,
            "indeed": 5,
            "instahyre": 20,
        },
        "send_email_report": True,
        "wait_for_internet_seconds": 60,
        "delay_between_applications_seconds": 5,
        "chrome_profile": "Default",
    },
    "search": {
        "max_job_age_days": 3,
        "exclude_remote": False,
        "work_models": ["On-site", "Hybrid", "Remote"],
        "target_locations": ["Delhi-NCR", "Gurgaon", "Noida", "Bangalore"],
        "min_experience_years": 0,
        "max_experience_years": 3,
        "minimum_fitness_score": 50,
        "exclude_senior_titles": True,
        "conflicting_skills": [],
        "custom_queries": {
            "naukri": [],
            "linkedin": [],
            "indeed": [],
        },
        "distribution": {
            "naukri": 8,
            "linkedin": 8,
            "indeed": 8,
            "instahyre": 5,
            "cutshort": 5,
            "foundit": 5,
            "wellfound": 5,
        },
    },
    "gmail_scanner": {
        "scan_from_tracker": True,
        "extra_watch_keywords": ["Instahyre", "Naukri", "LinkedIn", "Interview", "Shortlisted"],
        "max_companies_to_scan": 25,
    },
    "contact_extraction": {
        "enabled": True,
        "auto_connect_linkedin": True,
        "connect_mode": "auto",
        "max_companies_per_run": 10,
        "max_hr_per_company": 5,
        "max_employees_per_company": 5,
        "crawl_company_website": True,
        "extract_linkedin_people": True,
        "extract_linkedin_contact_info": True,
        "verify_email_smtp": False,
        "hr_search_keywords": [
            "HR",
            "Recruiter",
            "Talent Acquisition",
            "People Operations",
            "Hiring Manager",
        ],
        "employee_search_keywords": [
            "Software Engineer",
            "Engineering Manager",
            "Tech Lead",
            "Developer",
            "QA",
        ],
    },
    "email_outreach": {
        "enabled": False,
        "dry_run": True,
        "max_emails_per_run": 10,
        "delay_between_emails_seconds": 3,
        "attach_resume": True,
        "default_template": "hr",
        "templates": {
            "hr_subject": "Application for {job_role} at {company} — {candidate_name}",
            "hr_body": (
                "Hi {contact_first_name},\n\n"
                "I'm {candidate_name}, a {candidate_role} with {experience_years} years of experience in {skills}.\n\n"
                "I noticed the {job_role} opening at {company} and have attached my tailored resume for your review. "
                "{tailored_highlight}"
                "I'd welcome the chance to discuss how my background aligns with your team's needs.\n\n"
                "Best regards,\n{candidate_name}\n{candidate_phone} | {candidate_email}\n{linkedin_url}"
            ),
            "referral_subject": "Referral Request — {job_role} at {company}",
            "referral_body": (
                "Hi {contact_first_name},\n\n"
                "I came across your profile while researching {company}'s engineering team and noticed the {job_role} opportunity.\n\n"
                "I'm {candidate_name} ({candidate_role}) with {experience_years} years of experience working with {skills}. "
                "{tailored_highlight}"
                "If there's a fit and you'd be comfortable referring me or pointing me to the hiring team, I'd really appreciate it — I've attached my resume for quick reference.\n\n"
                "Best regards,\n{candidate_name}\n{candidate_phone} | {candidate_email}\n{linkedin_url}"
            ),
            "hiring_manager_subject": "Engineering Fit for {job_role} at {company} — {candidate_name}",
            "hiring_manager_body": (
                "Hi {contact_first_name},\n\n"
                "I saw the {job_role} opening at {company} and wanted to reach out directly. "
                "I'm {candidate_name}, a {candidate_role} ({experience_years} yrs) focused on {skills}.\n\n"
                "{tailored_highlight}"
                "I've attached my resume tailored for this role and would love 10 minutes to connect if my background fits your team.\n\n"
                "Best regards,\n{candidate_name}\n{candidate_phone} | {candidate_email}\n{linkedin_url}"
            ),
            "followup_subject": "Following up: {job_role} at {company} — {candidate_name}",
            "followup_body": (
                "Hi {contact_first_name},\n\n"
                "Hope your week is going well! Just following up briefly on my note regarding the {job_role} opening at {company}. "
                "I remain very excited about the team and have re-attached my resume for convenience.\n\n"
                "Best regards,\n{candidate_name}\n{candidate_phone} | {candidate_email}"
            ),
        },
    },
    "safety": {
        "enabled": True,
        "min_delay_sec": 2.0,
        "max_delay_sec": 4.5,
        "max_requests_per_platform_run": 18,
        "max_jobs_per_platform_cap": 8,
        "max_companies_crawl_per_run": 8,
        "max_profiles_per_company": 6,
        "cooldown_on_block_sec": 15,
    },
    "resume_customization": {
        "enabled": True,
        "max_resumes_per_run": 25,
        "output_format": "both",
    },
    "linkedin_outreach": {
        "enabled": False,
        "mode": "review",
        "target_categories": ["HR", "Hiring Manager", "Employee"],
        "max_connect_per_run": 10,
        "max_messages_per_run": 10,
        "delay_between_actions_seconds": 8,
        "send_note_with_connect": True,
        "max_note_chars": 280,
        "headless": True,
        "templates": {
            "hr_connect_note": (
                "Hi {contact_first_name}, I recently applied for the {job_role} role at {company}. "
                "With {experience_years} yrs in {top_skills}, I'd love to connect and learn more about the team!"
            ),
            "employee_connect_note": (
                "Hi {contact_first_name}, I came across the {job_role} opening at {company} and noticed your work there. "
                "I'm a {candidate_role} ({top_skills}) and would love to connect!"
            ),
            "hr_message_template": (
                "Hi {contact_first_name},\n\n"
                "Hope you're doing well! I noticed the {job_role} opening at {company} and wanted to reach out directly. "
                "I have {experience_years} years of experience working with {skills} and would be excited to contribute to {company}.\n\n"
                "Could you let me know if my profile aligns with what your team is looking for? Happy to share my resume.\n"
                "Job link: {job_url}\n\n"
                "Best regards,\n{candidate_name}\n{candidate_phone} | {candidate_email}"
            ),
            "employee_message_template": (
                "Hi {contact_first_name},\n\n"
                "Hope you're doing well! I'm interested in the {job_role} role at {company} and saw you're part of the team. "
                "I bring {experience_years} years of experience in {skills}.\n\n"
                "If you're open to it, I'd really appreciate any insights on the team or a referral if my background fits.\n"
                "Job link: {job_url}\n\n"
                "Thanks,\n{candidate_name}"
            ),
        },
    },
}


def _deep_merge(base: dict, override: dict) -> dict:
    merged = deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _deep_merge(merged[k], v)
        elif v is not None:
            merged[k] = v
    return merged


def load_profile(exit_on_missing: bool = False) -> dict:
    if PROFILE_PATH.exists():
        with open(PROFILE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)

    if exit_on_missing:
        print(
            f"[!] Profile not found at {PROFILE_PATH}.\n"
            f"    Drop your resume inside '{RESOURCE_DIR.name}/' and run: python setup_resume.py"
        )
        sys.exit(1)

    if PROFILE_EXAMPLE_PATH.exists():
        with open(PROFILE_EXAMPLE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_profile(profile: dict) -> None:
    PROFILE_PATH.write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")


def load_pipeline_config() -> dict:
    cfg = deepcopy(DEFAULT_PIPELINE_CONFIG)
    if PIPELINE_CONFIG_PATH.exists():
        try:
            with open(PIPELINE_CONFIG_PATH, "r", encoding="utf-8") as f:
                user_cfg = json.load(f)
            cfg = _deep_merge(cfg, user_cfg)
        except Exception as e:
            print(f"[!] Warning reading {PIPELINE_CONFIG_PATH.name}: {e}")

    profile = load_profile(exit_on_missing=False)
    strategy = profile.get("search_strategy", {})

    env_gmail = _clean_env_val(os.getenv("GMAIL_USER"), PLACEHOLDER_EMAILS)
    env_gmail_2 = _clean_env_val(os.getenv("GMAIL_USER_2"), PLACEHOLDER_EMAILS)
    profile_email = _clean_env_val(profile.get("email"), PLACEHOLDER_EMAILS)

    if not cfg["candidate"].get("report_owner_name"):
        cfg["candidate"]["report_owner_name"] = profile.get("name", "Candidate")
    if not _clean_env_val(cfg["candidate"].get("report_recipient"), PLACEHOLDER_EMAILS):
        cfg["candidate"]["report_recipient"] = profile_email or env_gmail
    if not _clean_env_val(cfg["candidate"].get("gmail_sender"), PLACEHOLDER_EMAILS):
        cfg["candidate"]["gmail_sender"] = env_gmail or profile_email
    if not _clean_env_val(cfg["candidate"].get("secondary_gmail"), PLACEHOLDER_EMAILS):
        sec = profile.get("secondary_emails") or []
        sec_first = _clean_env_val(sec[0], PLACEHOLDER_EMAILS) if sec else ""
        cfg["candidate"]["secondary_gmail"] = env_gmail_2 or sec_first

    if not PIPELINE_CONFIG_PATH.exists() and strategy:
        if "distribution" in strategy:
            cfg["search"]["distribution"] = _deep_merge(cfg["search"]["distribution"], strategy["distribution"])
        if "exclude_remote" in strategy:
            cfg["search"]["exclude_remote"] = strategy["exclude_remote"]
        if "auto_apply_platforms" in strategy:
            cfg["pipeline"]["auto_apply_platforms"] = strategy["auto_apply_platforms"]
        if "max_apply_per_execution" in strategy:
            cfg["pipeline"]["max_apply_per_execution"] = _deep_merge(
                cfg["pipeline"]["max_apply_per_execution"], strategy["max_apply_per_execution"]
            )
        if profile.get("target_locations"):
            cfg["search"]["target_locations"] = profile["target_locations"]
        if profile.get("total_experience_years") is not None:
            exp = float(profile.get("total_experience_years", 1.0))
            cfg["search"]["max_experience_years"] = max(2, int(round(exp + 2)))

    return cfg


def save_pipeline_config(cfg: dict) -> None:
    PIPELINE_CONFIG_PATH.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")


def expand_location_terms(locations: list) -> list:
    terms = []
    for loc in locations or []:
        loc_l = str(loc).strip().lower()
        if not loc_l or loc_l == "remote":
            continue
        terms.append(loc_l)
        for alias in CITY_ALIASES.get(loc_l, []):
            if alias not in terms:
                terms.append(alias)
        for part in loc_l.replace("/", " ").replace("-", " ").split():
            if len(part) >= 3 and part not in terms:
                terms.append(part)
    return terms


def find_resume_file(profile: dict | None = None) -> Path | None:
    if profile and profile.get("resume_path"):
        p = Path(profile["resume_path"])
        if not p.is_absolute():
            p = BASE_DIR / p
        if p.exists() and p.is_file():
            return p

    candidates = []
    for search_dir in (RESOURCE_DIR, BASE_DIR):
        if not search_dir.exists():
            continue
        for ext in ("*.pdf", "*.docx", "*.doc", "*.txt"):
            for f in search_dir.glob(ext):
                if f.is_file() and not f.name.startswith(".") and f.name.lower() != "requirements.txt":
                    candidates.append(f)

    if not candidates:
        return None
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return candidates[0]
