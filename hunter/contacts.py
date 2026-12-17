#!/usr/bin/env python3
"""
contacts.py - Master Free HR, Employee, Email & Phone Contact Extractor.

Layers (100% free out of the box, optional free-tier API keys supported):
1. Job posting inspection (resolves generic company names, LinkedIn hiring team, inline emails/phones)
2. LinkedIn Company People & Profile Contact Info (/company/<slug>/people/ + /overlay/contact-info/)
3. Clearbit free domain discovery + HTTP/Playwright company website crawler (/contact, /careers, /about, /team)
4. Companies CSV hiring emails (data/companies.csv)
5. Optional free-tier APIs (Hunter.io, Snov.io, Apollo.io org phone) + SMTP MX verifier

Saves deduplicated contacts to data/hunter.db, company_contacts.csv, and company_contacts.json.
"""

import argparse
from html.parser import HTMLParser
import json
import re
import smtplib
import socket
import sys
import time
import urllib.parse
from urllib.parse import quote_plus, urlparse

import requests
import urllib3

urllib3.disable_warnings()

from config import (
    APOLLO_API_KEY,
    HUNTER_API_KEY,
    SNOV_CLIENT_ID,
    SNOV_CLIENT_SECRET,
    load_companies,
)
from config_loader import (
    SEARCH_CACHE_PATH,
    SESSIONS_DIR,
    load_pipeline_config,
)
from rate_limiter import SafeRateLimiter, pick_user_agent
from tracker import (
    _sync_contacts_exports,
    get_contacts,
    get_jobs,
    save_contact,
    update_job_company,
)

GENERIC_COMPANY_NAMES = {
    "", "company", "employer", "unknown",
    "naukri employer", "instahyre employer", "foundit employer",
    "cutshort startup", "wellfound startup",
}

IGNORED_EMAIL_EXTENSIONS = (
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico",
    ".css", ".js", ".woff", ".woff2", ".ttf", ".eot", ".mp4", ".pdf",
)

IGNORED_EMAIL_DOMAINS = {
    "example.com", "example.org", "example.net", "test.com",
    "sentry.io", "sentry-next.wixpress.com", "wixpress.com", "wix.com",
    "w3.org", "schema.org", "googletagmanager.com", "google-analytics.com",
    "cloudflare.com", "cloudfront.net", "amazonaws.com",
    "linkedin.com", "naukri.com", "indeed.com", "instahyre.com",
    "foundit.in", "cutshort.io", "wellfound.com", "glassdoor.com",
}

IGNORED_EMAIL_PREFIXES = (
    "noreply", "no-reply", "donotreply", "do-not-reply",
    "mailer-daemon", "postmaster", "webmaster", "abuse", "bounce",
    "accessibility", "applicantaccessibility", "privacy", "legal",
    "security", "dmca", "unsubscribe", "billing", "investors",
)

HR_EMAIL_PREFIXES = (
    "hr", "career", "careers", "job", "jobs", "talent", "recruit",
    "recruiting", "recruitment", "hiring", "people", "peopleops",
    "campus", "internship", "internships", "join", "workwithus",
)

AGGREGATOR_DOMAINS = {
    "linkedin.com", "naukri.com", "indeed.com", "instahyre.com", "foundit.in",
    "cutshort.io", "wellfound.com", "glassdoor.com", "glassdoor.co.in",
    "ambitionbox.com", "crunchbase.com", "wikipedia.org", "facebook.com",
    "instagram.com", "twitter.com", "x.com", "youtube.com", "github.com",
    "duckduckgo.com", "bing.com", "google.com", "microsoft.com",
}

HR_TITLE_TERMS = (
    "hr", "human resource", "human resources", "recruiter", "recruiting",
    "recruitment", "talent acquisition", "talent partner", "people operations",
    "people ops", "staffing", "sourcer", "campus hiring", "head of people",
)

HIRING_MANAGER_TERMS = (
    "hiring manager", "engineering manager", "tech lead", "team lead",
    "vp engineering", "head of engineering", "cto", "founder", "co-founder",
    "director of engineering",
)

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,15}\b")
PHONE_CANDIDATE_RE = re.compile(
    r"(?:(?:\+|00)\d{1,3}[\s.\-]?)?(?:\(?\d{2,5}\)?[\s.\-]?)?\d{3,5}[\s.\-]?\d{4,6}"
)
PHONE_CONTEXT_RE = re.compile(
    r"\b(?:phone|ph|tel|telephone|mobile|mob|cell|call|contact|whatsapp|reach\s+us|hr)\b",
    re.I,
)


def is_generic_company_name(name: str) -> bool:
    return (name or "").strip().lower() in GENERIC_COMPANY_NAMES


def normalize_domain(url_or_domain: str) -> str:
    raw = (url_or_domain or "").strip()
    if not raw:
        return ""
    if "://" not in raw:
        raw = "https://" + raw
    parsed = urlparse(raw)
    host = (parsed.netloc or "").lower().split(":")[0]
    if host.startswith("www."):
        host = host[4:]
    return host


def is_aggregator_domain(domain: str) -> bool:
    d = (domain or "").lower()
    return any(d == agg or d.endswith("." + agg) for agg in AGGREGATOR_DOMAINS)


def classify_email_category(email: str) -> str:
    local = email.split("@")[0].lower()
    if any(local == p or local.startswith(p + ".") or local.startswith(p + "_") or local.startswith(p + "-") for p in HR_EMAIL_PREFIXES):
        return "HR"
    return "Company Contact"


def classify_contact_category(title: str, default: str = "Employee") -> str:
    low = (title or "").lower()
    if any(t in low for t in HR_TITLE_TERMS):
        return "HR"
    if any(t in low for t in HIRING_MANAGER_TERMS):
        return "Hiring Manager"
    return default


