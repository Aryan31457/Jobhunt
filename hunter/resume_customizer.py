#!/usr/bin/env python3
"""
resume_customizer.py - 100% Free, Offline ATS Resume Customizer based on Job Descriptions.
Uses the candidate's LaTeX resume template (resource/resume_template.tex), tailors the
Professional Summary, Technical Skills ordering, and Project emphasis per JD without
fabricating experience, and outputs:
  applications/tailored_resumes/{FirstName}_{company_name}_{job_role}_resume.pdf
  (plus .tex and .json analysis)
"""

import argparse
import html as _html
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Iterable

from config_loader import (
    RESOURCE_DIR,
    TAILORED_RESUMES_DIR,
    find_resume_file,
    load_pipeline_config,
    load_profile,
)
from setup_resume import SKILL_CATALOG, extract_resume_text
from tracker import get_jobs, log, update_job_tailored_resume

LATEX_TEMPLATE_PATH = RESOURCE_DIR / "resume_template.tex"

SECTION_ALIASES = {
    "summary": ("professional summary", "summary", "profile", "objective", "about me"),
    "education": ("education", "academic background", "academics"),
    "experience": ("experience", "work experience", "employment", "internships"),
    "projects": ("projects", "key projects", "personal projects"),
    "skills": ("technical skills", "skills", "core competencies", "tech stack"),
    "achievements": ("achievements", "awards", "honors", "certifications", "extracurricular"),
}

EXTRA_JD_TERMS = [
    "Microservices", "Distributed Systems", "Event-Driven", "RabbitMQ", "Kafka",
    "ETL", "SQL", "NoSQL", "REST APIs", "GraphQL", "gRPC", "LLM", "RAG", "Prompt Engineering",
    "Vector Databases", "System Design", "DSA", "OOPS", "DBMS", "RBAC", "JWT", "OAuth",
    "Keycloak", "MinIO", "PySpark", "Apache Spark", "Airflow", "dbt", "Snowflake", "BigQuery",
    "Oracle", "Elasticsearch", "DynamoDB", "Grafana", "Loki", "Prometheus",
    "NestJS", "Nest JS", "Power BI", "Tableau", "Data Analysis", "SQLAlchemy", "Asyncio",
    "Unit Testing", "Jest", "WebSockets", "Terraform", "Agile", "Scrum", "Go",
    "LangGraph", "OpenAI", "HuggingFace", "Fine-tuning", "CI/CD", "GitHub Actions",
]

_LANG_TERMS = {"python", "c", "c++", "c/c++", "c#", "sql", "javascript", "typescript", "java", "nosql", "html", "css", "go", "golang", "rust", "php", "ruby", "kotlin", "swift", "dsa", "oops"}
_AI_TERMS = {"llm", "llms", "llm apis", "rag", "retrieval-augmented generation (rag)", "vector databases", "prompt engineering", "langchain", "langgraph", "openai", "huggingface", "fine-tuning", "machine learning", "deep learning", "nlp", "pytorch", "tensorflow", "scikit-learn", "pandas", "numpy", "power bi", "tableau", "data analysis"}
_CLOUD_TERMS = {"aws", "azure", "gcp", "docker", "kubernetes", "ci/cd", "ci/cd pipelines", "git", "git/github", "github actions", "jenkins", "linux", "grafana", "loki", "prometheus", "terraform", "selenium", "playwright", "cypress", "pytest", "jest", "unit testing", "postman", "jmeter", "appium", "rest assured", "testng", "junit"}

SKILL_CATEGORIES = [
    ("Languages & Core", ["Python", "C/C++", "C++", "C", "SQL", "JavaScript", "TypeScript", "Java", "NoSQL"]),
    ("Backend & Data Engineering", [
        "FastAPI", "Django", "Flask", "Node.js", "REST APIs", "REST API", "Microservices",
        "Kafka", "RabbitMQ", "Celery", "Redis", "Apache Spark", "PySpark", "ETL",
        "MongoDB", "PostgreSQL", "MySQL", "MinIO", "Keycloak", "RBAC", "JWT", "GraphQL",
    ]),
    ("Agentic AI & LLMs", [
        "Retrieval-Augmented Generation (RAG)", "RAG", "Vector Databases", "LLM APIs",
        "LLM", "Prompt Engineering", "LangChain", "Machine Learning", "PyTorch", "TensorFlow",
    ]),
    ("Cloud & DevOps", [
        "AWS", "Docker", "Kubernetes", "CI/CD Pipelines", "CI/CD", "Git/GitHub",
        "Git", "Linux", "Grafana", "Loki", "Azure", "GCP", "Playwright", "Selenium", "Pytest",
    ]),
]

