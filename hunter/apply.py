"""
Auto-apply engine using Selenium (undetected Chrome).

Supports:
  - Indeed Easy Apply   (most reliable — applies as guest with resume upload)
  - LinkedIn Easy Apply (requires being logged in — semi-auto mode)
  - Greenhouse ATS      (direct form submission via API)

Always runs in DRY RUN by default. Pass confirm=True to actually submit.
"""
import os, time, json, random
import requests, urllib3
from config import (
    YOUR_NAME, YOUR_EMAIL, YOUR_PHONE, RESUME_PDF,
    YOUR_ROLE, YOUR_COLLEGE,
)
from tracker import mark_applied, log, get_jobs

urllib3.disable_warnings()


# ── Selenium bootstrap ─────────────────────────────────────────────────────

def _get_driver(headless: bool = False):
    """Return an undetected Chrome WebDriver."""
    try:
        import undetected_chromedriver as uc
        opts = uc.ChromeOptions()
        if headless:
            opts.add_argument("--headless=new")
        opts.add_argument("--no-sandbox")
        opts.add_argument("--disable-dev-shm-usage")
        driver = uc.Chrome(options=opts)
        driver.implicitly_wait(8)
        return driver
    except Exception as e:
        print(f"[apply] Chrome driver error: {e}")
        print("  Install Chrome browser if not present, then: pip3 install undetected-chromedriver")
        return None


def _wait(lo: float = 1.5, hi: float = 3.0):
    time.sleep(random.uniform(lo, hi))


# ── Indeed Easy Apply ──────────────────────────────────────────────────────

def apply_indeed(job_url: str, driver=None, confirm: bool = False) -> bool:
    """
    Apply to an Indeed job.
    - Opens the job page
    - Clicks 'Easy Apply' / 'Apply now'
    - Fills name, email, phone
    - Uploads resume PDF
    - Submits (only if confirm=True)
    """
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.common.exceptions import TimeoutException, NoSuchElementException

    own_driver = driver is None
    if own_driver:
        driver = _get_driver(headless=False)
    if not driver:
        return False

    print(f"\n[apply→indeed] {'DRY RUN — ' if not confirm else ''}Opening: {job_url[:80]}")

    try:
        driver.get(job_url)
        _wait(2, 4)

        wait = WebDriverWait(driver, 12)

        # click Apply / Easy Apply button
        apply_btn = None
        for selector in [
            "//button[contains(.,'Apply now')]",
            "//button[contains(.,'Easy Apply')]",
            "//a[contains(.,'Apply now')]",
            "//span[contains(.,'Apply now')]",
        ]:
            try:
                apply_btn = wait.until(EC.element_to_be_clickable((By.XPATH, selector)))
                break
            except TimeoutException:
                continue

        if not apply_btn:
            print("  [skip] No 'Apply' button found — may require login or external redirect")
            return False

        title_el = None
        try:
            title_el = driver.find_element(By.CSS_SELECTOR, "h1.jobsearch-JobInfoHeader-title")
        except NoSuchElementException:
            pass
        job_title = title_el.text.strip() if title_el else "Unknown Role"

        if confirm:
            apply_btn.click()
            _wait(2, 3)
        else:
            print(f"  [dry run] Would click '{apply_btn.text.strip()}'")

        # fill name
        for field_id in ["applicant.name", "input-applicant.name", "name"]:
            try:
                el = driver.find_element(By.ID, field_id)
                if confirm:
                    el.clear()
                    el.send_keys(YOUR_NAME)
                else:
                    print(f"  [dry run] Would fill name='{YOUR_NAME}' in #{field_id}")
                break
            except NoSuchElementException:
                pass

        # fill email
        for field_id in ["applicant.emailAddress", "input-applicant.emailAddress", "email"]:
            try:
                el = driver.find_element(By.ID, field_id)
                if confirm:
                    el.clear()
                    el.send_keys(YOUR_EMAIL)
                else:
                    print(f"  [dry run] Would fill email='{YOUR_EMAIL}' in #{field_id}")
                break
            except NoSuchElementException:
                pass

        # fill phone
        for field_id in ["applicant.phoneNumber", "input-applicant.phoneNumber", "phone"]:
            try:
                el = driver.find_element(By.ID, field_id)
                if confirm:
                    el.clear()
                    el.send_keys(YOUR_PHONE)
                else:
                    print(f"  [dry run] Would fill phone='{YOUR_PHONE}' in #{field_id}")
                break
            except NoSuchElementException:
                pass

        # upload resume
        if RESUME_PDF and os.path.exists(RESUME_PDF):
            try:
                upload = driver.find_element(By.CSS_SELECTOR, "input[type='file']")
                if confirm:
                    upload.send_keys(os.path.abspath(RESUME_PDF))
                    _wait(1, 2)
                else:
                    print(f"  [dry run] Would upload resume: {RESUME_PDF}")
            except NoSuchElementException:
                print("  [warn] No file upload found on this page")
        else:
            print(f"  [warn] Resume PDF not found at {RESUME_PDF}")

        # submit
        for selector in [
            "//button[contains(.,'Submit')]",
            "//button[contains(.,'Continue')]",
            "//button[@type='submit']",
        ]:
            try:
                btn = driver.find_element(By.XPATH, selector)
                if confirm:
                    btn.click()
                    _wait(2, 3)
                    print(f"  [✓] Submitted: {job_title}")
                    return True
                else:
                    print(f"  [dry run] Would click '{btn.text.strip()}'")
                    print(f"  [dry run] Application for '{job_title}' ready — run with confirm=True to submit")
                    return True
            except NoSuchElementException:
                continue

        print("  [warn] Submit button not found — page may have changed")
        return False

    except Exception as e:
        print(f"  [error] {e}")
        return False
    finally:
        if own_driver and driver:
            driver.quit()


