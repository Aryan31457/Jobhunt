#!/usr/bin/env python3
"""
pipeline.py - Master Fully-Automated End-to-End Job Hunting Pipeline.

Stages:
1. Safer-Limit Multi-Platform Job Scraping & Fitness Scoring
2. Free JD-Based LaTeX Resume Customization (Aryan_{company}_{role}_resume.pdf)
3. Target-Company Lead Generation, Contact Extraction & Auto LinkedIn Connect (HR + Employees)
4. Direct Auto-Apply (LinkedIn Easy Apply, Naukri Direct/Chatbot Apply) using tailored resumes
5. Template-Based Email Outreach (HR, Hiring Manager, Employee Referral)
6. Gmail & Instahyre Outcome / Reply Check
7. Concise Stats-Only Summary Email + Attached Detailed Logs, Links & Proof Bundle
"""

import argparse
import csv
from datetime import datetime
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import html as _html
import os
from pathlib import Path
import smtplib
import socket
import time
import zipfile

from config_loader import (
    APPLICATIONS_DIR,
    CONTACTS_CSV_PATH,
    PLACEHOLDER_EMAILS,
    PLACEHOLDER_PASSWORDS,
    SESSIONS_DIR,
    TAILORED_RESUMES_DIR,
    TRACKER_PATH,
    load_pipeline_config,
    load_profile,
)
from tracker import (
    get_contacts,
    get_emails_sent,
    get_jobs,
    get_outreach_persons,
    get_stats,
    recent_activity,
)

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


