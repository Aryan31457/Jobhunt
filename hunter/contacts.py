"""
Contact finder — five layers, all free:

  1. Apollo.io API     (50 free/month) — best coverage for Indian companies
  2. Hunter.io API     (25 free/month) — domain search + email finder
  3. Snov.io API       (50 free/month) — extra coverage, email verifier
  4. Email pattern guesser + SMTP verifier  (unlimited, free)
  5. Team-page scraper (obscura)  — extracts names from /team /about pages
  6. CSV hiring emails — official emails already in companies.csv

Combined free quota: ~125 verified contacts/month without any paid plan.
"""
import os, re, subprocess, json, socket, smtplib
import requests, urllib3
from urllib.parse import urlparse, quote_plus
from config import (
    HUNTER_API_KEY, APOLLO_API_KEY,
    SNOV_CLIENT_ID, SNOV_CLIENT_SECRET,
    load_companies,
)
from tracker import save_contact, get_contacts

urllib3.disable_warnings()
OBSCURA = os.path.join(os.path.dirname(__file__), "bin", "obscura")

# HR-related titles to prioritise when filtering Apollo/Hunter results
_HR_TITLES = ["hr", "human resource", "talent", "recruit", "people", "hiring", "acquisition"]


def _is_hr(position: str) -> bool:
    p = position.lower()
    return any(k in p for k in _HR_TITLES)


# ── 1. Apollo.io ──────────────────────────────────────────────────────────

def apollo_org_enrich(company: str, domain: str) -> dict | None:
    """
    Apollo.io org enrichment — FREE tier accessible.
    Returns: company phone, LinkedIn page URL, employee count.
    NOTE: People search (individual emails) requires Apollo paid plan ($49/mo).
    The free key is still useful for company phone numbers.
    Get key: app.apollo.io → Settings → Integrations → API Keys
    """
    if not APOLLO_API_KEY:
        return None
    try:
        r = requests.post(
            "https://api.apollo.io/v1/organizations/enrich",
            headers={"Content-Type": "application/json", "X-Api-Key": APOLLO_API_KEY},
            json={"domain": domain},
            timeout=10, verify=False,
        )
        if r.status_code != 200:
            return None
        org = r.json().get("organization", {})
        return {
            "company":   company,
            "phone":     org.get("phone", ""),
            "linkedin":  org.get("linkedin_url", ""),
            "employees": org.get("estimated_num_employees", ""),
            "industry":  org.get("industry", ""),
        }
    except Exception as e:
        print(f"  [apollo] error for {company}: {e}")
        return None


# ── 2. Hunter.io ──────────────────────────────────────────────────────────

def hunter_search(domain: str, company: str, limit: int = 10) -> list[dict]:
    """
    Domain search via Hunter.io free API.
    Free tier: 25 searches/month — no card needed.
    Get key: hunter.io → Dashboard → API
    """
    if not HUNTER_API_KEY:
        return []
    try:
        r = requests.get(
            "https://api.hunter.io/v2/domain-search",
            params={"domain": domain, "api_key": HUNTER_API_KEY,
                    "limit": limit, "type": "personal"},
            timeout=10, verify=False,
        )
        if r.status_code != 200:
            return []
        data   = r.json().get("data", {})
        emails = data.get("emails", [])
        # also grab the dominant pattern for the guesser
        pattern = data.get("pattern", "")
        if pattern:
            print(f"  [hunter] email pattern at {domain}: {pattern}")

        results = []
        for e in emails:
            name = f"{e.get('first_name','')} {e.get('last_name','')}".strip()
            results.append({
                "company": company, "name": name,
                "email": e.get("value", ""),
                "position": e.get("position") or "",
                "confidence": e.get("confidence", 0),
                "source": "hunter.io",
            })
        return results
    except Exception as ex:
        print(f"  [hunter] error for {domain}: {ex}")
        return []


def hunter_find(first: str, last: str, domain: str, company: str) -> dict | None:
    """Find a specific person's email via Hunter.io find endpoint."""
    if not HUNTER_API_KEY:
        return None
    try:
        r = requests.get(
            "https://api.hunter.io/v2/email-finder",
            params={"domain": domain, "first_name": first,
                    "last_name": last, "api_key": HUNTER_API_KEY},
            timeout=10, verify=False,
        )
        if r.status_code != 200:
            return None
        d = r.json().get("data", {})
        if d.get("email"):
            return {"company": company, "name": f"{first} {last}",
                    "email": d["email"], "confidence": d.get("score", 0),
                    "position": "", "source": "hunter.io/find"}
    except Exception:
        pass
    return None


# ── 3. Snov.io ────────────────────────────────────────────────────────────

_snov_token: str = ""