def extract_emails_from_text(text: str, company_domain: str = "") -> list[str]:
    if not text:
        return []
    found, seen = [], set()
    for match in EMAIL_RE.findall(text):
        email = match.strip().strip(".,;:)>]\"'").lower()
        if "@" not in email:
            continue
        local, domain = email.split("@", 1)
        if not local or "." not in domain:
            continue
        if any(email.endswith(ext) for ext in IGNORED_EMAIL_EXTENSIONS):
            continue
        if local.startswith(IGNORED_EMAIL_PREFIXES):
            continue
        if domain in IGNORED_EMAIL_DOMAINS and domain != company_domain:
            continue
        if email not in seen:
            seen.add(email)
            found.append(email)

    def _sort_key(em: str):
        return (
            0 if classify_email_category(em) == "HR" else 1,
            0 if company_domain and em.endswith("@" + company_domain) else 1,
            em,
        )

    return sorted(found, key=_sort_key)


def _normalize_phone(raw: str) -> str:
    stripped = raw.strip()
    cleaned = re.sub(r"[^\d+]", "", stripped)
    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]
    digits = re.sub(r"\D", "", cleaned)
    is_us_toll_free = len(digits) == 10 and digits[:3] in {"800", "888", "877", "866", "855", "844", "833"}
    if len(digits) == 10 and digits[0] in "6789" and not is_us_toll_free and not stripped.startswith("+1"):
        return f"+91-{digits}"
    if len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
        return f"+91-{digits[2:]}"
    if cleaned.startswith("+") and 10 <= len(digits) <= 15:
        return cleaned
    if 10 <= len(digits) <= 13:
        return stripped
    return ""


def _is_valid_phone_candidate(raw: str, full_text: str, start_idx: int, end_idx: int, from_tel_link: bool = False) -> bool:
    digits = re.sub(r"\D", "", raw)
    if len(digits) < 10 or len(digits) > 13:
        return False
    if len(set(digits)) <= 2:
        return False
    if digits in ("1234567890", "0123456789", "9876543210"):
        return False
    if re.match(r"^(?:19|20)\d{2}[-./]\d{2}[-./]\d{2}$", raw.strip()):
        return False
    if from_tel_link:
        return True

    has_intl_prefix = raw.strip().startswith("+")
    has_separators = any(ch in raw for ch in (" ", "-", "(", ")"))
    is_indian_mobile = (
        (len(digits) == 10 and digits[0] in "6789")
        or (len(digits) == 12 and digits.startswith("91") and digits[2] in "6789")
    )
    window = full_text[max(0, start_idx - 50):min(len(full_text), end_idx + 30)]
    has_context = bool(PHONE_CONTEXT_RE.search(window))

    if has_intl_prefix and (has_separators or is_indian_mobile or has_context):
        return True
    if is_indian_mobile and (has_separators or has_context):
        return True
    if has_context and has_separators:
        return True
    return False


def extract_phones_from_text(text: str, tel_links: list[str] | None = None) -> list[str]:
    found, seen_digits = [], set()
    for link in tel_links or []:
        raw = link.replace("tel:", "").strip()
        digits = re.sub(r"\D", "", raw)
        if _is_valid_phone_candidate(raw, raw, 0, len(raw), from_tel_link=True):
            norm = _normalize_phone(raw)
            if norm and digits[-10:] not in seen_digits:
                seen_digits.add(digits[-10:])
                found.append(norm)
    if text:
        for m in PHONE_CANDIDATE_RE.finditer(text):
            raw = m.group(0).strip()
            if not _is_valid_phone_candidate(raw, text, m.start(), m.end(), from_tel_link=False):
                continue
            digits = re.sub(r"\D", "", raw)
            norm = _normalize_phone(raw)
            if norm and digits[-10:] not in seen_digits:
                seen_digits.add(digits[-10:])
                found.append(norm)
    return found


class _ContactHTMLParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self.text_parts = []
        self.hrefs = []
        self.result_hrefs = []

    def handle_starttag(self, tag, attrs):
        tag_l = tag.lower()
        if tag_l in ("script", "style", "noscript"):
            self._skip_depth += 1
            return
        if tag_l == "a":
            attr_map = dict(attrs)
            href = (attr_map.get("href") or "").strip()
            cls = (attr_map.get("class") or "").lower()
            if href:
                self.hrefs.append(href)
                if "result__url" in cls or "result__a" in cls:
                    self.result_hrefs.append(href)

    def handle_endtag(self, tag):
        if tag.lower() in ("script", "style", "noscript") and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data):
        if self._skip_depth == 0 and data:
            self.text_parts.append(data)


def extract_emails_and_phones_from_html(html_text: str, company_domain: str = "") -> tuple[list[str], list[str]]:
    if not html_text:
        return [], []
    mailto_emails, tel_links = [], []
    try:
        parser = _ContactHTMLParser()
        parser.feed(html_text)
        parser.close()
        for href in parser.hrefs:
            low = href.lower()
            if low.startswith("mailto:"):
                mailto_emails.append(href[7:].split("?")[0].strip())
            elif low.startswith("tel:"):
                tel_links.append(href[4:].strip())
        visible_text = " ".join(parser.text_parts)
    except Exception:
        visible_text = html_text

    emails = extract_emails_from_text(" ".join(mailto_emails) + "\n" + visible_text, company_domain=company_domain)
    phones = extract_phones_from_text(visible_text, tel_links=tel_links)
    return emails, phones


def match_email_to_person(person_name: str, emails: list[str]) -> str:
    if not person_name or not emails:
        return ""
    tokens = [re.sub(r"[^a-z]", "", p.lower()) for p in person_name.split()]
    tokens = [t for t in tokens if len(t) >= 3]
    if not tokens:
        return ""
    first, last = tokens[0], (tokens[-1] if len(tokens) > 1 else "")
    for em in emails:
        local = em.split("@")[0].lower()
        if first in local and (not last or last in local or local.startswith(first)):
            return em
    return ""


