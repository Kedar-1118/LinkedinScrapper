"""Playwright LinkedIn scraper for US C2C hiring posts with strict filtering."""

from __future__ import annotations

import random
import re
import time
from pathlib import Path
from urllib.parse import quote_plus, urlsplit, urlunsplit

from outreach.config.client_config import (
    BENCH_EXCLUSION_PHRASES,
    NON_USA_INDICATORS,
    RECRUITERS_CSV,
    SESSION_PATH,
    US_STATE_CODES,
    USA_EXPLICIT_INDICATORS,
    get_role_config,
)
from outreach.core.csv_store import now_iso, upsert_scraped_posts
from outreach.core.logger_util import get_logger
from outreach.core.models import RoleConfig, ScrapedPost

logger = get_logger(__name__)

US_GEO_URN = "103644278"
EMAIL_REGEX = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
POST_MENU_SELECTOR = "button[aria-label*='control menu for post']"
POST_CARD_SELECTORS = (
    "div.feed-shared-update-v2",
    "div[data-urn^='urn:li:activity:']",
    "article",
)
CITY_STATE_REGEX = re.compile(
    r"\b[A-Z][a-zA-Z]+(?:[\s-][A-Z][a-zA-Z]+){0,2},\s*("
    + "|".join(sorted(US_STATE_CODES))
    + r")\b"
)
TITLE_PREFIX_REGEX = re.compile(
    r"^(?:role|title|position|job\s*title|hiring(?:\s*for)?|looking\s*for|need|urgent\s*requirement)\s*[:\-]\s*(.+)",
    re.IGNORECASE,
)


def build_search_query(role: str, extra_exclusions: list[str] | None = None) -> str:
    """Build LinkedIn C2C search query excluding bench hotlists and fulltime posts."""
    base = f'"{role.strip()}" + C2C -hotlist -fulltime -"available consultants" -Bench'
    if extra_exclusions:
        for term in extra_exclusions:
            clean = term.strip()
            if not clean:
                continue
            token = f'-"{clean}"' if " " in clean else f"-{clean}"
            if token.lower() not in base.lower():
                base += f" {token}"
    return base


def build_search_url(role: str, extra_exclusions: list[str] | None = None) -> str:
    """Construct the geo-targeted, past-24h, date-sorted LinkedIn content search URL."""
    query = build_search_query(role, extra_exclusions)
    encoded = quote_plus(query)
    return (
        "https://www.linkedin.com/search/results/content/"
        f"?datePosted=%22past-24h%22&keywords={encoded}"
        f"&origin=FACETED_SEARCH&sortBy=%22date_posted%22"
        f"&geoUrn=%5B%22{US_GEO_URN}%22%5D"
    )


def clean_post_url(url: str) -> str:
    """Strip tracking query parameters and fragments from a copied post URL."""
    raw = (url or "").strip()
    if not raw or not raw.startswith(("http://", "https://")):
        return ""
    parts = urlsplit(raw)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def extract_emails_from_text(text: str) -> list[str]:
    """Return unique, lowercased email addresses found in plain text."""
    seen: set[str] = set()
    results: list[str] = []
    # Separate fused words cleanly before matching
    normalized = re.sub(r"[\r\n\t]+", " ", text or "")
    for match in EMAIL_REGEX.findall(normalized):
        addr = match.strip().strip(".,;:()<>[]\"'").lower()
        # Filter obvious non-email image/asset false positives
        if addr.endswith((".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp")):
            continue
        if addr and addr not in seen:
            seen.add(addr)
            results.append(addr)
    return results


def _contains_phrase(text_lower: str, phrase: str) -> bool:
    """Word-boundary aware case-insensitive phrase matcher."""
    escaped = re.escape(phrase.strip().lower())
    pattern = rf"(?<![a-z0-9]){escaped}(?![a-z0-9])"
    return re.search(pattern, text_lower) is not None


def is_usa_job(text: str) -> bool:
    """Determine whether a LinkedIn hiring post targets the United States."""
    if not text or not text.strip():
        return False
    lower = text.lower()

    for bad in NON_USA_INDICATORS:
        if _contains_phrase(lower, bad):
            return False

    if CITY_STATE_REGEX.search(text):
        return True

    for good in USA_EXPLICIT_INDICATORS:
        if _contains_phrase(lower, good):
            return True

    return False


