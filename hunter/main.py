#!/usr/bin/env python3
"""
HUNTER MASTER — Fully Automated Job Search, Contacts, Auto-Apply & Outreach CLI + Web UI.
Usage: python main.py [command]
"""
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

try:
    from rich.console import Console
    from rich.prompt import Confirm, Prompt
    _console = Console()
    def _print(msg: str):
        _console.print(msg)
except ImportError:
    def _print(msg: str):
        import re
        print(re.sub(r"\[/?[a-zA-Z0-9_ ]+\]", "", msg))

    class Prompt:
        @staticmethod
        def ask(text: str, default: str = "", choices: list | None = None) -> str:
            suffix = f" [{'/'.join(choices)}]" if choices else ""
            val = input(f"{text}{suffix} [{default}]: ").strip() or default
            return val

    class Confirm:
        @staticmethod
        def ask(text: str, default: bool = False) -> bool:
            d = "Y/n" if default else "y/N"
            ans = input(f"{text} ({d}): ").strip().lower()
            if not ans:
                return default
            return ans in ("y", "yes")


def cmd_web():
    from web_app import run_server
    run_server(host="127.0.0.1", port=8501, open_browser=True)


def cmd_setup():
    from setup_resume import run_setup
    path = Prompt.ask("Resume file path (blank = auto-detect in resource/)", default="")
    run_setup(file_path=path or None, interactive=True)


def cmd_auth():
    from setup_auth import authenticate_gmail, authenticate_platform, print_status
    print_status()
    plat = Prompt.ask("Authenticate platform", choices=["linkedin", "naukri", "instahyre", "indeed", "gmail", "all", "status"], default="linkedin")
    if plat == "status":
        print_status()
    elif plat == "gmail":
        authenticate_gmail()
    elif plat == "all":
        for p in ("linkedin", "naukri", "instahyre", "indeed"):
            authenticate_platform(p)
        authenticate_gmail()
    else:
        authenticate_platform(plat)


def cmd_pipeline():
    from pipeline import run_master_pipeline
    track = Prompt.ask("Track", choices=["swe", "testing", "all"], default="swe")
    mode = Prompt.ask("Apply mode", choices=["review", "auto"], default="review")
    do_email = Confirm.ask("Include automated email outreach?", default=False)
    do_li = Confirm.ask("Include LinkedIn connection/message outreach?", default=False)
    outreach_mode = Prompt.ask("Outreach mode", choices=["review", "auto"], default="review") if (do_email or do_li) else "review"
    run_master_pipeline(track=track, apply_mode=mode, do_email_outreach=do_email, do_linkedin_outreach=do_li, outreach_mode=outreach_mode)


def cmd_leads():
    from leads import run
    raw = Prompt.ask("Categories (comma-separated, blank = all + scraped jobs)", default="")
    cats = [c.strip() for c in raw.split(",") if c.strip()] or None
    rows = run(categories=cats, include_scraped_jobs=True)
    _print(f"[green]Generated {len(rows)} lead search URLs -> data/leads.csv & hunter.db[/]")


def cmd_jobs():
    from jobs import run_all_scrapers
    from obscura_scraper import run_all as deep_run
    choice = Prompt.ask("1=7-Portal Playwright Scraper, 2=Deep Career Pages, 3=Both", choices=["1", "2", "3"], default="1")
    track = Prompt.ask("Track", choices=["swe", "testing", "all"], default="swe")
    counts = {}
    if choice in ("1", "3"):
        counts.update(run_all_scrapers(track=track, include_links=False))
    if choice in ("2", "3"):
        counts.update(deep_run())
    _print(f"[green]Scraped counts:[/] {counts}")


def cmd_jobs_list():
    from dashboard import show_jobs
    show_jobs(unapplied_only=Confirm.ask("Show unapplied only?", default=True))


def cmd_contacts():
    from contacts import extract_from_scraped_jobs, load_csv_contacts, run_all
    choice = Prompt.ask("1=Extract from Scraped Jobs (HR/Employees/Email/Phone), 2=All (Scraped + CSV Companies), 3=CSV only", choices=["1", "2", "3"], default="1")
    if choice == "1":
        co = Prompt.ask("Specific company (blank = all scraped)", default="")
        extract_from_scraped_jobs(target_company=co or None)
    elif choice == "2":
        run_all()
    else:
        load_csv_contacts()


