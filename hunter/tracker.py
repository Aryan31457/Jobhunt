import sqlite3
import os
from datetime import date, datetime, timedelta
from config import FOLLOWUP_AFTER_DAYS

DB_PATH = os.path.join(os.path.dirname(__file__), "data", "hunter.db")


def _conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    return sqlite3.connect(DB_PATH)


def init_db():
    with _conn() as con:
        con.executescript("""
            CREATE TABLE IF NOT EXISTS contacts (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                found_on     TEXT NOT NULL,
                company      TEXT NOT NULL,
                name         TEXT DEFAULT '',
                email        TEXT DEFAULT '',
                linkedin_url TEXT DEFAULT '',
                position     TEXT DEFAULT '',
                source       TEXT DEFAULT '',
                email_sent   INTEGER DEFAULT 0,
                dm_sent      INTEGER DEFAULT 0,
                replied      INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS activities (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                date      TEXT NOT NULL,
                company   TEXT NOT NULL,
                contact   TEXT DEFAULT '',
                action    TEXT NOT NULL,
                notes     TEXT DEFAULT '',
                url       TEXT DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS jobs (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                scraped_on  TEXT NOT NULL,
                company     TEXT NOT NULL,
                title       TEXT NOT NULL,
                location    TEXT DEFAULT '',
                url         TEXT DEFAULT '',
                source      TEXT DEFAULT '',
                applied     INTEGER DEFAULT 0
            );
        """)


def log(company: str, action: str, contact: str = "", notes: str = "", url: str = ""):
    init_db()
    with _conn() as con:
        con.execute(
            "INSERT INTO activities (date, company, contact, action, notes, url) VALUES (?,?,?,?,?,?)",
            (str(date.today()), company, contact, action, notes, url),
        )
    print(f"[logged] {action} → {company}")


def get_stats() -> dict:
    init_db()
    with _conn() as con:
        cur = con.cursor()
        cur.execute("SELECT action, COUNT(*) FROM activities GROUP BY action")
        by_action = dict(cur.fetchall())

        cur.execute("SELECT COUNT(DISTINCT company) FROM activities")
        companies = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM activities WHERE date = ?", (str(date.today()),))
        today = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM jobs")
        total_jobs = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM jobs WHERE applied = 1")
        applied_jobs = cur.fetchone()[0]

    return {
        "by_action": by_action,
        "companies_touched": companies,
        "today_actions": today,
        "jobs_scraped": total_jobs,
        "jobs_applied": applied_jobs,
    }


def get_followups() -> list[dict]:
    """Return contacts who haven't replied and are due for follow-up."""
    init_db()
    cutoff = str(date.today() - timedelta(days=FOLLOWUP_AFTER_DAYS))
    with _conn() as con:
        cur = con.cursor()
        # DMs sent but no "Reply Received" logged for same company+contact
        cur.execute("""
            SELECT a.company, a.contact, a.date, a.url
            FROM activities a
            WHERE a.action = 'DM Sent'
              AND a.date <= ?
              AND NOT EXISTS (
                SELECT 1 FROM activities b
                WHERE b.company = a.company
                  AND b.contact = a.contact
                  AND b.action IN ('Reply Received', 'Follow-up Sent', 'Not Interested')
              )
            ORDER BY a.date
        """, (cutoff,))
        rows = cur.fetchall()
    return [{"company": r[0], "contact": r[1], "dm_date": r[2], "url": r[3]} for r in rows]


def recent_activity(limit: int = 20) -> list[dict]:
    init_db()
    with _conn() as con:
        cur = con.cursor()
        cur.execute(
            "SELECT date, company, contact, action, notes FROM activities ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        rows = cur.fetchall()
    return [{"date": r[0], "company": r[1], "contact": r[2], "action": r[3], "notes": r[4]} for r in rows]


def save_job(company: str, title: str, location: str, url: str, source: str):
    init_db()
    with _conn() as con:
        # avoid duplicates
        cur = con.cursor()
        cur.execute("SELECT id FROM jobs WHERE url = ?", (url,))
        if cur.fetchone():
            return
        con.execute(
            "INSERT INTO jobs (scraped_on, company, title, location, url, source) VALUES (?,?,?,?,?,?)",
            (str(date.today()), company, title, location, url, source),
        )


def mark_applied(job_url: str):
    init_db()
    with _conn() as con:
        con.execute("UPDATE jobs SET applied = 1 WHERE url = ?", (job_url,))


def get_jobs(unapplied_only: bool = False) -> list[dict]:
    init_db()
    with _conn() as con:
        cur = con.cursor()
        query = "SELECT company, title, location, url, source, applied, scraped_on FROM jobs"
        if unapplied_only:
            query += " WHERE applied = 0"
        query += " ORDER BY id DESC"
        cur.execute(query)
        rows = cur.fetchall()
    keys = ["company", "title", "location", "url", "source", "applied", "scraped_on"]
    return [dict(zip(keys, r)) for r in rows]


# ── Contact helpers ────────────────────────────────────────────────────────

def save_contact(company: str, name: str = "", email: str = "",
                 linkedin_url: str = "", position: str = "", source: str = "") -> int:
    init_db()
    with _conn() as con:
        cur = con.cursor()
        cur.execute("SELECT id FROM contacts WHERE email = ? AND company = ?", (email, company))
        row = cur.fetchone()
        if row:
            return row[0]
        cur.execute(
            "INSERT INTO contacts (found_on, company, name, email, linkedin_url, position, source) VALUES (?,?,?,?,?,?,?)",
            (str(date.today()), company, name, email, linkedin_url, position, source),
        )
        return cur.lastrowid


def get_contacts(company: str | None = None, uncontacted_only: bool = False) -> list[dict]:
    init_db()
    with _conn() as con:
        cur = con.cursor()
        q = "SELECT id, company, name, email, linkedin_url, position, source, email_sent, dm_sent, replied FROM contacts"
        params = []
        clauses = []
        if company:
            clauses.append("company = ?")
            params.append(company)
        if uncontacted_only:
            clauses.append("email_sent = 0 AND dm_sent = 0")
        if clauses:
            q += " WHERE " + " AND ".join(clauses)
        q += " ORDER BY id DESC"
        cur.execute(q, params)
        rows = cur.fetchall()
    keys = ["id", "company", "name", "email", "linkedin_url", "position", "source", "email_sent", "dm_sent", "replied"]
    return [dict(zip(keys, r)) for r in rows]


def mark_email_sent(contact_id: int):
    init_db()
    with _conn() as con:
        con.execute("UPDATE contacts SET email_sent = 1 WHERE id = ?", (contact_id,))


def mark_dm_sent(contact_id: int):
    init_db()
    with _conn() as con:
        con.execute("UPDATE contacts SET dm_sent = 1 WHERE id = ?", (contact_id,))