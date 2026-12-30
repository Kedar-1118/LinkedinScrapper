"""Gmail SMTP cold outreach sender with dynamic JD hooks, dedup, and throttling."""

from __future__ import annotations

import os
import re
import smtplib
import time
from email.message import EmailMessage
from email.utils import make_msgid
from pathlib import Path
from typing import Callable

from dotenv import load_dotenv

from outreach.config.client_config import (
    DEDUP_MODE,
    GLOBAL_EMAIL_SLEEP_SECONDS,
    HISTORY_CSV,
    JD_KEYWORDS,
    RECRUITERS_CSV,
    SCRATCH_DIR,
    get_candidate,
)
from outreach.core.csv_store import (
    append_history_record,
    is_already_contacted,
    load_history,
    now_iso,
    update_recruiter_status,
)
from outreach.core.logger_util import get_logger
from outreach.core.models import CandidateProfile, CustomizationResult, ScrapedPost, SendResult
from outreach.ai.resume_customizer import customize_resume as default_customize_resume
from outreach.ai.resume_customizer import sanitize_filename_token

load_dotenv()
logger = get_logger(__name__)

# Registry for pluggable client-specific resume customizers.
# Example: CUSTOMIZER_REGISTRY["safi"] = safi_customizer.customize
CUSTOMIZER_REGISTRY: dict[str, Callable[..., CustomizationResult]] = {}


def dispatch_resume_customization(
    candidate: CandidateProfile,
    jd_text: str,
    output_dir: str | Path = SCRATCH_DIR,
) -> CustomizationResult:
    """Resolve the candidate's base resume and invoke the appropriate customizer."""
    resume_path = candidate.resolve_resume_path()
    if resume_path is None:
        raise FileNotFoundError(
            f"No resume template found for candidate '{candidate.name}'. "
            f"Checked: {candidate.resume_candidates}"
        )
    customizer_fn = (
        CUSTOMIZER_REGISTRY.get(candidate.customizer_key)
        if candidate.customizer_key
        else None
    ) or default_customize_resume
    return customizer_fn(resume_path, jd_text, candidate, output_dir)


def build_jd_hook(
    jd_text: str,
    keywords: list[str] | None = None,
    top_n: int = 3,
) -> tuple[str, list[str]]:
    """Scan JD against technology keywords and return a contextual hook sentence."""
    kw_list = keywords if keywords is not None else JD_KEYWORDS
    text_lower = (jd_text or "").lower()
    scored: list[tuple[int, int, str]] = []

    for kw in kw_list:
        kw_clean = kw.strip()
        if not kw_clean:
            continue
        escaped = re.escape(kw_clean.lower())
        pattern = rf"(?<![a-z0-9]){escaped}(?![a-z0-9])"
        matches = list(re.finditer(pattern, text_lower))
        if matches:
            scored.append((-len(matches), matches[0].start(), kw_clean))

    scored.sort(key=lambda item: (item[0], item[1]))
    top_matches = [item[2] for item in scored[:top_n]]

    if len(top_matches) >= 3:
        hook = (
            f"My hands-on experience with {top_matches[0]}, {top_matches[1]}, and "
            f"{top_matches[2]} maps directly to what you are looking for."
        )
    elif len(top_matches) == 2:
        hook = (
            f"My hands-on experience with {top_matches[0]} and {top_matches[1]} "
            "maps directly to what you are looking for."
        )
    elif len(top_matches) == 1:
        hook = f"My hands-on experience with {top_matches[0]} maps directly to what you are looking for."
    else:
        hook = "My background aligns closely with the technical requirements outlined in your posting."

    return hook, top_matches


def build_attachment_filename(candidate_name: str, epoch: int | None = None) -> str:
    """Create a randomized/timestamped ASCII-safe PDF filename to bypass Gmail preview cache."""
    ts = int(time.time()) if epoch is None else epoch
    return f"{sanitize_filename_token(candidate_name)}_Resume_{ts}.pdf"


