"""Atomic CSV persistence layer with automatic runtime schema migration."""

from __future__ import annotations

import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from outreach.core.logger_util import get_logger
from outreach.core.models import ScrapedPost

logger = get_logger(__name__)

RECRUITERS_COLUMNS: list[str] = [
    "recruiter_name",
    "recruiter_email",
    "role",
    "post_url",
    "job_description",
    "email_sent_status",
    "timestamp",
]

RECRUITERS_DEFAULTS: dict[str, Any] = {
    "recruiter_name": "",
    "recruiter_email": "",
    "role": "",
    "post_url": "",
    "job_description": "",
    "email_sent_status": "pending",
    "timestamp": "",
}

HISTORY_COLUMNS: list[str] = [
    "recruiter_name",
    "recruiter_email",
    "role",
    "post_url",
    "candidate",
    "email_sent_status",
    "timestamp",
    "subject",
    "message_id",
    "followup_count",
    "last_followup_at",
    "replied",
]

HISTORY_DEFAULTS: dict[str, Any] = {
    "recruiter_name": "",
    "recruiter_email": "",
    "role": "",
    "post_url": "",
    "candidate": "",
    "email_sent_status": "sent",
    "timestamp": "",
    "subject": "",
    "message_id": "",
    "followup_count": "0",
    "last_followup_at": "",
    "replied": "0",
}


def now_iso() -> str:
    """Return current local timestamp as YYYY-MM-DD HH:MM:SS."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def atomic_write_csv(df: pd.DataFrame, path: str | Path) -> None:
    """Write DataFrame to a temp sibling file and atomically replace target."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.stem}_",
        suffix=".tmp",
        dir=str(target.parent),
    )
    os.close(fd)
    try:
        df.to_csv(tmp_name, index=False, encoding="utf-8")
        os.replace(tmp_name, target)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def ensure_csv_schema(
    path: str | Path,
    columns: list[str],
    defaults: dict[str, Any],
) -> pd.DataFrame:
    """Ensure CSV exists with canonical columns, migrating older schemas safely."""
    target = Path(path)
    if not target.exists():
        df = pd.DataFrame(columns=columns)
        atomic_write_csv(df, target)
        return df

    try:
        df = pd.read_csv(target, dtype=str, keep_default_na=False, encoding="utf-8")
    except pd.errors.EmptyDataError:
        df = pd.DataFrame(columns=columns)
        atomic_write_csv(df, target)
        return df

    migrated = False
    for col in columns:
        if col not in df.columns:
            df[col] = str(defaults.get(col, ""))
            migrated = True
            logger.info("Migrated %s: added missing column '%s'", target.name, col)

    # Canonical column order, keeping any unexpected extra columns at the end
    extra_cols = [c for c in df.columns if c not in columns]
    ordered_cols = [*columns, *extra_cols]
    if list(df.columns) != ordered_cols:
        df = df[ordered_cols]
        migrated = True

    if migrated:
        atomic_write_csv(df, target)

    return df


def load_recruiters(path: str | Path = "recruiters.csv") -> pd.DataFrame:
    """Load recruiters.csv with schema validation."""
    return ensure_csv_schema(path, RECRUITERS_COLUMNS, RECRUITERS_DEFAULTS)


def save_recruiters(df: pd.DataFrame, path: str | Path = "recruiters.csv") -> None:
    """Persist recruiters.csv atomically."""
    atomic_write_csv(df, path)


def load_history(path: str | Path = "email_sent_history.csv") -> pd.DataFrame:
    """Load email_sent_history.csv with schema validation."""
    return ensure_csv_schema(path, HISTORY_COLUMNS, HISTORY_DEFAULTS)


def save_history(df: pd.DataFrame, path: str | Path = "email_sent_history.csv") -> None:
    """Persist email_sent_history.csv atomically."""
    atomic_write_csv(df, path)


def upsert_scraped_posts(posts: list[ScrapedPost], path: str | Path = "recruiters.csv") -> int:
    """Append newly scraped posts deduplicated by (recruiter_email, role).

    Returns number of new rows inserted.
    """
    if not posts:
        return 0

    df = load_recruiters(path)
    existing_keys: set[tuple[str, str]] = {
        (str(row["recruiter_email"]).strip().lower(), str(row["role"]).strip().lower())
        for _, row in df.iterrows()
    }

    new_rows: list[dict[str, str]] = []
    for post in posts:
        email_norm = post.recruiter_email.strip().lower()
        role_norm = post.role.strip().lower()
        key = (email_norm, role_norm)
        if not email_norm or key in existing_keys:
            continue
        existing_keys.add(key)
        new_rows.append(
            {
                "recruiter_name": post.recruiter_name.strip(),
                "recruiter_email": email_norm,
                "role": post.role.strip(),
                "post_url": post.post_url.strip(),
                "job_description": post.job_description.strip(),
                "email_sent_status": post.email_sent_status.strip() or "pending",
                "timestamp": post.timestamp or now_iso(),
            }
        )

    if not new_rows:
        return 0

    df_new = pd.DataFrame(new_rows, columns=RECRUITERS_COLUMNS)
    combined = pd.concat([df, df_new], ignore_index=True)
    save_recruiters(combined, path)
    return len(new_rows)


def is_already_contacted(
    history_df: pd.DataFrame,
    recruiter_email: str,
    candidate: str,
    dedup_mode: str = "per_candidate",
) -> bool:
    """Check whether a recruiter has already been emailed successfully."""
    if history_df.empty:
        return False
    email_norm = recruiter_email.strip().lower()
    cand_norm = candidate.strip().lower()
    mask_email = history_df["recruiter_email"].astype(str).str.strip().str.lower() == email_norm
    mask_sent = history_df["email_sent_status"].astype(str).str.strip().str.lower() == "sent"
    if dedup_mode == "global":
        return bool((mask_email & mask_sent).any())
    mask_cand = history_df["candidate"].astype(str).str.strip().str.lower() == cand_norm
    return bool((mask_email & mask_cand & mask_sent).any())


def append_history_record(record: dict[str, Any], path: str | Path = "email_sent_history.csv") -> None:
    """Append a single outreach history record atomically."""
    df = load_history(path)
    normalized = {col: str(record.get(col, HISTORY_DEFAULTS.get(col, ""))) for col in HISTORY_COLUMNS}
    if not normalized["timestamp"]:
        normalized["timestamp"] = now_iso()
    combined = pd.concat([df, pd.DataFrame([normalized], columns=HISTORY_COLUMNS)], ignore_index=True)
    save_history(combined, path)


def update_recruiter_status(
    recruiter_email: str,
    role: str,
    new_status: str,
    path: str | Path = "recruiters.csv",
) -> None:
    """Update email_sent_status for matching recruiter+role rows."""
    df = load_recruiters(path)
    if df.empty:
        return
    email_norm = recruiter_email.strip().lower()
    role_norm = role.strip().lower()
    mask = (
        (df["recruiter_email"].astype(str).str.strip().str.lower() == email_norm)
        & (df["role"].astype(str).str.strip().str.lower() == role_norm)
    )
    if mask.any():
        df.loc[mask, "email_sent_status"] = new_status
        save_recruiters(df, path)