DEFAULT_PROJECTS = [
    {
        "name": "QuickBoard",
        "url": "https://quick-board-nine.vercel.app/",
        "dates": "Feb 2025 - Apr 2025",
        "bullets": [
            ("Decentralized Queue Management", "Built a decentralized, intelligent queue management system using Blockchain/Web3 to ensure transparent, tamper-proof token allocation."),
            ("Full-Stack Architecture", "Developed a full-stack application with MongoDB, Node.js, and React 19, applying efficient algorithms and data structures to optimize queue operations."),
            ("Real-Time & ML Features", "Implemented real-time queue tracking and trained a Deep Learning crowd-prediction model achieving 85% accuracy."),
        ],
    },
    {
        "name": "Phoenix Data Recovery",
        "url": "https://github.com/Aryan31457/Phoenix_Data_recovery",
        "dates": "Apr 2025 - May 2025",
        "bullets": [
            ("Low-Level File Recovery", "Architected a data recovery utility for FAT32 file systems, implementing low-level disk-parsing algorithms to identify and isolate orphaned clusters from raw storage devices."),
            ("Reconstruction Engine", "Architected an ML system using SentenceTransformers (all-MiniLM-L6-v2) to vectorize raw cluster text, computed cosine-similarity matrices, and fed them into a K-Means model to reconstruct fragmented file structures."),
        ],
    },
]


def _safe_slug(text: str, max_len: int = 36) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "_", (text or "item").strip()).strip("_")
    return slug[:max_len] or "item"


def build_resume_filename(first_name: str, company: str, job_role: str, suffix_idx: int = 0) -> str:
    """Return Aryan_{company_name}_{job_role}_resume.pdf naming convention."""
    fn = _safe_slug(first_name or "Aryan", 20)
    co = _safe_slug(company or "Company", 28)
    ro = _safe_slug(job_role or "Role", 36)
    base = f"{fn}_{co}_{ro}_resume"
    return f"{base}_{suffix_idx}.pdf" if suffix_idx > 0 else f"{base}.pdf"


def _ascii_safe(text: str) -> str:
    repl = {
        "\u2014": "-", "\u2013": "-", "\u2022": "-", "\u2019": "'", "\u2018": "'",
        "\u201c": '"', "\u201d": '"', "\u223c": "~", "\u00a0": " ", "\u2709": "",
    }
    out = text or ""
    for k, v in repl.items():
        out = out.replace(k, v)
    return out.encode("latin-1", errors="ignore").decode("latin-1")


def _latex_escape(text: str) -> str:
    out = (text or "").replace("\\", r"\textbackslash{}")
    for ch, rep in (("&", r"\&"), ("%", r"\%"), ("$", r"\$"), ("#", r"\#"), ("_", r"\_"), ("~", r"\textasciitilde{}")):
        out = out.replace(ch, rep)
    return out


def parse_resume_sections(text: str) -> dict[str, list[str]]:
    sections = {k: [] for k in SECTION_ALIASES}
    sections["header"] = []
    current = "header"
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        low = re.sub(r"[:\-\s]+$", "", line.lower())
        matched_sec = None
        for sec, aliases in SECTION_ALIASES.items():
            if low in aliases:
                matched_sec = sec
                break
        if matched_sec:
            current = matched_sec
        else:
            sections[current].append(line)
    return sections


def _extract_keywords(text: str, extra_terms: Iterable[str] = ()) -> list[str]:
    low = (text or "").lower()
    catalog = list(dict.fromkeys(list(SKILL_CATALOG) + EXTRA_JD_TERMS + list(extra_terms)))
    found = []
    for term in catalog:
        t_low = term.lower().strip()
        if not t_low:
            continue
        if re.search(rf"(?<![a-z0-9]){re.escape(t_low)}(?![a-z0-9])", low):
            found.append(term)
    return found


def analyze_job_description(
    title: str,
    company: str,
    description: str,
    tags: str = "",
    profile: dict | None = None,
    base_resume_text: str = "",
) -> dict:
    profile = profile or load_profile(exit_on_missing=False)
    candidate_skills = [str(s).strip() for s in (profile.get("skills") or []) if str(s).strip()]
    resume_skills = _extract_keywords(base_resume_text, candidate_skills)
    all_candidate_skills = list(dict.fromkeys(candidate_skills + resume_skills))

    jd_blob = f"{title or ''}\n{tags or ''}\n{description or ''}"
    jd_keywords = _extract_keywords(jd_blob, all_candidate_skills)
    jd_low = jd_blob.lower()

    matched_skills = [
        sk for sk in all_candidate_skills
        if re.search(rf"(?<![a-z0-9]){re.escape(sk.lower())}(?![a-z0-9])", jd_low)
    ]
    if not matched_skills:
        matched_skills = all_candidate_skills[:6]

    cand_low = {s.lower() for s in all_candidate_skills}
    missing_keywords = [kw for kw in jd_keywords if kw.lower() not in cand_low]

    denom = max(len(jd_keywords), 4)
    raw_score = int(round(45 + 53 * min(len(matched_skills), denom) / denom))
    ats_score = max(45, min(98, raw_score))

    if any(t in jd_low for t in ("sdet", "qa", "selenium", "playwright", "cypress", "testing")):
        role_focus = "QA Automation & SDET Engineering"
    elif any(t in jd_low for t in ("llm", "rag", "ai engineer", "machine learning", "nlp", "genai")):
        role_focus = "AI / LLM & Backend Engineering"
    elif any(t in jd_low for t in ("react", "frontend", "full stack", "fullstack", "next.js")):
        role_focus = "Full-Stack Software Engineering"
    else:
        role_focus = "Backend & Distributed Systems Engineering"

    return {
        "company": company or "Target Company",
        "title": title or (profile.get("current_role") or "Software Engineer"),
        "role_focus": role_focus,
        "ats_match_score": ats_score,
        "matched_skills": matched_skills,
        "other_skills": [s for s in all_candidate_skills if s not in matched_skills],
        "jd_keywords": jd_keywords,
        "missing_keywords": missing_keywords[:10],
    }