# ── Optional free-tier APIs + SMTP verifier ───────────────────────────────

def apollo_org_enrich(company: str, domain: str) -> dict | None:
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
            "company": company,
            "phone": org.get("phone", ""),
            "linkedin": org.get("linkedin_url", ""),
            "employees": org.get("estimated_num_employees", ""),
            "industry": org.get("industry", ""),
        }
    except Exception:
        return None


def hunter_search(domain: str, company: str, limit: int = 10) -> list[dict]:
    if not HUNTER_API_KEY:
        return []
    try:
        r = requests.get(
            "https://api.hunter.io/v2/domain-search",
            params={"domain": domain, "api_key": HUNTER_API_KEY, "limit": limit, "type": "personal"},
            timeout=10, verify=False,
        )
        if r.status_code != 200:
            return []
        data = r.json().get("data", {})
        results = []
        for e in data.get("emails", []):
            name = f"{e.get('first_name','')} {e.get('last_name','')}".strip()
            results.append({
                "company": company, "name": name, "email": e.get("value", ""),
                "position": e.get("position") or "", "source": "hunter.io",
            })
        return results
    except Exception:
        return []


_snov_token = ""


def snov_search(domain: str, company: str, limit: int = 10) -> list[dict]:
    global _snov_token
    if not (SNOV_CLIENT_ID and SNOV_CLIENT_SECRET):
        return []
    if not _snov_token:
        try:
            r = requests.post(
                "https://api.snov.io/v1/oauth/access_token",
                data={"grant_type": "client_credentials", "client_id": SNOV_CLIENT_ID, "client_secret": SNOV_CLIENT_SECRET},
                timeout=10, verify=False,
            )
            _snov_token = r.json().get("access_token", "")
        except Exception:
            return []
    if not _snov_token:
        return []
    try:
        r = requests.post(
            "https://api.snov.io/v2/domain-emails-with-info",
            data={"access_token": _snov_token, "domain": domain, "type": "all", "limit": limit},
            timeout=12, verify=False,
        )
        if r.status_code != 200:
            return []
        out = []
        for e in r.json().get("emails", []):
            name = f"{e.get('firstName','')} {e.get('lastName','')}".strip()
            pos = e.get("currentJob", [{}])[0].get("position", "") if e.get("currentJob") else ""
            out.append({"company": company, "name": name, "email": e.get("email", ""), "position": pos, "source": "snov.io"})
        return out
    except Exception:
        return []


_PATTERNS = [
    "{first}@{domain}", "{first}.{last}@{domain}", "{first}{last}@{domain}",
    "{f}{last}@{domain}", "{first}_{last}@{domain}", "{f}.{last}@{domain}",
]


def guess_emails(first: str, last: str, domain: str) -> list[str]:
    f, l = first.lower().strip(), last.lower().strip()
    return [p.format(first=f, last=l, f=f[0], domain=domain) for p in _PATTERNS if f and l]


def verify_email_smtp(email: str, timeout: int = 5) -> bool:
    domain = email.split("@")[-1]
    try:
        import dns.resolver
        mx = str(sorted(dns.resolver.resolve(domain, "MX"), key=lambda r: r.preference)[0].exchange)
    except Exception:
        try:
            socket.gethostbyname(domain)
            return True
        except Exception:
            return False
    try:
        with smtplib.SMTP(mx, 25, timeout=timeout) as s:
            s.helo("hunter.local")
            s.mail("check@hunter.local")
            code, _ = s.rcpt(email)
            return code == 250
    except Exception:
        return True


# ── Website Discovery & Crawling ──────────────────────────────────────────

def discover_company_website_via_search(company_name: str) -> str:
    if not company_name or is_generic_company_name(company_name):
        return ""
    norm_target = re.sub(r"[^a-z0-9]", "", company_name.lower())
    try:
        cb = requests.get(
            "https://autocomplete.clearbit.com/v1/companies/suggest",
            params={"query": company_name},
            headers=HTTP_HEADERS,
            timeout=8,
        )
        if cb.status_code == 200:
            for item in cb.json() or []:
                dom = normalize_domain(item.get("domain") or "")
                item_name = re.sub(r"[^a-z0-9]", "", (item.get("name") or "").lower())
                if dom and not is_aggregator_domain(dom) and item_name:
                    if item_name == norm_target or item_name.startswith(norm_target) or norm_target in item_name:
                        return f"https://www.{dom}"
    except Exception:
        pass

    try:
        resp = requests.get(
            f"https://html.duckduckgo.com/html/?q={quote_plus(company_name + ' official website')}",
            headers=HTTP_HEADERS, timeout=10,
        )
        if resp.status_code == 200:
            parser = _ContactHTMLParser()
            parser.feed(resp.text)
            parser.close()
            for href in (parser.result_hrefs or parser.hrefs):
                cand = href
                if "uddg=" in href:
                    cand = urllib.parse.parse_qs(urlparse(href).query).get("uddg", [""])[0]
                if cand.startswith("http"):
                    dom = normalize_domain(cand)
                    if dom and not is_aggregator_domain(dom):
                        p = urlparse(cand)
                        return f"{p.scheme}://{p.netloc}"
    except Exception:
        pass
    return ""


