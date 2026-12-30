"""Unit tests for the Recruitment & Outreach Automation System."""

from __future__ import annotations

import json
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from outreach.reporting.analytics import compute_metrics, generate_html_report
from outreach.core.csv_store import (
    HISTORY_COLUMNS,
    RECRUITERS_COLUMNS,
    append_history_record,
    ensure_csv_schema,
    is_already_contacted,
    upsert_scraped_posts,
)
from outreach.mail.followup_sender import find_eligible_followups
from outreach.mail.gmail_sender import build_attachment_filename, build_jd_hook
from outreach.mail.imap_reply_detector import extract_sender_email, get_oldest_unreplied_date
from outreach.scrapers.linkedin_scraper import (
    build_search_query,
    clean_post_url,
    extract_emails_from_text,
    is_usa_job,
    matches_strict_filter,
)
from outreach.ai.llm_client import _strip_json_fences, generate_json
from outreach.core.lock_util import WordCOMLock
from outreach.core.models import RoleConfig, ScrapedPost


# ---------------------------------------------------------------------------
# Scraper filters & extractors
# ---------------------------------------------------------------------------
def test_build_search_query():
    q = build_search_query("Java Developer", ["w2 only"])
    assert '"Java Developer"' in q
    assert "C2C" in q
    assert "-hotlist" in q
    assert '-"w2 only"' in q


def test_clean_post_url_strips_tracking():
    url = "https://www.linkedin.com/posts/abc_123?utm_source=share&utm_medium=member_desktop#top"
    assert clean_post_url(url) == "https://www.linkedin.com/posts/abc_123"


def test_extract_emails_from_text():
    sample = "Send resume to Recruiter@Staffing.COM, or hiring.team+c2c@corp.io. Ignore logo@2x.png"
    assert extract_emails_from_text(sample) == ["recruiter@staffing.com", "hiring.team+c2c@corp.io"]


def test_is_usa_job():
    assert is_usa_job("Urgent C2C Java Developer in Dallas, TX") is True
    assert is_usa_job("Remote USA role, EST hours, C2C only") is True
    assert is_usa_job("Hiring Java Dev in Pune, India - immediate") is False
    assert is_usa_job("Contract developer needed in Toronto, Canada") is False


def test_matches_strict_filter():
    rc = RoleConfig(
        primary_role="Java Developer",
        search_roles=["Java Developer", "Senior Java Developer"],
        exclusion_keywords=["fulltime"],
        domain_blocklist=["qa", "sdet", "salesforce"],
    )
    ok, reason = matches_strict_filter("Hiring: Senior Java Developer (C2C) - Dallas, TX", rc)
    assert ok is True and reason == "ok"

    ok, reason = matches_strict_filter("Hotlist! Candidate available on my bench for Java Developer", rc)
    assert ok is False and reason.startswith("bench_or_exclusion:")

    ok, reason = matches_strict_filter("Role: QA Automation Engineer\nMust know Java", rc)
    assert ok is False and reason == "mismatched_role:qa"


# ---------------------------------------------------------------------------
# JD Hook & MIME filename sanitization
# ---------------------------------------------------------------------------
def test_build_jd_hook_matches_and_special_chars():
    jd = "Need Java, Spring Boot, PostgreSQL, and C++ experience. Java and Spring Boot required."
    hook, top = build_jd_hook(jd, ["Java", "Spring Boot", "PostgreSQL", "C++"], top_n=3)
    assert top == ["Java", "Spring Boot", "PostgreSQL"]
    assert "Java, Spring Boot, and PostgreSQL" in hook

    hook_empty, top_empty = build_jd_hook("General management role", ["Java", "Python"], top_n=3)
    assert top_empty == []
    assert "aligns closely" in hook_empty


def test_build_attachment_filename_ascii():
    name = build_attachment_filename("José García!", epoch=1700000000)
    assert name == "Jos_Garca_Resume_1700000000.pdf"


# ---------------------------------------------------------------------------
# CSV Store & schema migration
# ---------------------------------------------------------------------------
def test_csv_schema_migration_and_dedup(tmp_path: Path):
    legacy = tmp_path / "history.csv"
    pd.DataFrame([{"recruiter_email": "a@b.com", "candidate": "Jane Doe", "email_sent_status": "sent"}]).to_csv(
        legacy, index=False
    )
    df = ensure_csv_schema(legacy, HISTORY_COLUMNS, {"replied": "0", "followup_count": "0"})
    assert list(df.columns) == HISTORY_COLUMNS
    assert df.loc[0, "replied"] == "0"
    assert is_already_contacted(df, "A@B.COM", "Jane Doe", dedup_mode="per_candidate") is True
    assert is_already_contacted(df, "A@B.COM", "Other Candidate", dedup_mode="per_candidate") is False
    assert is_already_contacted(df, "A@B.COM", "Other Candidate", dedup_mode="global") is True


def test_upsert_scraped_posts(tmp_path: Path):
    rec_path = tmp_path / "recruiters.csv"
    posts = [
        ScrapedPost("Alice", "Alice@Corp.com", "Java Developer", "https://lnkd.in/1", "JD1"),
        ScrapedPost("Alice Dup", "alice@corp.com", "Java Developer", "https://lnkd.in/2", "JD2"),
    ]
    inserted = upsert_scraped_posts(posts, path=rec_path)
    assert inserted == 1


