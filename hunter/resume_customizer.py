#!/usr/bin/env python3
"""
resume_customizer.py - 100% Free, Offline ATS Resume Customizer based on Job Descriptions.
Parses the candidate's real base resume + profile, analyzes the target job title & JD,
computes ATS keyword match, tailors summary/skills/bullet ordering without fabricating
any experience, and outputs a selectable-text ATS PDF + DOCX in applications/tailored_resumes/.
"""

import argparse
import json
import re
from pathlib import Path
from typing import Iterable

from config_loader import (
    TAILORED_RESUMES_DIR,
    find_resume_file,
    load_pipeline_config,
    load_profile,
)
from setup_resume import SKILL_CATALOG, extract_resume_text
from tracker import get_jobs, log, update_job_tailored_resume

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
    "ETL", "SQL", "NoSQL", "REST APIs", "GraphQL", "LLM", "RAG", "Prompt Engineering",
    "Vector Databases", "System Design", "DSA", "OOPS", "DBMS", "RBAC", "JWT",
    "Keycloak", "MinIO", "PySpark", "Apache Spark", "Oracle", "Grafana",
]


def _safe_slug(text: str, max_len: int = 36) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "_", (text or "item").strip()).strip("_")
    return slug[:max_len] or "item"


def _ascii_safe(text: str) -> str:
    repl = {
        "\u2014": "-", "\u2013": "-", "\u2022": "-", "\u2019": "'", "\u2018": "'",
        "\u201c": '"', "\u201d": '"', "\u223c": "~", "\u00a0": " ", "\u2709": "",
    }
    out = text or ""
    for k, v in repl.items():
        out = out.replace(k, v)
    return out.encode("latin-1", errors="ignore").decode("latin-1")


def parse_resume_sections(text: str) -> dict[str, list[str]]:
    """Split extracted resume text into canonical sections."""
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
    """Analyze JD against candidate's real skills and resume text."""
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


def _rank_lines_by_jd(lines: list[str], jd_keywords: list[str]) -> list[str]:
    """Group experience/project items and prioritize blocks matching JD keywords."""
    if not lines:
        return []
    blocks: list[list[str]] = []
    cur: list[str] = []
    for ln in lines:
        if ln.startswith(("•", "*")) and cur:
            blocks.append(cur)
            cur = [ln]
        else:
            cur.append(ln)
    if cur:
        blocks.append(cur)

    kw_lows = [k.lower() for k in jd_keywords]

    def _score(blk: list[str]) -> int:
        blob = " ".join(blk).lower()
        return sum(1 for k in kw_lows if k in blob)

    ranked = sorted(blocks, key=_score, reverse=True)
    return [ln for blk in ranked for ln in blk]


