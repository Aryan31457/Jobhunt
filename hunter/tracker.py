"""SQLite tracker + CSV synchronization for jobs, contacts, leads, and activities."""
import csv
import json
import os
import re
import sqlite3
import time
from datetime import date, datetime, timedelta

from config import FOLLOWUP_AFTER_DAYS
from config_loader import (
    CONTACTS_CSV_PATH,
    CONTACTS_JSON_PATH,
    DB_PATH as _DB_PATH_OBJ,
    TRACKER_PATH,
)

DB_PATH = str(_DB_PATH_OBJ)

JOB_TRACKER_HEADERS = [
    "Date Found",
    "Company",
    "Role",
    "Job ID",
    "Platform",
    "Location",
    "Posted Date",
    "Job URL",
    "Fitness Score",
    "Resume Generated",
    "Cover Letter",
    "Status",
    "Date Applied",
    "Response Date",
    "Outcome",
    "Interview Stage",
    "Notes",
]

CONTACTS_CSV_HEADERS = [
    "Date Extracted",
    "Company",
    "Company Domain",
    "Job Role",
    "Job URL",
    "Contact Name",
    "Contact Category",
    "Contact Title",
    "Email",
    "Email Source",
    "Phone",
    "Phone Source",
    "LinkedIn URL",
    "Connection Degree",
    "Outreach Status",
    "Last Action Date",
    "Message Used",
    "Notes",
]


def _conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    return sqlite3.connect(DB_PATH)


def _ensure_columns(con: sqlite3.Connection, table: str, cols: dict[str, str]):
    existing = {row[1] for row in con.execute(f"PRAGMA table_info({table})").fetchall()}
    for col, col_def in cols.items():
        if col not in existing:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")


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
            CREATE TABLE IF NOT EXISTS leads (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                created_on  TEXT NOT NULL,
                company     TEXT NOT NULL,
                category    TEXT DEFAULT '',
                location    TEXT DEFAULT '',
                role        TEXT DEFAULT '',
                search_url  TEXT DEFAULT '',
                careers_url TEXT DEFAULT '',
                email       TEXT DEFAULT '',
                status      TEXT DEFAULT 'not contacted'
            );
        """)
        _ensure_columns(con, "jobs", {
            "job_id": "TEXT DEFAULT ''",
            "fitness_score": "INTEGER DEFAULT 0",
            "posted_date": "TEXT DEFAULT ''",
            "tags": "TEXT DEFAULT ''",
            "status": "TEXT DEFAULT 'Ready to Apply'",
            "date_applied": "TEXT DEFAULT ''",
            "outcome": "TEXT DEFAULT ''",
            "notes": "TEXT DEFAULT ''",
            "description": "TEXT DEFAULT ''",
            "tailored_resume_path": "TEXT DEFAULT ''",
        })
        _ensure_columns(con, "contacts", {
            "phone": "TEXT DEFAULT ''",
            "phone_source": "TEXT DEFAULT ''",
            "email_source": "TEXT DEFAULT ''",
            "category": "TEXT DEFAULT 'Employee'",
            "company_domain": "TEXT DEFAULT ''",
            "job_role": "TEXT DEFAULT ''",
            "job_url": "TEXT DEFAULT ''",
            "connection_degree": "TEXT DEFAULT ''",
            "outreach_status": "TEXT DEFAULT 'Extracted'",
            "last_action_date": "TEXT DEFAULT ''",
            "message_used": "TEXT DEFAULT ''",
            "notes": "TEXT DEFAULT ''",
        })


def log(company: str, action: str, contact: str = "", notes: str = "", url: str = ""):
    init_db()
    with _conn() as con:
        con.execute(
            "INSERT INTO activities (date, company, contact, action, notes, url) VALUES (?,?,?,?,?,?)",
            (str(date.today()), company, contact, action, notes, url),
        )
    print(f"[logged] {action} -> {company}")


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

        cur.execute("SELECT COUNT(*) FROM jobs WHERE applied = 1 OR status = 'Applied'")
        applied_jobs = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM contacts")
        total_contacts = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM contacts WHERE TRIM(COALESCE(email,'')) != ''")
        contacts_with_email = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM contacts WHERE TRIM(COALESCE(phone,'')) != ''")
        contacts_with_phone = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM contacts WHERE TRIM(COALESCE(linkedin_url,'')) != ''")
        contacts_with_li = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM leads")
        total_leads = cur.fetchone()[0]

    return {
        "by_action": by_action,
        "companies_touched": companies,
        "today_actions": today,
        "jobs_scraped": total_jobs,
        "jobs_applied": applied_jobs,
        "total_contacts": total_contacts,
        "contacts_with_email": contacts_with_email,
        "contacts_with_phone": contacts_with_phone,
        "contacts_with_linkedin": contacts_with_li,
        "total_leads": total_leads,
    }


def get_followups() -> list[dict]:
    """Return contacts who haven't replied and are due for follow-up."""
    init_db()
    cutoff = str(date.today() - timedelta(days=FOLLOWUP_AFTER_DAYS))
    with _conn() as con:
        cur = con.cursor()
        cur.execute("""
            SELECT a.company, a.contact, a.date, a.url
            FROM activities a
            WHERE a.action IN ('DM Sent', 'Email Sent', 'Connection Sent')
              AND a.date <= ?
              AND NOT EXISTS (
                SELECT 1 FROM activities b
                WHERE b.company = a.company
                  AND b.contact = a.contact
                  AND b.action IN ('Reply Received', 'Follow-up Sent', 'Not Interested', 'Interview', 'Offer')
              )
            ORDER BY a.date
        """, (cutoff,))
        rows = cur.fetchall()
    return [{"company": r[0], "contact": r[1], "dm_date": r[2], "url": r[3]} for r in rows]