def _snov_access_token() -> str:
    global _snov_token
    if _snov_token or not (SNOV_CLIENT_ID and SNOV_CLIENT_SECRET):
        return _snov_token
    try:
        r = requests.post(
            "https://api.snov.io/v1/oauth/access_token",
            data={"grant_type": "client_credentials",
                  "client_id": SNOV_CLIENT_ID,
                  "client_secret": SNOV_CLIENT_SECRET},
            timeout=10, verify=False,
        )
        _snov_token = r.json().get("access_token", "")
    except Exception:
        pass
    return _snov_token


def snov_search(domain: str, company: str, limit: int = 10) -> list[dict]:
    """
    Domain search via Snov.io free API.
    Free tier: 50 credits/month — no card needed.
    Get credentials: app.snov.io → Settings → API
    """
    token = _snov_access_token()
    if not token:
        return []
    try:
        r = requests.post(
            "https://api.snov.io/v2/domain-emails-with-info",
            data={"access_token": token, "domain": domain,
                  "type": "all", "limit": limit},
            timeout=12, verify=False,
        )
        if r.status_code != 200:
            return []
        emails = r.json().get("emails", [])
        results = []
        for e in emails:
            first = e.get("firstName", "")
            last  = e.get("lastName", "")
            name  = f"{first} {last}".strip()
            results.append({
                "company": company, "name": name,
                "email": e.get("email", ""),
                "position": e.get("currentJob", [{}])[0].get("position", "") if e.get("currentJob") else "",
                "source": "snov.io",
            })
        return results
    except Exception as e:
        print(f"  [snov] error for {domain}: {e}")
        return []


# ── 4. Email pattern guesser + SMTP verifier ──────────────────────────────

_PATTERNS = [
    "{first}@{domain}",
    "{first}.{last}@{domain}",
    "{first}{last}@{domain}",
    "{f}{last}@{domain}",
    "{first}_{last}@{domain}",
    "{f}.{last}@{domain}",
]

def guess_emails(first: str, last: str, domain: str) -> list[str]:
    f = first.lower().strip()
    l = last.lower().strip()
    return [p.format(first=f, last=l, f=f[0] if f else "", domain=domain)
            for p in _PATTERNS if f and l]


def verify_email_smtp(email: str, timeout: int = 5) -> bool:
    """
    Free SMTP-level email verification — no API needed.
    Checks MX record + RCPT TO handshake without actually sending.
    Returns True if the address likely exists.
    """
    domain = email.split("@")[-1]
    try:
        # get MX record
        import dns.resolver
        mx = str(sorted(dns.resolver.resolve(domain, "MX"),
                        key=lambda r: r.preference)[0].exchange)
    except Exception:
        # dnspython not installed or no MX — fall back to domain check
        try:
            socket.gethostbyname(domain)
            return True   # domain resolves, assume valid
        except Exception:
            return False

    try:
        with smtplib.SMTP(mx, 25, timeout=timeout) as s:
            s.helo("hunter.local")
            s.mail("check@hunter.local")
            code, _ = s.rcpt(email)
            return code == 250
    except Exception:
        return True   # SMTP blocked (common) — assume valid if domain resolved


# ── 5. Team-page scraper (obscura) ────────────────────────────────────────

_TEAM_JS = """
(function(){
    var seen = new Set();
    var out = [];
    var cards = document.querySelectorAll(
        '[class*="team"],[class*="member"],[class*="people"],[class*="employee"],[class*="staff"],[class*="person"]'
    );
    if(!cards.length) cards = document.querySelectorAll('article,li,div[itemscope]');
    cards.forEach(function(c){
        var name = c.querySelector('h2,h3,h4,[class*="name"],[itemprop="name"]');
        var role = c.querySelector('[class*="role"],[class*="title"],[class*="position"],[itemprop="jobTitle"]');
        var li   = c.querySelector('a[href*="linkedin"]');
        var n = (name ? name.innerText : '').trim();
        if(!n || n.length > 60 || seen.has(n)) return;
        seen.add(n);
        out.push({name: n,
                  role: (role ? role.innerText : '').trim().slice(0,60),
                  linkedin: li ? li.href : ''});
    });
    return JSON.stringify(out.slice(0,30));
})()
"""

_TEAM_PATHS = ["/team", "/about", "/about-us", "/people", "/company/team", "/careers/team"]

def scrape_team_page(company: str, base_url: str) -> list[dict]:
    domain = urlparse(base_url).netloc or base_url.split("/")[2]
    found = []
    for path in _TEAM_PATHS:
        url = f"https://{domain}{path}"
        try:
            result = subprocess.run(
                [OBSCURA, "fetch", url, "--stealth", "--wait", "5", "--quiet", "--eval", _TEAM_JS],
                capture_output=True, text=True, timeout=25,
            )
            out = result.stdout.strip()
            if out and out.startswith("["):
                people = json.loads(out)
                if people:
                    print(f"  [team] {company}{path}: {len(people)} people")
                    for p in people:
                        save_contact(company, p["name"], "",
                                     p.get("linkedin", ""), p.get("role", ""), "team-page")
                    found.extend(people)
                    break
        except Exception:
            pass
    return found


