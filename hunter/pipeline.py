#!/usr/bin/env python3
"""
pipeline.py - Master Fully-Automated End-to-End Job Hunting Pipeline.

Stages:
1. Safer-Limit Multi-Platform Job Scraping & Fitness Scoring
2. Free JD-Based Resume Customization (tailored ATS PDF + DOCX per job)
3. Target-Company Lead Generation & Free HR/Employee/Email/Phone Contact Extraction
4. Auto-Apply (LinkedIn Easy Apply, Naukri, Indeed, Instahyre) using tailored resumes
5. LinkedIn Connection & Message Outreach (review or auto)
6. Template-Based Email Outreach (HR, Hiring Manager, Employee Referral)
7. Gmail & Instahyre Outcome / Reply Check
8. HTML + Text Email Summary Report (Jobs, Contacts, Outreach Persons & Mails Sent)
"""

import argparse
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import html as _html
import os
import smtplib
import socket
import time

from config_loader import (
    PLACEHOLDER_EMAILS,
    PLACEHOLDER_PASSWORDS,
    SESSIONS_DIR,
    load_pipeline_config,
    load_profile,
)
from tracker import get_contacts, get_emails_sent, get_jobs, get_outreach_persons, get_stats

try:
    from gmail_client import TOKEN_FILE, send_email_api
except ImportError:
    TOKEN_FILE = None
    send_email_api = None


def wait_for_internet(max_wait_seconds: int = 60) -> bool:
    if max_wait_seconds <= 0:
        return True
    start = time.time()
    while time.time() - start < max_wait_seconds:
        try:
            socket.create_connection(("8.8.8.8", 53), timeout=3)
            return True
        except OSError:
            time.sleep(3)
    return False


def _esc(val) -> str:
    return _html.escape(str(val or ""))