def compose_email_message(
    sender_email: str,
    candidate: CandidateProfile,
    recruiter_name: str,
    recruiter_email: str,
    role: str,
    hook_sentence: str,
    pdf_path: Path,
    post_url: str = "",
) -> EmailMessage:
    """Build a properly encoded MIME cold outreach email with PDF attachment."""
    msg = EmailMessage()
    clean_recruiter = (recruiter_name or "Hiring Team").strip()
    greeting_name = clean_recruiter.split()[0] if clean_recruiter and clean_recruiter != "Hiring Recruiter" else "there"

    subject = f"C2C Submission: {candidate.name} | {role} | {candidate.location}"
    msg["From"] = sender_email
    msg["To"] = recruiter_email
    if candidate.cc_emails:
        msg["Cc"] = ", ".join(candidate.cc_emails)
    if candidate.bcc_emails:
        msg["Bcc"] = ", ".join(candidate.bcc_emails)
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain="gmail.com")

    ref_line = f"\nReference Post: {post_url}\n" if post_url else ""
    body = (
        f"Hi {greeting_name},\n\n"
        f"I came across your LinkedIn post regarding the {role} (C2C) opportunity. "
        f"{hook_sentence}\n\n"
        f"Please find {candidate.name}'s tailored resume attached for your review.\n\n"
        "Candidate Summary:\n"
        f"- Name: {candidate.name}\n"
        f"- Experience: {candidate.experience}\n"
        f"- Current Location: {candidate.location} (Relocation: {candidate.relocation})\n"
        f"- Work Authorization: {candidate.work_auth}\n"
        f"- Availability: {candidate.availability}\n"
        f"- Contact: {candidate.phone} | {candidate.email}\n"
        f"- LinkedIn: {candidate.linkedin}\n"
        f"{ref_line}\n"
        "Please let me know a convenient time to discuss this requirement and share the job details.\n\n"
        "Best regards,\n"
        f"{candidate.name}\n"
        f"{candidate.phone} | {candidate.email}\n"
    )
    msg.set_content(body, charset="utf-8")

    # Attach PDF with ASCII-safe timestamped filename
    attachment_name = build_attachment_filename(candidate.name)
    pdf_bytes = pdf_path.read_bytes()
    msg.add_attachment(
        pdf_bytes,
        maintype="application",
        subtype="pdf",
        filename=attachment_name,
    )
    return msg


def connect_smtp(
    email_addr: str | None = None,
    app_password: str | None = None,
    timeout_s: int = 30,
) -> smtplib.SMTP | smtplib.SMTP_SSL:
    """Connect to Gmail SMTP via STARTTLS (587), falling back to SSL (465)."""
    user = (email_addr if email_addr is not None else os.getenv("GMAIL_EMAIL", "")).strip()
    pwd = (app_password if app_password is not None else os.getenv("GMAIL_APP_PASSWORD", "")).strip()
    if not user or not pwd or "abcd efgh" in pwd:
        raise RuntimeError("GMAIL_EMAIL and GMAIL_APP_PASSWORD must be configured in .env")

    try:
        server = smtplib.SMTP("smtp.gmail.com", 587, timeout=timeout_s)
        server.ehlo()
        server.starttls()
        server.ehlo()
        server.login(user, pwd)
        logger.info("Connected to smtp.gmail.com:587 (STARTTLS)")
        return server
    except smtplib.SMTPAuthenticationError:
        raise
    except (TimeoutError, OSError, smtplib.SMTPException) as exc:
        logger.warning("SMTP STARTTLS 587 failed (%s); falling back to SSL 465.", exc)
        server_ssl = smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=timeout_s)
        server_ssl.login(user, pwd)
        logger.info("Connected to smtp.gmail.com:465 (SSL)")
        return server_ssl


