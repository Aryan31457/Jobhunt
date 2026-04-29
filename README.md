# Hunter — Automated Job Hunting Pipeline

Fully automated job hunting — scrapes listings, finds HR/employee contacts,
sends emails, auto-applies via Selenium, and tracks everything.

**100% free. No subscriptions. No credit card required.**

---

## Everything Used is Free

| Tool | Purpose | Cost |
|---|---|---|
| [python-jobspy](https://github.com/Bunsly/JobSpy) | Scrape Indeed + LinkedIn jobs | Free, open-source |
| [obscura](https://github.com/h4ckf0r0day/obscura) | Headless browser for JS-rendered pages | Free, open-source (Apache 2.0) |
| [Hunter.io](https://hunter.io) | Find HR/employee emails by company domain | Free — 25 searches/month, no card |
| Gmail SMTP | Send outreach emails | Free with Google App Password |
| Selenium + undetected-chromedriver | Auto-apply to jobs | Free, open-source |
| SQLite | Track all activity + jobs + contacts | Free, built into Python |
| rich, requests, pandas, bs4 | Terminal UI, HTTP, data | Free, open-source |

---

## Setup

### 1. Install Python dependencies
```bash
pip3 install -r requirements.txt
```

### 2. Download obscura headless browser

```bash
# macOS ARM64 (M1/M2/M3)
mkdir -p bin
curl -L https://github.com/h4ckf0r0day/obscura/releases/latest/download/obscura-aarch64-macos.tar.gz \
  | tar xz -C bin/

# Linux x86_64
curl -L https://github.com/h4ckf0r0day/obscura/releases/latest/download/obscura-x86_64-linux.tar.gz \
  | tar xz -C bin/
```

### 3. Get a free Hunter.io API key (optional — for finding emails)

1. Go to [hunter.io](https://hunter.io) → Sign up free (no card)
2. Dashboard → API → copy your key
3. Paste into `config.py`: `HUNTER_API_KEY = "your-key-here"`
4. Free tier: **25 domain searches/month** — enough for ~25 companies

### 4. Set up Gmail App Password (for email outreach)

1. Google Account → Security → 2-Step Verification → **App Passwords**
2. Create one named `hunter`
3. Copy the 16-character password
4. Paste into `config.py`:
   ```python
   GMAIL_ADDRESS      = "youremail@gmail.com"
   GMAIL_APP_PASSWORD = "xxxx xxxx xxxx xxxx"
   ```
> This is **not** your Gmail password. It's a separate app-only token. Free forever.

### 5. Fill in config.py (one time)

```python
# config.py
YOUR_NAME          = "Aryan Singh"
YOUR_EMAIL         = "youremail@gmail.com"
YOUR_PHONE         = "+91-XXXXXXXXXX"
RESUME_PDF         = "Aryan_SDE_RESUME.pdf"   # already in project root

HUNTER_API_KEY     = ""     # paste from hunter.io (free)
GMAIL_APP_PASSWORD = ""     # paste from Google App Passwords (free)
```

---

## File Structure

```
hunter/
├── main.py               ← CLI entry point (all commands)
├── config.py             ← your profile, API keys, email settings
│
├── leads.py              ← LinkedIn people-search URL generator
├── jobs.py               ← jobspy scraper (Indeed API + search links)
├── obscura_scraper.py    ← headless browser scraper (JS-rendered sites)
├── contacts.py           ← HR/employee email finder (Hunter.io + team pages)
├── outreach.py           ← Gmail SMTP email sender + templates
├── apply.py              ← Selenium auto-apply (Indeed + LinkedIn + Greenhouse)
├── messages.py           ← LinkedIn DM templates
├── tracker.py            ← SQLite: jobs, contacts, activities
├── dashboard.py          ← rich terminal dashboard
│
├── bin/
│   └── obscura           ← headless browser binary (57 MB, Rust)
└── data/
    ├── companies.csv     ← 68 target companies (edit freely)
    ├── hunter.db         ← SQLite database
    └── leads.csv         ← generated LinkedIn search URLs
```

---

## All Commands

```bash
python3 main.py              # interactive numbered menu

# ── Job Scraping ───────────────────────────────────────────────
python3 main.py leads        # generate LinkedIn people-search URLs
python3 main.py jobs         # scrape live job listings
python3 main.py jobs-list    # browse scraped jobs in terminal

# ── Contact Finding ────────────────────────────────────────────
python3 main.py contacts     # find HR & employee emails
python3 main.py contacts-list  # browse found contacts

# ── Outreach ───────────────────────────────────────────────────
python3 main.py email        # preview + send one email
python3 main.py email-batch  # send to all uncontacted contacts
python3 main.py msg          # generate LinkedIn DM (copy-paste)
python3 main.py followup     # generate follow-up DM

# ── Auto-Apply ─────────────────────────────────────────────────
python3 main.py apply        # Selenium auto-apply (dry-run by default)

# ── Tracking ───────────────────────────────────────────────────
python3 main.py log          # log any activity manually
python3 main.py followups    # show who needs a follow-up
python3 main.py recent       # last 20 activities
python3 main.py dash         # full dashboard
```

---

## Ideal Daily Routine

```
Morning   5 min  →  python3 main.py jobs       (scrape fresh listings)
Morning  10 min  →  python3 main.py leads      (generate people-search URLs)
Midday   20 min  →  open leads.csv → find 5–10 engineers on LinkedIn → send DMs
Midday    5 min  →  python3 main.py email-batch (send emails to HR contacts)
Anytime   5 min  →  python3 main.py apply       (auto-apply to 3–5 listings)
Evening   3 min  →  python3 main.py log + dash  (track what you did)
```

---

## Full Usage — Every Command

---

### `leads` — Generate LinkedIn people-search URLs

```bash
python3 main.py leads
```

Prompts for category filter, then generates clickable LinkedIn search URLs
for every company + role combo and saves them to `data/leads.csv`.

```
Categories (comma-separated): Startup,Product,Fintech
→ 63 LinkedIn search URLs generated → data/leads.csv
```

**CSV columns:**
- `search_url` — click to open LinkedIn people search for that company + role
- `careers_url` — direct link to the company's careers page
- `email` — official hiring email where available (service companies)
- `status` — update manually as you work through the list

**What to do with it:**
1. Open `data/leads.csv`
2. Click `search_url` for a company
3. On LinkedIn: filter by 1–4 years experience, same city
4. Pick 5–10 engineers
5. Run `python3 main.py msg` to generate a DM for each

**Category options:** `Product | Service | Startup | Product Engineering | Analytics | Fintech | Mid-size`

---

### `jobs` — Scrape live job listings

```bash
python3 main.py jobs
```

Choose scraper mode:

```
1. Quick  — jobspy   (Indeed API, ~30s, 30–90 jobs)      ← use daily
2. Deep   — obscura  (JS sites + career pages, ~3 min)   ← use weekly
3. Both   — run everything
```

**Quick (option 1):** Scrapes Indeed India for backend/Python/SDE roles
in Delhi NCR + Gurugram via the jobspy library. Gets 30–90 real listings fast.

**Deep (option 2):** Uses the obscura headless browser to:
- Scrape Indeed India with full JS rendering (bypasses bot detection)
- Extract job listing links from company career pages:
  `LambdaTest, BrowserStack, Nagarro, ThoughtWorks, Policybazaar,
  Cars24, RateGain, FarEye, Innovaccer, GreyOrange`

All jobs saved to `data/hunter.db`. View with `python3 main.py jobs-list`.

---

### `jobs-list` — Browse scraped jobs

```bash
python3 main.py jobs-list
# → "Show unapplied only? [Y/n]"
# Shows a table: company, title, location, source, URL
```

Copy a job URL → open in browser → apply directly or use `python3 main.py apply`.

---

### `contacts` — Find HR & employee emails

```bash
python3 main.py contacts
```

Choose source:

```
1. All companies     (Hunter.io + team pages + CSV emails)
2. Specific categories only
3. CSV hiring emails only  ← start here, instant, no API needed
```

**Option 3 (CSV emails) — instant, always works:**
Loads official hiring emails already in `data/companies.csv`.
Covers TCS (`careers@tcs.com`), Infosys (`careers@infosys.com`),
HCL (`careers@hcl.com`), Accenture (`careers.india@accenture.com`), Wipro.

**Option 1 (Full) — requires Hunter.io free key:**
- **Hunter.io:** searches each company's domain for employee emails (25/month free)
- **Team-page scraper:** uses obscura to fetch `/team`, `/about`, `/people` pages
  and extract employee names + LinkedIn URLs
- **CSV emails:** always included

All contacts saved to DB. View with `python3 main.py contacts-list`.

---

### `contacts-list` — Browse found contacts

```bash
python3 main.py contacts-list
# Filter by company (blank = all)
# Show uncontacted only? [y/N]
# Shows: name, email, position, source, email-sent status
```

---

### `email` — Send one personalized email

```bash
python3 main.py email
```

1. Enter company name → lists contacts found for that company
2. Pick a contact by number
3. Choose template: `referral` or `hr`
4. Preview the full email (subject + body + resume attached)
5. Confirm to send or abort

**Template — `referral`** (for engineers):
```
Subject: Referral Request — Backend Engineer at {company}
Body: mentions IIIT Una, 314e internship, E-Summit win, asks for referral
Attaches: Aryan_SDE_RESUME.pdf
```

**Template — `hr`** (auto-selected if contact's position contains "hr/recruit/talent"):
```
Subject: Application — Backend Engineer | Aryan Singh | IIIT Una '26
Body: full background, stack, achievements
Attaches: Aryan_SDE_RESUME.pdf
```

> Requires `GMAIL_ADDRESS` + `GMAIL_APP_PASSWORD` in `config.py`.

---

### `email-batch` — Send emails to all uncontacted contacts

```bash
python3 main.py email-batch
```

```
Template [referral/hr]: hr
Filter by company (blank = all):
Max emails to send: 10
Send for real? (No = dry run preview) [y/N]: N   ← DRY RUN by default
```

**Dry run by default** — shows every email it would send without actually sending.
Asks for double confirmation before real send.

Rate limited to 3 seconds between emails to avoid Gmail spam flags.

> Best practice: run dry first, review output, then re-run and confirm.

---

### `msg` — Generate LinkedIn DM (copy-paste manually)

```bash
python3 main.py msg
# Contact's first name: Rahul
# Company: Razorpay
# Type [referral/followup/cold]: referral
```

Generates a personalized message using your real resume details
(IIIT Una, 314e internship, hackathon wins, CodeChef rating).
Openers, body, and ask all rotate randomly — every DM sounds different.

**Copy the output → paste into LinkedIn → send manually.**
(LinkedIn auto-send = account ban risk. Manual send is always safe.)

| Type | When to use |
|---|---|
| `referral` | Found someone at a target company, haven't applied yet |
| `cold` | Already applied, reaching out to someone on the team |
| `followup` | No reply in 3+ days |

After sending: the tool asks if you want to log it — say yes.

---

### `followup` — Generate follow-up DM

```bash
python3 main.py followup
```

1. Shows everyone you DM'd 3+ days ago with no reply logged
2. You pick who to follow up with
3. Generates the follow-up message
4. Logs it as sent

---

### `apply` — Auto-apply via Selenium

```bash
python3 main.py apply
```

```
1. Batch apply to jobs from DB (Selenium, dry-run by default)
2. Apply to a specific job URL
```

**Option 1 (batch):**
```
Max jobs to attempt: 5
Filter source (indeed/linkedin/blank=all):
Run for real (submit applications)? [y/N]: N   ← DRY RUN by default
```

In dry-run mode, Chrome opens and shows exactly what it would fill in —
you can see every form field before committing.

**What it automates (Indeed Easy Apply):**
1. Opens job page in Chrome
2. Clicks "Apply now" / "Easy Apply"
3. Fills: name, email, phone
4. Uploads `Aryan_SDE_RESUME.pdf`
5. Clicks Submit (only if `confirm=True`)

**LinkedIn Easy Apply:**
Semi-automated — opens Chrome, clicks Easy Apply, then pauses
for you to review before submitting. Requires being logged in to LinkedIn in Chrome.

**Greenhouse ATS (API-based):**
For companies using Greenhouse (e.g. ThoughtWorks) — submits directly
via their public API, no Selenium needed.

> Always run dry first. Check the terminal output to confirm fields are filled correctly.

---

### `log` — Log any activity manually

```bash
python3 main.py log
```

| Action | When |
|---|---|
| `DM Sent` | After sending a LinkedIn message |
| `Follow-up Sent` | After sending a follow-up |
| `Email Sent` | After sending an outreach email |
| `Reply Received` | Someone replied |
| `Applied` | Submitted a job application |
| `Interview` | Interview scheduled or completed |
| `Offer` | Got an offer |
| `Rejected` | Rejected or ghosted after interview |
| `Not Interested` | Contact said no |

Log every action — follow-up alerts fire automatically from this data.

---

### `dash` — Full dashboard

```bash
python3 main.py dash
```

Shows:
- Stat cards: DMs sent, follow-ups, replies, applied, interviews, companies, today, jobs scraped
- Pending follow-up list (anyone 3+ days without reply)
- Last 20 activities log

---

### `followups` — Who needs a follow-up

```bash
python3 main.py followups
```

Lists every contact you DM'd 3+ days ago with no reply or follow-up logged.
Use this daily before generating new DMs.

---

### `recent` — Last 20 activities

```bash
python3 main.py recent
```

---

## Company List (`data/companies.csv`)

68 companies across Delhi NCR pre-loaded.

| Category | Count | Examples |
|---|---|---|
| Product | 23 | Microsoft, Google, Amazon, Adobe, Uber, SAP, IBM |
| Service | 14 | TCS, Infosys, HCL, Wipro, Accenture — most have hiring emails |
| Startup | 15 | Zomato, Razorpay, Meesho, Delhivery, BharatPe |
| Fintech | 5 | Amex, BlackRock, S&P Global, FIS, Fiserv |
| Analytics | 6 | ZS Associates, Fractal, EXL, Mu Sigma |
| Product Engineering | 4 | Nagarro, ThoughtWorks, GlobalLogic, EPAM |
| Mid-size | 1 | To The New |

To add a company — just append a row to `data/companies.csv`:
```
MyCompany,Noida,Startup,https://mycompany.com/careers,hiring@mycompany.com,Backend Engineer
```

---

## Targeting Strategy

**Who to DM on LinkedIn (highest reply rate):**
- Backend / SDE engineers with 1–4 years experience
- Located in Noida / Gurgaon (same city = more likely to help)
- Avoid HR and senior managers (engineers refer, HR screens)

**Warm-up trick (2× reply rate):**
1. Like one of their recent posts
2. View their profile
3. Send the DM the next day

**Same-day double touch:**
Apply to the job + DM someone on the team the same day.

**Email vs LinkedIn DM:**
- Emails to HR (`email-batch`) → higher open rate, resume attached
- LinkedIn DMs to engineers → higher referral rate
- Do both for same company

**Service companies (TCS, HCL, Infosys, Wipro, Accenture):**
These have official hiring emails in the CSV. Use `email-batch` to reach
them directly — much less competition than applying through their portal.

---

## Obscura — Headless Browser

[obscura](https://github.com/h4ckf0r0day/obscura) — lightweight Rust headless
browser (30 MB RAM vs Chrome's 200 MB). Used for JS-rendered pages that
plain `requests` can't scrape.

| Target | Works? | Notes |
|---|---|---|
| Indeed India (JS-rendered) | ✓ | Stealth mode, JS eval extracts jobs |
| Company career pages | ✓ | Extracts ATS links (Workday, Greenhouse, etc.) |
| Naukri | ✗ | 256 MB DOM crashes V8 |
| LinkedIn | ✗ | Anti-bot returns blank page |

**Run obscura manually:**
```bash
# Fetch any page with JS execution
bin/obscura fetch "https://example.com/jobs" --stealth --wait 6 --dump text --quiet

# Extract structured data with JS eval
bin/obscura fetch "https://example.com/team" --stealth --wait 5 --quiet \
  --eval "JSON.stringify(Array.from(document.querySelectorAll('h3')).map(h=>h.innerText))"

# Parallel scrape
bin/obscura scrape url1 url2 url3 --concurrency 5 --format json
```

**Add more career pages to scrape** in `obscura_scraper.py`:
```python
CAREER_PAGES["MyCompany"] = "https://mycompany.com/careers"
```

---

## Expected Timeline

| Week | What typically happens |
|---|---|
| 1 | Low replies — pipeline warming up |
| 2 | Email replies + referral replies start |
| 3 | First interviews |

Consistency beats volume. 5–10 DMs/day + 5–10 emails/day + daily logging
beats 100 actions done once and forgotten.