def _extract_title_lines(text: str) -> str:
    """Extract likely declared job title lines from a post body."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    collected: list[str] = []
    for line in lines[:3]:
        collected.append(line)
    for line in lines:
        m = TITLE_PREFIX_REGEX.match(line)
        if m:
            collected.append(m.group(1).strip())
    return " | ".join(collected).lower()


def matches_strict_filter(text: str, role_config: RoleConfig) -> tuple[bool, str]:
    """Filter out bench marketer spam, exclusions, and mismatched engineering domains.

    Returns ``(is_match, reason)`` where ``reason`` is ``"ok"`` on acceptance.
    """
    if not text or not text.strip():
        return False, "empty_text"

    lower = text.lower()

    # 1. Bench marketer & explicit exclusions
    all_exclusions = [*BENCH_EXCLUSION_PHRASES, *role_config.exclusion_keywords]
    for phrase in all_exclusions:
        if phrase.strip() and _contains_phrase(lower, phrase):
            return False, f"bench_or_exclusion:{phrase}"

    # 2. Domain mismatch check against declared title lines
    title_block = _extract_title_lines(text)
    target_terms = [role_config.primary_role.lower(), *(r.lower() for r in role_config.search_roles)]
    title_has_target = any(_contains_phrase(title_block, t) for t in target_terms if t)

    for blocked in role_config.domain_blocklist:
        if blocked.strip() and _contains_phrase(title_block, blocked) and not title_has_target:
            return False, f"mismatched_role:{blocked}"

    # 3. Require at least one target role term or primary keyword token in body
    if any(_contains_phrase(lower, t) for t in target_terms if t):
        return True, "ok"

    # Fallback: match significant words from primary_role (e.g., "Java" + "Developer")
    tokens = [
        tok
        for tok in re.findall(r"[a-zA-Z0-9+#.]+", role_config.primary_role.lower())
        if len(tok) >= 3 and tok not in {"senior", "junior", "lead", "staff", "principal", "the", "and"}
    ]
    if tokens and all(_contains_phrase(lower, tok) for tok in tokens):
        return True, "ok"

    return False, "no_role_match"


def _extract_recruiter_name(card) -> str:
    """Extract recruiter's display name from the /in/ profile anchor inside a card."""
    try:
        links = card.locator("a[href*='/in/']")
        count = min(links.count(), 4)
        for idx in range(count):
            raw = (links.nth(idx).inner_text(timeout=1000) or "").strip()
            if raw:
                first_line = raw.splitlines()[0].strip()
                # Remove connection degree noise like "• 2nd"
                cleaned = re.split(r"\s*[•·|]\s*", first_line)[0].strip()
                if cleaned and len(cleaned) <= 80:
                    return cleaned
    except Exception:
        pass
    return "Hiring Recruiter"


def _extract_emails_from_card(card, post_text: str) -> list[str]:
    """Check mailto: links first, then fall back to regex scanning of text nodes."""
    emails: list[str] = []
    seen: set[str] = set()
    try:
        mailto_links = card.locator("a[href^='mailto:']")
        for idx in range(mailto_links.count()):
            href = (mailto_links.nth(idx).get_attribute("href") or "").strip()
            addr = href.removeprefix("mailto:").split("?")[0].strip().lower()
            if EMAIL_REGEX.fullmatch(addr) and addr not in seen:
                seen.add(addr)
                emails.append(addr)
    except Exception:
        pass

    for addr in extract_emails_from_text(post_text):
        if addr not in seen:
            seen.add(addr)
            emails.append(addr)

    return emails


def copy_post_url_via_clipboard(page, card) -> str:
    """Resolve LinkedIn's obfuscated post link using the Three-Dots Clipboard Interceptor."""
    try:
        card.scroll_into_view_if_needed(timeout=4000)
        page.wait_for_timeout(200)

        menu_btn = card.locator(POST_MENU_SELECTOR).first
        if not menu_btn.is_visible(timeout=2000):
            return ""

        menu_btn.click(timeout=3000)
        page.wait_for_timeout(300)

        # Clear clipboard before clicking "Copy link"
        page.evaluate("() => navigator.clipboard.writeText('')")

        copy_opt = page.locator("div[role='menu'], div.artdeco-dropdown__content").get_by_text(
            re.compile(r"copy link", re.IGNORECASE)
        ).first
        if not copy_opt.is_visible(timeout=2000):
            page.keyboard.press("Escape")
            return ""

        copy_opt.click(timeout=3000)
        page.wait_for_timeout(350)

        copied = (page.evaluate("() => navigator.clipboard.readText()") or "").strip()
        if not copied:
            page.wait_for_timeout(350)
            copied = (page.evaluate("() => navigator.clipboard.readText()") or "").strip()

        return clean_post_url(copied)
    except Exception as exc:
        logger.debug("Clipboard URL copy failed: %s", exc)
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        return ""


def _expand_see_more_buttons(page) -> None:
    """Click visible 'See more' buttons to reveal full job descriptions."""
    try:
        buttons = page.locator("button:has-text('see more'), button:has-text('See more')")
        count = min(buttons.count(), 25)
        for idx in range(count):
            try:
                btn = buttons.nth(idx)
                if btn.is_visible(timeout=300):
                    btn.click(timeout=1000)
            except Exception:
                continue
    except Exception:
        pass