def cmd_contacts_list():
    from contacts import show_contacts
    co = Prompt.ask("Filter by company (blank = all)", default="")
    show_contacts(company=co or None, uncontacted_only=Confirm.ask("Uncontacted only?", default=False))


def cmd_email():
    from outreach import preview_email, send_to_contact
    from tracker import get_contacts
    company = Prompt.ask("Company name")
    contacts = [c for c in get_contacts(company=company) if c.get("email")]
    if not contacts:
        _print(f"[yellow]No contacts with emails for '{company}'. Run contacts first.[/]")
        return
    for i, c in enumerate(contacts, 1):
        print(f"  {i}. {c['name']} <{c['email']}> ({c.get('category','')})")
    idx = int(Prompt.ask("Pick contact #", default="1")) - 1
    contact = contacts[max(0, min(idx, len(contacts) - 1))]
    tmpl = Prompt.ask("Template", choices=["referral", "hr"], default="hr")
    subj, body = preview_email(contact["name"], company, tmpl, contact.get("job_role", ""))
    print(f"\nSubject: {subj}\n{body}\n")
    dry = not Confirm.ask("Send this email now?", default=False)
    send_to_contact(contact, template=tmpl, dry_run=dry)


def cmd_email_batch():
    from outreach import batch_send
    tmpl = Prompt.ask("Template", choices=["hr", "referral"], default="hr")
    company = Prompt.ask("Filter by company (blank = all)", default="")
    limit = int(Prompt.ask("Max emails", default="10"))
    dry = not Confirm.ask("Send for real?", default=False)
    batch_send(template=tmpl, dry_run=dry, company_filter=company or None, limit=limit)


def cmd_linkedin():
    from linkedin_outreach import run_outreach
    mode = Prompt.ask("Mode", choices=["review", "auto"], default="review")
    action = Prompt.ask("Action", choices=["all", "connect", "message"], default="all")
    category = Prompt.ask("Category", choices=["all", "hr", "employee"], default="all")
    company = Prompt.ask("Filter company (blank = all)", default="")
    limit = int(Prompt.ask("Max actions", default="5"))
    run_outreach(mode=mode, action=action, category=category, company=company or None, limit=limit)


def cmd_msg():
    from messages import print_message
    from tracker import log
    name = Prompt.ask("Contact first name")
    company = Prompt.ask("Company")
    msg_type = Prompt.ask("Type", choices=["referral", "followup", "cold"], default="referral")
    print_message(msg_type, name, company)
    if Confirm.ask("Log DM as sent?", default=False):
        log(company, "Follow-up Sent" if msg_type == "followup" else "DM Sent", name)


def cmd_followup():
    from dashboard import show_followups
    from messages import print_message
    from tracker import log
    show_followups()
    name = Prompt.ask("Contact name (blank to skip)", default="")
    if not name:
        return
    company = Prompt.ask("Company")
    print_message("followup", name, company)
    if Confirm.ask("Log follow-up as sent?", default=True):
        log(company, "Follow-up Sent", name)


def cmd_apply():
    from apply import batch_apply, run_single_url
    url = Prompt.ask("Specific Job URL (blank = batch apply from DB)", default="")
    mode = Prompt.ask("Mode", choices=["review", "auto"], default="review")
    if url:
        run_single_url(url, mode=mode)
    else:
        plat = Prompt.ask("Filter platform (linkedin/naukri/indeed/instahyre, blank = all)", default="")
        limit = int(Prompt.ask("Max jobs", default="5"))
        batch_apply(source_filter=plat or None, limit=limit, confirm=(mode == "auto"))


def cmd_outcomes():
    from check_gmail import check_gmail_outcomes
    check_gmail_outcomes()


