"""Shared dataclasses / DTOs for the Recruitment & Outreach Automation System."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class CandidateProfile:
    """Registered client candidate configuration."""

    key: str
    name: str
    email: str
    phone: str
    linkedin: str
    location: str
    relocation: str
    work_auth: str
    availability: str
    experience: str
    resume_candidates: list[str]
    cc_emails: list[str] = field(default_factory=list)
    bcc_emails: list[str] = field(default_factory=list)
    customizer_key: str | None = None

    def resolve_resume_path(self) -> Path | None:
        """Return the first existing resume template path, or None."""
        for candidate_path in self.resume_candidates:
            p = Path(candidate_path)
            if p.exists() and p.is_file():
                return p
        return None


@dataclass(frozen=True)
class RoleConfig:
    """Target role search and filtering configuration for a candidate."""

    primary_role: str
    search_roles: list[str]
    exclusion_keywords: list[str] = field(default_factory=list)
    domain_blocklist: list[str] = field(default_factory=list)


@dataclass
class ScrapedPost:
    """Normalized recruiter post record persisted in recruiters.csv."""

    recruiter_name: str
    recruiter_email: str
    role: str
    post_url: str
    job_description: str
    email_sent_status: str = "pending"
    timestamp: str = ""


@dataclass
class CustomizationResult:
    """Result returned by the resume customization engine."""

    output_pdf_path: Path
    output_docx_path: Path | None
    provider_used: str  # "gemini" | "groq" | "openrouter" | "fallback_original"
    rewritten_summary: str
    warnings: list[str] = field(default_factory=list)


@dataclass
class SendResult:
    """Outcome of a single outreach or follow-up email attempt."""

    success: bool
    recruiter_email: str
    candidate: str
    subject: str = ""
    message_id: str = ""
    error: str = ""
    timestamp: str = ""
    dry_run: bool = False