def crawl_company_website_contacts(website_url: str, page=None) -> dict:
    result = {"domain": "", "emails": [], "phones": [], "email_sources": {}, "phone_sources": {}, "people": []}
    if not website_url:
        return result
    if not website_url.startswith("http"):
        website_url = "https://" + website_url

    parsed = urlparse(website_url)
    base_url = f"{parsed.scheme}://{parsed.netloc}"
    domain = normalize_domain(base_url)
    if not domain or is_aggregator_domain(domain):
        return result
    result["domain"] = domain

    for path in ("/", "/contact", "/contact-us", "/careers", "/jobs", "/about", "/about-us", "/team"):
        target = urllib.parse.urljoin(base_url, path)
        try:
            resp = requests.get(target, headers=HTTP_HEADERS, timeout=8, allow_redirects=True)
            if resp.status_code != 200 or "text/html" not in resp.headers.get("Content-Type", ""):
                continue
            emails, phones = extract_emails_and_phones_from_html(resp.text, company_domain=domain)
            for em in emails:
                if em not in result["emails"]:
                    result["emails"].append(em)
                    result["email_sources"][em] = f"company_website ({path})"
            for ph in phones:
                if ph not in result["phones"]:
                    result["phones"].append(ph)
                    result["phone_sources"][ph] = f"company_website ({path})"
            if len(result["emails"]) >= 5 and len(result["phones"]) >= 3:
                break
        except Exception:
            continue

    if page and not result["emails"] and not result["phones"]:
        for path in ("/contact", "/contact-us", "/"):
            try:
                page.goto(urllib.parse.urljoin(base_url, path), wait_until="domcontentloaded", timeout=20000)
                page.wait_for_timeout(1200)
                emails, phones = extract_emails_and_phones_from_html(page.content(), company_domain=domain)
                for em in emails:
                    if em not in result["emails"]:
                        result["emails"].append(em)
                        result["email_sources"][em] = f"company_website ({path})"
                for ph in phones:
                    if ph not in result["phones"]:
                        result["phones"].append(ph)
                        result["phone_sources"][ph] = f"company_website ({path})"
                if result["emails"] or result["phones"]:
                    break
            except Exception:
                continue
    return result


# ── Playwright Job Posting & LinkedIn People Extraction ───────────────────

def _clean_linkedin_profile_url(href: str) -> str:
    if not href or "/in/" not in href:
        return ""
    if href.startswith("/"):
        href = "https://www.linkedin.com" + href
    clean_path = urlparse(href).path.rstrip("/") + "/"
    return f"https://www.linkedin.com{clean_path}" if clean_path.startswith("/in/") else ""


def _clean_linkedin_company_url(href: str) -> str:
    if not href or "/company/" not in href:
        return ""
    if href.startswith("/"):
        href = "https://www.linkedin.com" + href
    m = re.search(r"(https?://(?:www\.)?linkedin\.com/company/[^/?#]+)", href)
    return m.group(1).rstrip("/") + "/" if m else ""


def _extract_company_from_title(title_text: str) -> str:
    m = re.search(r"\bat\s+(.+?)\s*(?:—|\||–|-\s+[A-Z])", title_text or "")
    if m:
        cand = m.group(1).strip()
        if cand and not is_generic_company_name(cand):
            return cand
    return ""


def _unwrap_linkedin_redirect(href: str) -> str:
    if "linkedin.com/redir/redirect" in (href or ""):
        target = urllib.parse.parse_qs(urlparse(href).query).get("url", [""])[0]
        if target:
            return target.split("?")[0]
    return href


