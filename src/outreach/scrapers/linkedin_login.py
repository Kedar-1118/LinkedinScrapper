"""Headful LinkedIn authentication helper that saves Playwright session state."""

from __future__ import annotations

import os
import time
from pathlib import Path

from dotenv import load_dotenv

from outreach.config.client_config import SESSION_PATH
from outreach.core.logger_util import get_logger

load_dotenv()
logger = get_logger(__name__)

GLOBAL_NAV_SELECTORS = (
    "nav.global-nav",
    "#global-nav",
    "header.global-nav",
    "div.feed-identity-module",
)


def _is_logged_in(page) -> bool:
    """Detect whether the current page shows LinkedIn's authenticated global nav."""
    url = (page.url or "").lower()
    if any(token in url for token in ("/login", "/checkpoint", "/authwall", "/uas/")):
        return False
    for selector in GLOBAL_NAV_SELECTORS:
        try:
            if page.locator(selector).first.is_visible(timeout=500):
                return True
        except Exception:
            continue
    return "/feed" in url


def setup_linkedin_session(
    session_path: str | Path = SESSION_PATH,
    timeout_seconds: int = 300,
) -> bool:
    """Launch a headful Chromium window so the operator can sign in manually.

    Supports manual 2FA/CAPTCHA completion. Once the LinkedIn home feed /
    global navigation element is detected, cookies and local storage are saved
    to ``session_path``.
    """
    from playwright.sync_api import sync_playwright

    target = Path(session_path)
    email = os.getenv("LINKEDIN_EMAIL", "").strip()
    password = os.getenv("LINKEDIN_PASSWORD", "").strip()

    logger.info("Starting headful LinkedIn login flow (timeout=%ss)", timeout_seconds)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(viewport={"width": 1280, "height": 860})
        page = context.new_page()

        try:
            page.goto("https://www.linkedin.com/login", wait_until="domcontentloaded", timeout=60_000)

            # Optional convenience pre-fill (operator still submits / completes 2FA/CAPTCHA)
            if email and email != "your_linkedin_email@example.com":
                try:
                    user_input = page.locator("input#username").first
                    if user_input.is_visible(timeout=3000) and not user_input.input_value():
                        user_input.fill(email)
                except Exception:
                    pass
            if password and password != "your_linkedin_password":
                try:
                    pwd_input = page.locator("input#password").first
                    if pwd_input.is_visible(timeout=3000) and not pwd_input.input_value():
                        pwd_input.fill(password)
                except Exception:
                    pass

            deadline = time.monotonic() + timeout_seconds
            while time.monotonic() < deadline:
                if _is_logged_in(page):
                    # Allow feed scripts to settle before persisting cookies
                    page.wait_for_timeout(1500)
                    context.storage_state(path=str(target))
                    logger.info("LinkedIn session saved successfully to %s", target)
                    return True
                time.sleep(1.0)

            logger.warning("Timed out waiting for LinkedIn login after %ss", timeout_seconds)
            return False
        except Exception as exc:
            logger.error("LinkedIn login setup failed: %s", exc)
            return False
        finally:
            context.close()
            browser.close()


def validate_session(session_path: str | Path = SESSION_PATH) -> bool:
    """Verify headlessly that ``session_path`` exists and reaches LinkedIn feed."""
    target = Path(session_path)
    if not target.exists():
        logger.warning("Session file not found: %s", target)
        return False

    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(storage_state=str(target))
        page = context.new_page()
        try:
            page.goto("https://www.linkedin.com/feed/", wait_until="domcontentloaded", timeout=45_000)
            page.wait_for_timeout(2000)
            valid = _is_logged_in(page)
            if valid:
                logger.info("LinkedIn session validated successfully.")
            else:
                logger.warning("LinkedIn session is expired or redirected to login/checkpoint.")
            return valid
        except Exception as exc:
            logger.error("LinkedIn session validation failed: %s", exc)
            return False
        finally:
            context.close()
            browser.close()