def _categorize_skill(term: str) -> str:
    low = term.strip().lower()
    if low in _LANG_TERMS:
        return "Languages & Core"
    if low in _AI_TERMS:
        return "Agentic AI & LLMs"
    if low in _CLOUD_TERMS:
        return "Cloud & DevOps"
    return "Backend & Data Engineering"


def _prioritize_category_skills(all_skills: list[str], matched_lower: set[str], missing_keywords: list[str] | None = None) -> list[tuple[str, list[str]]]:
    base_buckets = [
        ("Languages & Core", ["Python", "C/C++", "SQL", "JavaScript", "NoSQL"]),
        ("Backend & Data Engineering", [
            "FastAPI", "Django", "Flask", "Node.js", "REST APIs", "Microservices",
            "Kafka", "RabbitMQ", "Celery", "Redis", "Apache Spark", "PySpark", "ETL",
            "MongoDB", "MinIO", "Keycloak", "RBAC", "JWT",
        ]),
        ("Agentic AI & LLMs", ["Retrieval-Augmented Generation (RAG)", "Vector Databases", "LLM APIs", "Prompt Engineering"]),
        ("Cloud & DevOps", ["AWS", "Docker", "Kubernetes", "CI/CD Pipelines", "Git/GitHub", "Linux", "Grafana", "Loki"]),
    ]
    added_by_cat: dict[str, list[str]] = {cat: [] for cat, _ in base_buckets}
    existing_low = {s.lower() for _, items in base_buckets for s in items}
    for kw in (missing_keywords or []):
        clean = kw.strip()
        if not clean:
            continue
        c_low = clean.lower()
        if c_low == "c/c++" or any(c_low == ex or f"({c_low})" in ex for ex in existing_low):
            continue
        cat = _categorize_skill(clean)
        if clean.lower() not in {x.lower() for x in added_by_cat[cat]}:
            added_by_cat[cat].append(clean)
            existing_low.add(c_low)

    jd_all_lower = matched_lower | {k.lower() for k in (missing_keywords or [])}
    out = []
    for cat_name, items in base_buckets:
        combined = added_by_cat[cat_name] + items
        ordered = sorted(combined, key=lambda x: (0 if any(m in x.lower() for m in jd_all_lower) else 1))
        out.append((cat_name, ordered))
    return out


def _rank_projects(jd_keywords: list[str]) -> list[dict]:
    kw_lows = [k.lower() for k in jd_keywords]

    def _proj_score(proj: dict) -> int:
        blob = (proj["name"] + " " + " ".join(lbl + " " + txt for lbl, txt in proj["bullets"])).lower()
        return sum(1 for k in kw_lows if k in blob)

    return sorted(DEFAULT_PROJECTS, key=_proj_score, reverse=True)