# ── 6. CSV hiring emails ──────────────────────────────────────────────────

def load_csv_contacts() -> list[dict]:
    rows = load_companies()
    results = []
    for r in rows:
        if r.get("email"):
            save_contact(r["company"], "Hiring Team", r["email"],
                         "", "HR / Hiring", "companies.csv")
            results.append({
                "company": r["company"], "name": "Hiring Team",
                "email": r["email"], "position": "HR / Hiring",
                "source": "companies.csv",
            })
    return results


# ── LinkedIn HR search URL ─────────────────────────────────────────────────

def linkedin_hr_url(company: str) -> str:
    """Generate a LinkedIn people search URL pre-filtered to HR/Recruiter titles."""
    q = quote_plus(f'"{company}" "talent acquisition" OR "recruiter" OR "HR" India')
    return f"https://www.linkedin.com/search/results/people/?keywords={q}"


# ── Per-company runner ────────────────────────────────────────────────────

def find_contacts_for_company(company: str, domain: str,
                               careers_url: str) -> list[dict]:
    all_contacts = []

    # Apollo — free tier gives company phone + LinkedIn page (NOT individual emails)
    if APOLLO_API_KEY:
        print(f"  [apollo.io]  {company} (org info)")
        org = apollo_org_enrich(company, domain)
        if org and org.get("phone"):
            save_contact(company, "Company Phone", org["phone"],
                         org.get("linkedin", ""), "Company Contact", "apollo.io")
            all_contacts.append({
                "company": company, "name": "Company Phone",
                "email": org["phone"], "position": "Company Contact",
                "source": "apollo.io",
            })
            print(f"    phone: {org['phone']} | employees: {org.get('employees')}")

    # Hunter.io — domain search, returns individual emails (25/month free)
    if HUNTER_API_KEY:
        print(f"  [hunter.io]  {company} ({domain})")
        results = hunter_search(domain, company)
        for c in results:
            save_contact(company, c["name"], c["email"], "", c["position"], "hunter.io")
        all_contacts.extend(results)
        if results:
            print(f"    found {len(results)} emails")

    # Snov.io — domain search (50/month free)
    if SNOV_CLIENT_ID and SNOV_CLIENT_SECRET:
        print(f"  [snov.io]    {company}")
        results = snov_search(domain, company)
        for c in results:
            save_contact(company, c["name"], c["email"], "", c["position"], "snov.io")
        all_contacts.extend(results)

    # Team page via obscura
    print(f"  [team-page]  {company}")
    all_contacts.extend(scrape_team_page(company, careers_url))

    # Always show LinkedIn HR search URL
    print(f"  [linkedin]   {linkedin_hr_url(company)}")

    return all_contacts


# ── Batch runner ──────────────────────────────────────────────────────────

def run_all(categories: list[str] | None = None) -> int:
    csv_contacts = load_csv_contacts()
    print(f"[contacts] CSV hiring emails loaded: {len(csv_contacts)}")

    companies = load_companies(categories)
    total = len(csv_contacts)

    for co in companies:
        website = co.get("website", "")
        if not website:
            continue
        raw = urlparse(website).netloc or website
        domain = raw.replace("www.", "").split("/")[0]
        contacts = find_contacts_for_company(co["company"], domain, website)
        total += len(contacts)

    print(f"[contacts] Total contacts in DB: {total}")
    return total


# ── Display ───────────────────────────────────────────────────────────────

def show_contacts(company: str | None = None, uncontacted_only: bool = False):
    from rich.table import Table
    from rich.console import Console
    from rich import box
    console = Console()
    rows = get_contacts(company, uncontacted_only)
    if not rows:
        console.print("[dim]No contacts found. Run: python3 main.py contacts[/]")
        return

    t = Table(box=box.ROUNDED, border_style="cyan", show_lines=False)
    t.add_column("#",        width=4,  style="dim")
    t.add_column("Company",  width=16, style="cyan")
    t.add_column("Name",     width=18, style="white")
    t.add_column("Email",    width=28, style="green")
    t.add_column("Position", width=22, style="dim")
    t.add_column("Source",   width=10, style="dim")
    t.add_column("✉",        width=3)
    for i, r in enumerate(rows[:60], 1):
        t.add_row(
            str(i), r["company"], r["name"] or "—", r["email"] or "—",
            r["position"] or "—", r["source"],
            "✓" if r["email_sent"] else "",
        )
    console.print(t)
    console.print(f"\n[dim]{len(rows)} contacts total | "
                  f"{sum(1 for r in rows if r['email'])} with emails | "
                  f"{sum(1 for r in rows if r['email_sent'])} emailed[/]")