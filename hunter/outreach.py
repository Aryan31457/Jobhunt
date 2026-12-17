"""
outreach.py - Dynamic Template-Based Email Outreach via Gmail OAuth2 REST API or Gmail SMTP.
Supports HR, Employee Referral, Hiring Manager, and Follow-up templates, automatically
attaches the JD-tailored resume if generated, and persists full sent-mail history.
"""
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import os
import re
import smtplib
import time

from config import (
    GMAIL_ADDRESS,
    GMAIL_APP_PASSWORD,
    RESUME_PDF,
    YOUR_EMAIL,
    YOUR_LINKEDIN,
    YOUR_NAME,
    YOUR_PHONE,
    YOUR_ROLE,
    YOUR_STACK,
)
from config_loader import load_pipeline_config, load_profile
from tracker import get_contacts, get_jobs, log, mark_email_sent

SKIP_EMAIL_LOCAL_PREFIXES = (
    "noreply", "no-reply", "donotreply", "do-not-reply", "mailer-daemon",
    "postmaster", "webmaster", "abuse", "bounce", "accessibility",
    "applicantaccessibility", "privacy", "legal", "security", "dmca",
    "unsubscribe", "billing", "investors", "press", "media", "support",
    "wecare", "sales",
)


try:
    from gmail_client import TOKEN_FILE, send_email_api
except ImportError:
    TOKEN_FILE = None
    send_email_api = None


def _profile_fields() -> dict:
    p = load_profile(exit_on_missing=False)
    skills = ", ".join((p.get("skills") or [])[:6]) or YOUR_STACK
    return {
        "name": p.get("name") or YOUR_NAME,
        "role": p.get("current_role") or YOUR_ROLE,
        "email": p.get("email") or YOUR_EMAIL,
        "phone": p.get("phone") or YOUR_PHONE,
        "linkedin": p.get("linkedin_url") or YOUR_LINKEDIN,
        "exp": p.get("total_experience_years", 1),
        "skills": skills,
    }


def _default_templates() -> dict[str, tuple[str, str]]:
    return {
        "hr": (
            "Application for {job_role} at {company} — {candidate_name}",
            "Hi {contact_first_name},\n\n"
            "I'm {candidate_name}, a {candidate_role} with {experience_years} years of experience in {skills}.\n\n"
            "I'm very interested in the {job_role} opening at {company} and have attached my tailored resume for your review. "
            "{tailored_highlight}"
            "I'd welcome the chance to discuss how my background aligns with your team's needs.\n\n"
            "Best regards,\n{candidate_name}\n{candidate_phone} | {candidate_email}\n{linkedin_url}",
        ),
        "referral": (
            "Referral Request — {job_role} at {company}",
            "Hi {contact_first_name},\n\n"
            "I came across your profile while researching {company}'s engineering team and noticed the {job_role} opportunity.\n\n"
            "I'm {candidate_name} ({candidate_role}) with {experience_years} years of experience working with {skills}. "
            "{tailored_highlight}"
            "If there's a fit and you'd be comfortable referring me or pointing me to the hiring team, I'd really appreciate it — I've attached my resume for reference.\n\n"
            "Best regards,\n{candidate_name}\n{candidate_phone} | {candidate_email}\n{linkedin_url}",
        ),
        "hiring_manager": (
            "Engineering Fit for {job_role} at {company} — {candidate_name}",
            "Hi {contact_first_name},\n\n"
            "I saw the {job_role} opening at {company} and wanted to reach out directly. "
            "I'm {candidate_name}, a {candidate_role} ({experience_years} yrs) focused on {skills}.\n\n"
            "{tailored_highlight}"
            "I've attached my resume tailored for this role and would love 10 minutes to connect if my background fits your team.\n\n"
            "Best regards,\n{candidate_name}\n{candidate_phone} | {candidate_email}\n{linkedin_url}",
        ),
        "followup": (
            "Following up: {job_role} at {company} — {candidate_name}",
            "Hi {contact_first_name},\n\n"
            "Hope your week is going well! Just following up briefly on my note regarding the {job_role} opening at {company}. "
            "I remain very excited about the team and have re-attached my resume for convenience.\n\n"
            "Best regards,\n{candidate_name}\n{candidate_phone} | {candidate_email}",
        ),
    }