def send_outreach_batch(
    candidate_key: str,
    records: list[ScrapedPost],
    dry_run: bool = True,
    daily_limit: int = 50,
    history_csv: str | Path = HISTORY_CSV,
    recruiters_csv: str | Path = RECRUITERS_CSV,
    scratch_dir: str | Path = SCRATCH_DIR,
    sleep_seconds: float = GLOBAL_EMAIL_SLEEP_SECONDS,
) -> list[SendResult]:
    """Customize resumes and dispatch outreach emails for a candidate's pending records."""
    candidate = get_candidate(candidate_key)
    history_df = load_history(history_csv)
    sender_email = os.getenv("GMAIL_EMAIL", candidate.email).strip() or candidate.email
    results: list[SendResult] = []
    sent_count = 0

    smtp_conn: smtplib.SMTP | smtplib.SMTP_SSL | None = None
    try:
        if not dry_run and records:
            smtp_conn = connect_smtp()

        for record in records:
            if sent_count >= daily_limit:
                logger.info("Reached daily limit of %d sends; stopping batch.", daily_limit)
                break

            if is_already_contacted(history_df, record.recruiter_email, candidate.name, dedup_mode=DEDUP_MODE):
                logger.info(
                    "Skipping duplicate recruiter %s for candidate %s",
                    record.recruiter_email,
                    candidate.name,
                )
                continue

            ts = now_iso()
            try:
                hook_sentence, _ = build_jd_hook(record.job_description)

                if dry_run:
                    fake_pdf = Path(scratch_dir) / build_attachment_filename(candidate.name)
                    res = SendResult(
                        success=True,
                        recruiter_email=record.recruiter_email,
                        candidate=candidate.name,
                        subject=f"C2C Submission: {candidate.name} | {record.role} | {candidate.location}",
                        message_id=make_msgid(domain="gmail.com"),
                        timestamp=ts,
                        dry_run=True,
                    )
                    logger.info(
                        "[DRY-RUN] Would send to %s | role='%s' | hook='%s' | attachment='%s'",
                        record.recruiter_email,
                        record.role,
                        hook_sentence,
                        fake_pdf.name,
                    )
                    results.append(res)
                    sent_count += 1
                    continue

                custom_result = dispatch_resume_customization(
                    candidate=candidate,
                    jd_text=record.job_description,
                    output_dir=scratch_dir,
                )
                msg = compose_email_message(
                    sender_email=sender_email,
                    candidate=candidate,
                    recruiter_name=record.recruiter_name,
                    recruiter_email=record.recruiter_email,
                    role=record.role,
                    hook_sentence=hook_sentence,
                    pdf_path=custom_result.output_pdf_path,
                    post_url=record.post_url,
                )

                assert smtp_conn is not None
                smtp_conn.send_message(msg)
                message_id = str(msg["Message-ID"]).strip()
                subject = str(msg["Subject"]).strip()

                append_history_record(
                    {
                        "recruiter_name": record.recruiter_name,
                        "recruiter_email": record.recruiter_email,
                        "role": record.role,
                        "post_url": record.post_url,
                        "candidate": candidate.name,
                        "email_sent_status": "sent",
                        "timestamp": ts,
                        "subject": subject,
                        "message_id": message_id,
                        "followup_count": 0,
                        "last_followup_at": "",
                        "replied": 0,
                    },
                    path=history_csv,
                )
                update_recruiter_status(
                    record.recruiter_email,
                    record.role,
                    "sent",
                    path=recruiters_csv,
                )

                # Refresh local df for intra-batch dedup
                history_df = load_history(history_csv)
                results.append(
                    SendResult(
                        success=True,
                        recruiter_email=record.recruiter_email,
                        candidate=candidate.name,
                        subject=subject,
                        message_id=message_id,
                        timestamp=ts,
                        dry_run=False,
                    )
                )
                sent_count += 1

                if sent_count < daily_limit and sleep_seconds > 0:
                    time.sleep(sleep_seconds)

            except smtplib.SMTPAuthenticationError:
                logger.error("SMTP authentication failed; aborting remaining sends.")
                raise
            except Exception as exc:
                logger.error("Failed outreach to %s: %s", record.recruiter_email, exc)
                if not dry_run:
                    append_history_record(
                        {
                            "recruiter_name": record.recruiter_name,
                            "recruiter_email": record.recruiter_email,
                            "role": record.role,
                            "post_url": record.post_url,
                            "candidate": candidate.name,
                            "email_sent_status": "failed",
                            "timestamp": ts,
                            "subject": "",
                            "message_id": "",
                            "followup_count": 0,
                            "last_followup_at": "",
                            "replied": 0,
                        },
                        path=history_csv,
                    )
                    update_recruiter_status(
                        record.recruiter_email,
                        record.role,
                        "failed",
                        path=recruiters_csv,
                    )
                results.append(
                    SendResult(
                        success=False,
                        recruiter_email=record.recruiter_email,
                        candidate=candidate.name,
                        error=str(exc),
                        timestamp=ts,
                        dry_run=dry_run,
                    )
                )
    finally:
        if smtp_conn is not None:
            try:
                smtp_conn.quit()
            except Exception:
                pass

    return results