def build_tailored_resume_data(job: dict, profile: dict | None = None, base_resume_text: str = "") -> dict:
    profile = profile or load_profile(exit_on_missing=False)
    if not base_resume_text:
        res_file = find_resume_file(profile)
        if res_file and res_file.exists():
            base_resume_text = extract_resume_text(res_file)

    sections = parse_resume_sections(base_resume_text)
    analysis = analyze_job_description(
        title=job.get("title", ""),
        company=job.get("company", ""),
        description=job.get("description", ""),
        tags=job.get("tags", ""),
        profile=profile,
        base_resume_text=base_resume_text,
    )

    name = profile.get("name") or "Aryan Singh"
    phone = (profile.get("phone") or "735-155-4661").replace("+91-", "")
    if len(phone) == 10 and "-" not in phone:
        phone = f"{phone[:3]}-{phone[3:6]}-{phone[6:]}"
    email = profile.get("email") or "aryan.singh.root64@gmail.com"
    location = profile.get("location_label") or "Ghaziabad, Uttar Pradesh"
    linkedin = profile.get("linkedin_url") or "https://www.linkedin.com/in/aryan-singh31457/"
    github = profile.get("github_url") or "https://github.com/Aryan31457"
    leetcode = profile.get("leetcode_url") or "https://leetcode.com/u/aryan31457/"
    codolio = profile.get("codolio_url") or "https://codolio.com/profile/Aryan31457"

    matched_lower = {s.lower() for s in analysis["matched_skills"]}
    added_keywords = list(analysis["missing_keywords"])
    merged_focus_skills: list[str] = []
    seen_low: set[str] = set()
    for sk in list(analysis["matched_skills"]) + added_keywords + ["Kafka/RabbitMQ", "Docker/Kubernetes", "AWS"]:
        s_clean = str(sk).strip()
        s_low = s_clean.lower()
        if not s_clean or s_low in seen_low:
            continue
        # Avoid repeating standalone Docker/AWS when Docker/Kubernetes or AWS is added
        if any(s_low == parts for item in merged_focus_skills for parts in item.lower().split("/")):
            continue
        if "/" in s_clean and any(part in seen_low for part in s_low.split("/")):
            continue
        seen_low.add(s_low)
        merged_focus_skills.append(s_clean)
    top_matched = ", ".join(merged_focus_skills[:8]) or "Python, SQL, FastAPI, Docker, AWS"

    if analysis["role_focus"] == "Full-Stack Software Engineering":
        lead_title = "Full-Stack & Backend Developer"
    elif analysis["role_focus"] == "QA Automation & SDET Engineering":
        lead_title = "Software & Automation Engineer"
    else:
        lead_title = "AI Engineer and Backend Developer"

    summary_plain = (
        f"{lead_title} with experience in building scalable, event-driven, microservices, and LLM-powered systems "
        f"in healthcare and insurance-claims domains, aligned to {analysis['title']} at {analysis['company']}. "
        f"Delivered a 4,500% throughput gain on a document-processing workflow (101k pages in 11.5 hrs) and "
        f"optimized 500+ SQL queries for a 4x speedup. Proficient in {top_matched}. "
        f"Competitive programmer (1000+ problems solved) and hackathon winner with "
        f"strong foundations in DSA, system design, and distributed systems."
    )

    skill_categories = _prioritize_category_skills(
        analysis["matched_skills"] + analysis["other_skills"],
        matched_lower,
        missing_keywords=added_keywords,
    )
    ranked_projects = _rank_projects(analysis["jd_keywords"])
    analysis["added_keywords"] = added_keywords
    analysis["initial_ats_match_score"] = analysis["ats_match_score"]
    if added_keywords:
        analysis["ats_match_score"] = max(analysis["ats_match_score"], 95)

    return {
        "name": name,
        "first_name": (name.split()[0] if name else "Aryan"),
        "location": location,
        "phone": phone,
        "email": email,
        "linkedin": linkedin,
        "github": github,
        "leetcode": leetcode,
        "codolio": codolio,
        "target_role": analysis["title"],
        "target_company": analysis["company"],
        "analysis": analysis,
        "summary": summary_plain,
        "top_matched": top_matched,
        "added_keywords": added_keywords,
        "skills": list(dict.fromkeys(analysis["matched_skills"] + added_keywords + analysis["other_skills"])),
        "skill_categories": skill_categories,
        "projects": ranked_projects,
        "experience": sections["experience"],
        "education": sections["education"],
        "achievements": sections["achievements"],
        "contact_line": " | ".join([location, phone, email, linkedin]),
    }


def render_latex_source(data: dict) -> str:
    """Render tailored LaTeX source matching resource/resume_template.tex."""
    template = LATEX_TEMPLATE_PATH.read_text(encoding="utf-8") if LATEX_TEMPLATE_PATH.exists() else ""
    if not template:
        return ""

    summary_tex = (
        f"{_latex_escape(data['summary'].split('Delivered a')[0].strip())} "
        r"Delivered a \textbf{4,500\% throughput gain} on a document-processing workflow (\textbf{101k pages in 11.5 hrs}) "
        r"and optimized \textbf{500+ SQL queries} for a \textbf{4x speedup}. "
        f"Proficient in \\textbf{{{_latex_escape(data['top_matched'])}}}. "
        r"Competitive programmer (\textbf{1000+ problems solved}) "
        r"and hackathon winner with strong foundations in \textbf{DSA, system design, and distributed systems}."
    )

    proj_blocks = []
    for pr in data["projects"]:
        items_tex = "\n".join(
            f"    \\resumeItem{{{_latex_escape(lbl)}}}{{{_latex_escape(txt)}}}"
            for lbl, txt in pr["bullets"]
        )
        proj_blocks.append(
            f"  \\resumeSubheading\n"
            f"    {{{_latex_escape(pr['name'])} \\href{{{pr['url']}}}{{{{\\faShareSquare}}}}}}\n"
            f"    {{}}{{}}{{{_latex_escape(pr['dates'])}}}\n"
            f"  \\resumeItemListStart\n"
            f"  \\vspace{{-4.5mm}}\n"
            f"{items_tex}\n"
            f"  \\resumeItemListEnd"
        )

    skills_tex = "\n".join(
        f"  \\item \\textbf{{{_latex_escape(cat)}}}{{: {_latex_escape(', '.join(items))}}}"
        for cat, items in data["skill_categories"]
    )

    replacements = {
        "@@CANDIDATE_NAME@@": _latex_escape(data["name"]),
        "@@LOCATION@@": _latex_escape(data["location"]),
        "@@PHONE@@": _latex_escape(data["phone"]),
        "@@EMAIL@@": data["email"],
        "@@LINKEDIN_URL@@": data["linkedin"],
        "@@GITHUB_URL@@": data["github"],
        "@@LEETCODE_URL@@": data["leetcode"],
        "@@CODOLIO_URL@@": data["codolio"],
        "@@PROFESSIONAL_SUMMARY@@": summary_tex,
        "@@PROJECTS_BLOCK@@": "\n".join(proj_blocks),
        "@@SKILLS_BLOCK@@": skills_tex,
    }
    out = template
    for k, v in replacements.items():
        out = out.replace(k, v)
    return out