def _resolve_resume_for_contact(contact: dict, jobs_cache: list[dict] | None = None) -> str | None:
    jobs = jobs_cache if jobs_cache is not None else get_jobs(unapplied_only=False)
    job_url = (contact.get("job_url") or "").strip().rstrip("/")
    company = (contact.get("company") or "").strip().lower()
    for j in jobs:
        tr = (j.get("tailored_resume_path") or "").strip()
        if not tr or not os.path.exists(tr):
            continue
        if job_url and (j.get("url") or "").strip().rstrip("/") == job_url:
            return tr
        if company and (j.get("company") or "").strip().lower() == company:
            return tr
    return RESUME_PDF if (RESUME_PDF and os.path.exists(RESUME_PDF)) else None


def _is_outreach_eligible_email(email: str) -> bool:
    em = (email or "").strip().lower()
    if not em or "@" not in em:
        return False
    local = em.split("@", 1)[0]
    return not any(local == p or local.startswith(p + ".") or local.startswith(p + "_") or local.startswith(p + "-") for p in SKIP_EMAIL_LOCAL_PREFIXES)


def _select_template_key(contact: dict, fallback: str = "hr") -> str:
    pos = f"{contact.get('position', '')} {contact.get('category', '')}".lower()
    if any(k in pos for k in ("hiring manager", "engineering manager", "tech lead", "cto", "founder", "vp engineering", "head of engineering")):
        return "hiring_manager"
    if any(k in pos for k in ("hr", "recruit", "talent", "people", "hiring")):
        return "hr"
    if "employee" in pos:
        return "referral"
    return fallback if fallback in ("hr", "referral", "hiring_manager", "followup") else "hr"


def preview_email(
    name: str,
    company: str,
    template: str = "referral",
    job_role: str = "",
    tailored_highlight: str = "",
) -> tuple[str, str]:
    pf = _profile_fields()
    cfg_templates = load_pipeline_config().get("email_outreach", {}).get("templates", {})
    defaults = _default_templates()
    tmpl_key = "hr" if template == "cold" else (template if template in defaults else "referral")
    def_subj, def_body = defaults[tmpl_key]
    subj_tmpl = cfg_templates.get(f"{tmpl_key}_subject") or def_subj
    body_tmpl = cfg_templates.get(f"{tmpl_key}_body") or def_body

    clean_name = (name or "").strip()
    first = (
        clean_name.split()[0]
        if clean_name and not any(tok in clean_name.lower() for tok in ("team", "contact", "company", "hr"))
        else "there"
    )
    values = {
        "contact_name": clean_name or "Hiring Team",
        "contact_first_name": first,
        "company": company or "your company",
        "job_role": job_role or pf["role"],
        "candidate_name": pf["name"],
        "candidate_role": pf["role"],
        "experience_years": str(pf["exp"]),
        "skills": pf["skills"],
        "candidate_phone": pf["phone"],
        "candidate_email": pf["email"],
        "linkedin_url": pf["linkedin"],
        "tailored_highlight": (tailored_highlight.strip() + " ") if tailored_highlight.strip() else "",
    }
    subject = re.sub(r"\{([a-zA-Z0-9_]+)\}", lambda m: values.get(m.group(1), m.group(0)), subj_tmpl).strip()
    body = re.sub(r"\{([a-zA-Z0-9_]+)\}", lambda m: values.get(m.group(1), m.group(0)), body_tmpl)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    return subject, body


def _send(to_email: str, subject: str, body: str, attachment_path: str | None = None) -> bool:
    attachment = attachment_path if (attachment_path and os.path.exists(attachment_path)) else None

    if send_email_api and TOKEN_FILE and TOKEN_FILE.exists():
        try:
            if send_email_api(to_email=to_email, subject=subject, text_body=body, from_email=GMAIL_ADDRESS or None, attachment_path=attachment):
                return True
        except Exception as e:
            print(f"[outreach] Gmail OAuth API failed, trying SMTP: {e}")

    if not GMAIL_ADDRESS or not GMAIL_APP_PASSWORD:
        print("[outreach] Gmail not configured. Set GMAIL_USER + GMAIL_APP_PASSWORD in .env or run setup_auth.py --platform gmail")
        return False

    pf = _profile_fields()
    msg = MIMEMultipart()
    msg["From"] = f"{pf['name']} <{GMAIL_ADDRESS}>"
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.attach(MIMEText(body, "plain"))

    if attachment:
        with open(attachment, "rb") as f:
            part = MIMEBase("application", "octet-stream")
            part.set_payload(f.read())
        encoders.encode_base64(part)
        part.add_header("Content-Disposition", f'attachment; filename="{os.path.basename(attachment)}"')
        msg.attach(part)

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as server:
            server.login(GMAIL_ADDRESS, GMAIL_APP_PASSWORD)
            server.sendmail(GMAIL_ADDRESS, to_email, msg.as_string())
        return True
    except Exception as e:
        print(f"[outreach] SMTP error: {e}")
        return False