def build_report_attachments() -> list[str]:
    """Build detailed CSVs (jobs, contacts, activity logs) and ZIP bundle (proofs, links, screenshots, resumes)."""
    attachments: list[str] = []
    if TRACKER_PATH.exists():
        attachments.append(str(TRACKER_PATH))
    if CONTACTS_CSV_PATH.exists():
        attachments.append(str(CONTACTS_CSV_PATH))

    APPLICATIONS_DIR.mkdir(parents=True, exist_ok=True)
    activities = recent_activity(500)
    activity_csv_path = APPLICATIONS_DIR / "pipeline_activity_logs.csv"
    with open(activity_csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["Date", "Company", "Contact", "Action", "Notes", "URL"])
        writer.writeheader()
        for a in activities:
            writer.writerow({
                "Date": a.get("date", ""),
                "Company": a.get("company", ""),
                "Contact": a.get("contact", ""),
                "Action": a.get("action", ""),
                "Notes": a.get("notes", ""),
                "URL": a.get("url", ""),
            })
    attachments.append(str(activity_csv_path))

    bundle_path = APPLICATIONS_DIR / "outreach_proofs_bundle.zip"
    jobs = get_jobs(unapplied_only=False)
    sent_mails = get_emails_sent(limit=200)
    outreach_people = get_outreach_persons()
    msg_by_email = {
        (p.get("email") or "").strip().lower(): (p.get("message_used") or "")
        for p in outreach_people
        if p.get("email")
    }

    activity_lines = ["HUNTER PIPELINE & AUTO-APPLY ACTIVITY LOGS", "=" * 60]
    for a in activities:
        activity_lines.append(
            f"[{a.get('date')}] {a.get('action')} | {a.get('company')} | "
            f"{a.get('contact') or '-'} | {a.get('notes') or ''} | {a.get('url') or ''}"
        )

    job_lines = ["ALL JOB APPLICATION LINKS & TAILORED RESUMES", "=" * 60]
    for j in jobs:
        tr = Path(j["tailored_resume_path"]).name if j.get("tailored_resume_path") else "-"
        job_lines.append(
            f"{j.get('scraped_on')} | {j.get('company')} — {j.get('title')} | "
            f"{j.get('source')} | {j.get('fitness_score',0)}% | {j.get('status')} | "
            f"Resume: {tr} | {j.get('url')}"
        )

    proof_lines = ["HUNTER OUTREACH & SENT EMAIL PROOFS", "=" * 60, ""]
    for m in sent_mails:
        em = (m.get("email") or "").strip()
        proof_lines.append(f"Date   : {m.get('date')}")
        proof_lines.append(f"Company: {m.get('company')}")
        proof_lines.append(f"Contact: {m.get('contact')} <{em}>")
        proof_lines.append(f"Summary: {m.get('notes')}")
        full_body = msg_by_email.get(em.lower(), "")
        if full_body:
            proof_lines.append(full_body)
        proof_lines.append("-" * 60)

    proof_lines.append("\nLINKEDIN OUTREACH PROOFS:")
    for p in outreach_people:
        if p.get("linkedin_url"):
            proof_lines.append(
                f"- {p.get('company')} | {p.get('name')} ({p.get('category')}) | "
                f"Status: {p.get('outreach_status')} | {p.get('linkedin_url')}"
            )
            if p.get("message_used"):
                proof_lines.append(f"  Message: {p.get('message_used')}")

    with zipfile.ZipFile(bundle_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("activity_and_apply_logs.txt", "\n".join(activity_lines))
        zf.writestr("job_application_links.txt", "\n".join(job_lines))
        zf.writestr("sent_emails_and_outreach_proofs.txt", "\n".join(proof_lines))
        for png in sorted(APPLICATIONS_DIR.rglob("*.png"), key=lambda x: x.stat().st_mtime, reverse=True)[:50]:
            zf.write(png, arcname=str(Path("screenshots") / png.relative_to(APPLICATIONS_DIR)))
        if TAILORED_RESUMES_DIR.exists():
            for pdf in sorted(TAILORED_RESUMES_DIR.glob("*.pdf"))[:35]:
                zf.write(pdf, arcname=str(Path("tailored_resumes") / pdf.name))

    if bundle_path.exists():
        attachments.append(str(bundle_path))
    return attachments


def generate_report(profile: dict, cfg: dict, track: str, summary: dict) -> tuple[str, str]:
    """Generate a concise, clear stats-only summary email body (details live in attached files)."""
    now_str = datetime.now().strftime("%d %b %Y, %I:%M %p")
    cand = cfg.get("candidate", {})
    owner = cand.get("report_owner_name") or profile.get("name", "Candidate")
    stats = get_stats()
    jobs = get_jobs(unapplied_only=False)
    contacts = get_contacts()
    outreach_persons = get_outreach_persons()
    emails_sent = get_emails_sent(limit=200)
    activities = recent_activity(500)
    tailored_count = sum(1 for j in jobs if (j.get("tailored_resume_path") or "").strip())
    screenshots_count = len(list(APPLICATIONS_DIR.rglob("*.png"))) if APPLICATIONS_DIR.exists() else 0

    applied_jobs = [j for j in jobs if j.get("applied") or (j.get("status") or "").lower() == "applied"]
    external_jobs = [j for j in jobs if "external" in (j.get("status") or "").lower()]
    li_connected = sum(1 for c in contacts if (c.get("outreach_status") or "") == "Connection Sent")
    li_previewed = sum(1 for c in contacts if (c.get("outreach_status") or "") == "Connection Previewed")
    li_messaged = sum(1 for c in contacts if (c.get("outreach_status") or "") == "Message Sent")
    applied_logs = [a for a in activities if a.get("action") == "Applied"]
    by_action = stats.get("by_action") or {}

    text_body = f"""HUNTER PIPELINE SUMMARY [{track.upper()}] — {now_str}
============================================================
Hi {owner},

Pipeline Stats:
• Jobs Extracted          : {stats['jobs_scraped']} (New this run: {summary.get('scraped', 0)})
• Direct Auto-Applied     : {len(applied_jobs)} (This run: {summary.get('applied', 0)}, External/Skipped: {len(external_jobs)})
• Tailored Resumes (PDF)  : {tailored_count}
• Contacts Extracted      : {stats['total_contacts']} (Emails: {stats['contacts_with_email']}, Phones: {stats['contacts_with_phone']}, LinkedIn: {stats['contacts_with_linkedin']})
• Outreach Persons        : {len(outreach_persons)}
• LinkedIn Outreach       : Connected={li_connected}, Messaged={li_messaged}, Previewed={li_previewed}
• Emails Sent             : {len(emails_sent)}
• Replies / Outcomes      : {by_action.get('Reply Received', 0)}
• Activity Log Entries    : {len(activities)} (Applied logs: {len(applied_logs)})
• Screenshot Proofs       : {screenshots_count}

Attached Detailed Files:
1. job_tracker.csv — All job links, platforms, fitness scores, and application statuses
2. company_contacts.csv — All extracted contacts, outreach statuses, and sent messages
3. pipeline_activity_logs.csv — Full activity & direct auto-apply logs
4. outreach_proofs_bundle.zip — Application/outreach screenshots, tailored PDFs, and full email proofs
"""

    rows = [
        ("Jobs Extracted", f"{stats['jobs_scraped']} (this run: {summary.get('scraped', 0)})"),
        ("Direct Auto-Applied", f"{len(applied_jobs)} (this run: {summary.get('applied', 0)}, external: {len(external_jobs)})"),
        ("Tailored Resumes (LaTeX PDF)", str(tailored_count)),
        ("Contacts Extracted", f"{stats['total_contacts']} (Emails: {stats['contacts_with_email']}, Phones: {stats['contacts_with_phone']}, LinkedIn: {stats['contacts_with_linkedin']})"),
        ("Outreach Persons", str(len(outreach_persons))),
        ("LinkedIn Outreach", f"Connected: {li_connected} | Messaged: {li_messaged} | Previewed: {li_previewed}"),
        ("Outreach Emails Sent", str(len(emails_sent))),
        ("Replies / Outcomes", str(by_action.get("Reply Received", 0))),
        ("Logged Activities / Apply Logs", f"{len(activities)} total ({len(applied_logs)} Applied)"),
        ("Screenshot Proofs", str(screenshots_count)),
    ]
    stat_rows_html = "".join(
        f"<tr><td style='padding:7px 10px;border-bottom:1px solid #e2e8f0;color:#475569'>{_esc(k)}</td>"
        f"<td style='padding:7px 10px;border-bottom:1px solid #e2e8f0;font-weight:700;color:#0f172a'>{_esc(v)}</td></tr>"
        for k, v in rows
    )

    html_body = f"""<html><body style='font-family:Arial,sans-serif;padding:20px;background:#f8fafc;'>
    <div style='max-width:640px;margin:auto;background:#fff;padding:22px;border-radius:8px;border:1px solid #e2e8f0;'>
      <h2 style='margin-top:0;color:#0f172a'>Hunter Pipeline Stats [{_esc(track.upper())}]</h2>
      <p style='color:#475569;margin-top:0'>Hi {_esc(owner)}, summary as of <strong>{_esc(now_str)}</strong>.</p>
      <table style='width:100%;border-collapse:collapse;font-size:13px;margin:12px 0'>
        <tbody>{stat_rows_html}</tbody>
      </table>
      <p style='background:#f1f5f9;padding:10px 12px;border-radius:6px;font-size:12px;color:#334155;margin-bottom:0'>
        <b>Detailed Attachments:</b><br/>
        &bull; <code>job_tracker.csv</code> (all job application links &amp; statuses)<br/>
        &bull; <code>company_contacts.csv</code> (all contacts &amp; outreach messages)<br/>
        &bull; <code>pipeline_activity_logs.csv</code> (full activity &amp; auto-apply logs)<br/>
        &bull; <code>outreach_proofs_bundle.zip</code> (screenshots, tailored PDFs, &amp; full email proofs)
      </p>
    </div></body></html>"""
    return text_body, html_body


def dispatch_report(cfg: dict, text_body: str, html_body: str, track: str, attach_proofs: bool = True) -> bool:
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

    attachments = build_report_attachments() if attach_proofs else []
    subject = f"[Hunter {track.upper()}] Pipeline Stats & Detailed Proof Files — {datetime.now().strftime('%d %b %Y')}"
    if send_email_api and TOKEN_FILE and TOKEN_FILE.exists():
        try:
            if send_email_api(
                recipient,
                subject,
                text_body,
                html_body,
                from_email=sender or None,
                attachment_paths=attachments,
            ):
                return True
        except Exception:
            pass
    if not sender or not app_pw:
        return False

    msg = MIMEMultipart("mixed")
    msg["From"] = f"Hunter Master <{sender}>"
    msg["To"] = recipient
    msg["Subject"] = subject

    alt = MIMEMultipart("alternative")
    alt.attach(MIMEText(text_body, "plain"))
    alt.attach(MIMEText(html_body, "html"))
    msg.attach(alt)

    for ap in attachments:
        if ap and os.path.exists(ap):
            with open(ap, "rb") as f:
                part = MIMEBase("application", "octet-stream")
                part.set_payload(f.read())
            encoders.encode_base64(part)
            part.add_header("Content-Disposition", f'attachment; filename="{os.path.basename(ap)}"')
            msg.attach(part)

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=90) as s:
            s.login(sender, app_pw)
            s.send_message(msg)
        return True
    except Exception as e:
        print(f"[!] Report SMTP error: {e}")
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
    eff_apply_mode = apply_mode or pipe_cfg.get("apply_mode", "auto")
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
        summary["linkedin"] = run_outreach(mode=outreach_mode or li_cfg.get("mode", "auto"), action="all")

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
    parser.add_argument("--report-only", action="store_true", help="Send the concise stats email + attached proof files immediately")
    parser.add_argument("--loop-minutes", type=int, default=0, help="Repeat autonomously every N minutes (0 = run once)")
    args = parser.parse_args()

    if args.report_only:
        prof = load_profile(exit_on_missing=False)
        cfg = load_pipeline_config()
        eff_track = args.track or cfg.get("pipeline", {}).get("default_track", "all")
        t_rep, h_rep = generate_report(prof, cfg, eff_track, {})
        ok = dispatch_report(cfg, t_rep, h_rep, eff_track, attach_proofs=True)
        print(f"[+] Report dispatched: {ok}")
        raise SystemExit(0 if ok else 1)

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
