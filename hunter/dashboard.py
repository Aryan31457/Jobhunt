"""Terminal dashboard for Hunter Master Suite (works with or without rich)."""
from datetime import date
from tracker import get_followups, get_jobs, get_stats, recent_activity

try:
    from rich import box
    from rich.columns import Columns
    from rich.console import Console
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text
    HAS_RICH = True
    console = Console()
except ImportError:
    HAS_RICH = False
    console = None


def show_overview():
    stats = get_stats()
    ba = stats["by_action"]
    if HAS_RICH:
        def _p(lbl, val, col):
            return Panel(Text(str(val), style=f"bold {col}", justify="center"), title=lbl, border_style=col, width=16)

        console.print(f"\n[bold white]HUNTER MASTER DASHBOARD[/]  [dim]{date.today()}[/]\n")
        panels = [
            _p("Jobs", stats["jobs_scraped"], "cyan"),
            _p("Applied", stats["jobs_applied"], "blue"),
            _p("Contacts", stats["total_contacts"], "green"),
            _p("Emails", stats["contacts_with_email"], "bright_green"),
            _p("Phones", stats["contacts_with_phone"], "magenta"),
            _p("Emails Sent", ba.get("Email Sent", 0), "yellow"),
            _p("LI Sent", ba.get("Connection Sent", 0) + ba.get("DM Sent", 0), "green"),
            _p("Replies", ba.get("Reply Received", 0), "cyan"),
        ]
        console.print(Columns(panels))
    else:
        print(f"\n=== HUNTER MASTER DASHBOARD ({date.today()}) ===")
        print(
            f"Jobs: {stats['jobs_scraped']} (Applied: {stats['jobs_applied']}) | "
            f"Contacts: {stats['total_contacts']} (Emails: {stats['contacts_with_email']}, Phones: {stats['contacts_with_phone']}) | "
            f"Emails Sent: {ba.get('Email Sent', 0)} | LinkedIn Sent: {ba.get('Connection Sent', 0) + ba.get('DM Sent', 0)}"
        )


def show_followups():
    rows = get_followups()
    if not rows:
        print("[followups] No pending follow-ups.")
        return
    if HAS_RICH:
        t = Table(title="Follow-ups Due", box=box.ROUNDED, border_style="yellow")
        t.add_column("Company", style="cyan")
        t.add_column("Contact", style="white")
        t.add_column("Date", style="dim")
        for r in rows:
            t.add_row(r["company"], r["contact"] or "-", r["dm_date"])
        console.print(t)
    else:
        for r in rows:
            print(f"  {r['company']} | {r['contact'] or '-'} | {r['dm_date']}")


def show_recent():
    rows = recent_activity(20)
    if not rows:
        print("[activity] No activity yet.")
        return
    if HAS_RICH:
        t = Table(title="Recent Activity", box=box.SIMPLE)
        t.add_column("Date", width=11)
        t.add_column("Company", style="cyan", width=18)
        t.add_column("Contact", width=16)
        t.add_column("Action", style="green")
        t.add_column("Notes")
        for r in rows:
            t.add_row(r["date"], r["company"], r["contact"] or "-", r["action"], r["notes"] or "")
        console.print(t)
    else:
        for r in rows:
            print(f"  [{r['date']}] {r['action']} -> {r['company']} ({r['contact'] or '-'}) {r['notes'] or ''}")


def show_jobs(unapplied_only: bool = True):
    rows = get_jobs(unapplied_only=unapplied_only)
    if not rows:
        print("[jobs] No jobs found. Run scraper first.")
        return
    if HAS_RICH:
        t = Table(title=f"Jobs ({'unapplied' if unapplied_only else 'all'})", box=box.ROUNDED, border_style="blue")
        t.add_column("#", width=4)
        t.add_column("Company", style="cyan", width=18)
        t.add_column("Title", width=28)
        t.add_column("Location", width=14)
        t.add_column("Source", width=12)
        t.add_column("Fit", width=6)
        t.add_column("URL", style="blue")
        for i, r in enumerate(rows[:40], 1):
            mark = "[green]✓[/]" if r["applied"] else ""
            t.add_row(f"{i}{mark}", r["company"], r["title"], r["location"], r["source"], f"{r.get('fitness_score',0)}%", r["url"])
        console.print(t)
    else:
        for i, r in enumerate(rows[:40], 1):
            print(f"[{i}] {r['company']} | {r['title']} | {r['source']} | {r.get('fitness_score',0)}% | {r['url']}")


def show_all():
    show_overview()
    print()
    show_followups()
    print()
    show_recent()