def send_to_contact(
    contact: dict,
    template: str = "auto",
    dry_run: bool = True,
    attach_resume: bool = True,
    jobs_cache: list[dict] | None = None,
) -> bool:
    name = contact.get("name", "")
    company = contact.get("company", "")
    email = (contact.get("email") or "").strip()
    job_role = contact.get("job_role", "")

    if not _is_outreach_eligible_email(email):
        print(f"  [skip] {name} @ {company} — invalid/non-outreach email ({email or 'none'})")
        return False

    tmpl = _select_template_key(contact, fallback="hr") if template in ("auto", "", None) else template
    attachment = _resolve_resume_for_contact(contact, jobs_cache=jobs_cache) if attach_resume else None
    att_name = os.path.basename(attachment) if attachment else "none"
    highlight = ""
    if attachment and "tailored_resumes" in str(attachment):
        highlight = f"My attached resume is tailored specifically to the {job_role or 'role'} requirements."

    subject, body = preview_email(name, company, tmpl, job_role=job_role, tailored_highlight=highlight)

    print(f"\n{'-'*60}\nTo: {name} <{email}>\nTemplate: {tmpl} | Attachment: {att_name}\nSubject: {subject}\n{'-'*60}\n{body[:350]}...\n{'-'*60}")
    if dry_run:
        print("[DRY RUN] Not sent.")
        return False

    ok = _send(email, subject, body, attachment_path=attachment)
    if ok:
        full_msg = f"Subject: {subject}\nAttachment: {att_name}\n\n{body}"
        if contact.get("id"):
            mark_email_sent(contact["id"], message_used=full_msg)
        log(company, "Email Sent", name, f"Subject: {subject} | template={tmpl} | resume={att_name}", email)
        print(f"  [+] Email sent to {email}")
    return ok


def send_to_contact_id(contact_id: int, template: str = "auto", dry_run: bool = False) -> dict:
    """Send or preview an outreach email for a single contact ID from the Web UI."""
    match = next((c for c in get_contacts() if c.get("id") == int(contact_id)), None)
    if not match:
        return {"ok": False, "error": "Contact not found."}
    cfg = load_pipeline_config().get("email_outreach", {})
    attach = bool(cfg.get("attach_resume", True))
    ok = send_to_contact(match, template=template, dry_run=dry_run, attach_resume=attach)
    return {"ok": ok, "email": match.get("email", ""), "dry_run": dry_run}


def batch_send(
    template: str = "auto",
    dry_run: bool = True,
    company_filter: str | None = None,
    limit: int = 10,
    delay_sec: float | None = None,
) -> dict:
    cfg = load_pipeline_config().get("email_outreach", {})
    attach = bool(cfg.get("attach_resume", True))
    eff_delay = float(delay_sec if delay_sec is not None else cfg.get("delay_between_emails_seconds", 3.0))
    jobs_cache = get_jobs(unapplied_only=False)

    contacts = [
        c for c in get_contacts(company=company_filter)
        if not c.get("email_sent") and _is_outreach_eligible_email(c.get("email", ""))
    ][:limit]

    if not contacts:
        print("[outreach] No un-emailed contacts with valid outreach emails found.")
        return {"eligible": 0, "sent": 0}

    sent = 0
    for c in contacts:
        if send_to_contact(c, template=template, dry_run=dry_run, attach_resume=attach, jobs_cache=jobs_cache):
            sent += 1
            time.sleep(eff_delay)

    print(f"[outreach] Done — {sent}/{len(contacts)} emails sent (dry_run={dry_run})")
    return {"eligible": len(contacts), "sent": sent}
