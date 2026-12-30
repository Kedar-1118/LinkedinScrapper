"""Read-only Gmail IMAP reply detector that syncs recruiter replies into CSV history."""

from __future__ import annotations

import email
import imaplib
import os
from datetime import date, datetime, timedelta
from email.utils import parseaddr
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

from outreach.config.client_config import DEFAULT_IMAP_LOOKBACK_DAYS, HISTORY_CSV
from outreach.core.csv_store import load_history, save_history
from outreach.core.logger_util import get_logger

load_dotenv()
logger = get_logger(__name__)


def extract_sender_email(raw_from_header: str) -> str:
    """Parse and normalize sender email address from an RFC 2822 From header."""
    _, addr = parseaddr(raw_from_header or "")
    return addr.strip().lower()


def get_oldest_unreplied_date(
    history_df: pd.DataFrame,
    default_days: int = DEFAULT_IMAP_LOOKBACK_DAYS,
    reference_date: date | None = None,
) -> date:
    """Compute IMAP SINCE boundary from oldest unreplied sent email timestamp."""
    fallback = (reference_date or date.today()) - timedelta(days=default_days)
    if history_df.empty:
        return fallback

    unreplied = history_df[
        (history_df["email_sent_status"].astype(str).str.strip().str.lower() == "sent")
        & (history_df["replied"].astype(str).str.strip() != "1")
    ]
    if unreplied.empty:
        return fallback

    parsed_dates: list[date] = []
    for raw_ts in unreplied["timestamp"].astype(str):
        raw_ts = raw_ts.strip()
        if not raw_ts:
            continue
        try:
            parsed_dates.append(datetime.strptime(raw_ts, "%Y-%m-%d %H:%M:%S").date())
        except ValueError:
            continue

    return min(parsed_dates) if parsed_dates else fallback


def check_replies(
    history_csv: str | Path = HISTORY_CSV,
    batch_size: int = 100,
    default_days: int = DEFAULT_IMAP_LOOKBACK_DAYS,
    email_addr: str | None = None,
    app_password: str | None = None,
) -> int:
    """Scan Gmail INBOX (read-only) for replies from pending recruiters.

    Returns the number of history rows newly marked ``replied=1``.
    """
    history_df = load_history(history_csv)
    if history_df.empty:
        logger.info("Outreach history is empty; nothing to sync.")
        return 0

    pending_mask = (
        (history_df["email_sent_status"].astype(str).str.strip().str.lower() == "sent")
        & (history_df["replied"].astype(str).str.strip() != "1")
    )
    pending_emails: set[str] = {
        str(val).strip().lower()
        for val in history_df.loc[pending_mask, "recruiter_email"].tolist()
        if str(val).strip()
    }
    if not pending_emails:
        logger.info("No unreplied sent emails pending IMAP check.")
        return 0

    user = (email_addr if email_addr is not None else os.getenv("GMAIL_EMAIL", "")).strip()
    pwd = (app_password if app_password is not None else os.getenv("GMAIL_APP_PASSWORD", "")).strip()
    if not user or not pwd or "abcd efgh" in pwd:
        raise RuntimeError("GMAIL_EMAIL and GMAIL_APP_PASSWORD must be configured in .env")

    since_date = get_oldest_unreplied_date(history_df, default_days=default_days)
    since_token = since_date.strftime("%d-%b-%Y")
    logger.info("Scanning Gmail INBOX (read-only) SINCE %s for %d pending recruiters", since_token, len(pending_emails))

    matched_senders: set[str] = set()
    mail = imaplib.IMAP4_SSL("imap.gmail.com", 993)
    try:
        mail.login(user, pwd)
        status, _ = mail.select("INBOX", readonly=True)
        if status != "OK":
            raise RuntimeError("Failed to open Gmail INBOX in read-only mode.")

        status, data = mail.search(None, "SINCE", since_token)
        if status != "OK" or not data or not data[0]:
            logger.info("No messages found SINCE %s.", since_token)
            return 0

        msg_ids = data[0].split()
        logger.info("Found %d inbox messages SINCE %s; fetching headers in batches of %d.", len(msg_ids), since_token, batch_size)

        for start in range(0, len(msg_ids), batch_size):
            chunk = msg_ids[start : start + batch_size]
            id_set = b",".join(chunk)
            fetch_status, fetched = mail.fetch(id_set, "(BODY.PEEK[HEADER.FIELDS (FROM)])")
            if fetch_status != "OK" or not fetched:
                continue

            for item in fetched:
                if not isinstance(item, tuple) or len(item) < 2:
                    continue
                raw_header = item[1]
                if not isinstance(raw_header, (bytes, bytearray)):
                    continue
                msg = email.message_from_bytes(raw_header)
                sender = extract_sender_email(msg.get("From", ""))
                if sender and sender in pending_emails:
                    matched_senders.add(sender)
    finally:
        try:
            mail.close()
        except Exception:
            pass
        try:
            mail.logout()
        except Exception:
            pass

    if not matched_senders:
        logger.info("No new recruiter replies detected.")
        return 0

    update_mask = pending_mask & history_df["recruiter_email"].astype(str).str.strip().str.lower().isin(matched_senders)
    updated_count = int(update_mask.sum())
    history_df.loc[update_mask, "replied"] = "1"
    save_history(history_df, history_csv)
    logger.info("Marked %d outreach records as replied=1 (%d unique senders).", updated_count, len(matched_senders))
    return updated_count