# ── LinkedIn Easy Apply ────────────────────────────────────────────────────

def apply_linkedin(job_url: str, confirm: bool = False) -> bool:
    """
    LinkedIn Easy Apply — opens the job page in Chrome.
    Requires being logged in to LinkedIn in Chrome.
    Semi-automated: fills what it can, pauses for human review before submit.
    """
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.common.exceptions import TimeoutException

    driver = _get_driver(headless=False)  # always visible for LinkedIn
    if not driver:
        return False

    print(f"\n[apply→linkedin] Opening: {job_url[:80]}")
    print("  NOTE: LinkedIn Easy Apply requires you to be logged in to Chrome.")

    try:
        driver.get(job_url)
        _wait(3, 5)

        wait = WebDriverWait(driver, 15)
        try:
            btn = wait.until(EC.element_to_be_clickable(
                (By.CSS_SELECTOR, "button.jobs-apply-button, button[aria-label*='Easy Apply']")
            ))
            print(f"  Found 'Easy Apply' button: {btn.text.strip()}")
            if confirm:
                btn.click()
                _wait(2, 3)
                print("  Chrome is open — complete any remaining fields and submit manually.")
                input("  Press ENTER here when done (or Ctrl+C to cancel)…")
            else:
                print("  [dry run] Would click Easy Apply. Run with confirm=True.")
        except TimeoutException:
            print("  [skip] No Easy Apply button — job may require external application.")
        return True
    except Exception as e:
        print(f"  [error] {e}")
        return False
    finally:
        if driver:
            driver.quit()


# ── Greenhouse ATS (API-based, no Selenium needed) ─────────────────────────

def apply_greenhouse(job_id: str, board_token: str, confirm: bool = False) -> bool:
    """
    Submit directly to a Greenhouse ATS job via their public API.
    job_id: the numeric ID from the job URL
    board_token: company slug (e.g. 'thoughtworks')
    """
    if not os.path.exists(RESUME_PDF):
        print(f"[apply→greenhouse] Resume not found: {RESUME_PDF}")
        return False

    url = f"https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs/{job_id}"
    r = requests.get(url, timeout=10)
    if r.status_code != 200:
        print(f"[apply→greenhouse] Job not found: {board_token}/{job_id}")
        return False

    job = r.json()
    title = job.get("title", "Unknown")
    print(f"\n[apply→greenhouse] {'DRY RUN — ' if not confirm else ''}{title} @ {board_token}")

    payload = {
        "first_name": YOUR_NAME.split()[0],
        "last_name":  " ".join(YOUR_NAME.split()[1:]) or ".",
        "email":      YOUR_EMAIL,
        "phone":      YOUR_PHONE,
        "resume":     open(RESUME_PDF, "rb"),
    }
    print(f"  Payload: {list(payload.keys())}")

    if not confirm:
        print("  [dry run] Would POST to Greenhouse API. Run with confirm=True to submit.")
        return True

    try:
        resp = requests.post(
            f"https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs/{job_id}",
            files={"resume": open(RESUME_PDF, "rb")},
            data={
                "first_name": YOUR_NAME.split()[0],
                "last_name":  " ".join(YOUR_NAME.split()[1:]),
                "email":      YOUR_EMAIL,
                "phone":      YOUR_PHONE,
            },
            timeout=20,
        )
        if resp.status_code in (200, 201):
            print(f"  [✓] Applied via Greenhouse API")
            return True
        else:
            print(f"  [error] {resp.status_code}: {resp.text[:200]}")
            return False
    except Exception as e:
        print(f"  [error] {e}")
        return False


# ── Batch auto-apply from DB ───────────────────────────────────────────────

def batch_apply(source_filter: str | None = None, limit: int = 10,
                confirm: bool = False) -> dict:
    """
    Apply to unapplied jobs from the DB.
    Only targets jobs with direct apply URLs (Indeed/LinkedIn Easy Apply).
    """
    jobs = get_jobs(unapplied_only=True)
    if source_filter:
        jobs = [j for j in jobs if source_filter in j.get("source", "")]

    # filter to real job pages (not search links)
    applicable = [
        j for j in jobs
        if j["url"].startswith("http")
        and "search" not in j["url"]
        and j["url"] not in ("", "#")
    ][:limit]

    if not applicable:
        print("[apply] No applicable jobs found in DB. Run 'python3 main.py jobs' first.")
        return {}

    results = {"attempted": 0, "success": 0, "skipped": 0}
    driver = _get_driver(headless=False)

    try:
        for job in applicable:
            url  = job["url"]
            co   = job["company"]
            title= job["title"]
            src  = job["source"]
            print(f"\n{'═'*60}")
            print(f"  {title} @ {co}  [{src}]")
            print(f"  {url[:70]}")

            results["attempted"] += 1
            ok = False

            if "indeed" in url or "indeed" in src:
                ok = apply_indeed(url, driver=driver, confirm=confirm)
            elif "linkedin" in url or "linkedin" in src:
                ok = apply_linkedin(url, confirm=confirm)
            else:
                print(f"  [skip] Unknown source — open manually: {url}")
                results["skipped"] += 1
                continue

            if ok and confirm:
                mark_applied(url)
                log(co, "Applied", "", f"auto-apply via {src}", url)
                results["success"] += 1

    finally:
        if driver:
            try:
                driver.quit()
            except Exception:
                pass

    print(f"\n[apply] Done — attempted={results['attempted']}, "
          f"success={results['success']}, skipped={results['skipped']}")
    return results