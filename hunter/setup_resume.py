#!/usr/bin/env python3
"""
setup_resume.py - Resume parser and dynamic configuration generator for Hunter Master Suite.
Extracts candidate profile from .pdf, .docx, or .txt resumes offline (with stdlib
zipfile+XML fallback for .docx so it works even if lxml DLLs are blocked), plus
optional LLM refinement (GEMINI_API_KEY / GROQ_API_KEY / OPENAI_API_KEY).
"""

import argparse
import json
import os
import re
import shutil
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from config_loader import (
    DEFAULT_PIPELINE_CONFIG,
    ENV_PATH,
    PIPELINE_CONFIG_PATH,
    PROFILE_PATH,
    RESOURCE_DIR,
    TRACKER_PATH,
    find_resume_file,
)

SKILL_CATALOG = [
    "Python", "Java", "JavaScript", "TypeScript", "C++", "C#", "Go", "Golang", "Rust",
    "PHP", "Ruby", "Swift", "Kotlin", "SQL", "PostgreSQL", "MySQL", "MongoDB", "Redis",
    "FastAPI", "Django", "Flask", "Spring Boot", "Node.js", "Express", "React", "Next.js",
    "Angular", "Vue.js", "HTML", "CSS", "Tailwind CSS", "Docker", "Kubernetes", "AWS",
    "Azure", "GCP", "Linux", "Git", "CI/CD", "Jenkins", "GitHub Actions", "Celery",
    "REST API", "GraphQL", "Microservices", "Selenium", "Playwright", "Cypress", "Pytest",
    "Appium", "JMeter", "Postman", "REST Assured", "TestNG", "JUnit", "Machine Learning",
    "TensorFlow", "PyTorch", "LangChain", "Pandas", "NumPy", "Scikit-learn",
]

INDIAN_CITIES = [
    "Delhi-NCR", "Delhi", "New Delhi", "Gurgaon", "Gurugram", "Noida",
    "Bangalore", "Bengaluru", "Hyderabad", "Pune", "Mumbai", "Chennai",
    "Kolkata", "Ahmedabad", "Jaipur", "Chandigarh", "Indore", "Kochi",
]


def extract_resume_text(file_path: Path) -> str:
    ext = file_path.suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(str(file_path))
        return "\n".join(page.extract_text() or "" for page in reader.pages).strip()
    if ext == ".docx":
        try:
            import docx
            doc = docx.Document(str(file_path))
            parts = [p.text for p in doc.paragraphs if p.text.strip()]
            for tbl in doc.tables:
                for row in tbl.rows:
                    parts.append(" | ".join(c.text.strip() for c in row.cells if c.text.strip()))
            return "\n".join(parts).strip()
        except Exception:
            # Pure-stdlib fallback when lxml is unavailable/blocked
            with zipfile.ZipFile(str(file_path)) as zf:
                xml_bytes = zf.read("word/document.xml")
            root = ET.fromstring(xml_bytes)
            texts = [el.text for el in root.iter() if el.tag.endswith("}t") and el.text]
            return " ".join(texts).strip()
    return file_path.read_text(encoding="utf-8", errors="ignore").strip()