def cmd_open_job():
    from open_job import open_in_chrome, format_url_for_member
    from tracker import get_jobs
    jobs = get_jobs(unapplied_only=True)
    if not jobs:
        print("[!] No unapplied jobs.")
        return
    for i, j in enumerate(jobs[:20], 1):
        print(f"  [{i}] {j['company']} - {j['title']} ({j['source']})")
    idx = int(Prompt.ask("Open #", default="1")) - 1
    j = jobs[max(0, min(idx, len(jobs) - 1))]
    open_in_chrome(format_url_for_member(j["url"], j["source"]))


def cmd_log():
    from tracker import log
    company = Prompt.ask("Company")
    contact = Prompt.ask("Contact (optional)", default="")
    action = Prompt.ask("Action", choices=["DM Sent", "Follow-up Sent", "Reply Received", "Applied", "Interview", "Rejected", "Offer", "Email Sent", "Connection Sent"])
    notes = Prompt.ask("Notes", default="")
    log(company, action, contact, notes)


def cmd_dash():
    from dashboard import show_all
    show_all()


def cmd_recent():
    from dashboard import show_recent
    show_recent()


def cmd_followups():
    from dashboard import show_followups
    show_followups()


COMMANDS = {
    "web":           (cmd_web,           "Launch Master Web UI & Dashboard (http://127.0.0.1:8501)"),
    "pipeline":      (cmd_pipeline,      "Run full automated pipeline (Scrape -> Apply -> Contacts -> Outreach)"),
    "setup":         (cmd_setup,         "Parse resume & build dynamic profile/pipeline configs"),
    "auth":          (cmd_auth,          "Authenticate LinkedIn, Naukri, Instahyre, Indeed & Gmail"),
    "jobs":          (cmd_jobs,          "Scrape jobs across 7 portals + company career pages"),
    "jobs-list":     (cmd_jobs_list,     "Browse scraped jobs"),
    "leads":         (cmd_leads,         "Generate LinkedIn people-search URLs"),
    "contacts":      (cmd_contacts,      "Extract HR, employee profiles, emails & phones"),
    "contacts-list": (cmd_contacts_list, "Show all extracted contacts"),
    "apply":         (cmd_apply,         "Playwright auto-apply (LinkedIn, Naukri, Indeed, Instahyre)"),
    "email":         (cmd_email,         "Preview / send email to a contact"),
    "email-batch":   (cmd_email_batch,   "Batch-send emails to uncontacted contacts"),
    "linkedin":      (cmd_linkedin,      "LinkedIn automated Connect + Note & Message templates"),
    "msg":           (cmd_msg,           "Generate LinkedIn DM"),
    "followup":      (cmd_followup,      "Generate follow-up DM"),
    "outcomes":      (cmd_outcomes,      "Scan Gmail & Instahyre for replies / interviews"),
    "open-job":      (cmd_open_job,      "Open a tracked job in Chrome"),
    "log":           (cmd_log,           "Log activity manually"),
    "followups":     (cmd_followups,     "Show contacts due for follow-up"),
    "recent":        (cmd_recent,        "Last 20 activities"),
    "dash":          (cmd_dash,          "Terminal dashboard"),
}


def show_help():
    print("\nHUNTER MASTER — Free Automated Job Suite\n")
    for cmd, (_, desc) in COMMANDS.items():
        print(f"  {cmd:<16} {desc}")


def interactive_menu():
    print("\nHUNTER MASTER — Choose an action:\n")
    items = list(COMMANDS.items())
    for i, (cmd, (_, desc)) in enumerate(items, 1):
        print(f"  {i:>2}. {cmd:<16} {desc}")
    print("   0. exit\n")
    choice = Prompt.ask("Choose", default="1")
    if choice == "0":
        return
    try:
        items[int(choice) - 1][1][0]()
    except (ValueError, IndexError):
        if choice in COMMANDS:
            COMMANDS[choice][0]()
        else:
            print("Unknown choice.")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        interactive_menu()
    elif sys.argv[1] in ("-h", "--help", "help"):
        show_help()
    elif sys.argv[1] in COMMANDS:
        COMMANDS[sys.argv[1]][0]()
    else:
        print(f"Unknown command: {sys.argv[1]}")
        show_help()
        sys.exit(1)
