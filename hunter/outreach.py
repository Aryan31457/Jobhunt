"""
Email outreach — generates and sends personalized emails via Gmail SMTP.
Uses app password (not OAuth). Set GMAIL_ADDRESS + GMAIL_APP_PASSWORD in config.py.

How to get an app password:
  1. Google Account → Security → 2-Step Verification → App Passwords
  2. Create one named "hunter"
  3. Paste the 16-char password into config.py GMAIL_APP_PASSWORD
"""
import smtplib
import time
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email import encoders
import os

from config import (
    YOUR_NAME, YOUR_ROLE, YOUR_LINKEDIN, YOUR_COLLEGE, YOUR_CGPA,
    YOUR_INTERNSHIP, YOUR_HACKATHONS, YOUR_STACK,
    GMAIL_ADDRESS, GMAIL_APP_PASSWORD, RESUME_PDF,
)
from tracker import get_contacts, mark_email_sent, log


# ── Email templates ────────────────────────────────────────────────────────

def _referral_email(name: str, company: str) -> tuple[str, str]:
    first = name.split()[0] if name and name != "Hiring Team" else "there"
    subject = f"Referral Request — Backend Engineer at {company}"
    body = f"""Hi {first},

I came across your profile while researching {company}'s engineering team — your work looks really interesting.

I'm {YOUR_NAME}, a final-year B.Tech CS student at {YOUR_COLLEGE} (CGPA: {YOUR_CGPA}), currently interning at 314e Corporation on backend pipelines.

Quick background:
• Stack: {YOUR_STACK}
• {YOUR_INTERNSHIP}
• DSA: {YOUR_HACKATHONS}

I'd love to explore backend engineering opportunities at {company}. If there's a suitable role and you'd be comfortable with a referral, I'd really appreciate it — no pressure at all.

Happy to share my resume or answer any questions.

Thanks,
{YOUR_NAME}
{YOUR_LINKEDIN}"""
    return subject, body


def _hr_email(name: str, company: str) -> tuple[str, str]:
    first = name.split()[0] if name and name != "Hiring Team" else "there"
    subject = f"Application — Backend Engineer | {YOUR_NAME} | {YOUR_COLLEGE} '26"
    body = f"""Hi {first},

I'm {YOUR_NAME}, a final-year B.Tech CS student at {YOUR_COLLEGE} (CGPA: {YOUR_CGPA}), and I'm actively looking for backend engineering roles.

About me:
• Stack: {YOUR_STACK}
• {YOUR_INTERNSHIP}
• {YOUR_HACKATHONS}
• DSA: 1000+ problems solved, CodeChef 3-star (1753 rating)

I believe I'd be a strong fit for a backend role at {company}. I've attached my resume for your review.

Would love to connect and learn more about open opportunities.

Thanks,
{YOUR_NAME}
{YOUR_LINKEDIN}"""
    return subject, body


def _cold_email(name: str, company: str, job_title: str) -> tuple[str, str]:
    first = name.split()[0] if name and name != "Hiring Team" else "there"
    subject = f"Re: {job_title} at {company} — {YOUR_NAME}"
    body = f"""Hi {first},

I recently applied for the {job_title} role at {company} and wanted to reach out directly.

I'm {YOUR_NAME} from {YOUR_COLLEGE} (CGPA: {YOUR_CGPA}), with hands-on backend experience in {YOUR_STACK}.

{YOUR_INTERNSHIP}
{YOUR_HACKATHONS}

I'm genuinely excited about {company}'s engineering challenges. If you have a moment to review my application or share any context on the role, I'd greatly appreciate it.

Resume attached.

Thanks,
{YOUR_NAME}
{YOUR_LINKEDIN}"""
    return subject, body


TEMPLATE_MAP = {
    "referral": _referral_email,
    "hr":       _hr_email,
}


# ── SMTP sender ───────────────────────────────────────────────────────────

def _send(to_email: str, subject: str, body: str, attach_resume: bool = True) -> bool:
    if not GMAIL_ADDRESS or not GMAIL_APP_PASSWORD:
        print("[outreach] Gmail not configured. Set GMAIL_ADDRESS + GMAIL_APP_PASSWORD in config.py")
        return False

    msg = MIMEMultipart()
    msg["From"]    = f"{YOUR_NAME} <{GMAIL_ADDRESS}>"
    msg["To"]      = to_email
    msg["Subject"] = subject
    msg.attach(MIMEText(body, "plain"))

    if attach_resume and RESUME_PDF and os.path.exists(RESUME_PDF):
        with open(RESUME_PDF, "rb") as f:
            part = MIMEBase("application", "octet-stream")
            part.set_payload(f.read())
        encoders.encode_base64(part)
        part.add_header("Content-Disposition", f'attachment; filename="{os.path.basename(RESUME_PDF)}"')
        msg.attach(part)

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
            server.login(GMAIL_ADDRESS, GMAIL_APP_PASSWORD)
            server.sendmail(GMAIL_ADDRESS, to_email, msg.as_string())
        return True
    except smtplib.SMTPAuthenticationError:
        print("[outreach] Gmail auth failed — check GMAIL_APP_PASSWORD in config.py")
        return False
    except Exception as e:
        print(f"[outreach] send error: {e}")
        return False


# ── Public API ────────────────────────────────────────────────────────────

def preview_email(name: str, company: str, template: str = "referral") -> tuple[str, str]:
    fn = TEMPLATE_MAP.get(template, _referral_email)
    return fn(name, company)


def send_to_contact(contact: dict, template: str = "referral",
                    dry_run: bool = True) -> bool:
    name    = contact.get("name", "")
    company = contact.get("company", "")
    email   = contact.get("email", "")

    if not email:
        print(f"  [skip] {name} @ {company} — no email")
        return False

    # choose template: HR team → use hr template
    pos = (contact.get("position") or "").lower()
    tmpl = "hr" if any(k in pos for k in ["hr", "recruit", "talent", "people", "hiring"]) else template

    subject, body = TEMPLATE_MAP.get(tmpl, _referral_email)(name, company)

    print(f"\n{'─'*60}")
    print(f"To:      {name} <{email}>")
    print(f"Company: {company}  |  Template: {tmpl}")
    print(f"Subject: {subject}")
    print(f"{'─'*60}")
    print(body[:400] + "…")
    print(f"{'─'*60}")

    if dry_run:
        print("[DRY RUN] Not sent. Pass dry_run=False to send.")
        return False

    ok = _send(email, subject, body)
    if ok:
        mark_email_sent(contact["id"])
        log(company, "Email Sent", name, f"template={tmpl}", email)
        print(f"  [✓] Sent to {email}")
    return ok


def batch_send(template: str = "referral", dry_run: bool = True,
               company_filter: str | None = None, limit: int = 20,
               delay_sec: float = 3.0):
    """Send emails to all uncontacted contacts, with rate limiting."""
    contacts = get_contacts(company=company_filter, uncontacted_only=True)
    contacts = [c for c in contacts if c.get("email")][:limit]

    if not contacts:
        print("[outreach] No uncontacted contacts with emails found.")
        print("  Run: python3 main.py contacts   to find contacts first.")
        return

    print(f"[outreach] {'DRY RUN — ' if dry_run else ''}Sending to {len(contacts)} contacts…\n")
    sent = 0
    for c in contacts:
        ok = send_to_contact(c, template=template, dry_run=dry_run)
        if ok:
            sent += 1
            time.sleep(delay_sec)

    print(f"\n[outreach] Done — {sent}/{len(contacts)} emails {'would be ' if dry_run else ''}sent")