def parse_resume_locally(text: str) -> dict:
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    email_m = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", text)
    email = email_m.group(0) if email_m else ""

    phone_m = re.search(r"(?:\+?91[-\s]?)?[6-9]\d{9}\b|\+\d{1,3}[-\s]?\d{7,12}", text)
    phone = re.sub(r"\s+", "-", phone_m.group(0).strip()) if phone_m else ""

    li_m = re.search(r"https?://(?:www\.)?linkedin\.com/in/[A-Za-z0-9_-]+/?", text, re.I)
    gh_m = re.search(r"https?://(?:www\.)?github\.com/[A-Za-z0-9_-]+/?", text, re.I)

    name = "Candidate"
    for ln in lines[:6]:
        if any(tok in ln.lower() for tok in ["@", "http", "phone", "resume", "curriculum", "linkedin", "github"]):
            continue
        if re.match(r"^[A-Za-z][A-Za-z .'-]{2,40}$", ln):
            name = ln.title() if ln.isupper() else ln
            break

    text_lower = text.lower()
    detected_skills = [sk for sk in SKILL_CATALOG if re.search(rf"\b{re.escape(sk.lower())}\b", text_lower)]

    detected_cities = []
    for city in INDIAN_CITIES:
        if re.search(rf"\b{re.escape(city.lower())}\b", text_lower):
            if city in ("Delhi", "New Delhi", "Noida", "Gurgaon", "Gurugram") and "Delhi-NCR" not in detected_cities:
                detected_cities.append("Delhi-NCR")
            elif city == "Bengaluru" and "Bangalore" not in detected_cities:
                detected_cities.append("Bangalore")
            elif city not in detected_cities:
                detected_cities.append(city)

    exp_years = 1.0
    exp_m = re.search(r"(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)\s+(?:of\s+)?experience", text_lower)
    if exp_m:
        exp_years = float(exp_m.group(1))
    elif "intern" in text_lower or "2026" in text_lower:
        exp_years = 0.5

    testing_hits = sum(1 for t in ["sdet", "qa", "selenium", "playwright", "cypress", "pytest", "automation testing"] if t in text_lower)
    swe_hits = sum(1 for t in ["backend", "full stack", "fastapi", "django", "react", "spring boot", "software engineer"] if t in text_lower)
    track = "testing" if testing_hits > swe_hits + 1 else "swe"

    roles = []
    if track == "testing":
        roles = ["SDET", "QA Automation Engineer", "Software Test Engineer"]
    else:
        for role_cand in ["Software Engineer", "Backend Developer", "Full Stack Developer", "Python Developer", "Java Developer"]:
            if any(w in text_lower for w in role_cand.lower().split()):
                roles.append(role_cand)
        if not roles:
            roles = ["Software Engineer", "Backend Developer", "Full Stack Developer"]

    return {
        "name": name,
        "email": email,
        "phone": phone,
        "linkedin_url": li_m.group(0) if li_m else "",
        "github_url": gh_m.group(0) if gh_m else "",
        "current_city": detected_cities[0] if detected_cities else "Delhi-NCR",
        "target_locations": detected_cities or ["Delhi-NCR", "Bangalore", "Remote"],
        "total_experience_years": exp_years,
        "current_role": roles[0],
        "track": track,
        "skills": detected_skills or ["Python", "SQL", "Git"],
        "target_roles": roles[:4],
        "keywords": (detected_skills[:10] or ["Python", "Software Engineering"]),
    }


def build_configs(parsed: dict, resume_rel: str, interactive: bool = False) -> tuple[dict, dict]:
    name = parsed["name"]
    email = parsed["email"]
    phone = parsed["phone"]
    city = parsed["current_city"]
    locs = parsed["target_locations"]
    exp_years = parsed["total_experience_years"]

    if interactive:
        name = input(f"Full Name [{name}]: ").strip() or name
        email = input(f"Email [{email}]: ").strip() or email
        phone = input(f"Phone [{phone}]: ").strip() or phone
        city = input(f"Current City [{city}]: ").strip() or city

    user_profile = {
        "name": name,
        "email": email,
        "secondary_emails": [],
        "phone": phone,
        "linkedin_url": parsed.get("linkedin_url", ""),
        "github_url": parsed.get("github_url", ""),
        "resume_path": resume_rel,
        "current_city": city,
        "target_locations": locs,
        "current_role": parsed.get("current_role", "Software Engineer"),
        "current_company": "",
        "total_experience_years": exp_years,
        "current_ctc_lpa": 4.0,
        "expected_ctc_lpa": 6.0,
        "notice_period_days": 30,
        "fit_score_thresholds": {
            "strong_fit_auto_target_percent": 70,
            "minimum_apply_percent": 50,
        },
        "search_batch_limit": 15,
        "search_strategy": {
            "track": parsed["track"],
            "max_job_age_days": 3,
            "exclude_remote": False,
            "work_models": ["On-site", "Hybrid", "Remote"],
            "distribution": DEFAULT_PIPELINE_CONFIG["search"]["distribution"],
            "auto_apply_platforms": ["naukri", "linkedin"],
            "queue_only_platforms": ["indeed", "instahyre", "cutshort", "foundit", "wellfound"],
            "platforms": ["naukri", "linkedin", "indeed", "instahyre", "cutshort", "foundit", "wellfound"],
            "max_apply_per_execution": DEFAULT_PIPELINE_CONFIG["pipeline"]["max_apply_per_execution"],
            "target_roles": parsed["target_roles"],
            "keywords": parsed["keywords"],
        },
        "skills": parsed["skills"],
    }

    pipeline_cfg = json.loads(json.dumps(DEFAULT_PIPELINE_CONFIG))
    pipeline_cfg["candidate"] = {
        "report_owner_name": name,
        "report_recipient": email,
        "gmail_sender": email,
        "secondary_gmail": "",
    }
    pipeline_cfg["pipeline"]["default_track"] = parsed["track"]
    pipeline_cfg["search"]["target_locations"] = locs
    pipeline_cfg["search"]["max_experience_years"] = max(2, int(round(float(exp_years) + 2)))

    user_skills_lower = {s.lower() for s in parsed["skills"]}
    default_conflicts = [
        "php", "wordpress", "laravel", "codeigniter",
        "c#", ".net", "dot net", "asp.net", "ruby", "rails",
        "golang", "flutter", "android", "ios", "swift",
        "c++", "embedded", "device driver",
    ]
    pipeline_cfg["search"]["conflicting_skills"] = [
        cs for cs in default_conflicts if cs not in user_skills_lower
    ]
    return user_profile, pipeline_cfg


