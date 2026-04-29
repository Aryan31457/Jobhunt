#!/usr/bin/env python3
"""
HUNTER — Fully Automated Job Hunting Pipeline
Usage: python main.py [command]

── Job Scraping ──────────────────────────────────
  leads        Generate LinkedIn people-search URLs
  jobs         Scrape job listings (Indeed + obscura + career pages)
  jobs-list    Browse scraped listings

── Contact Finding ───────────────────────────────
  contacts     Find HR & employee emails (Hunter.io + team pages + CSV)
  contacts-list  Show all found contacts

── Outreach ──────────────────────────────────────
  email        Preview or send email to a contact
  email-batch  Send emails to all uncontacted contacts (dry-run by default)
  msg          Generate LinkedIn DM (copy-paste manually)
  followup     Generate follow-up DM for non-replies

── Auto-Apply ────────────────────────────────────
  apply        Auto-apply to jobs from DB (Selenium, dry-run by default)

── Tracking ──────────────────────────────────────
  log          Log any activity manually
  followups    Show contacts due for follow-up
  recent       Last 20 activities
  dash         Full dashboard
"""
import sys
from rich.console import Console
from rich.prompt import Prompt, Confirm

console = Console()


# ── Job scraping ───────────────────────────────────────────────────────────

def cmd_leads():
    from leads import run
    from rich.table import Table
    from rich import box

    console.print("\nFilter by category (leave blank = all companies):")
    console.print("  [dim]Product | Service | Startup | Product Engineering | Analytics | Fintech | Mid-size[/]")
    raw = Prompt.ask("Categories (comma-separated)", default="")
    cats = [c.strip() for c in raw.split(",") if c.strip()] or None

    rows = run(categories=cats)
    console.print(f"\n[green]Generated {len(rows)} lead search URLs.[/]")

    t = Table(box=box.SIMPLE, border_style="dim", show_header=True)
    t.add_column("Company",  style="cyan",  width=20)
    t.add_column("Category", style="dim",   width=18)
    t.add_column("Location", style="white", width=12)
    t.add_column("Role",     style="green", width=22)
    t.add_column("Careers",  style="blue")
    for r in rows[:20]:
        t.add_row(r["company"], r["category"], r["location"], r["role"], r["careers_url"])
    if len(rows) > 20:
        t.add_row(f"… +{len(rows)-20} more", "", "", "", "")
    console.print(t)
    console.print("[dim]Full list → data/leads.csv[/]")


def cmd_jobs():
    from jobs import run_all_scrapers
    from obscura_scraper import run_all as obscura_run_all

    console.print("\n[bold]Choose scraper:[/]")
    console.print("  [green]1.[/] Quick — jobspy  (Indeed API, ~30s, 30–90 jobs)")
    console.print("  [green]2.[/] Deep  — obscura  (JS-rendered sites + career pages, ~3 min)")
    console.print("  [green]3.[/] Both  — run everything")
    choice = Prompt.ask("Choice", choices=["1", "2", "3"], default="1")

    counts = {}
    if choice in ("1", "3"):
        counts.update(run_all_scrapers())
    if choice in ("2", "3"):
        counts.update(obscura_run_all())

    console.print("\n[green]Jobs collected:[/]")
    for source, n in counts.items():
        console.print(f"  {source:22s} → {n}")
    console.print("[dim]Run: python3 main.py jobs-list[/]")


def cmd_jobs_list():
    from dashboard import show_jobs
    unapplied = Confirm.ask("Show unapplied only?", default=True)
    show_jobs(unapplied_only=unapplied)


# ── Contact finding ────────────────────────────────────────────────────────

def cmd_contacts():
    from rich.table import Table
    from rich import box

    console.print("\n[bold]Contact finder[/]")
    console.print("  [green]1.[/] All companies (Hunter.io + team pages + CSV emails)")
    console.print("  [green]2.[/] Specific categories only")
    console.print("  [green]3.[/] CSV hiring emails only (instant, no API needed)")
    choice = Prompt.ask("Choice", choices=["1", "2", "3"], default="3")

    from contacts import run_all, load_csv_contacts
    if choice == "1":
        n = run_all()
    elif choice == "2":
        console.print("  [dim]Product | Service | Startup | Product Engineering | Analytics | Fintech[/]")
        raw = Prompt.ask("Categories (comma-separated)", default="Startup,Product,Fintech")
        cats = [c.strip() for c in raw.split(",") if c.strip()] or None
        n = run_all(categories=cats)
    else:
        contacts = load_csv_contacts()
        n = len(contacts)

    console.print(f"\n[green]Found {n} contacts.[/]  Run: python3 main.py contacts-list")


