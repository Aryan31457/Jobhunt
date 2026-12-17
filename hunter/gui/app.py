"""
HUNTER — Job Hunting GUI
Run: streamlit run gui/app.py
"""
import sys, os, io, contextlib
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import streamlit as st
import pandas as pd
from datetime import date

st.set_page_config(
    page_title="Hunter — Job Hunt",
    page_icon="🎯",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── init DB ────────────────────────────────────────────────────────────────
from tracker import (
    init_db, get_stats, get_jobs, get_contacts, recent_activity,
    get_followups, mark_applied, log, save_contact,
)
init_db()

# ── sidebar nav ───────────────────────────────────────────────────────────
PAGES = {
    "📊 Dashboard":  "dashboard",
    "💼 Jobs":       "jobs",
    "👥 Contacts":   "contacts",
    "📧 Outreach":   "outreach",
    "🤖 Auto-Apply": "apply",
    "💬 DM Generator": "messages",
    "⚙️ Settings":   "settings",
}

st.sidebar.markdown("## 🎯 Hunter")
st.sidebar.markdown("*Automated Job Pipeline*")
st.sidebar.markdown("---")
page = st.sidebar.radio("Navigate", list(PAGES.keys()), label_visibility="collapsed")
st.sidebar.markdown("---")

# API key status indicators
from config import HUNTER_API_KEY, APOLLO_API_KEY, GMAIL_APP_PASSWORD
st.sidebar.markdown("**API Status**")
st.sidebar.markdown(f"{'🟢' if HUNTER_API_KEY else '🔴'} Hunter.io")
st.sidebar.markdown(f"{'🟢' if APOLLO_API_KEY else '🔴'} Apollo.io")
st.sidebar.markdown(f"{'🟢' if GMAIL_APP_PASSWORD else '🔴'} Gmail SMTP")
st.sidebar.markdown(f"🟢 SQLite DB")


def capture(fn, *args, **kwargs):
    """Run fn and return (result, printed_output)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        result = fn(*args, **kwargs)
    return result, buf.getvalue()


# ══════════════════════════════════════════════════════════════════════════
# 📊 DASHBOARD
# ══════════════════════════════════════════════════════════════════════════
if PAGES[page] == "dashboard":
    st.title("📊 Dashboard")
    st.caption(f"Today: {date.today()}")

    stats = get_stats()
    ba    = stats.get("by_action", {})

    # stat cards
    cols = st.columns(8)
    cards = [
        ("DMs Sent",      ba.get("DM Sent", 0),        "🟢"),
        ("Follow-ups",    ba.get("Follow-up Sent", 0),  "🟡"),
        ("Replies",       ba.get("Reply Received", 0),  "🔵"),
        ("Emails Sent",   ba.get("Email Sent", 0),      "📧"),
        ("Applied",       ba.get("Applied", 0),         "📋"),
        ("Interviews",    ba.get("Interview", 0),       "🎤"),
        ("Companies",     stats.get("companies_touched", 0), "🏢"),
        ("Jobs Scraped",  stats.get("jobs_scraped", 0), "💼"),
    ]
    for col, (label, val, icon) in zip(cols, cards):
        col.metric(f"{icon} {label}", val)

    st.markdown("---")
    col1, col2 = st.columns([1, 1])

    # follow-ups due
    with col1:
        st.subheader("⏰ Follow-ups Due")
        followups = get_followups()
        if followups:
            df = pd.DataFrame(followups)
            st.dataframe(df[["company", "contact", "dm_date"]], use_container_width=True, hide_index=True)
        else:
            st.success("No pending follow-ups!")

    # recent activity
    with col2:
        st.subheader("🕐 Recent Activity")
        activity = recent_activity(15)
        if activity:
            df = pd.DataFrame(activity)
            st.dataframe(df[["date", "company", "contact", "action", "notes"]],
                         use_container_width=True, hide_index=True)
        else:
            st.info("No activity logged yet.")

    # jobs chart
    st.markdown("---")
    st.subheader("📈 Action Breakdown")
    if ba:
        chart_df = pd.DataFrame({"Action": list(ba.keys()), "Count": list(ba.values())})
        st.bar_chart(chart_df.set_index("Action"))


# ══════════════════════════════════════════════════════════════════════════
# 💼 JOBS
# ══════════════════════════════════════════════════════════════════════════
elif PAGES[page] == "jobs":
    st.title("💼 Jobs")

    tab1, tab2, tab3 = st.tabs(["🔍 Scrape", "📋 Browse Listings", "🔗 Search Links"])

    # ── Scrape tab
    with tab1:
        st.subheader("Scrape Fresh Job Listings")
        col1, col2 = st.columns(2)
        with col1:
            scraper = st.radio("Scraper",
                ["⚡ 7-Portal Playwright Scraper (Naukri, LinkedIn, Indeed, Instahyre, Cutshort, Foundit, Wellfound)",
                 "🌐 Deep — Playwright Career Pages & Indeed India",
                 "🚀 Both — run everything"])
        with col2:
            st.info("""
**7-Portal Scraper** — scrapes real openings with fitness scores and filters.\n
**Deep** — uses Playwright for JS-rendered sites + company career pages.
            """)

        if st.button("▶ Run Scraper", type="primary"):
            from jobs import run_all_scrapers
            from obscura_scraper import run_all as obscura_all

            with st.spinner("Scraping…"):
                counts = {}
                log_lines = []
                if "7-Portal" in scraper or "Both" in scraper:
                    res, out = capture(run_all_scrapers)
                    counts.update(res)
                    log_lines.append(out)
                if "Deep" in scraper or "Both" in scraper:
                    res, out = capture(obscura_all)
                    counts.update(res)
                    log_lines.append(out)

            st.success("Done!")
            result_cols = st.columns(len(counts))
            for col, (src, n) in zip(result_cols, counts.items()):
                col.metric(src, n)
            with st.expander("Scraper log"):
                st.text("\n".join(log_lines))

    # ── Browse Listings tab
    with tab2:
        st.subheader("Browse Scraped Jobs")
        jobs = get_jobs(unapplied_only=False)

        if not jobs:
            st.info("No jobs yet — run the scraper first.")
        else:
            df = pd.DataFrame(jobs)

            # filters
            fc1, fc2, fc3, fc4 = st.columns(4)
            with fc1:
                show_unapplied = st.checkbox("Unapplied only", value=True)
            with fc2:
                sources = ["All"] + sorted(df["source"].unique().tolist())
                src_filter = st.selectbox("Source", sources)
            with fc3:
                title_search = st.text_input("Search title", placeholder="python, backend…")
            with fc4:
                company_search = st.text_input("Search company")

            filtered = df.copy()
            if show_unapplied:
                filtered = filtered[filtered["applied"] == 0]
            if src_filter != "All":
                filtered = filtered[filtered["source"] == src_filter]
            if title_search:
                filtered = filtered[filtered["title"].str.contains(title_search, case=False, na=False)]
            if company_search:
                filtered = filtered[filtered["company"].str.contains(company_search, case=False, na=False)]

            st.caption(f"Showing {len(filtered)} of {len(df)} jobs")

            # display with clickable links
            display_df = filtered[["company", "title", "location", "source", "url", "applied"]].copy()
            display_df["applied"] = display_df["applied"].map({0: "No", 1: "✅ Yes"})
            st.dataframe(
                display_df,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "url": st.column_config.LinkColumn("Apply Link", display_text="Open ↗"),
                    "applied": st.column_config.TextColumn("Applied?"),
                }
            )

            # mark applied
            st.markdown("---")
            st.markdown("**Mark a job as applied:**")
            a1, a2 = st.columns([3, 1])
            with a1:
                apply_url = st.text_input("Paste job URL", key="mark_applied_url")
            with a2:
                st.write("")
                st.write("")
                if st.button("✅ Mark Applied") and apply_url:
                    mark_applied(apply_url)
                    log("(from URL)", "Applied", "", "", apply_url)
                    st.success("Marked as applied!")
                    st.rerun()

    # ── Search Links tab
    with tab3:
        st.subheader("Pre-filtered Search Links (open in browser)")
        st.markdown("These links open job boards **pre-filtered for entry-level / fresher roles**.")

        from jobs import naukri_links, linkedin_job_links, indeed_links
        _, naukri = capture(naukri_links)
        _, li_out = capture(linkedin_job_links)
        _, indeed = capture(indeed_links)

        link_jobs = get_jobs()
        link_df   = pd.DataFrame([j for j in link_jobs
                                   if j["source"] in ("naukri-fresher","linkedin-fresher","indeed-fresher")])
        if not link_df.empty:
            st.dataframe(
                link_df[["source","company","title","url"]],
                use_container_width=True,
                hide_index=True,
                column_config={"url": st.column_config.LinkColumn("Open ↗")},
            )


# ══════════════════════════════════════════════════════════════════════════
# 👥 CONTACTS
# ══════════════════════════════════════════════════════════════════════════
elif PAGES[page] == "contacts":
    st.title("👥 Contacts")

    tab1, tab2 = st.tabs(["🔍 Find Contacts", "📋 Contact List"])

    with tab1:
        st.subheader("Find HR & Employee Contacts")

        col1, col2 = st.columns(2)
        with col1:
            source_choice = st.selectbox("Source", [
                "📄 CSV hiring emails only (instant)",
                "🔍 Hunter.io (25/month free)",
                "📊 Apollo org info + phone",
                "🌐 Team-page scraper (obscura)",
                "🚀 All sources",
            ])
            cat_filter = st.multiselect("Filter categories",
                ["Product","Service","Startup","Product Engineering","Analytics","Fintech","Mid-size"],
                default=["Startup","Product","Fintech"])

        with col2:
            st.info("""
**CSV** — instant, no API. Gets TCS/Infosys/HCL official emails.\n
**Hunter.io** — real verified emails. Needs free API key.\n
**Apollo** — company phone numbers. Your key is active.\n
**Team-page** — scrapes /about and /team pages with headless browser.
            """)

        if st.button("▶ Find Contacts", type="primary"):
            from contacts import load_csv_contacts, hunter_search, apollo_org_enrich, scrape_team_page, run_all
            from config import load_companies
            from urllib.parse import urlparse

            cats = cat_filter or None

            with st.spinner("Finding contacts…"):
                log_output = []
                total = 0

                if "CSV" in source_choice or "All" in source_choice:
                    rows, out = capture(load_csv_contacts)
                    total += len(rows)
                    log_output.append(f"CSV: {len(rows)} emails")

                if "Hunter" in source_choice or "All" in source_choice:
                    if HUNTER_API_KEY:
                        companies = load_companies(cats)
                        for co in companies[:10]:
                            domain = urlparse(co["website"]).netloc.replace("www.", "")
                            rows, out = capture(hunter_search, domain, co["company"])
                            total += len(rows)
                        log_output.append(f"Hunter.io: searched {min(len(companies),10)} companies")
                    else:
                        log_output.append("Hunter.io: ⚠ No API key — set HUNTER_API_KEY in config.py")

                if "Apollo" in source_choice or "All" in source_choice:
                    companies = load_companies(cats)
                    found_phones = 0
                    for co in companies[:15]:
                        domain = urlparse(co["website"]).netloc.replace("www.", "")
                        org, _ = capture(apollo_org_enrich, co["company"], domain)
                        if org and org.get("phone"):
                            save_contact(co["company"], "Company Phone", "",
                                         org.get("linkedin",""), "Company Contact", "apollo.io", phone=org["phone"], phone_source="apollo.io")
                            found_phones += 1
                            total += 1
                    log_output.append(f"Apollo: {found_phones} company phones")

                if "Team" in source_choice or "All" in source_choice:
                    from contacts import extract_from_scraped_jobs
                    found, _ = capture(extract_from_scraped_jobs)
                    total += len(found or [])
                    log_output.append(f"Scraped-job HR/Employee/Website extractor: {len(found or [])} contacts")

            st.success(f"Done! Added contacts to DB.")
            for line in log_output:
                st.write(f"• {line}")

    with tab2:
        st.subheader("All Contacts")
        contacts = get_contacts()

        if not contacts:
            st.info("No contacts yet — run contact finder first.")
        else:
            df = pd.DataFrame(contacts)

            c1, c2, c3 = st.columns(3)
            with c1:
                co_filter = st.text_input("Filter company")
            with c2:
                has_email = st.checkbox("Has email only", value=False)
            with c3:
                uncontacted = st.checkbox("Uncontacted only", value=False)

            filtered = df.copy()
            if co_filter:
                filtered = filtered[filtered["company"].str.contains(co_filter, case=False, na=False)]
            if has_email:
                filtered = filtered[filtered["email"].str.len() > 3]
            if uncontacted:
                filtered = filtered[(filtered["email_sent"] == 0) & (filtered["dm_sent"] == 0)]

            st.caption(f"{len(filtered)} contacts | {(df['email'].str.len() > 3).sum()} with emails")

            filtered["emailed"] = filtered["email_sent"].map({0: "", 1: "✅"})
            cols_to_show = [c for c in ["company","name","category","position","email","phone","linkedin_url","outreach_status","emailed"] if c in filtered.columns]
            st.dataframe(
                filtered[cols_to_show],
                use_container_width=True,
                hide_index=True,
                column_config={"emailed": st.column_config.TextColumn("Emailed")},
            )


# ══════════════════════════════════════════════════════════════════════════
# 📧 OUTREACH
# ══════════════════════════════════════════════════════════════════════════
elif PAGES[page] == "outreach":
    st.title("📧 Email Outreach")

    tab1, tab2, tab3 = st.tabs(["✉ Send One Email", "📬 Batch Send", "👁 Preview Templates"])

    with tab1:
        st.subheader("Send Email to a Contact")
        col1, col2 = st.columns(2)
        with col1:
            company_q = st.text_input("Company name", key="email_company")
            contacts  = get_contacts(company=company_q or None) if company_q else []
            contact_opts = [f"{c['name']} — {c['email']} ({c['position']})" for c in contacts]
            selected_idx = st.selectbox("Select contact", range(len(contact_opts)),
                                        format_func=lambda i: contact_opts[i] if contact_opts else "—",
                                        disabled=not contacts)
            template = st.selectbox("Template", ["referral", "hr"])

        with col2:
            if contacts and company_q:
                contact = contacts[selected_idx]
                from outreach import preview_email
                subject, body = preview_email(contact["name"], company_q, template)
                st.markdown(f"**To:** `{contact['email']}`")
                st.markdown(f"**Subject:** {subject}")
                st.text_area("Body preview", body, height=220, disabled=True)

        if contacts and company_q:
            dry = st.checkbox("Dry run (don't actually send)", value=True)
            if st.button("📤 Send Email", type="primary"):
                if not contact.get("email"):
                    st.error("This contact has no email address.")
                elif not GMAIL_APP_PASSWORD:
                    st.error("Gmail not configured — set GMAIL_APP_PASSWORD in config.py")
                else:
                    from outreach import send_to_contact
                    _, out = capture(send_to_contact, contact, template=template, dry_run=dry)
                    if dry:
                        st.info("Dry run — email NOT sent. Uncheck 'Dry run' to send for real.")
                    else:
                        st.success(f"Email sent to {contact['email']}!")
                    st.text(out)

    with tab2:
        st.subheader("Batch Send to All Uncontacted Contacts")
        contacts_with_email = [c for c in get_contacts(uncontacted_only=True) if c.get("email")]
        st.metric("Uncontacted contacts with emails", len(contacts_with_email))

        if contacts_with_email:
            b1, b2, b3 = st.columns(3)
            with b1: batch_template = st.selectbox("Template", ["hr", "referral"], key="batch_tmpl")
            with b2: batch_limit = st.number_input("Max to send", 1, 50, 10)
            with b3: batch_dry = st.checkbox("Dry run", value=True, key="batch_dry")

            if not batch_dry:
                st.warning("⚠️ This will send real emails via Gmail SMTP!")

            if st.button("📬 Send Batch", type="primary"):
                if not GMAIL_APP_PASSWORD and not batch_dry:
                    st.error("Gmail not configured — set GMAIL_APP_PASSWORD in config.py")
                else:
                    from outreach import batch_send
                    with st.spinner("Sending…"):
                        _, out = capture(batch_send,
                            template=batch_template, dry_run=batch_dry, limit=int(batch_limit))
                    st.success("Done!")
                    st.text(out)
        else:
            st.info("No uncontacted contacts with emails. Run Contact Finder first.")

    with tab3:
        st.subheader("Template Preview")
        from outreach import preview_email
        prev_name    = st.text_input("Contact name", value="Priya Sharma")
        prev_company = st.text_input("Company",      value="Razorpay")
        prev_tmpl    = st.radio("Template", ["referral", "hr"], horizontal=True)
        subj, body   = preview_email(prev_name, prev_company, prev_tmpl)
        st.markdown(f"**Subject:** `{subj}`")
        st.text_area("Email body", body, height=300)
        st.button("📋 Copy to clipboard", help="Select all text above and copy manually")


# ══════════════════════════════════════════════════════════════════════════
# 🤖 AUTO-APPLY
# ══════════════════════════════════════════════════════════════════════════
elif PAGES[page] == "apply":
    st.title("🤖 Auto-Apply")
    st.warning("⚠️ Always dry-run first to verify form filling before submitting real applications.")

    tab1, tab2 = st.tabs(["📋 Batch Apply", "🔗 Apply to URL"])

    with tab1:
        jobs = get_jobs(unapplied_only=True)
        applicable = [j for j in jobs
                      if j["url"].startswith("http") and "search" not in j["url"]
                      and j["source"] in ("indeed", "indeed-obscura")]

        st.metric("Unapplied Indeed jobs in DB", len(applicable))

        if applicable:
            ap1, ap2, ap3 = st.columns(3)
            with ap1: ap_limit = st.number_input("Max to attempt", 1, 20, 5)
            with ap2: ap_dry   = st.checkbox("Dry run", value=True, key="ap_dry")
            with ap3:
                st.write("")
                st.write("")
                if not ap_dry:
                    st.error("LIVE MODE — will submit real applications!")

            st.dataframe(
                pd.DataFrame(applicable[:int(ap_limit)])[["company","title","location","url"]],
                use_container_width=True, hide_index=True,
                column_config={"url": st.column_config.LinkColumn("Job Link")},
            )

            if st.button("🤖 Run Auto-Apply", type="primary"):
                from apply import batch_apply
                with st.spinner("Running Selenium… Chrome will open."):
                    _, out = capture(batch_apply, limit=int(ap_limit), confirm=not ap_dry)
                st.success("Done!")
                st.text(out)
                st.rerun()
        else:
            st.info("No applicable Indeed jobs found. Scrape jobs first.")

    with tab2:
        st.subheader("Apply to a Specific Job URL")
        single_url = st.text_input("Paste job URL (Indeed or LinkedIn)")
        single_dry = st.checkbox("Dry run", value=True, key="single_dry")

        if single_url:
            src = "indeed" if "indeed" in single_url else ("linkedin" if "linkedin" in single_url else "unknown")
            st.caption(f"Detected source: **{src}**")

        if st.button("Apply to this job", type="primary") and single_url:
            from apply import apply_indeed, apply_linkedin
            with st.spinner("Opening Chrome…"):
                if "indeed" in single_url:
                    _, out = capture(apply_indeed, single_url, confirm=not single_dry)
                else:
                    _, out = capture(apply_linkedin, single_url, confirm=not single_dry)
            st.text(out)


# ══════════════════════════════════════════════════════════════════════════
# 💬 DM GENERATOR
# ══════════════════════════════════════════════════════════════════════════
elif PAGES[page] == "messages":
    st.title("💬 LinkedIn DM Generator")
    st.caption("Generate personalized messages. Copy → paste into LinkedIn manually.")

    col1, col2 = st.columns([1, 2])
    with col1:
        dm_name    = st.text_input("Contact's first name", value="Rahul")
        dm_company = st.text_input("Company",              value="Razorpay")
        dm_type    = st.selectbox("Message type", ["referral", "followup", "cold"])
        generate   = st.button("✨ Generate Message", type="primary")

    with col2:
        if generate or (dm_name and dm_company):
            from messages import referral_dm, followup_dm, cold_apply_dm
            fn_map = {"referral": referral_dm, "followup": followup_dm, "cold": cold_apply_dm}
            msg = fn_map[dm_type](dm_name, dm_company)
            st.text_area("Generated message", msg, height=280)

            c1, c2 = st.columns(2)
            with c1:
                if st.button("📝 Log as DM Sent"):
                    log(dm_company, "DM Sent", dm_name)
                    st.success("Logged!")
            with c2:
                if st.button("🔄 Regenerate"):
                    st.rerun()

    # follow-ups
    st.markdown("---")
    st.subheader("⏰ Follow-ups Due")
    followups = get_followups()
    if followups:
        df = pd.DataFrame(followups)
        st.dataframe(df, use_container_width=True, hide_index=True)

        selected_co = st.selectbox("Generate follow-up for",
            [f"{r['contact']} @ {r['company']}" for r in followups])
        if st.button("Generate Follow-up"):
            name, company = selected_co.split(" @ ")
            from messages import followup_dm
            msg = followup_dm(name, company)
            st.text_area("Follow-up message", msg, height=180)
            if st.button("Log as Follow-up Sent", key="log_fu"):
                log(company, "Follow-up Sent", name)
                st.success("Logged!")
    else:
        st.success("No follow-ups due right now.")

    # log activity
    st.markdown("---")
    st.subheader("📝 Log Activity")
    la1, la2, la3 = st.columns(3)
    with la1: log_company = st.text_input("Company", key="log_co")
    with la2: log_contact = st.text_input("Contact",  key="log_ct")
    with la3: log_action  = st.selectbox("Action",
        ["DM Sent","Follow-up Sent","Email Sent","Reply Received",
         "Applied","Interview","Offer","Rejected","Not Interested"])
    log_notes = st.text_input("Notes (optional)", key="log_notes")
    if st.button("Log") and log_company:
        log(log_company, log_action, log_contact, log_notes)
        st.success("Logged!")
        st.rerun()


# ══════════════════════════════════════════════════════════════════════════
# ⚙️ SETTINGS
# ══════════════════════════════════════════════════════════════════════════
elif PAGES[page] == "settings":
    st.title("⚙️ Settings")
    st.info("Edit `config.py` to update these permanently. Changes here are for the current session only.")

    import config

    st.subheader("👤 Your Profile")
    c1, c2 = st.columns(2)
    with c1:
        st.text_input("Name",     value=config.YOUR_NAME,    disabled=True)
        st.text_input("Role",     value=config.YOUR_ROLE,    disabled=True)
        st.text_input("Email",    value=config.YOUR_EMAIL,   disabled=True)
    with c2:
        st.text_input("LinkedIn", value=config.YOUR_LINKEDIN, disabled=True)
        st.text_input("College",  value=config.YOUR_COLLEGE,  disabled=True)
        st.text_input("Phone",    value=config.YOUR_PHONE,    disabled=True)

    st.subheader("🔑 API Keys")
    st.markdown("""
| Key | Status | Get Free Key |
|---|---|---|
| Hunter.io | """ + ("✅ Set" if HUNTER_API_KEY else "❌ Not set") + """ | [hunter.io](https://hunter.io) |
| Apollo.io | """ + ("✅ Set" if APOLLO_API_KEY else "❌ Not set") + """ | [app.apollo.io](https://app.apollo.io) |
| Gmail SMTP | """ + ("✅ Set" if GMAIL_APP_PASSWORD else "❌ Not set") + """ | Google Account → Security → App Passwords |
""")

    st.subheader("🏢 Company List")
    from config import load_companies
    companies = load_companies()
    df = pd.DataFrame(companies)
    st.caption(f"{len(df)} companies in data/companies.csv")

    cat_counts = df.groupby("category").size().reset_index(name="count")
    c1, c2 = st.columns([1, 2])
    with c1: st.dataframe(cat_counts, hide_index=True, use_container_width=True)
    with c2: st.bar_chart(cat_counts.set_index("category"))

    st.dataframe(df[["company","location","category","website","email","roles"]],
                 use_container_width=True, hide_index=True,
                 column_config={"website": st.column_config.LinkColumn("Website")})

    st.subheader("🗄️ Database")
    stats = get_stats()
    db_cols = st.columns(4)
    db_cols[0].metric("Activities", sum(stats["by_action"].values()))
    db_cols[1].metric("Jobs",       stats["jobs_scraped"])
    db_cols[2].metric("Applied",    stats["jobs_applied"])
    db_cols[3].metric("Contacts",   len(get_contacts()))

    if st.button("🧹 Clear all jobs (keep activities)", type="secondary"):
        import sqlite3
        from tracker import DB_PATH
        with sqlite3.connect(DB_PATH) as con:
            con.execute("DELETE FROM jobs")
        st.success("Jobs table cleared.")
        st.rerun()