def recent_activity(limit: int = 25) -> list[dict]:
    init_db()
    with _conn() as con:
        cur = con.cursor()
        cur.execute(
            "SELECT date, company, contact, action, notes, url FROM activities ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        rows = cur.fetchall()
    return [
        {"date": r[0], "company": r[1], "contact": r[2], "action": r[3], "notes": r[4], "url": r[5]}
        for r in rows
    ]


def _sync_jobs_to_csv():
    """Keep job_tracker.csv synchronized with the jobs table in hunter.db."""
    rows = get_jobs(unapplied_only=False)
    existing_map = {}
    if TRACKER_PATH.exists():
        try:
            with open(TRACKER_PATH, "r", encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    u = (r.get("Job URL") or r.get("URL") or "").strip()
                    if u:
                        existing_map[u] = r
        except Exception:
            pass

    out_rows = []
    seen_urls = set()
    for j in rows:
        url = (j.get("url") or "").strip()
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        prev = existing_map.get(url, {})
        fit_val = j.get("fitness_score") or 0
        fit_str = f"{fit_val}% Fit" if fit_val else prev.get("Fitness Score", "")
        status = j.get("status") or ("Applied" if j.get("applied") else "Ready to Apply")
        out_rows.append({
            "Date Found": j.get("scraped_on") or prev.get("Date Found", str(date.today())),
            "Company": j.get("company") or prev.get("Company", ""),
            "Role": j.get("title") or prev.get("Role", ""),
            "Job ID": j.get("job_id") or prev.get("Job ID", ""),
            "Platform": j.get("source") or prev.get("Platform", ""),
            "Location": j.get("location") or prev.get("Location", ""),
            "Posted Date": j.get("posted_date") or prev.get("Posted Date", ""),
            "Job URL": url,
            "Fitness Score": fit_str,
            "Resume Generated": prev.get("Resume Generated", ""),
            "Cover Letter": prev.get("Cover Letter", ""),
            "Status": status,
            "Date Applied": j.get("date_applied") or prev.get("Date Applied", ""),
            "Response Date": prev.get("Response Date", ""),
            "Outcome": j.get("outcome") or prev.get("Outcome", ""),
            "Interview Stage": prev.get("Interview Stage", ""),
            "Notes": j.get("notes") or prev.get("Notes", ""),
        })

    with open(TRACKER_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=JOB_TRACKER_HEADERS)
        writer.writeheader()
        writer.writerows(out_rows)


def save_job(
    company: str,
    title: str,
    location: str,
    url: str,
    source: str,
    fitness_score: int = 0,
    posted_date: str = "",
    tags: str = "",
    job_id: str = "",
    status: str = "Ready to Apply",
    notes: str = "",
    description: str = "",
    tailored_resume_path: str = "",
    sync_csv: bool = True,
) -> int:
    init_db()
    clean_url = (url or "").strip()
    if not clean_url:
        return 0
    with _conn() as con:
        cur = con.cursor()
        cur.execute("SELECT id, company, fitness_score, description, tailored_resume_path FROM jobs WHERE url = ?", (clean_url,))
        existing = cur.fetchone()
        if existing:
            jid, old_co, old_fit, old_desc, old_res = existing
            if (not old_co or old_co.lower() in ("company", "employer")) and company:
                con.execute("UPDATE jobs SET company = ? WHERE id = ?", (company, jid))
            if fitness_score and not old_fit:
                con.execute("UPDATE jobs SET fitness_score = ? WHERE id = ?", (fitness_score, jid))
            if description and not (old_desc or "").strip():
                con.execute("UPDATE jobs SET description = ? WHERE id = ?", (description, jid))
            if tailored_resume_path and not (old_res or "").strip():
                con.execute("UPDATE jobs SET tailored_resume_path = ? WHERE id = ?", (tailored_resume_path, jid))
            if sync_csv:
                _sync_jobs_to_csv()
            return jid

        if not job_id:
            code = re.sub(r"[^A-Z]", "", (source or "JOB").upper())[:3] or "JOB"
            job_id = f"{code}-{int(time.time())}-{abs(hash(clean_url)) % 1000}"

        cur.execute(
            """
            INSERT INTO jobs (
                scraped_on, company, title, location, url, source, applied,
                job_id, fitness_score, posted_date, tags, status, notes, description, tailored_resume_path
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                str(date.today()), company, title, location, clean_url, source, 0,
                job_id, int(fitness_score or 0), posted_date, tags, status,
                notes or (f"Tags: {tags}" if tags else ""), description or "", tailored_resume_path or "",
            ),
        )
        new_id = cur.lastrowid

    if sync_csv:
        _sync_jobs_to_csv()
    return new_id


def update_job_status(job_identifier: str, status: str = "Applied", outcome: str = "Pending"):
    init_db()
    norm = str(job_identifier or "").strip().rstrip("/")
    applied_flag = 1 if status == "Applied" else 0
    date_app = str(date.today()) if status == "Applied" else ""
    with _conn() as con:
        if status == "Applied":
            con.execute(
                """
                UPDATE jobs SET applied = 1, status = ?, date_applied = ?, outcome = ?
                WHERE rtrim(url, '/') = ? OR job_id = ? OR url LIKE ?
                """,
                (status, date_app, outcome, norm, norm, f"%{norm}%"),
            )
        else:
            con.execute(
                """
                UPDATE jobs SET status = ?, outcome = ?
                WHERE rtrim(url, '/') = ? OR job_id = ? OR url LIKE ?
                """,
                (status, outcome, norm, norm, f"%{norm}%"),
            )
    _sync_jobs_to_csv()


def mark_applied(job_url: str):
    update_job_status(job_url, status="Applied", outcome="Pending")


def update_job_company(job_url: str, company_name: str):
    init_db()
    with _conn() as con:
        con.execute("UPDATE jobs SET company = ? WHERE url = ?", (company_name, job_url))
    _sync_jobs_to_csv()


def update_job_tailored_resume(job_identifier: str, resume_path: str):
    """Store the tailored resume path generated for a specific job."""
    init_db()
    norm = str(job_identifier or "").strip().rstrip("/")
    with _conn() as con:
        con.execute(
            "UPDATE jobs SET tailored_resume_path = ? WHERE rtrim(url, '/') = ? OR job_id = ? OR CAST(id AS TEXT) = ?",
            (resume_path, norm, norm, norm),
        )
    _sync_jobs_to_csv()


def update_job_description(job_identifier: str, description: str):
    """Store full job description text for a scraped job."""
    init_db()
    norm = str(job_identifier or "").strip().rstrip("/")
    clean_desc = (description or "").strip()
    if not clean_desc:
        return
    with _conn() as con:
        con.execute(
            "UPDATE jobs SET description = ? WHERE rtrim(url, '/') = ? OR job_id = ? OR CAST(id AS TEXT) = ?",
            (clean_desc, norm, norm, norm),
        )


def delete_old_jobs(older_than_days: int = 7, include_all_tables: bool = False) -> dict:
    """Remove jobs (and optionally stale contacts/activities/leads) older than N days."""
    init_db()
    cutoff = str(date.today() - timedelta(days=max(0, int(older_than_days))))
    deleted = {"jobs": 0, "contacts": 0, "activities": 0, "leads": 0}
    with _conn() as con:
        cur = con.execute("DELETE FROM jobs WHERE scraped_on < ?", (cutoff,))
        deleted["jobs"] = cur.rowcount
        if include_all_tables:
            deleted["contacts"] = con.execute("DELETE FROM contacts WHERE found_on < ?", (cutoff,)).rowcount
            deleted["activities"] = con.execute("DELETE FROM activities WHERE date < ?", (cutoff,)).rowcount
            deleted["leads"] = con.execute("DELETE FROM leads WHERE created_on < ?", (cutoff,)).rowcount
    _sync_jobs_to_csv()
    if include_all_tables:
        _sync_contacts_exports()
    return deleted


def get_jobs(unapplied_only: bool = False) -> list[dict]:
    init_db()
    with _conn() as con:
        cur = con.cursor()
        query = (
            "SELECT id, company, title, location, url, source, applied, scraped_on, "
            "job_id, fitness_score, posted_date, tags, status, date_applied, outcome, notes, "
            "description, tailored_resume_path "
            "FROM jobs"
        )
        if unapplied_only:
            query += " WHERE applied = 0 AND COALESCE(status, 'Ready to Apply') != 'Applied'"
        query += " ORDER BY id DESC"
        cur.execute(query)
        rows = cur.fetchall()
    keys = [
        "id", "company", "title", "location", "url", "source", "applied", "scraped_on",
        "job_id", "fitness_score", "posted_date", "tags", "status", "date_applied", "outcome", "notes",
        "description", "tailored_resume_path",
    ]
    return [dict(zip(keys, r)) for r in rows]


# ── Contact helpers ────────────────────────────────────────────────────────

def _sync_contacts_exports():
    rows = get_contacts()
    export_rows = []
    for c in rows:
        export_rows.append({
            "Date Extracted": c.get("found_on", ""),
            "Company": c.get("company", ""),
            "Company Domain": c.get("company_domain", ""),
            "Job Role": c.get("job_role", ""),
            "Job URL": c.get("job_url", ""),
            "Contact Name": c.get("name", ""),
            "Contact Category": c.get("category", ""),
            "Contact Title": c.get("position", ""),
            "Email": c.get("email", ""),
            "Email Source": c.get("email_source", ""),
            "Phone": c.get("phone", ""),
            "Phone Source": c.get("phone_source", ""),
            "LinkedIn URL": c.get("linkedin_url", ""),
            "Connection Degree": c.get("connection_degree", ""),
            "Outreach Status": c.get("outreach_status", "Extracted"),
            "Last Action Date": c.get("last_action_date", ""),
            "Message Used": c.get("message_used", ""),
            "Notes": c.get("notes", ""),
        })

    with open(CONTACTS_CSV_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CONTACTS_CSV_HEADERS)
        writer.writeheader()
        writer.writerows(export_rows)

    CONTACTS_JSON_PATH.write_text(json.dumps(export_rows, indent=2), encoding="utf-8")


def save_contact(
    company: str,
    name: str = "",
    email: str = "",
    linkedin_url: str = "",
    position: str = "",
    source: str = "",
    phone: str = "",
    phone_source: str = "",
    email_source: str = "",
    category: str = "Employee",
    company_domain: str = "",
    job_role: str = "",
    job_url: str = "",
    connection_degree: str = "",
    outreach_status: str = "Extracted",
    notes: str = "",
    sync_exports: bool = True,
) -> int:
    init_db()
    clean_li = (linkedin_url or "").strip().rstrip("/")
    clean_email = (email or "").strip().lower()
    clean_phone = (phone or "").strip()
    clean_name = (name or "").strip()

    with _conn() as con:
        cur = con.cursor()
        row = None
        if clean_li:
            cur.execute(
                "SELECT id FROM contacts WHERE lower(company) = lower(?) AND rtrim(lower(linkedin_url), '/') = lower(?)",
                (company, clean_li),
            )
            row = cur.fetchone()
        if not row and clean_email:
            cur.execute(
                "SELECT id FROM contacts WHERE lower(company) = lower(?) AND lower(email) = ?",
                (company, clean_email),
            )
            row = cur.fetchone()
        if not row and clean_phone and not clean_email and not clean_li:
            cur.execute(
                "SELECT id FROM contacts WHERE lower(company) = lower(?) AND phone = ?",
                (company, clean_phone),
            )
            row = cur.fetchone()

        if row:
            cid = row[0]
            updates = {}
            cur.execute(
                "SELECT name, email, email_source, phone, phone_source, linkedin_url, position, category, company_domain, job_role, job_url, connection_degree, notes FROM contacts WHERE id = ?",
                (cid,),
            )
            old = cur.fetchone()
            fields = [
                ("name", clean_name, old[0]),
                ("email", clean_email, old[1]),
                ("email_source", email_source or source, old[2]),
                ("phone", clean_phone, old[3]),
                ("phone_source", phone_source or source, old[4]),
                ("linkedin_url", linkedin_url.strip(), old[5]),
                ("position", position, old[6]),
                ("category", category, old[7]),
                ("company_domain", company_domain, old[8]),
                ("job_role", job_role, old[9]),
                ("job_url", job_url, old[10]),
                ("connection_degree", connection_degree, old[11]),
                ("notes", notes, old[12]),
            ]
            for fname, new_val, old_val in fields:
                if new_val and not (old_val or "").strip():
                    updates[fname] = new_val
            if updates:
                set_clause = ", ".join(f"{k} = ?" for k in updates)
                con.execute(f"UPDATE contacts SET {set_clause} WHERE id = ?", list(updates.values()) + [cid])
            if sync_exports:
                _sync_contacts_exports()
            return cid

        cur.execute(
            """
            INSERT INTO contacts (
                found_on, company, name, email, linkedin_url, position, source,
                phone, phone_source, email_source, category, company_domain,
                job_role, job_url, connection_degree, outreach_status, notes
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                str(date.today()), company, clean_name, clean_email, linkedin_url.strip(), position, source,
                clean_phone, phone_source, email_source or source, category, company_domain,
                job_role, job_url, connection_degree, outreach_status, notes,
            ),
        )
        new_id = cur.lastrowid

    if sync_exports:
        _sync_contacts_exports()
    return new_id


def update_contact_outreach(
    contact_id: int,
    outreach_status: str,
    message_used: str = "",
    connection_degree: str = "",
    dm_sent: bool = False,
    email_sent: bool = False,
):
    init_db()
    with _conn() as con:
        con.execute(
            """
            UPDATE contacts
            SET outreach_status = ?,
                last_action_date = ?,
                message_used = CASE WHEN ? != '' THEN ? ELSE message_used END,
                connection_degree = CASE WHEN ? != '' THEN ? ELSE connection_degree END,
                dm_sent = CASE WHEN ? = 1 THEN 1 ELSE dm_sent END,
                email_sent = CASE WHEN ? = 1 THEN 1 ELSE email_sent END
            WHERE id = ?
            """,
            (
                outreach_status,
                str(date.today()),
                message_used, message_used,
                connection_degree, connection_degree,
                1 if dm_sent else 0,
                1 if email_sent else 0,
                contact_id,
            ),
        )
    _sync_contacts_exports()


def get_contacts(company: str | None = None, uncontacted_only: bool = False) -> list[dict]:
    init_db()
    with _conn() as con:
        cur = con.cursor()
        q = (
            "SELECT id, found_on, company, name, email, linkedin_url, position, source, "
            "email_sent, dm_sent, replied, phone, phone_source, email_source, category, "
            "company_domain, job_role, job_url, connection_degree, outreach_status, "
            "last_action_date, message_used, notes "
            "FROM contacts"
        )
        params = []
        clauses = []
        if company:
            clauses.append("lower(company) LIKE lower(?)")
            params.append(f"%{company}%")
        if uncontacted_only:
            clauses.append("email_sent = 0 AND dm_sent = 0")
        if clauses:
            q += " WHERE " + " AND ".join(clauses)
        q += " ORDER BY id DESC"
        cur.execute(q, params)
        rows = cur.fetchall()
    keys = [
        "id", "found_on", "company", "name", "email", "linkedin_url", "position", "source",
        "email_sent", "dm_sent", "replied", "phone", "phone_source", "email_source", "category",
        "company_domain", "job_role", "job_url", "connection_degree", "outreach_status",
        "last_action_date", "message_used", "notes",
    ]
    return [dict(zip(keys, r)) for r in rows]


def mark_email_sent(contact_id: int, message_used: str = ""):
    update_contact_outreach(contact_id, outreach_status="Email Sent", message_used=message_used, email_sent=True)


def get_outreach_persons() -> list[dict]:
    """Return contacts who have been targeted for outreach (email or LinkedIn)."""
    return [
        c for c in get_contacts()
        if c.get("email_sent") or c.get("dm_sent") or (c.get("outreach_status") or "Extracted") != "Extracted"
    ]


def get_emails_sent(limit: int = 100) -> list[dict]:
    """Return logged email outreach actions from activities joined with contact info."""
    init_db()
    with _conn() as con:
        rows = con.execute(
            "SELECT id, date, company, contact, action, notes, url FROM activities "
            "WHERE action = 'Email Sent' ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [
        {"id": r[0], "date": r[1], "company": r[2], "contact": r[3], "action": r[4], "notes": r[5], "email": r[6]}
        for r in rows
    ]


def mark_dm_sent(contact_id: int):
    update_contact_outreach(contact_id, outreach_status="DM Sent", dm_sent=True)


def save_lead(
    company: str,
    category: str,
    location: str,
    role: str,
    search_url: str,
    careers_url: str = "",
    email: str = "",
    status: str = "not contacted",
):
    init_db()
    with _conn() as con:
        cur = con.cursor()
        cur.execute("SELECT id FROM leads WHERE search_url = ?", (search_url,))
        if cur.fetchone():
            return
        con.execute(
            """
            INSERT INTO leads (created_on, company, category, location, role, search_url, careers_url, email, status)
            VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (str(date.today()), company, category, location, role, search_url, careers_url, email, status),
        )


def get_leads() -> list[dict]:
    init_db()
    with _conn() as con:
        rows = con.execute(
            "SELECT id, created_on, company, category, location, role, search_url, careers_url, email, status FROM leads ORDER BY id DESC"
        ).fetchall()
    keys = ["id", "created_on", "company", "category", "location", "role", "search_url", "careers_url", "email", "status"]
    return [dict(zip(keys, r)) for r in rows]