def cmd_contacts_list():
    from contacts import show_contacts
    company = Prompt.ask("Filter by company (blank = all)", default="")
    uncontacted = Confirm.ask("Show uncontacted only?", default=False)
    show_contacts(company=company or None, uncontacted_only=uncontacted)


# ── Email outreach ─────────────────────────────────────────────────────────

def cmd_email():
    from outreach import preview_email, send_to_contact
    from tracker import get_contacts

    console.print("\n[bold]Email outreach[/]")
    company = Prompt.ask("Company name")
    contacts = get_contacts(company=company)

    if not contacts:
        console.print(f"[yellow]No contacts for '{company}'. Run: python3 main.py contacts[/]")
        return

    from rich.table import Table
    from rich import box
    t = Table(box=box.SIMPLE)
    t.add_column("#"); t.add_column("Name"); t.add_column("Email"); t.add_column("Position")
    for i, c in enumerate(contacts, 1):
        t.add_row(str(i), c["name"] or "—", c["email"] or "—", c["position"] or "—")
    console.print(t)

    idx = int(Prompt.ask("Pick contact #")) - 1
    if idx < 0 or idx >= len(contacts):
        console.print("[red]Invalid choice[/]"); return

    contact = contacts[idx]
    tmpl = Prompt.ask("Template", choices=["referral", "hr"], default="referral")
    subject, body = preview_email(contact["name"], company, tmpl)

    console.print(f"\n[bold]Subject:[/] {subject}")
    console.print(f"[bold]To:[/] {contact['email']}")
    console.print("─" * 60)
    console.print(body)
    console.print("─" * 60)

    if not contact["email"]:
        console.print("[red]No email for this contact.[/]"); return

    dry = not Confirm.ask("\nSend this email now?", default=False)
    send_to_contact(contact, template=tmpl, dry_run=dry)


def cmd_email_batch():
    from outreach import batch_send

    console.print("\n[bold]Batch email outreach[/]")
    console.print("[yellow]This sends emails to ALL uncontacted contacts with known emails.[/]")

    tmpl    = Prompt.ask("Template", choices=["referral", "hr"], default="hr")
    company = Prompt.ask("Filter by company (blank = all)", default="")
    limit   = int(Prompt.ask("Max emails to send", default="10"))
    dry     = not Confirm.ask("Send for real? (No = dry run preview)", default=False)

    if not dry:
        console.print("[bold red]⚠ This will send real emails via Gmail SMTP![/]")
        if not Confirm.ask("Are you sure?", default=False):
            console.print("Aborted."); return

    batch_send(template=tmpl, dry_run=dry, company_filter=company or None, limit=limit)


# ── LinkedIn DMs ───────────────────────────────────────────────────────────

def cmd_msg():
    from messages import print_message
    name     = Prompt.ask("Contact's first name")
    company  = Prompt.ask("Company")
    msg_type = Prompt.ask("Type", choices=["referral", "followup", "cold"], default="referral")
    msg      = print_message(msg_type, name, company)
    if Confirm.ask("\nLog this DM as sent?", default=False):
        from tracker import log
        action = "Follow-up Sent" if msg_type == "followup" else "DM Sent"
        log(company=company, action=action, contact=name)


def cmd_followup():
    from dashboard import show_followups
    from messages import print_message
    from tracker import log

    show_followups()
    console.print()
    name = Prompt.ask("Contact name for follow-up (blank to skip)", default="")
    if not name:
        return
    company = Prompt.ask("Company")
    print_message("followup", name, company)
    if Confirm.ask("Log follow-up as sent?", default=True):
        log(company=company, action="Follow-up Sent", contact=name)


# ── Auto-apply ─────────────────────────────────────────────────────────────

def cmd_apply():
    from apply import batch_apply, apply_indeed, apply_linkedin

    console.print("\n[bold]Auto-Apply[/]")
    console.print("  [green]1.[/] Batch apply to jobs from DB  (Selenium, dry-run by default)")
    console.print("  [green]2.[/] Apply to a specific job URL")
    choice = Prompt.ask("Choice", choices=["1", "2"], default="1")

    if choice == "1":
        limit = int(Prompt.ask("Max jobs to attempt", default="5"))
        src   = Prompt.ask("Filter source (indeed/linkedin/blank=all)", default="")

        console.print("\n[bold yellow]⚠ DRY RUN by default — review output before confirming.[/]")
        dry = not Confirm.ask("Run for real (submit applications)?", default=False)
        if not dry:
            console.print("[bold red]⚠ This will actually submit job applications![/]")
            if not Confirm.ask("100% sure?", default=False):
                console.print("Aborted."); return

        batch_apply(source_filter=src or None, limit=limit, confirm=not dry)

    else:
        url = Prompt.ask("Job URL")
        src = "indeed" if "indeed" in url else ("linkedin" if "linkedin" in url else "")
        if not src:
            src = Prompt.ask("Source type", choices=["indeed", "linkedin"])

        dry = not Confirm.ask("Submit for real?", default=False)
        if src == "indeed":
            apply_indeed(url, confirm=not dry)
        else:
            apply_linkedin(url, confirm=not dry)