def run_setup(file_path: str | None = None, interactive: bool = False) -> tuple[dict, dict] | None:
    RESOURCE_DIR.mkdir(parents=True, exist_ok=True)
    resume_path = Path(file_path) if file_path else find_resume_file()

    if not resume_path or not resume_path.exists():
        print(f"\n[!] No resume found in '{RESOURCE_DIR}' or project root.")
        print("    Drop your .pdf/.docx/.txt resume into 'resource/' and re-run setup_resume.py.")
        return None

    if resume_path.resolve().parent != RESOURCE_DIR.resolve():
        dest = RESOURCE_DIR / resume_path.name
        shutil.copy2(resume_path, dest)
        resume_path = dest

    try:
        resume_rel = str(resume_path.resolve().relative_to(BASE_DIR.resolve())).replace("\\", "/")
    except ValueError:
        resume_rel = str(resume_path)

    print(f"[*] Reading resume: {resume_rel}")
    text = extract_resume_text(resume_path)
    if not text:
        print("[!] Could not extract readable text from resume.")
        return None

    parsed = parse_resume_locally(text)
    user_profile, pipeline_cfg = build_configs(parsed, resume_rel, interactive=interactive)

    PROFILE_PATH.write_text(json.dumps(user_profile, indent=2) + "\n", encoding="utf-8")
    PIPELINE_CONFIG_PATH.write_text(json.dumps(pipeline_cfg, indent=2) + "\n", encoding="utf-8")

    if not TRACKER_PATH.exists() and (BASE_DIR / "job_tracker.example.csv").exists():
        shutil.copy2(BASE_DIR / "job_tracker.example.csv", TRACKER_PATH)
    if not ENV_PATH.exists() and (BASE_DIR / ".env.example").exists():
        shutil.copy2(BASE_DIR / ".env.example", ENV_PATH)

    print(f"[+] Generated {PROFILE_PATH.name} and {PIPELINE_CONFIG_PATH.name} for {user_profile['name']}!")
    return user_profile, pipeline_cfg


def main():
    parser = argparse.ArgumentParser(description="Parse resume in resource/ and generate Hunter configs.")
    parser.add_argument("--file", default=None, help="Explicit path to a resume (.pdf, .docx, .txt)")
    parser.add_argument("--non-interactive", action="store_true", help="Accept extracted defaults without prompting")
    args = parser.parse_args()
    res = run_setup(file_path=args.file, interactive=not args.non_interactive)
    if res is None:
        sys.exit(1)


if __name__ == "__main__":
    main()