def scrape_role(
    context,
    role: str,
    role_config: RoleConfig,
    scroll_count: int = 6,
    record_mismatched: bool = True,
) -> list[ScrapedPost]:
    """Scrape LinkedIn posts for a single role using an authenticated Playwright context."""
    page = context.new_page()
    collected: list[ScrapedPost] = []
    seen_card_keys: set[tuple[str, str]] = set()

    try:
        url = build_search_url(role, role_config.exclusion_keywords)
        logger.info("Navigating to LinkedIn search for role '%s'", role)
        page.goto(url, wait_until="domcontentloaded", timeout=60_000)
        page.wait_for_timeout(2500)

        current_url = (page.url or "").lower()
        if any(tok in current_url for tok in ("/login", "/checkpoint", "/authwall")):
            raise RuntimeError(
                "LinkedIn session expired or redirected to login/checkpoint. "
                "Re-run Option 2 (Setup/Test LinkedIn Login Session)."
            )

        # Scroll & expand "See more"
        for i in range(scroll_count):
            _expand_see_more_buttons(page)
            page.evaluate("() => window.scrollBy(0, document.body.scrollHeight * 0.85)")
            time.sleep(random.uniform(1.2, 2.2))
            logger.debug("Scroll %d/%d completed for role '%s'", i + 1, scroll_count, role)
        _expand_see_more_buttons(page)

        # Locate post cards
        cards = None
        for selector in POST_CARD_SELECTORS:
            locator = page.locator(selector)
            if locator.count() > 0:
                cards = locator
                break

        if cards is None:
            logger.warning("No post cards found for role '%s'", role)
            return []

        card_count = cards.count()
        logger.info("Found %d raw post cards for role '%s'", card_count, role)

        for idx in range(card_count):
            card = cards.nth(idx)
            try:
                post_text = (card.inner_text(timeout=2000) or "").strip()
            except Exception:
                continue

            if not post_text:
                continue

            emails = _extract_emails_from_card(card, post_text)
            if not emails:
                continue

            if not is_usa_job(post_text):
                logger.debug("Skipped non-USA post for role '%s'", role)
                continue

            is_match, reason = matches_strict_filter(post_text, role_config)
            recruiter_name = _extract_recruiter_name(card)

            if not is_match:
                if record_mismatched and reason.startswith("mismatched_role:"):
                    post_url = copy_post_url_via_clipboard(page, card)
                    for email_addr in emails:
                        key = (email_addr, role.lower())
                        if key in seen_card_keys:
                            continue
                        seen_card_keys.add(key)
                        collected.append(
                            ScrapedPost(
                                recruiter_name=recruiter_name,
                                recruiter_email=email_addr,
                                role=role,
                                post_url=post_url,
                                job_description=post_text,
                                email_sent_status="mismatched_role",
                                timestamp=now_iso(),
                            )
                        )
                continue

            post_url = copy_post_url_via_clipboard(page, card)
            for email_addr in emails:
                key = (email_addr, role.lower())
                if key in seen_card_keys:
                    continue
                seen_card_keys.add(key)
                collected.append(
                    ScrapedPost(
                        recruiter_name=recruiter_name,
                        recruiter_email=email_addr,
                        role=role,
                        post_url=post_url,
                        job_description=post_text,
                        email_sent_status="pending",
                        timestamp=now_iso(),
                    )
                )

        logger.info("Collected %d filtered records for role '%s'", len(collected), role)
        return collected
    finally:
        page.close()


def create_authenticated_context(playwright_instance, session_path: str | Path = SESSION_PATH):
    """Create a headless Chromium browser & context loaded with session.json."""
    target = Path(session_path)
    if not target.exists():
        raise FileNotFoundError(
            f"Session file '{target}' not found. Run Option 2 to authenticate first."
        )
    browser = playwright_instance.chromium.launch(headless=True)
    context = browser.new_context(
        storage_state=str(target),
        viewport={"width": 1366, "height": 900},
        permissions=["clipboard-read", "clipboard-write"],
    )
    return browser, context


def scrape_for_candidate(
    candidate_key: str,
    context=None,
    session_path: str | Path = SESSION_PATH,
    recruiters_csv: str | Path = RECRUITERS_CSV,
    scroll_count: int = 6,
) -> list[ScrapedPost]:
    """Run LinkedIn scraping for all search roles configured for a candidate."""
    role_config = get_role_config(candidate_key)
    all_posts: list[ScrapedPost] = []

    if context is not None:
        for role in role_config.search_roles:
            all_posts.extend(scrape_role(context, role, role_config, scroll_count=scroll_count))
    else:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser, ctx = create_authenticated_context(p, session_path=session_path)
            try:
                for role in role_config.search_roles:
                    all_posts.extend(scrape_role(ctx, role, role_config, scroll_count=scroll_count))
            finally:
                ctx.close()
                browser.close()

    inserted = upsert_scraped_posts(all_posts, path=recruiters_csv)
    logger.info(
        "Candidate '%s': scraped %d matches, inserted %d new records into %s",
        candidate_key,
        len(all_posts),
        inserted,
        recruiters_csv,
    )
    return all_posts