# ---------------------------------------------------------------------------
# LLM Client
# ---------------------------------------------------------------------------
def test_strip_json_fences():
    raw = "Here is the JSON:\n```json\n{\"a\": 1}\n```"
    assert json.loads(_strip_json_fences(raw)) == {"a": 1}


def test_generate_json_fallback_chain():
    with (
        patch("outreach.ai.llm_client._call_gemini", side_effect=RuntimeError("no key")),
        patch(
            "outreach.ai.llm_client._call_groq",
            return_value='```json\n{"rewritten_summary":"s","rewritten_paragraphs":[],"rewritten_skills":[]}\n```',
        ),
    ):
        payload, provider = generate_json(
            "test",
            required_keys=["rewritten_summary", "rewritten_paragraphs", "rewritten_skills"],
        )
        assert provider == "groq"
        assert payload["rewritten_summary"] == "s"


# ---------------------------------------------------------------------------
# Follow-up eligibility & IMAP helpers
# ---------------------------------------------------------------------------
def test_find_eligible_followups():
    now = datetime(2026, 6, 20, 12, 0, 0)
    df = pd.DataFrame(
        [
            {"email_sent_status": "sent", "followup_count": "0", "replied": "0", "timestamp": (now - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")},
            {"email_sent_status": "sent", "followup_count": "0", "replied": "0", "timestamp": (now - timedelta(days=9)).strftime("%Y-%m-%d %H:%M:%S")},
            {"email_sent_status": "sent", "followup_count": "1", "replied": "0", "timestamp": (now - timedelta(days=10)).strftime("%Y-%m-%d %H:%M:%S")},
            {"email_sent_status": "sent", "followup_count": "0", "replied": "1", "timestamp": (now - timedelta(days=10)).strftime("%Y-%m-%d %H:%M:%S")},
            {"email_sent_status": "sent", "followup_count": "0", "replied": "0", "timestamp": (now - timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S")},
        ]
    )
    assert len(find_eligible_followups(df, days_threshold=7, exact_day=False, reference_now=now)) == 2
    assert len(find_eligible_followups(df, days_threshold=7, exact_day=True, reference_now=now)) == 1


def test_imap_helpers():
    assert extract_sender_email("John Doe <Recruiter@Corp.COM>") == "recruiter@corp.com"
    df = pd.DataFrame(
        [
            {"email_sent_status": "sent", "replied": "0", "timestamp": "2026-06-12 09:30:00"},
            {"email_sent_status": "sent", "replied": "1", "timestamp": "2026-05-01 09:30:00"},
        ]
    )
    assert get_oldest_unreplied_date(df, reference_date=date(2026, 6, 30)) == date(2026, 6, 12)


# ---------------------------------------------------------------------------
# Word COM Lock
# ---------------------------------------------------------------------------
def test_word_com_lock_mutual_exclusion_and_stale_recovery(tmp_path: Path):
    lock_file = tmp_path / "test.lock"
    order: list[str] = []

    def worker(label: str, hold: float) -> None:
        with WordCOMLock(lock_path=lock_file, timeout=5.0, poll_interval=0.05):
            order.append(f"{label}_in")
            time.sleep(hold)
            order.append(f"{label}_out")

    t1 = threading.Thread(target=worker, args=("t1", 0.15))
    t2 = threading.Thread(target=worker, args=("t2", 0.05))
    t1.start()
    time.sleep(0.03)
    t2.start()
    t1.join()
    t2.join()
    assert order in (["t1_in", "t1_out", "t2_in", "t2_out"], ["t2_in", "t2_out", "t1_in", "t1_out"])
    assert not lock_file.exists()

    # Stale lock recovery
    lock_file.write_text("99999|0\n", encoding="utf-8")
    old_ts = time.time() - 500
    import os

    os.utime(lock_file, (old_ts, old_ts))
    with WordCOMLock(lock_path=lock_file, timeout=2.0, stale_ttl=10.0):
        assert lock_file.exists()
    assert not lock_file.exists()


# ---------------------------------------------------------------------------
# Analytics report
# ---------------------------------------------------------------------------
def test_analytics_report_generation(tmp_path: Path):
    rec = tmp_path / "recruiters.csv"
    hist = tmp_path / "history.csv"
    out = tmp_path / "report.html"

    upsert_scraped_posts(
        [ScrapedPost("Bob", "bob@corp.com", "Java Developer", "https://lnkd.in/x", "JD")],
        path=rec,
    )
    append_history_record(
        {
            "recruiter_name": "Bob",
            "recruiter_email": "bob@corp.com",
            "role": "Java Developer",
            "candidate": "Alex Morgan",
            "email_sent_status": "sent",
            "timestamp": "2026-06-15 10:00:00",
            "followup_count": "1",
            "replied": "1",
        },
        path=hist,
    )
    report_path = generate_html_report(rec, hist, out)
    assert report_path.exists()
    html_text = report_path.read_text(encoding="utf-8")
    assert "100.0%" in html_text
    assert "Alex Morgan" in html_text