def build_tailored_resume_data(job: dict, profile: dict | None = None, base_resume_text: str = "") -> dict:
    """Create structured tailored resume content strictly grounded in candidate's real resume & profile."""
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

    name = profile.get("name") or (sections["header"][0] if sections["header"] else "Candidate")
    contact_parts = [
        p for p in (
            profile.get("current_city", ""),
            profile.get("phone", ""),
            profile.get("email", ""),
            profile.get("linkedin_url", ""),
            profile.get("github_url", ""),
        ) if str(p).strip()
    ]
    exp_years = profile.get("total_experience_years", 1)
    top_matched = ", ".join(analysis["matched_skills"][:7])
    base_summary_lines = [l for l in sections["summary"] if l]
    base_highlight = ""
    for ln in base_summary_lines:
        if any(ch.isdigit() for ch in ln):
            base_highlight = ln.strip()
            break

    tailored_summary = (
        f"{profile.get('current_role') or 'Software Engineer'} specializing in {analysis['role_focus']} "
        f"with {exp_years} years of hands-on experience delivering production systems with {top_matched}. "
        f"Tailored for {analysis['title']} at {analysis['company']}."
    )
    if base_highlight:
        tailored_summary += f" {base_highlight}"

    prioritized_skills = analysis["matched_skills"] + analysis["other_skills"]
    exp_lines = _rank_lines_by_jd(sections["experience"], analysis["jd_keywords"])
    proj_lines = _rank_lines_by_jd(sections["projects"], analysis["jd_keywords"])

    return {
        "name": name,
        "contact_line": " | ".join(contact_parts),
        "target_role": analysis["title"],
        "target_company": analysis["company"],
        "analysis": analysis,
        "summary": tailored_summary,
        "skills": prioritized_skills,
        "experience": exp_lines,
        "projects": proj_lines,
        "education": sections["education"],
        "achievements": sections["achievements"],
    }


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
    """Write a clean, selectable-text vector PDF (PDF 1.4, Type1 Helvetica) with zero external dependencies."""
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    page_w, page_h = 612, 792  # US Letter
    margin_x, top_y, bottom_y = 46, 750, 48

    # Build drawing operations across pages: (font, size, x, y, text)
    pages_ops: list[list[str]] = [[]]
    y = top_y

    def new_page():
        nonlocal y
        pages_ops.append([])
        y = top_y

    def ensure_space(needed: int):
        if y - needed < bottom_y:
            new_page()

    def draw_line(text: str, font: str = "F1", size: int = 10, indent: int = 0, step: int = 13):
        nonlocal y
        ensure_space(step)
        pages_ops[-1].append(f"BT /{font} {size} Tf 1 0 0 1 {margin_x + indent} {y} Tm ({_pdf_escape(text)}) Tj ET")
        y -= step

    def draw_wrapped(text: str, font: str = "F1", size: int = 10, indent: int = 0, max_chars: int = 92, step: int = 13):
        for ln in _wrap_text(text, max_chars=max_chars):
            draw_line(ln, font=font, size=size, indent=indent, step=step)

    def draw_section(title: str):
        nonlocal y
        ensure_space(28)
        y -= 5
        pages_ops[-1].append(f"BT /F2 11 Tf 1 0 0 1 {margin_x} {y} Tm ({_pdf_escape(title.upper())}) Tj ET")
        y -= 4
        pages_ops[-1].append(f"0.6 w {margin_x} {y} m {page_w - margin_x} {y} l S")
        y -= 13

    # Header
    draw_line(data["name"], font="F2", size=16, step=18)
    if data["contact_line"]:
        draw_wrapped(data["contact_line"], font="F1", size=9, max_chars=100, step=12)

    draw_section("Professional Summary")
    draw_wrapped(data["summary"], font="F1", size=10, max_chars=94, step=13)

    if data["skills"]:
        draw_section("Technical Skills (Prioritized for Role)")
        draw_wrapped(", ".join(data["skills"]), font="F1", size=10, max_chars=94, step=13)

    if data["experience"]:
        draw_section("Experience")
        for ln in data["experience"]:
            is_bullet = ln.startswith(("-", "•", "*"))
            clean = ln.lstrip("-•* ").strip()
            draw_wrapped(("- " + clean) if is_bullet else clean, font="F1" if is_bullet else "F2", size=9.5 if is_bullet else 10, indent=8 if is_bullet else 0, max_chars=90, step=12)

    if data["projects"]:
        draw_section("Projects")
        for ln in data["projects"]:
            is_bullet = ln.startswith(("-", "•", "*"))
            clean = ln.lstrip("-•* ").strip()
            draw_wrapped(("- " + clean) if is_bullet else clean, font="F1" if is_bullet else "F2", size=9.5 if is_bullet else 10, indent=8 if is_bullet else 0, max_chars=90, step=12)

    if data["education"]:
        draw_section("Education")
        for ln in data["education"]:
            draw_wrapped(ln, font="F1", size=9.5, max_chars=94, step=12)

    if data["achievements"]:
        draw_section("Achievements")
        for ln in data["achievements"]:
            clean = ln.lstrip("-•* ").strip()
            draw_wrapped("- " + clean, font="F1", size=9.5, indent=8, max_chars=90, step=12)

    # Assemble PDF objects
    objects: list[bytes] = []
    # 1: Catalog, 2: Pages, 3: Font F1 (Helvetica), 4: Font F2 (Helvetica-Bold)
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    page_obj_nums = []
    next_id = 5
    page_entries: list[tuple[int, bytes, bytes]] = []
    for ops in pages_ops:
        stream_data = "\n".join(ops).encode("latin-1", errors="ignore")
        content_id = next_id
        page_id = next_id + 1
        next_id += 2
        page_obj_nums.append(page_id)
        content_obj = (
            f"{content_id} 0 obj\n<< /Length {len(stream_data)} >>\nstream\n".encode("ascii")
            + stream_data
            + b"\nendstream\nendobj\n"
        )
        page_obj = (
            f"{page_id} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {page_w} {page_h}] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {content_id} 0 R >>\nendobj\n"
        ).encode("ascii")
        page_entries.append((content_id, content_obj, page_obj))

    kids = " ".join(f"{pid} 0 R" for pid in page_obj_nums)
    objects.append(f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {len(page_obj_nums)} >>\nendobj\n".encode("ascii"))
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")
    objects.append(b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>\nendobj\n")
    for _, c_obj, p_obj in page_entries:
        objects.append(c_obj)
        objects.append(p_obj)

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


def write_tailored_docx(docx_path: Path, data: dict) -> Path | None:
    """Write a formatted DOCX version of the tailored resume if python-docx is available."""
    try:
        import docx
    except ImportError:
        return None
    docx_path.parent.mkdir(parents=True, exist_ok=True)
    doc = docx.Document()
    doc.add_heading(data["name"], level=0)
    if data["contact_line"]:
        doc.add_paragraph(data["contact_line"])
    doc.add_heading("Professional Summary", level=1)
    doc.add_paragraph(data["summary"])
    if data["skills"]:
        doc.add_heading("Technical Skills", level=1)
        doc.add_paragraph(", ".join(data["skills"]))
    for label, key in (("Experience", "experience"), ("Projects", "projects"), ("Education", "education"), ("Achievements", "achievements")):
        items = data.get(key) or []
        if items:
            doc.add_heading(label, level=1)
            for ln in items:
                doc.add_paragraph(ln.lstrip("-•* ").strip(), style="List Bullet" if ln.startswith(("-", "•", "*")) else None)
    doc.save(str(docx_path))
    return docx_path


def customize_resume_for_job(job: dict, output_dir: Path | None = None, persist_db: bool = True) -> dict:
    """Generate tailored PDF, DOCX, and JSON analysis for a single job posting."""
    profile = load_profile(exit_on_missing=False)
    data = build_tailored_resume_data(job, profile=profile)
    out_dir = output_dir or TAILORED_RESUMES_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    stem = f"{_safe_slug(job.get('company', 'Company'), 24)}_{_safe_slug(job.get('title', 'Role'), 28)}_{job.get('job_id') or job.get('id') or 'job'}"
    pdf_path = write_ats_pdf(out_dir / f"{stem}.pdf", data)
    docx_path = write_tailored_docx(out_dir / f"{stem}.docx", data)

    meta = {
        "job_id": job.get("job_id") or job.get("id"),
        "company": data["target_company"],
        "title": data["target_role"],
        "ats_match_score": data["analysis"]["ats_match_score"],
        "role_focus": data["analysis"]["role_focus"],
        "matched_skills": data["analysis"]["matched_skills"],
        "missing_keywords": data["analysis"]["missing_keywords"],
        "tailored_summary": data["summary"],
        "pdf_path": str(pdf_path),
        "pdf_filename": pdf_path.name,
        "docx_path": str(docx_path) if docx_path else "",
    }
    (out_dir / f"{stem}.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    if persist_db and (job.get("url") or job.get("job_id") or job.get("id")):
        ident = job.get("url") or job.get("job_id") or str(job.get("id"))
        update_job_tailored_resume(ident, str(pdf_path))
    return meta


def customize_resumes_for_jobs(limit: int | None = None, force: bool = False, unapplied_only: bool = True) -> list[dict]:
    """Batch-customize resumes for scraped jobs in hunter.db."""
    cfg = load_pipeline_config().get("resume_customization", {})
    if not cfg.get("enabled", True):
        return []
    cap = limit if limit is not None else int(cfg.get("max_resumes_per_run", 25))
    jobs = get_jobs(unapplied_only=unapplied_only)
    if not jobs and unapplied_only:
        jobs = get_jobs(unapplied_only=False)

    results = []
    for j in jobs:
        if len(results) >= cap:
            break
        existing = (j.get("tailored_resume_path") or "").strip()
        if not force and existing and Path(existing).exists():
            continue
        res = customize_resume_for_job(j, persist_db=True)
        results.append(res)
    if results:
        log("Hunter", "Resume Tailored", "", f"Customized {len(results)} JD-tailored resume(s)")
    print(f"[resume-customizer] Generated {len(results)} JD-tailored resume(s) in {TAILORED_RESUMES_DIR}")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Customize resume per job description (100% free).")
    parser.add_argument("--limit", type=int, default=15)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    out = customize_resumes_for_jobs(limit=args.limit, force=args.force, unapplied_only=False)
    for item in out:
        print(f"  [+] {item['company']} — {item['title']} | ATS {item['ats_match_score']}% -> {item['pdf_filename']}")