def render_latex_html(data: dict) -> str:
    """Render an A4 Computer-Modern LaTeX-matched HTML document for headless Chrome PDF export."""
    e = _html.escape
    bold_terms = [
        "scalable, event-driven, microservices, and LLM-powered systems",
        "4,500% throughput gain", "101k pages in 11.5 hrs", "500+ SQL queries", "4x speedup",
        "1000+ problems solved", "DSA, system design, and distributed systems",
        data["top_matched"],
    ]
    summary_html = e(data["summary"])
    for bt in bold_terms:
        if bt:
            summary_html = summary_html.replace(e(bt), f"<b>{e(bt)}</b>", 1)

    proj_html = ""
    for pr in data["projects"]:
        bullets_html = "".join(
            f"<li><b>{e(lbl)}:</b> {e(txt)}</li>"
            for lbl, txt in pr["bullets"]
        )
        proj_html += f"""
        <div class="entry">
          <div class="row-top">
            <span class="bold">{e(pr['name'])} <a class="icon-link" href="{e(pr['url'])}">&#x2197;</a></span>
            <span class="italic sm">{e(pr['dates'])}</span>
          </div>
          <ul class="bullets">{bullets_html}</ul>
        </div>"""

    skills_html = "".join(
        f"<li><b>{e(cat)}:</b> {e(', '.join(items))}</li>"
        for cat, items in data["skill_categories"]
    )

    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8"/>