def inspect_job_posting_page(page, job_url: str, platform: str) -> dict:
    info = {
        "company_name": "", "company_linkedin_url": "", "company_website": "",
        "hiring_team": [], "emails": [], "phones": [], "linkedin_guest_mode": False,
    }
    if not job_url:
        return info

    target_url = job_url
    if "linkedin.com" in job_url.lower():
        m_id = re.search(r"currentJobId=(\d{9,})", job_url)
        if m_id:
            target_url = f"https://www.linkedin.com/jobs/view/{m_id.group(1)}/"

    try:
        page.goto(target_url, wait_until="domcontentloaded", timeout=35000)
        page.wait_for_timeout(1800)
    except Exception:
        return info

    if "linkedin" in (platform or "").lower() or "linkedin.com" in target_url.lower():
        if any(p in page.url.lower() for p in ["/login", "/authwall", "/checkpoint"]):
            info["linkedin_guest_mode"] = True
            return info
        try:
            if page.locator("a:has-text('Sign in'), a:has-text('Join now')").count() > 0:
                info["linkedin_guest_mode"] = True
        except Exception:
            pass

        for sel in (
            "a.topcard__org-name-link", "a[href*='topcard-org-name']",
            ".job-details-jobs-unified-top-card__company-name a",
            ".jobs-unified-top-card__company-name a", "a[href*='/company/']",
        ):
            for loc in page.locator(sel).all()[:10]:
                try:
                    txt = (loc.inner_text() or "").strip()
                    comp_li = _clean_linkedin_company_url(loc.get_attribute("href") or "")
                    if comp_li and not info["company_linkedin_url"]:
                        info["company_linkedin_url"] = comp_li
                    if txt and not is_generic_company_name(txt) and not info["company_name"]:
                        info["company_name"] = txt
                    if info["company_name"] and info["company_linkedin_url"]:
                        break
                except Exception:
                    continue
            if info["company_name"] and info["company_linkedin_url"]:
                break

        if not info["company_name"]:
            try:
                info["company_name"] = _extract_company_from_title(page.title())
            except Exception:
                pass

        try:
            for hc in page.locator(".hirer-card__hirer-information, .jobs-poster__details").all():
                link = hc.locator("a[href*='/in/']").first
                if link.count() == 0:
                    continue
                li_url = _clean_linkedin_profile_url(link.get_attribute("href") or "")
                lines = [l.strip() for l in hc.inner_text().splitlines() if l.strip()]
                name = lines[0] if lines else ""
                title = lines[1] if len(lines) > 1 else "Hiring Team"
                if li_url and name:
                    info["hiring_team"].append({
                        "name": name, "title": title,
                        "category": classify_contact_category(title, default="Hiring Manager"),
                        "linkedin_url": li_url, "degree": "",
                    })
        except Exception:
            pass

    elif "naukri" in (platform or "").lower() or "naukri.com" in target_url.lower():
        for sel in ("a.comp-name", ".jd-header-comp-name a", ".styles_jd-header-comp-name__MvqAI a"):
            loc = page.locator(sel).first
            if loc.count() > 0:
                txt = (loc.inner_text() or "").strip()
                if txt and not is_generic_company_name(txt):
                    info["company_name"] = txt
                    break

    try:
        html_content = page.content()
        for m in re.findall(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', html_content, re.S | re.I):
            try:
                data = json.loads(m)
                org = data.get("hiringOrganization") if isinstance(data, dict) else None
                if isinstance(org, dict):
                    if not info["company_name"] and org.get("name") and not is_generic_company_name(org["name"]):
                        info["company_name"] = org["name"].strip()
                    same_as = org.get("sameAs") or org.get("url") or ""
                    if same_as and not info["company_website"] and not is_aggregator_domain(normalize_domain(same_as)):
                        info["company_website"] = same_as
            except Exception:
                continue
        info["emails"], info["phones"] = extract_emails_and_phones_from_html(html_content)
    except Exception:
        pass
    return info


def _find_linkedin_company_url(page, company_name: str) -> str:
    if not company_name or is_generic_company_name(company_name):
        return ""
    try:
        page.goto(f"https://www.linkedin.com/search/results/companies/?keywords={urllib.parse.quote(company_name)}", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(1800)
        for a in page.locator("a[href*='/company/']").all():
            li_url = _clean_linkedin_company_url(a.get_attribute("href") or "")
            if li_url:
                return li_url
    except Exception:
        pass
    return ""


def _extract_company_website_from_linkedin_about(page, company_linkedin_url: str) -> str:
    if not company_linkedin_url:
        return ""
    for suffix in ("/about/", "/"):
        try:
            page.goto(company_linkedin_url.rstrip("/") + suffix, wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(1500)
            if any(p in page.url.lower() for p in ["/login", "/authwall", "/checkpoint"]):
                continue
            for a in page.locator(
                "a[data-tracking-control-name*='website'], a[href*='redir/redirect'], "
                "section a[href^='http'], .org-page-details-module__card-spacing a[href^='http']"
            ).all():
                href = _unwrap_linkedin_redirect((a.get_attribute("href") or "").strip())
                dom = normalize_domain(href)
                if dom and not is_aggregator_domain(dom):
                    return href
        except Exception:
            continue
    return ""


def _parse_linkedin_person_cards(page, limit: int, default_category: str) -> list[dict]:
    people, seen_urls = [], set()
    for a in page.locator("a[href*='/in/']").all():
        if len(people) >= limit:
            break
        try:
            li_url = _clean_linkedin_profile_url(a.get_attribute("href") or "")
            if not li_url or li_url in seen_urls:
                continue
            card = a.locator("xpath=ancestor::li[1]")
            card_text = card.first.inner_text().strip() if card.count() > 0 else a.inner_text().strip()
            lines = [l.strip() for l in card_text.splitlines() if l.strip()]
            name = ""
            for ln in lines:
                low_ln = ln.lower()
                if "linkedin member" in low_ln:
                    name = ""
                    break
                if (
                    re.match(r"^(•\s*)?(1st|2nd|3rd\+?)$", ln, re.I)
                    or low_ln in ("view", "connect", "message", "follow", "pending")
                    or any(tok in low_ln for tok in ("follows this page", "followers", "mutual connection", "connections"))
                ):
                    continue
                name = re.sub(r"\s*•\s*(1st|2nd|3rd\+?)$", "", ln, flags=re.I).strip()
                break
            if not name or len(name) < 2:
                continue
            deg_m = re.search(r"\b(1st|2nd|3rd\+?)\b", card_text)
            degree = deg_m.group(1) if deg_m else ""
            title = ""
            for ln in lines[1:]:
                if re.match(r"^(•\s*)?(1st|2nd|3rd\+?)$", ln, re.I) or ln.lower() in ("connect", "message", "follow", "pending", "view profile"):
                    continue
                if ln != name:
                    title = ln
                    break
            seen_urls.add(li_url)
            people.append({
                "name": name, "title": title,
                "category": classify_contact_category(title, default=default_category),
                "linkedin_url": li_url, "degree": degree,
            })
        except Exception:
            continue
    return people


def extract_linkedin_people_for_company(page, company_name: str, company_linkedin_url: str, extract_cfg: dict, limiter: SafeRateLimiter | None = None) -> list[dict]:
    limiter = limiter or SafeRateLimiter()
    max_hr = min(int(extract_cfg.get("max_hr_per_company", 5)), limiter.max_profiles_per_co)
    max_emp = min(int(extract_cfg.get("max_employees_per_company", 5)), limiter.max_profiles_per_co)
    hr_keywords = extract_cfg.get("hr_search_keywords") or ["HR", "Recruiter", "Talent Acquisition"]
    emp_keywords = extract_cfg.get("employee_search_keywords") or ["Software Engineer", "Tech Lead"]
    collected, seen_urls = [], set()

    def _collect(url: str, cap: int, default_cat: str):
        if not limiter.before_request("linkedin_contacts", scale=0.8):
            return
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1600)
            if not limiter.check_page("linkedin_contacts", page):
                return
            if any(p in page.url.lower() for p in ["/login", "/authwall", "/checkpoint"]):
                limiter.trip("linkedin_contacts", "authwall")
                return
            page.mouse.wheel(0, 1200)
            page.wait_for_timeout(800)
            for p_item in _parse_linkedin_person_cards(page, cap * 2, default_cat):
                if p_item["linkedin_url"] not in seen_urls:
                    seen_urls.add(p_item["linkedin_url"])
                    collected.append(p_item)
        except Exception:
            pass

    if company_linkedin_url:
        base_people = company_linkedin_url.rstrip("/") + "/people/"
        _collect(f"{base_people}?keywords={urllib.parse.quote(' OR '.join(hr_keywords[:3]))}", max_hr, "HR")
        _collect(f"{base_people}?keywords={urllib.parse.quote(' OR '.join(emp_keywords[:3]))}", max_emp, "Employee")
    elif company_name and not is_generic_company_name(company_name):
        for kw in hr_keywords[:2]:
            _collect(f"https://www.linkedin.com/search/results/people/?keywords={urllib.parse.quote(f'{company_name} {kw}')}", max_hr, "HR")
        for kw in emp_keywords[:2]:
            _collect(f"https://www.linkedin.com/search/results/people/?keywords={urllib.parse.quote(f'{company_name} {kw}')}", max_emp, "Employee")

    return (
        [p for p in collected if p["category"] in ("HR", "Hiring Manager")][:max_hr]
        + [p for p in collected if p["category"] == "Employee"][:max_emp]
    )


def extract_linkedin_profile_contact_info(page, profile_url: str, company_domain: str = "", limiter: SafeRateLimiter | None = None) -> dict:
    result = {"email": "", "email_source": "", "phone": "", "phone_source": "", "degree": ""}
    if not profile_url:
        return result
    if limiter and not limiter.before_request("linkedin_contacts", scale=0.8):
        return result
    try:
        page.goto(profile_url, wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(1400)
        if limiter and not limiter.check_page("linkedin_contacts", page):
            return result
        if any(p in page.url.lower() for p in ["/login", "/authwall", "/checkpoint"]):
            if limiter:
                limiter.trip("linkedin_contacts", "authwall")
            return result
        body_text = page.locator("body").inner_text()
        deg_m = re.search(r"\b(1st|2nd|3rd\+?)\b", body_text[:1500])
        if deg_m:
            result["degree"] = deg_m.group(1)
        bio_emails = extract_emails_from_text(body_text, company_domain=company_domain)
        bio_phones = extract_phones_from_text(body_text)
        if bio_emails:
            result["email"], result["email_source"] = bio_emails[0], "linkedin_bio"
        if bio_phones:
            result["phone"], result["phone_source"] = bio_phones[0], "linkedin_bio"

        page.goto(profile_url.rstrip("/") + "/overlay/contact-info/", wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(1200)
        modal = page.locator("div[role='dialog'], .artdeco-modal").first
        modal_html = modal.inner_html() if modal.count() > 0 else page.content()
        c_emails, c_phones = extract_emails_and_phones_from_html(modal_html, company_domain=company_domain)
        if c_emails:
            result["email"], result["email_source"] = c_emails[0], "linkedin_contact_info"
        if c_phones:
            result["phone"], result["phone_source"] = c_phones[0], "linkedin_contact_info"
    except Exception:
        pass
    return result


# ── High-level runners ────────────────────────────────────────────────────

def load_csv_contacts() -> list[dict]:
    rows = load_companies()
    results = []
    for r in rows:
        if r.get("email"):
            save_contact(
                company=r["company"], name="Hiring Team", email=r["email"],
                position="HR / Hiring", source="companies.csv", category="HR",
                company_domain=normalize_domain(r.get("website", "")),
                notes=f"Website: {r.get('website', '')}", sync_exports=False,
            )
            results.append({"company": r["company"], "name": "Hiring Team", "email": r["email"], "position": "HR / Hiring", "source": "companies.csv"})
    _sync_contacts_exports()
    return results


def linkedin_hr_url(company: str) -> str:
    q = quote_plus(f'"{company}" "talent acquisition" OR "recruiter" OR "HR"')
    return f"https://www.linkedin.com/search/results/people/?keywords={q}"


def find_contacts_for_company(
    company: str,
    domain: str = "",
    careers_url: str = "",
    job_role: str = "",
    job_url: str = "",
    platform: str = "",
    page=None,
    has_linkedin_session: bool = False,
    extract_cfg: dict | None = None,
    limiter: SafeRateLimiter | None = None,
) -> list[dict]:
    extract_cfg = extract_cfg or load_pipeline_config().get("contact_extraction", {})
    limiter = limiter or SafeRateLimiter()
    found_records = []

    posting_info = {"company_name": "", "company_linkedin_url": "", "company_website": "", "hiring_team": [], "emails": [], "phones": [], "linkedin_guest_mode": False}
    if page and job_url:
        posting_info = inspect_job_posting_page(page, job_url, platform)
        if posting_info["company_name"] and is_generic_company_name(company):
            company = posting_info["company_name"]
            update_job_company(job_url, company)
            print(f"    [+] Resolved company name: {company}")

    if not company or is_generic_company_name(company):
        return []

    li_auth = has_linkedin_session and not posting_info.get("linkedin_guest_mode", False)
    company_linkedin_url = posting_info.get("company_linkedin_url", "")
    if page and li_auth and not company_linkedin_url:
        company_linkedin_url = _find_linkedin_company_url(page, company)

    company_website = careers_url or posting_info.get("company_website", "")
    if page and company_linkedin_url and not company_website:
        company_website = _extract_company_website_from_linkedin_about(page, company_linkedin_url)
    if not company_website and domain:
        company_website = f"https://{domain}"
    if not company_website and extract_cfg.get("crawl_company_website", True):
        company_website = discover_company_website_via_search(company)

    site_data = {"domain": "", "emails": [], "phones": [], "email_sources": {}, "phone_sources": {}}
    if company_website and extract_cfg.get("crawl_company_website", True):
        site_data = crawl_company_website_contacts(company_website, page=page)

    eff_domain = domain or site_data["domain"] or normalize_domain(company_website)

    # Optional free-tier APIs
    if APOLLO_API_KEY and eff_domain:
        org = apollo_org_enrich(company, eff_domain)
        if org and org.get("phone"):
            save_contact(
                company=company, name=f"{company} Main Phone", phone=org["phone"],
                phone_source="apollo.io", linkedin_url=org.get("linkedin", ""),
                position="Company Contact", source="apollo.io", category="Company Contact",
                company_domain=eff_domain, job_role=job_role, job_url=job_url, sync_exports=False,
            )

    if HUNTER_API_KEY and eff_domain:
        for c in hunter_search(eff_domain, company):
            save_contact(
                company=company, name=c["name"], email=c["email"], email_source="hunter.io",
                position=c["position"], source="hunter.io",
                category=classify_contact_category(c["position"], default="Employee"),
                company_domain=eff_domain, job_role=job_role, job_url=job_url, sync_exports=False,
            )

    if SNOV_CLIENT_ID and SNOV_CLIENT_SECRET and eff_domain:
        for c in snov_search(eff_domain, company):
            save_contact(
                company=company, name=c["name"], email=c["email"], email_source="snov.io",
                position=c["position"], source="snov.io",
                category=classify_contact_category(c["position"], default="Employee"),
                company_domain=eff_domain, job_role=job_role, job_url=job_url, sync_exports=False,
            )

    all_emails = list(posting_info["emails"])
    email_sources = {em: "job_posting" for em in posting_info["emails"]}
    for em in site_data["emails"]:
        if em not in all_emails:
            all_emails.append(em)
            email_sources[em] = site_data["email_sources"].get(em, "company_website")

    all_phones = list(posting_info["phones"])
    phone_sources = {ph: "job_posting" for ph in posting_info["phones"]}
    for ph in site_data["phones"]:
        if ph not in all_phones:
            all_phones.append(ph)
            phone_sources[ph] = site_data["phone_sources"].get(ph, "company_website")

    people = list(posting_info["hiring_team"])
    if page and li_auth and extract_cfg.get("extract_linkedin_people", True) and not limiter.is_tripped("linkedin_contacts"):
        li_people = extract_linkedin_people_for_company(page, company, company_linkedin_url, extract_cfg, limiter=limiter)
        seen_li = {p["linkedin_url"] for p in people}
        for lp in li_people:
            if lp["linkedin_url"] not in seen_li:
                seen_li.add(lp["linkedin_url"])
                people.append(lp)

    matched_emails = set()
    for person in people:
        p_email, p_email_src, p_phone, p_phone_src, p_deg = "", "", "", "", person.get("degree", "")
        if page and li_auth and extract_cfg.get("extract_linkedin_contact_info", True) and not limiter.is_tripped("linkedin_contacts"):
            cinfo = extract_linkedin_profile_contact_info(page, person["linkedin_url"], company_domain=eff_domain, limiter=limiter)
            p_email, p_email_src = cinfo["email"], cinfo["email_source"]
            p_phone, p_phone_src = cinfo["phone"], cinfo["phone_source"]
            if cinfo["degree"]:
                p_deg = cinfo["degree"]
        if not p_email:
            matched = match_email_to_person(person["name"], all_emails)
            if matched:
                p_email, p_email_src = matched, email_sources.get(matched, "company_website")
                matched_emails.add(matched)

        save_contact(
            company=company, name=person["name"], email=p_email, email_source=p_email_src,
            phone=p_phone, phone_source=p_phone_src, linkedin_url=person["linkedin_url"],
            position=person.get("title", ""), source="linkedin", category=person["category"],
            company_domain=eff_domain, job_role=job_role, job_url=job_url,
            connection_degree=p_deg, notes=f"Company LinkedIn: {company_linkedin_url}" if company_linkedin_url else "",
            sync_exports=False,
        )
        found_records.append({"company": company, "name": person["name"], "email": p_email, "phone": p_phone, "linkedin_url": person["linkedin_url"], "category": person["category"]})

    unmatched_emails = [em for em in all_emails if em not in matched_emails]
    for i in range(max(len(unmatched_emails), len(all_phones))):
        em = unmatched_emails[i] if i < len(unmatched_emails) else ""
        ph = all_phones[i] if i < len(all_phones) else ""
        if not em and not ph:
            continue
        cat = classify_email_category(em) if em else "Company Contact"
        label = f"{company} {cat}" if cat == "HR" else f"{company} Contact"
        save_contact(
            company=company, name=label, email=em, email_source=email_sources.get(em, "") if em else "",
            phone=ph, phone_source=phone_sources.get(ph, "") if ph else "",
            position="Extracted Company Contact", source="website", category=cat,
            company_domain=eff_domain, job_role=job_role, job_url=job_url,
            notes=f"Website: {company_website}" if company_website else "", sync_exports=False,
        )
        found_records.append({"company": company, "name": label, "email": em, "phone": ph, "linkedin_url": "", "category": cat})

    _sync_contacts_exports()
    print(f"    [+] {company}: {len(people)} LinkedIn people, {len(all_emails)} email(s), {len(all_phones)} phone(s)")
    return found_records


def extract_from_scraped_jobs(
    target_company: str | None = None,
    max_companies: int | None = None,
    headless: bool = True,
) -> list[dict]:
    cfg = load_pipeline_config()
    extract_cfg = cfg.get("contact_extraction", {})
    limiter = SafeRateLimiter(cfg.get("safety", {}))
    req_limit = max_companies or int(extract_cfg.get("max_companies_per_run", 10))
    limit = min(req_limit, limiter.max_companies_crawl) if limiter.enabled else req_limit

    targets = []
    if target_company:
        targets = [{"company": target_company.strip(), "title": "", "url": "", "source": ""}]
    else:
        seen = set()
        for j in get_jobs(unapplied_only=False):
            u = (j.get("url") or "").strip()
            co = (j.get("company") or "").strip()
            if not u or ("search" in u and "currentJobId=" not in u):
                continue
            key = u if is_generic_company_name(co) else co.lower()
            if key not in seen:
                seen.add(key)
                targets.append(j)
            if len(targets) >= limit:
                break

    if not targets:
        print("[i] No scraped job targets found.")
        return []

    li_state = SESSIONS_DIR / "linkedin_state.json"
    storage_state = None
    if li_state.exists():
        try:
            storage_state = json.loads(li_state.read_text(encoding="utf-8"))
        except Exception:
            pass

    all_found = []
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        launch_args = ["--disable-blink-features=AutomationControlled", "--no-sandbox"]
        try:
            browser = p.chromium.launch(channel="chrome", headless=headless, args=launch_args)
        except Exception:
            browser = p.chromium.launch(headless=headless, args=launch_args)
        ctx = browser.new_context(storage_state=storage_state, user_agent=pick_user_agent(), viewport={"width": 1280, "height": 800})
        page = ctx.new_page()

        for idx, t in enumerate(targets, 1):
            print(f"[{idx}/{len(targets)}] Extracting contacts for {t.get('company') or 'Target'} | {t.get('title','')[:45]}")
            all_found.extend(find_contacts_for_company(
                company=t.get("company", ""),
                job_role=t.get("title", ""),
                job_url=t.get("url", ""),
                platform=t.get("source", ""),
                page=page,
                has_linkedin_session=storage_state is not None,
                extract_cfg=extract_cfg,
                limiter=limiter,
            ))
            limiter.wait_jitter("contact_company", scale=0.6)
        browser.close()

    return all_found


def extract_and_connect_outreach(
    target_company: str | None = None,
    max_companies: int | None = None,
    connect_linkedin: bool | None = None,
    connect_mode: str | None = None,
    connect_limit: int | None = None,
    headless: bool = True,
) -> dict:
    """Extract HR & employee contacts for target companies, then send LinkedIn connection requests."""
    cfg = load_pipeline_config()
    extract_cfg = cfg.get("contact_extraction", {})
    li_cfg = cfg.get("linkedin_outreach", {})
    do_connect = bool(extract_cfg.get("auto_connect_linkedin", True)) if connect_linkedin is None else bool(connect_linkedin)
    eff_mode = connect_mode or extract_cfg.get("connect_mode") or (
        "auto" if li_cfg.get("mode", "auto") == "auto" else "auto"
    )

    found = extract_from_scraped_jobs(
        target_company=target_company,
        max_companies=max_companies,
        headless=headless,
    )
    connect_stats = {"connected": 0, "messaged": 0, "previewed": 0, "skipped": 0, "failed": 0}
    if do_connect:
        from linkedin_outreach import run_outreach
        connect_stats = run_outreach(
            mode=eff_mode,
            action="connect",
            category="all",
            company=target_company,
            limit=connect_limit,
            headless=headless,
        )
    return {"contacts_extracted": len(found), "linkedin_connect": connect_stats}


def run_all(categories: list[str] | None = None, include_scraped_jobs: bool = True, max_companies: int = 10) -> int:
    csv_contacts = load_csv_contacts()
    total = len(csv_contacts)

    if include_scraped_jobs:
        total += len(extract_from_scraped_jobs(max_companies=max_companies))

    companies = load_companies(categories)[:max_companies]
    from playwright.sync_api import sync_playwright
    li_state = SESSIONS_DIR / "linkedin_state.json"
    storage_state = json.loads(li_state.read_text(encoding="utf-8")) if li_state.exists() else None

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome", headless=True, args=["--disable-blink-features=AutomationControlled", "--no-sandbox"])
        except Exception:
            browser = p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled", "--no-sandbox"])
        ctx = browser.new_context(storage_state=storage_state, user_agent=HTTP_HEADERS["User-Agent"], viewport={"width": 1280, "height": 800})
        page = ctx.new_page()
        for co in companies:
            web = co.get("website", "")
            dom = normalize_domain(web)
            total += len(find_contacts_for_company(
                company=co["company"], domain=dom, careers_url=web,
                page=page, has_linkedin_session=storage_state is not None,
            ))
        browser.close()

    return total


def show_contacts(company: str | None = None, uncontacted_only: bool = False):
    rows = get_contacts(company, uncontacted_only)
    if not rows:
        print("[contacts] No contacts found.")
        return
    try:
        from rich.console import Console
        from rich.table import Table
        from rich import box
        t = Table(box=box.ROUNDED, border_style="cyan")
        t.add_column("#", width=4)
        t.add_column("Company", style="cyan")
        t.add_column("Name")
        t.add_column("Category", style="yellow")
        t.add_column("Email", style="green")
        t.add_column("Phone", style="magenta")
        t.add_column("Status")
        for i, r in enumerate(rows[:50], 1):
            t.add_row(str(i), r["company"], r["name"], r.get("category", ""), r.get("email", ""), r.get("phone", ""), r.get("outreach_status", ""))
        Console().print(t)
    except ImportError:
        for i, r in enumerate(rows[:50], 1):
            print(f"[{i}] {r['company']} | {r['name']} ({r.get('category','')}) | {r.get('email','')} | {r.get('phone','')} | {r.get('outreach_status','')}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Extract HR, employee, email, and phone contacts and send LinkedIn connection requests.")
    parser.add_argument("--company", default=None)
    parser.add_argument("--max-companies", type=int, default=10)
    parser.add_argument("--visible", action="store_true")
    parser.add_argument("--csv-only", action="store_true")
    parser.add_argument("--no-connect", action="store_true", help="Skip automatic LinkedIn Connect requests after extraction")
    parser.add_argument("--connect-mode", choices=["auto", "review"], default="auto")
    args = parser.parse_args()
    if args.csv_only:
        print(f"Loaded {len(load_csv_contacts())} CSV contacts")
    else:
        print(extract_and_connect_outreach(
            target_company=args.company,
            max_companies=args.max_companies,
            connect_linkedin=not args.no_connect,
            connect_mode=args.connect_mode,
            headless=not args.visible,
        ))
