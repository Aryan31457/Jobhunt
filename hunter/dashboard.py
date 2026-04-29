"""Rich terminal dashboard for the job hunting pipeline."""
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.columns import Columns
from rich.text import Text
from rich import box
from datetime import date
from tracker import get_stats, get_followups, recent_activity, get_jobs

console = Console()


def _stat_panel(label: str, value, color: str = "cyan") -> Panel:
    return Panel(
        Text(str(value), style=f"bold {color}", justify="center"),
        title=label,
        border_style=color,
        width=18,
    )


def show_overview():
    stats = get_stats()
    ba = stats["by_action"]

    console.print(f"\n[bold white]HUNTER DASHBOARD[/]  [dim]{date.today()}[/]\n")

    panels = [
        _stat_panel("DMs Sent",        ba.get("DM Sent", 0),         "green"),
        _stat_panel("Follow-ups",       ba.get("Follow-up Sent", 0),  "yellow"),
        _stat_panel("Replies",          ba.get("Reply Received", 0),  "cyan"),
        _stat_panel("Applied",          ba.get("Applied", 0),         "blue"),
        _stat_panel("Interviews",       ba.get("Interview", 0),       "magenta"),
        _stat_panel("Companies",        stats["companies_touched"],    "white"),
        _stat_panel("Today",            stats["today_actions"],        "bright_green"),
        _stat_panel("Jobs Scraped",     stats["jobs_scraped"],         "dim cyan"),
    ]
    console.print(Columns(panels))


def show_followups():
    rows = get_followups()
    if not rows:
        console.print("[green]No pending follow-ups.[/]")
        return

    table = Table(title="Follow-ups Due", box=box.ROUNDED, border_style="yellow")
    table.add_column("Company",  style="cyan")
    table.add_column("Contact",  style="white")
    table.add_column("DM Date",  style="dim")
    for r in rows:
        table.add_row(r["company"], r["contact"] or "—", r["dm_date"])
    console.print(table)


def show_recent():
    rows = recent_activity(20)
    if not rows:
        console.print("[dim]No activity yet.[/]")
        return

    table = Table(title="Recent Activity", box=box.SIMPLE, border_style="dim")
    table.add_column("Date",    style="dim",   width=11)
    table.add_column("Company", style="cyan",  width=18)
    table.add_column("Contact", style="white", width=15)
    table.add_column("Action",  style="green")
    table.add_column("Notes",   style="dim")
    for r in rows:
        table.add_row(r["date"], r["company"], r["contact"] or "—", r["action"], r["notes"] or "")
    console.print(table)


def show_jobs(unapplied_only: bool = True):
    rows = get_jobs(unapplied_only=unapplied_only)
    if not rows:
        console.print("[dim]No jobs found. Run the scraper first.[/]")
        return

    table = Table(
        title=f"Jobs ({'unapplied' if unapplied_only else 'all'})",
        box=box.ROUNDED, border_style="blue",
    )
    table.add_column("#",        width=4)
    table.add_column("Company",  style="cyan",  width=18)
    table.add_column("Title",    style="white", width=28)
    table.add_column("Location", style="dim",   width=14)
    table.add_column("Source",   style="dim",   width=12)
    table.add_column("URL",      style="blue",  no_wrap=False)

    for i, r in enumerate(rows[:40], 1):
        applied_mark = "[green]✓[/]" if r["applied"] else ""
        table.add_row(
            f"{i}{applied_mark}",
            r["company"], r["title"], r["location"],
            r["source"], r["url"],
        )
    console.print(table)


def show_all():
    show_overview()
    console.print()
    show_followups()
    console.print()
    show_recent()