def generate_report(profile: dict, cfg: dict, track: str, summary: dict) -> tuple[str, str]:
    now_str = datetime.now().strftime("%d %b %Y, %I:%M %p")
    cand = cfg.get("candidate", {})
    owner = cand.get("report_owner_name") or profile.get("name", "Candidate")
    stats = get_stats()
    jobs = get_jobs(unapplied_only=False)[:30]
    contacts = get_contacts()[:30]
    outreach_persons = get_outreach_persons()[:25]
    emails_sent = get_emails_sent(limit=25)
    tailored_count = sum(1 for j in get_jobs(unapplied_only=False) if (j.get("tailored_resume_path") or "").strip())

    text_body = f"""HUNTER MASTER PIPELINE REPORT [{track.upper()}] — {now_str}
======================================================================
Hi {owner},

Run Summary:
• Scraped This Run    : {summary.get('scraped', 0)}
• Resumes Tailored    : {summary.get('resumes_tailored', 0)} (Total Tailored: {tailored_count})
• Applied This Run    : {summary.get('applied', 0)}
• Contacts Found      : {summary.get('contacts_found', 0)}
• Outreach Emails Sent: {summary.get('emails_sent', 0)}
• LinkedIn Outreach   : {summary.get('linkedin', {})}
• Total DB Jobs       : {stats['jobs_scraped']} (Applied: {stats['jobs_applied']})
• Total DB Contacts   : {stats['total_contacts']} (Emails: {stats['contacts_with_email']}, Phones: {stats['contacts_with_phone']})

Extracted Jobs ({len(jobs)} shown):
""" + ("\n".join(
        f"• {j['company']} — {j['title']} ({j['source']}, {j.get('fitness_score',0)}%, {j.get('status','')}) -> {j['url']}"
        for j in jobs
    ) or "None") + f"""

Extracted Contacts ({len(contacts)} shown):
""" + ("\n".join(
        f"• {c['company']} | {c['name']} ({c.get('category','')}) | {c.get('email') or '-'} | {c.get('phone') or '-'} | Status: {c.get('outreach_status','Extracted')}"
        for c in contacts
    ) or "None") + f"""

Outreach Persons & Mails Sent ({len(emails_sent)} email(s) sent, {len(outreach_persons)} outreach contact(s)):
""" + ("\n".join(
        f"• [{e['date']}] {e['contact']} <{e['email']}> @ {e['company']} — {e['notes']}"
        for e in emails_sent
    ) or "No outreach emails sent yet.")

    job_rows = "".join(
        f"<tr><td style='padding:6px;border-bottom:1px solid #e2e8f0'><b>{_esc(j['company'])}</b></td>"
        f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{_esc(j['title'])}</td>"
        f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{_esc(j['source'])} ({j.get('fitness_score',0)}%)</td>"
        f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{'Tailored' if j.get('tailored_resume_path') else '-'}</td>"
        f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'><a href='{_esc(j['url'])}'>Open</a></td></tr>"
        for j in jobs
    ) or "<tr><td colspan='5'>No extracted jobs.</td></tr>"

    contact_rows = "".join(
        f"<tr><td style='padding:6px;border-bottom:1px solid #e2e8f0'><b>{_esc(c['company'])}</b></td>"
        f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{_esc(c['name'])} ({_esc(c.get('category',''))})</td>"
        f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{_esc(c.get('email') or '-')}</td>"
        f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{_esc(c.get('phone') or '-')}</td>"
        f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{_esc(c.get('outreach_status') or 'Extracted')}</td></tr>"
        for c in contacts
    ) or "<tr><td colspan='5'>No contacts extracted yet.</td></tr>"

    outreach_rows = "".join(
        f"<tr><td style='padding:6px;border-bottom:1px solid #e2e8f0'><b>{_esc(p['company'])}</b></td>"
        f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{_esc(p['name'])} ({_esc(p.get('category',''))})</td>"
        f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{_esc(p.get('email') or p.get('linkedin_url') or '-')}</td>"
        f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{_esc(p.get('outreach_status') or '-')}</td>"
        f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{_esc(p.get('last_action_date') or '-')}</td></tr>"
        for p in outreach_persons
    ) or "<tr><td colspan='5'>No outreach persons contacted yet.</td></tr>"

    mail_rows = "".join(
        f"<tr><td style='padding:6px;border-bottom:1px solid #e2e8f0'>{_esc(e['date'])}</td>"
        f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'><b>{_esc(e['company'])}</b></td>"
        f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{_esc(e['contact'])} &lt;{_esc(e['email'])}&gt;</td>"
        f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{_esc(e['notes'])}</td></tr>"
        for e in emails_sent
    ) or "<tr><td colspan='4'>No outreach emails sent yet.</td></tr>"

    html_body = f"""<html><body style='font-family:Arial,sans-serif;padding:20px;background:#f8fafc;'>
    <div style='max-width:860px;margin:auto;background:#fff;padding:24px;border-radius:8px;border:1px solid #e2e8f0;'>
      <h2 style='margin-top:0'>Hunter Master Pipeline Report [{_esc(track.upper())}]</h2>
      <p>Hi {_esc(owner)}, summary for <strong>{_esc(now_str)}</strong></p>
      <p><b>Scraped:</b> {summary.get('scraped',0)} &bull; <b>Tailored Resumes:</b> {tailored_count} &bull; <b>Applied:</b> {summary.get('applied',0)} &bull; <b>Contacts:</b> {stats['total_contacts']} &bull; <b>Outreach Emails Sent:</b> {len(emails_sent)} &bull; <b>Outreach Persons:</b> {len(outreach_persons)}</p>
      <h3>Extracted Jobs</h3>
      <table style='width:100%;border-collapse:collapse;font-size:13px'>
        <thead><tr style='background:#f1f5f9'><th align='left' style='padding:6px'>Company</th><th align='left' style='padding:6px'>Role</th><th align='left' style='padding:6px'>Source</th><th align='left' style='padding:6px'>Resume</th><th align='left' style='padding:6px'>Link</th></tr></thead>
        <tbody>{job_rows}</tbody>
      </table>
      <h3>Extracted Contacts</h3>
      <table style='width:100%;border-collapse:collapse;font-size:13px'>
        <thead><tr style='background:#f1f5f9'><th align='left' style='padding:6px'>Company</th><th align='left' style='padding:6px'>Name</th><th align='left' style='padding:6px'>Email</th><th align='left' style='padding:6px'>Phone</th><th align='left' style='padding:6px'>Status</th></tr></thead>
        <tbody>{contact_rows}</tbody>
      </table>
      <h3>Outreach Persons Targeted</h3>
      <table style='width:100%;border-collapse:collapse;font-size:13px'>
        <thead><tr style='background:#f1f5f9'><th align='left' style='padding:6px'>Company</th><th align='left' style='padding:6px'>Person</th><th align='left' style='padding:6px'>Channel</th><th align='left' style='padding:6px'>Status</th><th align='left' style='padding:6px'>Date</th></tr></thead>
        <tbody>{outreach_rows}</tbody>
      </table>
      <h3>Emails Sent for Reaching Out</h3>
      <table style='width:100%;border-collapse:collapse;font-size:13px'>
        <thead><tr style='background:#f1f5f9'><th align='left' style='padding:6px'>Date</th><th align='left' style='padding:6px'>Company</th><th align='left' style='padding:6px'>Recipient</th><th align='left' style='padding:6px'>Details / Subject</th></tr></thead>
        <tbody>{mail_rows}</tbody>
      </table>
    </div></body></html>"""
    return text_body, html_body


