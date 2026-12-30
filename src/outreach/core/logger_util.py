"""Structured rotating logger with automatic secret redaction."""

from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

_SECRET_ENV_KEYS = (
    "LINKEDIN_PASSWORD",
    "GMAIL_APP_PASSWORD",
    "GEMINI_API_KEY",
    "OPENROUTER_API_KEY",
    "GROQ_API_KEY",
)


class SecretRedactionFilter(logging.Filter):
    """Scrub sensitive credential values from every log message."""

    def __init__(self) -> None:
        super().__init__()
        self._secrets: list[str] = []
        for key in _SECRET_ENV_KEYS:
            val = os.getenv(key, "").strip()
            if val and len(val) >= 4:
                self._secrets.append(val)

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
            redacted = msg
            for secret in self._secrets:
                if secret in redacted:
                    redacted = redacted.replace(secret, "***REDACTED***")
            if redacted != msg:
                record.msg = redacted
                record.args = ()
        except Exception:
            pass
        return True


def get_logger(name: str, log_dir: str = "logs", level: int = logging.INFO) -> logging.Logger:
    """Return a configured logger writing to rotating file and console."""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    logger.setLevel(level)
    logger.propagate = False

    redactor = SecretRedactionFilter()
    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Rotating file handler
    Path(log_dir).mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        filename=Path(log_dir) / "pipeline.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(formatter)
    file_handler.addFilter(redactor)
    logger.addHandler(file_handler)

    # Console handler (warnings and above to keep Rich UI clean)
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.WARNING)
    console_handler.setFormatter(formatter)
    console_handler.addFilter(redactor)
    logger.addHandler(console_handler)

    return logger
