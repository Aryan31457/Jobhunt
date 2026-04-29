import csv, os

# ── Your profile ───────────────────────────────────────────────────────────
YOUR_NAME       = "Aryan Singh"
YOUR_ROLE       = "Backend Developer (Python | Django | FastAPI | Celery | Docker) — IIIT Una, B.Tech CS '26"
YOUR_LINKEDIN   = "https://www.linkedin.com/in/aryan-singh31457/"
YOUR_COLLEGE    = "IIIT Una"
YOUR_CGPA       = "8.14"
YOUR_DSA        = "1000+ DSA problems, CodeChef 3-star (1753), Codeforces Pupil (1235)"
YOUR_INTERNSHIP = "SWE Intern @ 314e Corporation (backend pipelines, ETL, SQL optimization)"
YOUR_HACKATHONS = "1st at E-Summit Hackathon (100+ teams), 3rd at Fintech Hackathon (200+ teams)"
YOUR_STACK      = "Python, Django, FastAPI, Celery, Redis, Docker, AWS, SQL"

# ── Contact & apply info (used by outreach + auto-apply) ──────────────────
YOUR_EMAIL      = "your.email@gmail.com"          # Gmail you send FROM
YOUR_PHONE      = "+91-XXXXXXXXXX"
RESUME_PDF      = os.path.join(os.path.dirname(__file__), "Aryan_SDE_RESUME.pdf")

# ── API keys (all free tiers, no credit card) ─────────────────────────────
# Hunter.io  → https://hunter.io          free: 25 domain searches/month
HUNTER_API_KEY  = ""

# Apollo.io  → https://app.apollo.io      free: 50 email credits/month
# Settings → Integrations → API Keys → Create Key
APOLLO_API_KEY  = "10MdSEVT2NvF6ex9-wHqDg"

# Snov.io    → https://app.snov.io        free: 50 credits/month
# Settings → API → Client ID + Secret
SNOV_CLIENT_ID     = ""
SNOV_CLIENT_SECRET = ""

# ── Gmail SMTP (for email outreach) ───────────────────────────────────────
# Generate an App Password: Google Account → Security → App Passwords
GMAIL_ADDRESS       = YOUR_EMAIL
GMAIL_APP_PASSWORD  = ""   # 16-char app password, NOT your Google password

# ── Company CSV ───────────────────────────────────────────────────────────
_CSV = os.path.join(os.path.dirname(__file__), "data", "companies.csv")


def load_companies(categories: list[str] | None = None) -> list[dict]:
    with open(_CSV, newline="") as f:
        rows = list(csv.DictReader(f))
    if categories:
        cats = {c.lower() for c in categories}
        rows = [r for r in rows if r["category"].lower() in cats]
    return rows


def company_names(categories: list[str] | None = None) -> list[str]:
    return [r["company"] for r in load_companies(categories)]


TARGET_COMPANIES    = company_names()
TARGET_ROLES        = [
    "Backend Engineer",
    "Software Development Engineer",
    "Python Developer",
    "Software Engineer",
    "SDE",
]
TARGET_LOCATIONS    = ["Noida", "Gurgaon", "Delhi NCR", "Delhi"]
FOLLOWUP_AFTER_DAYS = 3
PRIORITY_CATEGORIES = ["Startup", "Product", "Product Engineering", "Fintech"]