def dispatch_report(cfg: dict, text_body: str, html_body: str, track: str) -> bool:
    cand = cfg.get("candidate", {})
    env_user = (os.getenv("GMAIL_USER") or "").strip()
    if env_user in PLACEHOLDER_EMAILS:
        env_user = ""
    recipient = (cand.get("report_recipient") or "").strip()
    if recipient in PLACEHOLDER_EMAILS:
        recipient = env_user
    sender = (cand.get("gmail_sender") or "").strip()
    if sender in PLACEHOLDER_EMAILS:
        sender = env_user
    app_pw = (os.getenv("GMAIL_APP_PASSWORD") or "").strip()
    if app_pw in PLACEHOLDER_PASSWORDS:
        app_pw = ""
    if not recipient:
        return False

    subject = f"[Hunter {track.upper()}] Job Pipeline Report — {datetime.now().strftime('%d %b %Y')}"
    if send_email_api and TOKEN_FILE and TOKEN_FILE.exists():
        try:
            if send_email_api(recipient, subject, text_body, html_body, from_email=sender or None):
                return True
        except Exception:
            pass
    if not sender or not app_pw:
        return False

    msg = MIMEMultipart("alternative")
    msg["From"] = f"Hunter Master <{sender}>"
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.attach(MIMEText(text_body, "plain"))
    msg.attach(MIMEText(html_body, "html"))
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as s:
            s.login(sender, app_pw)
            s.send_message(msg)
        return True
    except Exception:
        return False


