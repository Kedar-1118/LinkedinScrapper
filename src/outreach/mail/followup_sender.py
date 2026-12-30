"""Threaded follow-up email automation using In-Reply-To / References headers."""

from __future__ import annotations

import os
import time
from datetime import datetime
from email.message import EmailMessage
from email.utils import make_msgid
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

from outreach.config.client_config import (
    DEFAULT_FOLLOWUP_DAYS,
    GLOBAL_EMAIL_SLEEP_SECONDS,
    HISTORY_CSV,
    RECRUITERS_CSV,
    get_candidate,
    list_candidate_keys,
)
from outreach.core.csv_store import load_history, load_recruiters, now_iso, save_history
from outreach.mail.gmail_sender import build_attachment_filename, connect_smtp
from outreach.ai.llm_client import generate_text
from outreach.core.logger_util import get_logger
from outreach.core.models import CandidateProfile, SendResult

load_dotenv()
logger = get_logger(__name__)


def _find_candidate_by_name(name: str) -> CandidateProfile | None:
    target = (name or "").strip().lower()
    for key in list_candidate_keys():
        cand = get_candidate(key)
        if cand.name.strip().lower() == target or cand.key.strip().lower() == target:
            return cand
    return None


def find_eligible_followups(
    history_df: pd.DataFrame,
    days_threshold: int = DEFAULT_FOLLOWUP_DAYS,
    exact_day: bool = False,
    reference_now: datetime | None = None,
) -> pd.DataFrame:
    """Filter outreach records eligible for a threaded follow-up email."""
    if history_df.empty:
        return history_df.copy()

    now_dt = reference_now or datetime.now()
    eligible_indices: list[int] = []

    for idx, row in history_df.iterrows():
        status = str(row.get("email_sent_status", "")).strip().lower()
        replied = str(row.get("replied", "0")).strip()
        followup_count_raw = str(row.get("followup_count", "0")).strip()
        ts_raw = str(row.get("timestamp", "")).strip()

        if status != "sent" or replied == "1":
            continue
        try:
            followup_count = int(float(followup_count_raw or "0"))
        except ValueError:
            followup_count = 0
        if followup_count != 0:
            continue

        try:
            sent_dt = datetime.strptime(ts_raw, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue

        elapsed_days = (now_dt - sent_dt).days
        if exact_day:
            if elapsed_days == days_threshold:
                eligible_indices.append(idx)
        else:
            if elapsed_days >= days_threshold:
                eligible_indices.append(idx)

    return history_df.loc[eligible_indices].copy()


def generate_value_proposition(
    candidate: CandidateProfile,
    jd_text: str,
    role: str,
) -> str:
    """Generate a concise 1-2 sentence value proposition via OpenRouter (with fallback)."""
    prompt = (
        "Write a concise, professional 1 to 2 sentence follow-up value proposition linking the "
        "candidate's background directly to the recruiter's role and JD. "
        "No greetings, no sign-offs, no quotes.\n\n"
        f"Role: {role}\n"
        f"Candidate: {candidate.name} ({candidate.experience}, {candidate.work_auth}, {candidate.location})\n"
        f"JD Snippet:\n{(jd_text or '')[:2500]}"
    )
    try:
        text, provider = generate_text(prompt, preferred_chain=["openrouter", "groq", "gemini"])
        logger.debug("Generated follow-up value prop via %s", provider)
        return text.strip()
    except Exception as exc:
        logger.warning("Value prop LLM failed (%s); using concise default.", exc)
        return (
            f"{candidate.name} brings {candidate.experience} of relevant hands-on delivery "
            f"for {role} engagements and is available to start immediately on C2C."
        )


def _lookup_jd(recruiters_df: pd.DataFrame, recruiter_email: str, role: str) -> str:
    if recruiters_df.empty:
        return ""
    mask = (
        (recruiters_df["recruiter_email"].astype(str).str.strip().str.lower() == recruiter_email.strip().lower())
        & (recruiters_df["role"].astype(str).str.strip().str.lower() == role.strip().lower())
    )
    matches = recruiters_df.loc[mask, "job_description"]
    return str(matches.iloc[0]) if not matches.empty else ""


def compose_followup_message(
    sender_email: str,
    candidate: CandidateProfile,
    recruiter_name: str,
    recruiter_email: str,
    role: str,
    original_subject: str,
    original_message_id: str,
    value_prop: str,
    resume_path: Path,
) -> EmailMessage:
    """Compose a properly threaded follow-up EmailMessage with In-Reply-To / References."""
    msg = EmailMessage()
    subject = original_subject.strip() or f"C2C Submission: {candidate.name} | {role}"
    if not subject.lower().startswith("re:"):
        subject = f"Re: {subject}"

    greeting_name = (
        recruiter_name.split()[0]
        if recruiter_name and recruiter_name.strip() != "Hiring Recruiter"
        else "there"
    )

    msg["From"] = sender_email
    msg["To"] = recruiter_email
    if candidate.cc_emails:
        msg["Cc"] = ", ".join(candidate.cc_emails)
    if candidate.bcc_emails:
        msg["Bcc"] = ", ".join(candidate.bcc_emails)
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain="gmail.com")
    if original_message_id.strip():
        msg["In-Reply-To"] = original_message_id.strip()
        msg["References"] = original_message_id.strip()

    body = (
        f"Hi {greeting_name},\n\n"
        f"I wanted to briefly follow up on my earlier email regarding the {role} (C2C) position. "
        f"{value_prop}\n\n"
        f"I have re-attached {candidate.name}'s resume for convenience. "
        "Please let me know if the requirement is still open or if you need any additional details.\n\n"
        "Best regards,\n"
        f"{candidate.name}\n"
        f"{candidate.phone} | {candidate.email}\n"
    )
    msg.set_content(body, charset="utf-8")

    attachment_name = build_attachment_filename(candidate.name)
    msg.add_attachment(
        resume_path.read_bytes(),
        maintype="application",
        subtype="pdf" if resume_path.suffix.lower() == ".pdf" else "vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=attachment_name,
    )
    return msg


