#!/usr/bin/env python3
"""
rate_limiter.py - Safer-limit throttling, human-like jitter, and anti-block circuit breaker.
Prevents automated scraping/crawling from triggering rate-limits, CAPTCHAs, or account locks.
"""

import random
import time

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
]

BLOCK_MARKERS = (
    "just a moment",
    "additional verification",
    "verify you are human",
    "unusual traffic",
    "too many requests",
    "access denied",
    "security verification",
    "please complete the security check",
    "captcha",
    "/authwall",
    "/checkpoint",
)


def pick_user_agent() -> str:
    """Return a realistic desktop browser User-Agent string."""
    return random.choice(USER_AGENTS)


def detect_block(url_or_title: str = "", body_text: str = "", status_code: int = 200) -> str:
    """Return a short reason string if a response/page indicates blocking or rate-limiting."""
    if status_code in (403, 429, 999):
        return f"HTTP {status_code}"
    combined = f"{url_or_title or ''} {(body_text or '')[:2000]}".lower()
    for marker in BLOCK_MARKERS:
        if marker in combined:
            return marker
    return ""


class SafeRateLimiter:
    """Per-platform request counter, randomized jitter, and automatic block circuit breaker."""

    def __init__(self, safety_cfg: dict | None = None):
        cfg = safety_cfg or {}
        self.enabled = bool(cfg.get("enabled", True))
        self.min_delay = max(0.2, float(cfg.get("min_delay_sec", 2.0)))
        self.max_delay = max(self.min_delay, float(cfg.get("max_delay_sec", 4.5)))
        self.max_requests = max(1, int(cfg.get("max_requests_per_platform_run", 18)))
        self.max_jobs_cap = max(1, int(cfg.get("max_jobs_per_platform_cap", 8)))
        self.max_companies_crawl = max(1, int(cfg.get("max_companies_crawl_per_run", 8)))
        self.max_profiles_per_co = max(1, int(cfg.get("max_profiles_per_company", 6)))
        self.cooldown_sec = max(1.0, float(cfg.get("cooldown_on_block_sec", 15)))
        self._counts: dict[str, int] = {}
        self._tripped: dict[str, str] = {}
        self._last_ts: dict[str, float] = {}

    def cap_job_target(self, requested: int) -> int:
        if not self.enabled:
            return max(0, int(requested))
        return min(max(0, int(requested)), self.max_jobs_cap)

    def can_request(self, platform: str) -> bool:
        key = (platform or "default").lower()
        if key in self._tripped:
            return False
        if not self.enabled:
            return True
        return self._counts.get(key, 0) < self.max_requests

    def is_tripped(self, platform: str) -> bool:
        return (platform or "default").lower() in self._tripped

    def trip(self, platform: str, reason: str, do_cooldown: bool = False) -> None:
        key = (platform or "default").lower()
        if key not in self._tripped:
            self._tripped[key] = reason
            print(f"[safety] Circuit breaker tripped for '{key}' ({reason}) — pausing requests on this source.")
        if do_cooldown and self.enabled:
            time.sleep(min(self.cooldown_sec, 30.0))

    def wait_jitter(self, platform: str = "default", scale: float = 1.0) -> None:
        if not self.enabled:
            return
        key = (platform or "default").lower()
        now = time.monotonic()
        prev = self._last_ts.get(key)
        delay = random.uniform(self.min_delay, self.max_delay) * max(0.25, scale)
        if prev is not None:
            elapsed = now - prev
            if elapsed < delay:
                time.sleep(delay - elapsed)
        else:
            time.sleep(min(delay * 0.4, 1.5))
        self._last_ts[key] = time.monotonic()

    def before_request(self, platform: str, scale: float = 1.0) -> bool:
        """Wait politely and increment counter; returns False if cap or circuit breaker reached."""
        key = (platform or "default").lower()
        if not self.can_request(key):
            return False
        self.wait_jitter(key, scale=scale)
        self._counts[key] = self._counts.get(key, 0) + 1
        return True

    def check_page(self, platform: str, page, status_code: int = 200) -> bool:
        """Inspect a Playwright page for blocks; returns True if safe, False if blocked."""
        try:
            title = page.title() or ""
            url = page.url or ""
            body = page.locator("body").inner_text()[:2000] if page.locator("body").count() > 0 else ""
        except Exception:
            return True
        reason = detect_block(f"{url} {title}", body, status_code=status_code)
        if reason:
            self.trip(platform, reason, do_cooldown=False)
            return False
        return True

    def summary(self) -> dict:
        return {
            "requests_by_platform": dict(self._counts),
            "tripped_circuit_breakers": dict(self._tripped),
        }