# ── Tracking ───────────────────────────────────────────────────────────────

def cmd_log():
    from tracker import log
    company = Prompt.ask("Company")
    contact = Prompt.ask("Contact name (optional)", default="")
    action  = Prompt.ask(
        "Action",
        choices=["DM Sent", "Follow-up Sent", "Reply Received", "Applied",
                 "Interview", "Rejected", "Offer", "Not Interested", "Email Sent"],
    )
    notes = Prompt.ask("Notes (optional)", default="")
    url   = Prompt.ask("URL (optional)", default="")
    log(company=company, action=action, contact=contact, notes=notes, url=url)


def cmd_dash():
    from dashboard import show_all
    show_all()


def cmd_recent():
    from dashboard import show_recent
    show_recent()


def cmd_followups():
    from dashboard import show_followups
    show_followups()


# ── Command registry ───────────────────────────────────────────────────────

COMMANDS = {
    # scraping
    "leads":         (cmd_leads,         "Generate LinkedIn people-search URLs → CSV"),
    "jobs":          (cmd_jobs,          "Scrape jobs (Indeed + obscura + career pages)"),
    "jobs-list":     (cmd_jobs_list,     "Browse scraped job listings"),
    # contacts
    "contacts":      (cmd_contacts,      "Find HR & employee emails"),
    "contacts-list": (cmd_contacts_list, "Show all found contacts"),
    # outreach
    "email":         (cmd_email,         "Preview / send email to a contact"),
    "email-batch":   (cmd_email_batch,   "Batch-send emails to all uncontacted contacts"),
    "msg":           (cmd_msg,           "Generate LinkedIn DM (copy-paste manually)"),
    "followup":      (cmd_followup,      "Generate follow-up DM for non-replies"),
    # apply
    "apply":         (cmd_apply,         "Auto-apply to jobs via Selenium (dry-run by default)"),
    # tracking
    "log":           (cmd_log,           "Log any activity manually"),
    "followups":     (cmd_followups,     "Show contacts due for follow-up"),
    "recent":        (cmd_recent,        "Last 20 activities"),
    "dash":          (cmd_dash,          "Full dashboard"),
}


def show_help():
    console.print("\n[bold cyan]HUNTER[/] — Automated Job Hunting Pipeline\n")
    sections = [
        ("Job Scraping",   ["leads", "jobs", "jobs-list"]),
        ("Contact Finding",["contacts", "contacts-list"]),
        ("Outreach",       ["email", "email-batch", "msg", "followup"]),
        ("Auto-Apply",     ["apply"]),
        ("Tracking",       ["log", "followups", "recent", "dash"]),
    ]
    for section, cmds in sections:
        console.print(f"  [bold dim]{section}[/]")
        for cmd in cmds:
            _, desc = COMMANDS[cmd]
            console.print(f"    [green]{cmd:<16}[/] {desc}")
        console.print()


def interactive_menu():
    console.print("\n[bold cyan]HUNTER[/] — What do you want to do?\n")
    items = list(COMMANDS.items())
    for i, (cmd, (_, desc)) in enumerate(items, 1):
        console.print(f"  [dim]{i:>2}.[/] [green]{cmd:<16}[/] {desc}")
    console.print("   [dim]0.[/]  exit\n")

    choice = Prompt.ask("Choose", default="1")
    if choice == "0":
        return
    try:
        idx = int(choice) - 1
        fn, _ = items[idx][1]
        fn()
    except (ValueError, IndexError):
        if choice in COMMANDS:
            COMMANDS[choice][0]()
        else:
            console.print("[red]Unknown choice.[/]")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        interactive_menu()
    elif sys.argv[1] in ("-h", "--help", "help"):
        show_help()
    elif sys.argv[1] in COMMANDS:
        COMMANDS[sys.argv[1]][0]()
    else:
        console.print(f"[red]Unknown command: {sys.argv[1]}[/]")
        show_help()
        sys.exit(1)