def send_followups(
    days_threshold: int = DEFAULT_FOLLOWUP_DAYS,
    exact_day: bool = False,
    dry_run: bool = True,
    daily_limit: int = 30,
    history_csv: str | Path = HISTORY_CSV,
    recruiters_csv: str | Path = RECRUITERS_CSV,
    sleep_seconds: float = GLOBAL_EMAIL_SLEEP_SECONDS,
) -> list[SendResult]:
    """Identify unanswered emails and send threaded follow-ups."""
    history_df = load_history(history_csv)
    recruiters_df = load_recruiters(recruiters_csv)
    eligible = find_eligible_followups(history_df, days_threshold=days_threshold, exact_day=exact_day)

    if eligible.empty:
        logger.info("No eligible follow-ups found (days_threshold=%d, exact=%s).", days_threshold, exact_day)
        return []

    sender_email = os.getenv("GMAIL_EMAIL", "").strip()
    results: list[SendResult] = []
    sent_count = 0
    smtp_conn = None

    try:
        if not dry_run:
            smtp_conn = connect_smtp()

        for idx, row in eligible.iterrows():
            if sent_count >= daily_limit:
                break

            recruiter_email = str(row["recruiter_email"]).strip()
            recruiter_name = str(row.get("recruiter_name", "Hiring Recruiter")).strip()
            role = str(row.get("role", "")).strip()
            candidate_name = str(row.get("candidate", "")).strip()
            orig_subject = str(row.get("subject", "")).strip()
            orig_msg_id = str(row.get("message_id", "")).strip()
            ts = now_iso()

            candidate = _find_candidate_by_name(candidate_name)
            if candidate is None:
                logger.warning("Skipping follow-up for unknown candidate '%s'", candidate_name)
                continue

            jd_text = _lookup_jd(recruiters_df, recruiter_email, role)
            value_prop = generate_value_proposition(candidate, jd_text, role)

            if dry_run:
                subject = orig_subject if orig_subject.lower().startswith("re:") else f"Re: {orig_subject}"
                logger.info(
                    "[DRY-RUN] Would follow up %s | In-Reply-To=%s | pitch='%s'",
                    recruiter_email,
                    orig_msg_id,
                    value_prop,
                )
                results.append(
                    SendResult(
                        success=True,
                        recruiter_email=recruiter_email,
                        candidate=candidate.name,
                        subject=subject,
                        message_id=orig_msg_id,
                        timestamp=ts,
                        dry_run=True,
                    )
                )
                sent_count += 1
                continue

            resume_path = candidate.resolve_resume_path()
            if resume_path is None:
                logger.warning("No resume found for candidate '%s'; skipping follow-up.", candidate.name)
                results.append(
                    SendResult(
                        success=False,
                        recruiter_email=recruiter_email,
                        candidate=candidate.name,
                        error="Resume template not found",
                        timestamp=ts,
                    )
                )
                continue

            try:
                msg = compose_followup_message(
                    sender_email=sender_email or candidate.email,
                    candidate=candidate,
                    recruiter_name=recruiter_name,
                    recruiter_email=recruiter_email,
                    role=role,
                    original_subject=orig_subject,
                    original_message_id=orig_msg_id,
                    value_prop=value_prop,
                    resume_path=resume_path,
                )
                assert smtp_conn is not None
                smtp_conn.send_message(msg)

                history_df.at[idx, "followup_count"] = str(int(float(row.get("followup_count", "0") or "0")) + 1)
                history_df.at[idx, "last_followup_at"] = ts
                save_history(history_df, history_csv)

                results.append(
                    SendResult(
                        success=True,
                        recruiter_email=recruiter_email,
                        candidate=candidate.name,
                        subject=str(msg["Subject"]),
                        message_id=str(msg["Message-ID"]),
                        timestamp=ts,
                    )
                )
                sent_count += 1
                if sent_count < daily_limit and sleep_seconds > 0:
                    time.sleep(sleep_seconds)
            except Exception as exc:
                logger.error("Failed follow-up to %s: %s", recruiter_email, exc)
                results.append(
                    SendResult(
                        success=False,
                        recruiter_email=recruiter_email,
                        candidate=candidate.name,
                        error=str(exc),
                        timestamp=ts,
                    )
                )
    finally:
        if smtp_conn is not None:
            try:
                smtp_conn.quit()
            except Exception:
                pass

    return results
