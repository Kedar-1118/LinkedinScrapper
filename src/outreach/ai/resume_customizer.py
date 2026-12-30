"""AI-powered PDF/DOCX resume customizer preserving original Word XML formatting."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from outreach.config.client_config import ALLOW_UNCUSTOMIZED_FALLBACK, SCRATCH_DIR
from outreach.ai.llm_client import generate_json
from outreach.core.lock_util import WordCOMLock
from outreach.core.logger_util import get_logger
from outreach.core.models import CandidateProfile, CustomizationResult

logger = get_logger(__name__)

SUMMARY_HEADERS = (
    "professional summary",
    "executive summary",
    "career summary",
    "summary",
    "profile",
    "objective",
)
EXPERIENCE_HEADERS = (
    "professional experience",
    "work experience",
    "project experience",
    "projects",
    "experience",
    "employment history",
)
SKILLS_HEADERS = (
    "technical skills",
    "core competencies",
    "skills",
    "technologies",
    "tech stack",
)
OTHER_SECTION_HEADERS = (
    "education",
    "certifications",
    "certification",
    "awards",
    "publications",
    "references",
    "languages",
    "volunteer",
)


def sanitize_filename_token(name: str) -> str:
    """Convert arbitrary text to an ASCII-safe filename token."""
    ascii_only = name.encode("ascii", errors="ignore").decode("ascii")
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", ascii_only).strip("_")
    return cleaned or "Candidate"


def _normalize_heading(text: str) -> str:
    return re.sub(r"[:\-\u2013\u2014]+$", "", (text or "").strip()).strip().lower()


def _classify_heading(text: str) -> str | None:
    """Classify a paragraph as a major resume section header if applicable."""
    norm = _normalize_heading(text)
    if not norm or len(norm) > 60:
        return None
    if norm in SUMMARY_HEADERS:
        return "summary"
    if norm in EXPERIENCE_HEADERS:
        return "experience"
    if norm in SKILLS_HEADERS:
        return "skills"
    if norm in OTHER_SECTION_HEADERS:
        return "other"
    return None


def _is_meaningful_paragraph(text: str) -> bool:
    return bool((text or "").strip())


def extract_resume_sections(doc) -> dict[str, Any]:
    """Extract paragraph indices for summary, experience, and skills sections."""
    current_section: str | None = None
    summary_indices: list[int] = []
    experience_indices: list[int] = []
    skills_indices: list[int] = []

    for idx, para in enumerate(doc.paragraphs):
        raw = para.text or ""
        section_type = _classify_heading(raw)
        if section_type is not None:
            current_section = section_type
            continue
        if not _is_meaningful_paragraph(raw):
            continue

        if current_section == "summary":
            summary_indices.append(idx)
        elif current_section == "experience":
            experience_indices.append(idx)
        elif current_section == "skills":
            skills_indices.append(idx)

    # Also capture table-based skills if present
    skills_table_cells: list[tuple[int, int, int]] = []
    for t_idx, table in enumerate(doc.tables):
        table_text = " ".join(
            cell.text.lower() for row in table.rows for cell in row.cells
        )
        if any(tok in table_text for tok in ("languages", "frameworks", "databases", "cloud", "tools", "skills")):
            for r_idx, row in enumerate(table.rows):
                for c_idx, cell in enumerate(row.cells):
                    if cell.text.strip():
                        skills_table_cells.append((t_idx, r_idx, c_idx))

    return {
        "summary_indices": summary_indices,
        "experience_indices": experience_indices,
        "skills_indices": skills_indices,
        "skills_table_cells": skills_table_cells,
    }


def _rewrite_paragraph_preserving_style(paragraph, new_text: str) -> None:
    """Overwrite paragraph text run-by-run preserving XML formatting properties (rPr)."""
    new_str = (new_text or "").strip()
    if not new_str:
        return

    runs = paragraph.runs
    if not runs:
        paragraph.add_run(new_str)
        return

    # Preserve bold lead-in label like "Environment:" or "Tools:" if present
    first_run = runs[0]
    first_text = first_run.text or ""
    if (
        len(runs) >= 2
        and first_run.bold
        and first_text.strip().endswith(":")
        and new_str.lower().startswith(first_text.strip().lower())
    ):
        remainder = new_str[len(first_text.strip()) :].lstrip()
        runs[1].text = f" {remainder}" if remainder else ""
        for extra in runs[2:]:
            extra.text = ""
        return

    first_run.text = new_str
    for extra in runs[1:]:
        extra.text = ""


def _cleanup_excess_blank_paragraphs(doc) -> None:
    """Collapse 2+ consecutive empty paragraphs into a single blank separator."""
    consecutive_blanks = 0
    to_remove = []
    for para in doc.paragraphs:
        if not (para.text or "").strip():
            consecutive_blanks += 1
            if consecutive_blanks > 1:
                to_remove.append(para)
        else:
            consecutive_blanks = 0

    for para in to_remove:
        element = para._element
        parent = element.getparent()
        if parent is not None:
            parent.remove(element)


def apply_rewrites_preserving_style(doc, sections_map: dict[str, Any], ai_payload: dict[str, Any]) -> None:
    """Apply LLM-rewritten summary, experience paragraphs, and skills to a DOCX document."""
    rewritten_summary = str(ai_payload.get("rewritten_summary", "")).strip()
    summary_indices: list[int] = sections_map.get("summary_indices", [])
    if rewritten_summary and summary_indices:
        _rewrite_paragraph_preserving_style(doc.paragraphs[summary_indices[0]], rewritten_summary)
        for extra_idx in summary_indices[1:]:
            for run in doc.paragraphs[extra_idx].runs:
                run.text = ""

    rewritten_paragraphs = ai_payload.get("rewritten_paragraphs", [])
    exp_indices: list[int] = sections_map.get("experience_indices", [])
    if isinstance(rewritten_paragraphs, list) and exp_indices:
        for para_idx, new_para in zip(exp_indices, rewritten_paragraphs):
            if isinstance(new_para, str) and new_para.strip():
                _rewrite_paragraph_preserving_style(doc.paragraphs[para_idx], new_para)

    rewritten_skills = ai_payload.get("rewritten_skills", [])
    skills_indices: list[int] = sections_map.get("skills_indices", [])
    if isinstance(rewritten_skills, list) and skills_indices:
        for para_idx, new_skill_line in zip(skills_indices, rewritten_skills):
            if isinstance(new_skill_line, str) and new_skill_line.strip():
                _rewrite_paragraph_preserving_style(doc.paragraphs[para_idx], new_skill_line)
    elif isinstance(rewritten_skills, str) and rewritten_skills.strip() and skills_indices:
        _rewrite_paragraph_preserving_style(doc.paragraphs[skills_indices[0]], rewritten_skills)

    _cleanup_excess_blank_paragraphs(doc)


def _build_tailoring_prompt(
    candidate: CandidateProfile,
    jd_text: str,
    summary_text: str,
    experience_paragraphs: list[str],
    skills_lines: list[str],
) -> str:
    payload = {
        "candidate_role_experience": candidate.experience,
        "summary": summary_text,
        "experience_paragraphs": experience_paragraphs,
        "skills": skills_lines,
    }
    return (
        "You are an expert technical resume editor specializing in US C2C contract roles.\n"
        "Align the candidate's resume sections to the target Job Description (JD) while strictly "
        "preserving truthfulness, employers, titles, dates, and historical context.\n\n"
        "Rules:\n"
        "1. Weave relevant JD technologies naturally 2 to 3 times per project/experience group.\n"
        "2. Do NOT fabricate employers, degrees, certifications, or timelines.\n"
        "3. `rewritten_paragraphs` MUST have the EXACT same number of items as input `experience_paragraphs`.\n"
        "4. `rewritten_skills` MUST be a list of strings matching input `skills` length (or concise categorized lines).\n"
        "5. Return STRICT JSON ONLY with keys: `rewritten_summary`, `rewritten_paragraphs`, `rewritten_skills`.\n\n"
        f"TARGET JOB DESCRIPTION:\n{jd_text[:5000]}\n\n"
        f"ORIGINAL RESUME SECTIONS (JSON):\n{json.dumps(payload, ensure_ascii=False)}"
    )


def _kill_hung_winword() -> None:
    """Force-terminate hung Microsoft Word processes on Windows."""
    try:
        subprocess.run(
            ["taskkill", "/f", "/im", "winword.exe"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )
    except Exception as exc:
        logger.debug("taskkill winword.exe skipped/failed: %s", exc)


def _run_docx2pdf_with_timeout(docx_path: Path, pdf_path: Path, timeout_s: int) -> None:
    from docx2pdf import convert

    error_box: list[BaseException] = []

    def _worker() -> None:
        try:
            convert(str(docx_path), str(pdf_path))
        except BaseException as exc:
            error_box.append(exc)

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()
    thread.join(timeout=timeout_s)

    if thread.is_alive():
        _kill_hung_winword()
        raise TimeoutError(f"docx2pdf timed out after {timeout_s}s for {docx_path.name}")
    if error_box:
        raise error_box[0]


def convert_docx_to_pdf(docx_path: Path, pdf_path: Path, timeout_s: int = 90) -> Path:
    """Compile DOCX to PDF via MS Word COM guarded by WordCOMLock with 1 recovery retry."""
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    with WordCOMLock():
        try:
            _run_docx2pdf_with_timeout(docx_path, pdf_path, timeout_s=timeout_s)
        except Exception as exc:
            logger.warning("docx2pdf failed (%s); killing hung Word and retrying once.", exc)
            _kill_hung_winword()
            time.sleep(1.0)
            _run_docx2pdf_with_timeout(docx_path, pdf_path, timeout_s=timeout_s)

    if not pdf_path.exists():
        raise RuntimeError(f"Expected PDF output was not created: {pdf_path}")
    return pdf_path


def _convert_pdf_to_docx(pdf_path: Path, output_docx: Path) -> Path:
    from pdf2docx import Converter

    output_docx.parent.mkdir(parents=True, exist_ok=True)
    converter = Converter(str(pdf_path))
    try:
        converter.convert(str(output_docx))
    finally:
        converter.close()
    return output_docx


def customize_resume(
    resume_path: str | Path,
    jd_text: str,
    candidate: CandidateProfile,
    output_dir: str | Path = SCRATCH_DIR,
) -> CustomizationResult:
    """Customize a client's DOCX/PDF resume to align with a JD and export as PDF."""
    import docx

    src_path = Path(resume_path)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = int(time.time())
    safe_name = sanitize_filename_token(candidate.name)
    warnings: list[str] = []

    if not src_path.exists():
        raise FileNotFoundError(f"Base resume not found: {src_path}")

    working_docx = out_dir / f"{safe_name}_Resume_{stamp}.docx"
    output_pdf = out_dir / f"{safe_name}_Resume_{stamp}.pdf"

    # 1. Normalize PDF -> DOCX if required
    if src_path.suffix.lower() == ".pdf":
        try:
            _convert_pdf_to_docx(src_path, working_docx)
        except Exception as exc:
            msg = f"pdf2docx conversion failed for {src_path.name}: {exc}"
            logger.warning(msg)
            warnings.append(msg)
            if ALLOW_UNCUSTOMIZED_FALLBACK:
                shutil.copy2(src_path, output_pdf)
                return CustomizationResult(
                    output_pdf_path=output_pdf,
                    output_docx_path=None,
                    provider_used="fallback_original",
                    rewritten_summary="",
                    warnings=warnings,
                )
            raise
    else:
        shutil.copy2(src_path, working_docx)

    # 2. Extract structure
    document = docx.Document(str(working_docx))
    sections_map = extract_resume_sections(document)
    summary_text = "\n".join(document.paragraphs[i].text for i in sections_map["summary_indices"])
    exp_paragraphs = [document.paragraphs[i].text for i in sections_map["experience_indices"]]
    skills_lines = [document.paragraphs[i].text for i in sections_map["skills_indices"]]

    provider_used = "fallback_original"
    rewritten_summary = summary_text

    # 3. AI Tailoring
    if summary_text or exp_paragraphs or skills_lines:
        prompt = _build_tailoring_prompt(
            candidate=candidate,
            jd_text=jd_text,
            summary_text=summary_text,
            experience_paragraphs=exp_paragraphs,
            skills_lines=skills_lines,
        )
        try:
            ai_payload, provider_used = generate_json(
                prompt=prompt,
                required_keys=["rewritten_summary", "rewritten_paragraphs", "rewritten_skills"],
            )
            if (
                exp_paragraphs
                and isinstance(ai_payload.get("rewritten_paragraphs"), list)
                and len(ai_payload["rewritten_paragraphs"]) != len(exp_paragraphs)
            ):
                warnings.append(
                    f"LLM returned {len(ai_payload['rewritten_paragraphs'])} experience paragraphs "
                    f"(expected {len(exp_paragraphs)}); zipping safely."
                )
            # 4. Style-preserving XML rewrite
            apply_rewrites_preserving_style(document, sections_map, ai_payload)
            document.save(str(working_docx))
            rewritten_summary = str(ai_payload.get("rewritten_summary", summary_text)).strip()
        except Exception as exc:
            msg = f"LLM customization failed; using original content ({exc})"
            logger.warning(msg)
            warnings.append(msg)
    else:
        warnings.append("No standard Summary/Experience/Skills headings detected; leaving resume content intact.")

    # 5. Convert DOCX -> PDF via MS Word COM
    try:
        convert_docx_to_pdf(working_docx, output_pdf)
    except Exception as exc:
        msg = f"docx2pdf conversion failed: {exc}"
        logger.warning(msg)
        warnings.append(msg)
        if ALLOW_UNCUSTOMIZED_FALLBACK and src_path.suffix.lower() == ".pdf":
            shutil.copy2(src_path, output_pdf)
            return CustomizationResult(
                output_pdf_path=output_pdf,
                output_docx_path=working_docx,
                provider_used="fallback_original",
                rewritten_summary=rewritten_summary,
                warnings=warnings,
            )
        raise

    return CustomizationResult(
        output_pdf_path=output_pdf,
        output_docx_path=working_docx,
        provider_used=provider_used,
        rewritten_summary=rewritten_summary,
        warnings=warnings,
    )