def run_master_pipeline(
    track: str | None = None,
    apply_mode: str | None = None,
    do_scrape: bool = True,
    do_tailor_resumes: bool | None = None,
    do_apply: bool = True,
    do_contacts: bool = True,
    do_email_outreach: bool | None = None,
    do_linkedin_outreach: bool | None = None,
    outreach_mode: str | None = None,
    send_report: bool | None = None,
) -> dict:
    profile = load_profile(exit_on_missing=False)
    cfg = load_pipeline_config()
    pipe_cfg = cfg.get("pipeline", {})
    eff_track = track or pipe_cfg.get("default_track", "swe")
    eff_apply_mode = apply_mode or pipe_cfg.get("apply_mode", "review")
    wait_for_internet(int(pipe_cfg.get("wait_for_internet_seconds", 60)))

    summary = {
        "scraped": 0,
        "resumes_tailored": 0,
        "applied": 0,
        "contacts_found": 0,
        "emails_sent": 0,
        "linkedin": {},
        "outcomes": {},
        "report_sent": False,
    }

    if do_scrape:
        from jobs import run_all_scrapers
        counts = run_all_scrapers(track=eff_track)
        summary["scraped"] = sum(counts.values())

    tailor_cfg = cfg.get("resume_customization", {})
    run_tailor = tailor_cfg.get("enabled", True) if do_tailor_resumes is None else do_tailor_resumes
    if run_tailor:
        from resume_customizer import customize_resumes_for_jobs
        tailored = customize_resumes_for_jobs(limit=int(tailor_cfg.get("max_resumes_per_run", 25)), unapplied_only=False)
        summary["resumes_tailored"] = len(tailored)

    if do_contacts and cfg.get("contact_extraction", {}).get("enabled", True):
        from leads import run as generate_leads
        from contacts import extract_from_scraped_jobs
        generate_leads(include_scraped_jobs=True, scraped_only=True)
        found = extract_from_scraped_jobs()
        summary["contacts_found"] = len(found)

    if do_apply:
        from apply import batch_apply
        for plat in pipe_cfg.get("auto_apply_platforms", ["naukri", "linkedin"]):
            if not (SESSIONS_DIR / f"{plat.lower()}_state.json").exists():
                continue
            res = batch_apply(
                source_filter=plat.lower(),
                limit=int(pipe_cfg.get("max_apply_per_execution", {}).get(plat.lower(), 15)),
                confirm=(eff_apply_mode == "auto"),
                track=eff_track,
            )
            summary["applied"] += res.get("success", 0)

    email_cfg = cfg.get("email_outreach", {})
    run_email = email_cfg.get("enabled", False) if do_email_outreach is None else do_email_outreach
    if run_email:
        from outreach import batch_send
        res = batch_send(
            template=email_cfg.get("default_template", "auto"),
            dry_run=bool(email_cfg.get("dry_run", True)) if outreach_mode != "auto" else False,
            limit=int(email_cfg.get("max_emails_per_run", 10)),
        )
        summary["emails_sent"] = res.get("sent", 0)

    li_cfg = cfg.get("linkedin_outreach", {})
    run_li = li_cfg.get("enabled", False) if do_linkedin_outreach is None else do_linkedin_outreach
    if run_li:
        from linkedin_outreach import run_outreach
        summary["linkedin"] = run_outreach(mode=outreach_mode or li_cfg.get("mode", "review"), action="all")

    from check_gmail import check_gmail_outcomes
    summary["outcomes"] = check_gmail_outcomes()

    should_send_report = pipe_cfg.get("send_email_report", True) if send_report is None else send_report
    if should_send_report:
        t_rep, h_rep = generate_report(profile, cfg, eff_track, summary)
        summary["report_sent"] = dispatch_report(cfg, t_rep, h_rep, eff_track)

    print(f"\n[+] Master Pipeline Complete: {summary}")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Hunter Master Automated Pipeline")
    parser.add_argument("--track", choices=["swe", "testing", "all"], default=None)
    parser.add_argument("--mode", choices=["review", "auto"], default=None)
    parser.add_argument("--no-scrape", action="store_true")
    parser.add_argument("--no-tailor", action="store_true")
    parser.add_argument("--no-apply", action="store_true")
    parser.add_argument("--no-contacts", action="store_true")
    parser.add_argument("--email-outreach", action="store_true", default=None)
    parser.add_argument("--linkedin-outreach", action="store_true", default=None)
    parser.add_argument("--outreach-mode", choices=["review", "auto"], default=None)
    parser.add_argument("--loop-minutes", type=int, default=0, help="Repeat autonomously every N minutes (0 = run once)")
    args = parser.parse_args()

    while True:
        run_master_pipeline(
            track=args.track,
            apply_mode=args.mode,
            do_scrape=not args.no_scrape,
            do_tailor_resumes=not args.no_tailor,
            do_apply=not args.no_apply,
            do_contacts=not args.no_contacts,
            do_email_outreach=args.email_outreach,
            do_linkedin_outreach=args.linkedin_outreach,
            outreach_mode=args.outreach_mode,
        )
        if args.loop_minutes <= 0:
            break
        print(f"[*] Sleeping {args.loop_minutes} minutes before next automated cycle...")
        time.sleep(args.loop_minutes * 60)