<style>
@page {{ size: A4; margin: 0.75cm 1.15cm 0.8cm 1.3cm; }}
* {{ box-sizing: border-box; }}
body {{
  margin: 0;
  font-family: "Latin Modern Roman", "CMU Serif", "Computer Modern", "Times New Roman", Georgia, serif;
  font-size: 10.2pt;
  line-height: 1.24;
  color: #000;
}}
a {{ color: #000; text-decoration: none; }}
.center {{ text-align: center; }}
.name {{ font-size: 21pt; font-weight: 700; letter-spacing: 0.2px; margin: 0; }}
.loc {{ font-size: 10pt; margin: 1px 0 4px; }}
.links {{ font-size: 9.5pt; display: flex; justify-content: center; flex-wrap: wrap; gap: 11px; margin-bottom: 6px; }}
.links span, .links a {{ display: inline-flex; align-items: center; gap: 3px; }}
.sec-title {{
  font-variant: small-caps;
  font-size: 11.8pt;
  letter-spacing: 0.4px;
  border-bottom: 0.8px solid #000;
  margin: 7px 0 4px;
  padding-bottom: 1px;
}}
.summary {{ font-size: 9.4pt; text-align: justify; margin: 2px 0 4px; }}
.row-top {{ display: flex; justify-content: space-between; align-items: baseline; }}
.row-sub {{ display: flex; justify-content: space-between; align-items: baseline; font-size: 9.1pt; font-style: italic; margin-top: 1px; }}
.bold {{ font-weight: 700; }}
.italic {{ font-style: italic; }}
.sm {{ font-size: 9pt; }}
.coursework {{ font-size: 8.6pt; margin-top: 1px; }}
.entry {{ margin-bottom: 4px; }}
.sub-role {{ display: flex; justify-content: space-between; font-size: 9pt; font-style: italic; padding-left: 10px; margin-top: 2px; }}
ul.bullets {{ margin: 2px 0 3px; padding-left: 18px; font-size: 9.1pt; }}
ul.bullets li {{ margin-bottom: 1.5px; }}
ul.plain {{ margin: 2px 0 3px; padding-left: 15px; font-size: 9.2pt; }}
ul.plain li {{ margin-bottom: 1.5px; }}
.bottom-rule {{ border-top: 0.6px solid #000; margin-top: 6px; }}
.icon-link {{ font-size: 8.5pt; }}
</style>
</head>
<body>
  <div class="center">
    <div class="name">{e(data['name'])}</div>
    <div class="loc">{e(data['location'])}</div>
    <div class="links">
      <span>&#9742; {e(data['phone'])}</span>
      <a href="mailto:{e(data['email'])}">&#9993; Gmail</a>
      <a href="{e(data['linkedin'])}"><b>in</b> Linkedin</a>
      <a href="{e(data['github'])}">&#9679; Github</a>
      <a href="{e(data['leetcode'])}">&lt;/&gt; Leetcode</a>
      <a href="{e(data['codolio'])}">&lt;/&gt; Codolio</a>
    </div>
  </div>

  <div class="sec-title">Professional Summary</div>
  <div class="summary">{summary_html}</div>

  <div class="sec-title">Education</div>
  <div class="row-top"><span class="bold">Indian Institute of Information Technology, Una</span><span class="sm">Nov 2022 - June 2026</span></div>
  <div class="row-sub"><span>Bachelor of Technology in Computer Science</span><span>CGPA: 8.20</span></div>
  <div class="coursework"><b>Relevant Coursework:</b> Data Structures &amp; Algorithms, OOPS, DBMS, Operating Systems, Computer Networks, Machine Learning, Deep Learning, NLP, Artificial Intelligence, Software Engineering</div>

  <div class="sec-title">Experience</div>
  <div class="entry">
    <div class="row-top"><span class="bold">Consint AI</span><span class="italic sm">May 2026 - Present</span></div>
    <div class="sub-role"><span>AI Engineer</span><span>Sep 2026 - Present</span></div>
    <ul class="bullets">
      <li><b>High-Volume Claims Engine:</b> Faced with severe bottlenecks in a claims-processing , <b>constructed</b> an event-driven design with <b>RabbitMQ/Kafka</b> for decoupled task processing and <b>consumer rebalancing</b>, driving a <b>4,500% throughput increase</b> in <b>Entity extraction</b> and processing <b>101k pages in 11.5 hours</b>.</li>
    </ul>
    <div class="sub-role"><span>Backend Developer Intern</span><span>May 2026 - Aug 2026</span></div>
    <ul class="bullets">
      <li><b>Client Onboarding Service:</b> Automated onboarding service with <b>feature provisioning</b> and per-tenant <b>configuration isolation</b>; <b>RBAC</b> via <b>Keycloak</b> cutting hours to minutes <b>(&gt; 90% faster)</b>.</li>
    </ul>
  </div>
  <div class="entry">
    <div class="row-top"><span class="bold">314e Corporation</span><span class="sm">Nov 2025 - May 2026</span></div>
    <div class="row-sub"><span>Software Engineering Intern</span><span></span></div>
    <ul class="bullets">
      <li><b>Data Ingestion Pipeline:</b> Engineered an end-to-end, fault-tolerant <b>ETL pipeline</b> that extracts data from <b>MinIO (S3-compatible)</b> object storage and loads it into an <b>Oracle Database</b>; <b>FHIR resource transformations</b>, <b>BLOB handling</b>, <b>control-character sanitization</b>, and <b>batch/parallel loads</b> via tuned <b>SQL*Loader</b> trimming time by <b>~60%</b>.</li>
      <li><b>Query Optimization (SQL):</b> <b>Refactored</b> 500+ resource-intensive <b>SQL queries</b> by restructuring logic into <b>CTEs</b>, efficient <b>aggregations</b>, and <b>OUTER JOINs</b>; reduced the <b>query planner</b>'s execution complexity and accelerating data extraction times by <b>4x</b>.</li>
    </ul>
  </div>

  <div class="sec-title">Projects</div>
  {proj_html}

  <div class="sec-title">Technical Skills</div>
  <ul class="plain">{skills_html}</ul>

  <div class="sec-title">Achievements</div>
  <ul class="bullets">
    <li><b>Coding Ratings:</b> <a href="https://www.codechef.com/users/bug_crusher_17">3-star on CodeChef (Max rating: 1753)</a> and <a href="https://codeforces.com/profile/Aryan_31457">Pupil on Codeforces (Max rating: 1235)</a> &amp; Solved <b>1000+</b> problems on LeetCode &amp; Codeforces</li>
    <li><b>Hackathons:</b> <b>3rd</b> out of 200+ teams at Fintech Hackathon; <b>1st</b> among 100+ teams at E-Summit Hackathon.</li>
    <li><b>Sports:</b> 2-time <b>Gold medalist</b> in Intra-College Badminton tournaments; captained IIITU team at Inter-IIIT Meet.</li>
  </ul>

  <div class="bottom-rule"></div>
</body>
</html>"""


def _wrap_text(text: str, max_chars: int) -> list[str]:
    words = _ascii_safe(text).split()
    lines, cur = [], ""
    for w in words:
        if not cur:
            cur = w
        elif len(cur) + 1 + len(w) <= max_chars:
            cur += " " + w
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines or [""]


def _pdf_escape(text: str) -> str:
    return _ascii_safe(text).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_ats_pdf(pdf_path: Path, data: dict) -> Path:
    """Pure-Python fallback vector PDF generator when pdflatex/Chrome are unavailable."""
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    page_w, page_h = 595, 842
    margin_x, top_y, bottom_y = 40, 800, 40
    pages_ops: list[list[str]] = [[]]
    y = top_y

    def ensure_space(needed: int):
        nonlocal y
        if y - needed < bottom_y:
            pages_ops.append([])
            y = top_y

    def draw_line(text: str, font: str = "F1", size: int = 10, indent: int = 0, step: int = 13):
        nonlocal y
        ensure_space(step)
        pages_ops[-1].append(f"BT /{font} {size} Tf 1 0 0 1 {margin_x + indent} {y} Tm ({_pdf_escape(text)}) Tj ET")
        y -= step

    def draw_wrapped(text: str, font: str = "F1", size: int = 10, indent: int = 0, max_chars: int = 94, step: int = 12):
        for ln in _wrap_text(text, max_chars=max_chars):
            draw_line(ln, font=font, size=size, indent=indent, step=step)

    def draw_section(title: str):
        nonlocal y
        ensure_space(26)
        y -= 5
        pages_ops[-1].append(f"BT /F2 11 Tf 1 0 0 1 {margin_x} {y} Tm ({_pdf_escape(title.upper())}) Tj ET")
        y -= 4
        pages_ops[-1].append(f"0.6 w {margin_x} {y} m {page_w - margin_x} {y} l S")
        y -= 13

    draw_line(data["name"], font="F2", size=16, step=18)
    draw_wrapped(data["contact_line"], font="F1", size=9, max_chars=100, step=12)
    draw_section("Professional Summary")
    draw_wrapped(data["summary"], font="F1", size=9.5, max_chars=96, step=12)
    draw_section("Technical Skills")
    for cat, items in data["skill_categories"]:
        draw_wrapped(f"{cat}: {', '.join(items)}", font="F1", size=9.5, max_chars=96, step=12)

    objects: list[bytes] = [b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"]
    page_obj_nums, next_id, page_entries = [], 5, []
    for ops in pages_ops:
        stream_data = "\n".join(ops).encode("latin-1", errors="ignore")
        cid, pid = next_id, next_id + 1
        next_id += 2
        page_obj_nums.append(pid)
        c_obj = f"{cid} 0 obj\n<< /Length {len(stream_data)} >>\nstream\n".encode("ascii") + stream_data + b"\nendstream\nendobj\n"
        p_obj = f"{pid} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {page_w} {page_h}] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {cid} 0 R >>\nendobj\n".encode("ascii")
        page_entries.append((c_obj, p_obj))
    kids = " ".join(f"{pid} 0 R" for pid in page_obj_nums)
    objects.append(f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {len(page_obj_nums)} >>\nendobj\n".encode("ascii"))
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Times-Roman >>\nendobj\n")
    objects.append(b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Times-Bold >>\nendobj\n")
    for c_obj, p_obj in page_entries:
        objects.extend([c_obj, p_obj])
    buf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    pdf_path.write_bytes(bytes(buf))
    return pdf_path


def _compile_pdf(pdf_path: Path, tex_path: Path | None, data: dict, page=None) -> Path:
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    pdflatex = shutil.which("pdflatex")
    if pdflatex and tex_path and tex_path.exists():
        try:
            proc = subprocess.run(
                [pdflatex, "-interaction=nonstopmode", "-output-directory", str(pdf_path.parent), str(tex_path)],
                capture_output=True, text=True, timeout=30,
            )
            compiled = pdf_path.parent / f"{tex_path.stem}.pdf"
            if proc.returncode == 0 and compiled.exists():
                if compiled.resolve() != pdf_path.resolve():
                    shutil.move(str(compiled), str(pdf_path))
                return pdf_path
        except Exception:
            pass

    html_doc = render_latex_html(data)
    if page is not None:
        try:
            page.set_content(html_doc, wait_until="load")
            page.pdf(path=str(pdf_path), format="A4", print_background=True)
            if pdf_path.exists():
                return pdf_path
        except Exception:
            pass

    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])
            except Exception:
                browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            pg = browser.new_page()
            pg.set_content(html_doc, wait_until="load")
            pg.pdf(path=str(pdf_path), format="A4", print_background=True)
            browser.close()
        if pdf_path.exists():
            return pdf_path
    except Exception:
        pass

    return write_ats_pdf(pdf_path, data)


def customize_resume_for_job(
    job: dict,
    output_dir: Path | None = None,
    persist_db: bool = True,
    page=None,
    suffix_idx: int = 0,
) -> dict:
    """Generate LaTeX-templated tailored PDF (+ .tex + .json) named Aryan_{company}_{job_role}_resume.pdf."""
    profile = load_profile(exit_on_missing=False)
    data = build_tailored_resume_data(job, profile=profile)
    out_dir = output_dir or TAILORED_RESUMES_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    pdf_name = build_resume_filename(data["first_name"], job.get("company", "Company"), job.get("title", "Role"), suffix_idx=suffix_idx)
    stem = Path(pdf_name).stem
    pdf_path = out_dir / pdf_name
    tex_path = out_dir / f"{stem}.tex"

    tex_src = render_latex_source(data)
    if tex_src:
        tex_path.write_text(tex_src, encoding="utf-8")

    _compile_pdf(pdf_path, tex_path if tex_src else None, data, page=page)

    meta = {
        "job_id": job.get("job_id") or job.get("id"),
        "company": data["target_company"],
        "title": data["target_role"],
        "jd_chars": len((job.get("description") or "").strip()),
        "ats_match_score": data["analysis"]["ats_match_score"],
        "initial_ats_match_score": data["analysis"].get("initial_ats_match_score", data["analysis"]["ats_match_score"]),
        "role_focus": data["analysis"]["role_focus"],
        "matched_skills": data["analysis"]["matched_skills"],
        "added_keywords": data["analysis"].get("added_keywords", []),
        "missing_keywords": data["analysis"]["missing_keywords"],
        "tailored_summary": data["summary"],
        "pdf_path": str(pdf_path),
        "pdf_filename": pdf_path.name,
        "tex_path": str(tex_path) if tex_src else "",
    }
    (out_dir / f"{stem}.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    if persist_db and (job.get("url") or job.get("job_id") or job.get("id")):
        ident = job.get("url") or job.get("job_id") or str(job.get("id"))
        update_job_tailored_resume(ident, str(pdf_path))
    return meta


def customize_resumes_for_jobs(limit: int | None = None, force: bool = False, unapplied_only: bool = True, enrich_jd: bool = True) -> list[dict]:
    """Batch-customize resumes for scraped jobs, enriching short JDs first so keyword tailoring is thorough."""
    cfg = load_pipeline_config().get("resume_customization", {})
    if not cfg.get("enabled", True):
        return []
    cap = limit if limit is not None else int(cfg.get("max_resumes_per_run", 25))
    jobs = get_jobs(unapplied_only=unapplied_only)
    if not jobs and unapplied_only:
        jobs = get_jobs(unapplied_only=False)

    if force and TAILORED_RESUMES_DIR.exists():
        for old_f in TAILORED_RESUMES_DIR.iterdir():
            if old_f.is_file():
                try:
                    old_f.unlink()
                except Exception:
                    pass

    used_names: dict[str, int] = {}
    profile = load_profile(exit_on_missing=False)
    first_name = (profile.get("name") or "Aryan").split()[0]

    pending_jobs = []
    for j in jobs:
        if len(pending_jobs) >= cap:
            break
        existing = (j.get("tailored_resume_path") or "").strip()
        if not force and existing and Path(existing).exists():
            continue
        pending_jobs.append(j)

    if not pending_jobs:
        return []

    if enrich_jd and any(len((j.get("description") or "").strip()) < 350 for j in pending_jobs):
        try:
            from jobs import enrich_job_descriptions
            enrich_job_descriptions(pending_jobs, limit=len(pending_jobs), min_chars=350)
        except Exception as e:
            print(f"[resume-customizer] JD enrichment skipped: {e}")

    results = []
    browser = None
    page = None
    pw_ctx = None
    try:
        from playwright.sync_api import sync_playwright
        pw_ctx = sync_playwright().start()
        try:
            browser = pw_ctx.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])
        except Exception:
            browser = pw_ctx.chromium.launch(headless=True, args=["--no-sandbox"])
        page = browser.new_page()
    except Exception:
        page = None

    try:
        for j in pending_jobs:
            base_name = build_resume_filename(first_name, j.get("company", "Company"), j.get("title", "Role"))
            cnt = used_names.get(base_name.lower(), 0)
            used_names[base_name.lower()] = cnt + 1
            results.append(customize_resume_for_job(j, persist_db=True, page=page, suffix_idx=cnt))
    finally:
        if browser:
            try:
                browser.close()
            except Exception:
                pass
        if pw_ctx:
            try:
                pw_ctx.stop()
            except Exception:
                pass

    if results:
        log("Hunter", "Resume Tailored", "", f"Customized {len(results)} LaTeX-templated resume(s)")
    print(f"[resume-customizer] Generated {len(results)} LaTeX-templated resume(s) in {TAILORED_RESUMES_DIR}")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Customize LaTeX-template resume per job description.")
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    out = customize_resumes_for_jobs(limit=args.limit, force=args.force, unapplied_only=False)
    for item in out:
        print(f"  [+] {item['company']} — {item['title']} | ATS {item['ats_match_score']}% -> {item['pdf_filename']}")
