"""Interactive CLI console and automated batch orchestrator."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, IntPrompt, Prompt
from rich.table import Table

from analytics import generate_html_report
from client_config import (
    ANALYTICS_OUTPUT,
    DEDUP_MODE,
    DEFAULT_DAILY_LIMIT,
    DEFAULT_FOLLOWUP_DAYS,
    HISTORY_CSV,
    RECRUITERS_CSV,
    SESSION_PATH,
    get_candidate,
    get_role_config,
    list_candidate_keys,
)
from csv_store import is_already_contacted, load_history, load_recruiters
from followup_sender import send_followups
from gmail_sender import send_outreach_batch
from imap_reply_detector import check_replies
from linkedin_login import setup_linkedin_session, validate_session
from linkedin_scraper import create_authenticated_context, scrape_for_candidate
from logger_util import get_logger
from models import ScrapedPost

load_dotenv()
console = Console()
logger = get_logger(__name__)


def _select_candidate() -> str | None:
    keys = list_candidate_keys()
    if not keys:
        console.print("[red]No candidates configured in client_config.py[/red]")
        return None

    table = Table(title="Registered Client Candidates")
    table.add_column("#", style="cyan", width=4)
    table.add_column("Key", style="bold")
    table.add_column("Name")
    table.add_column("Primary Role")
    table.add_column("Resume")

    for i, key in enumerate(keys, start=1):
        cand = get_candidate(key)
        rc = get_role_config(key)
        resume_ok = "[green]Found[/green]" if cand.resolve_resume_path() else "[yellow]Missing[/yellow]"
        table.add_row(str(i), key, cand.name, rc.primary_role, resume_ok)

    console.print(table)
    choice = IntPrompt.ask("Select candidate number", default=1)
    if 1 <= choice <= len(keys):
        return keys[choice - 1]
    console.print("[red]Invalid selection.[/red]")
    return None


def _get_pending_for_candidate(candidate_key: str) -> list[ScrapedPost]:
    cand = get_candidate(candidate_key)
    rc = get_role_config(candidate_key)
    allowed_roles = {r.strip().lower() for r in rc.search_roles}

    rec_df = load_recruiters(RECRUITERS_CSV)
    hist_df = load_history(HISTORY_CSV)
    if rec_df.empty:
        return []

    pending_df = rec_df[rec_df["email_sent_status"].astype(str).str.strip().str.lower() == "pending"]
    results: list[ScrapedPost] = []
    for _, row in pending_df.iterrows():
        role = str(row.get("role", "")).strip()
        email_addr = str(row.get("recruiter_email", "")).strip().lower()
        if allowed_roles and role.lower() not in allowed_roles:
            continue
        if is_already_contacted(hist_df, email_addr, cand.name, dedup_mode=DEDUP_MODE):
            continue
        results.append(
            ScrapedPost(
                recruiter_name=str(row.get("recruiter_name", "")),
                recruiter_email=email_addr,
                role=role,
                post_url=str(row.get("post_url", "")),
                job_description=str(row.get("job_description", "")),
                email_sent_status="pending",
                timestamp=str(row.get("timestamp", "")),
            )
        )
    return results


def option_validate_setup() -> None:
    """Option 1: Check environment, CSV schemas, session file, and candidate resumes."""
    table = Table(title="System Setup Validation")
    table.add_column("Check", style="bold")
    table.add_column("Status")
    table.add_column("Details")

    def _status_env(var: str, required: bool = False) -> tuple[str, str]:
        val = os.getenv(var, "").strip()
        if val and not val.startswith(("your_", "abcd efgh")):
            return "[green]OK[/green]", "Configured"
        return ("[red]MISSING[/red]" if required else "[yellow]UNSET[/yellow]"), f"{var} not set in .env"

    for var, req in (
        ("GMAIL_EMAIL", True),
        ("GMAIL_APP_PASSWORD", True),
        ("GEMINI_API_KEY", False),
        ("GROQ_API_KEY", False),
        ("OPENROUTER_API_KEY", False),
        ("LINKEDIN_EMAIL", False),
    ):
        st, detail = _status_env(var, req)
        table.add_row(var, st, detail)

    session_exists = Path(SESSION_PATH).exists()
    table.add_row(
        "session.json",
        "[green]OK[/green]" if session_exists else "[yellow]MISSING[/yellow]",
        "Found" if session_exists else "Run Option 2 to authenticate LinkedIn",
    )

    rec_df = load_recruiters(RECRUITERS_CSV)
    hist_df = load_history(HISTORY_CSV)
    table.add_row("recruiters.csv", "[green]OK[/green]", f"{len(rec_df)} rows (schema verified)")
    table.add_row("email_sent_history.csv", "[green]OK[/green]", f"{len(hist_df)} rows (schema verified)")

    for key in list_candidate_keys():
        cand = get_candidate(key)
        rp = cand.resolve_resume_path()
        table.add_row(
            f"Resume: {cand.name}",
            "[green]OK[/green]" if rp else "[yellow]MISSING[/yellow]",
            str(rp) if rp else f"Checked: {cand.resume_candidates}",
        )

    table.add_row(
        "Platform",
        "[green]OK[/green]" if sys.platform == "win32" else "[yellow]NON-WINDOWS[/yellow]",
        f"{sys.platform} (Word COM docx2pdf requires Windows)",
    )
    console.print(table)


def option_setup_linkedin() -> None:
    """Option 2: Setup or validate LinkedIn browser session."""
    if Path(SESSION_PATH).exists():
        if Confirm.ask("session.json already exists. Test existing session first?", default=True):
            if validate_session(SESSION_PATH):
                console.print("[green]Existing LinkedIn session is valid![/green]")
                return
            console.print("[yellow]Existing session expired. Launching headful login...[/yellow]")
    ok = setup_linkedin_session(SESSION_PATH)
    if ok:
        console.print(f"[green]LinkedIn session saved to {SESSION_PATH}.[/green]")
    else:
        console.print("[red]LinkedIn login was not completed before timeout.[/red]")


def option_scrape_candidate() -> None:
    """Option 3: Run headless LinkedIn scraper for one candidate."""
    key = _select_candidate()
    if not key:
        return
    try:
        posts = scrape_for_candidate(key)
        pending = sum(1 for p in posts if p.email_sent_status == "pending")
        mismatched = sum(1 for p in posts if p.email_sent_status == "mismatched_role")
        console.print(
            f"[green]Scrape complete.[/green] Matched pending: {pending} | Mismatched logged: {mismatched}"
        )
    except Exception as exc:
        logger.exception("Scrape failed for %s", key)
        console.print(f"[red]Scrape failed:[/red] {exc}")


def option_review_pending() -> None:
    """Option 4: Display pending recruiter records."""
    df = load_recruiters(RECRUITERS_CSV)
    pending = df[df["email_sent_status"].astype(str).str.strip().str.lower() == "pending"]
    if pending.empty:
        console.print("[yellow]No pending recruiter records found.[/yellow]")
        return

    table = Table(title=f"Pending Recruiters ({len(pending)})")
    table.add_column("Recruiter")
    table.add_column("Email")
    table.add_column("Role")
    table.add_column("Scraped At")
    for _, row in pending.head(30).iterrows():
        table.add_row(
            str(row.get("recruiter_name", "")),
            str(row.get("recruiter_email", "")),
            str(row.get("role", "")),
            str(row.get("timestamp", "")),
        )
    console.print(table)
    if len(pending) > 30:
        console.print(f"[dim]...and {len(pending) - 30} more records.[/dim]")


def option_send_outreach() -> None:
    """Option 5: Customize resumes & dispatch outreach emails."""
    key = _select_candidate()
    if not key:
        return
    pending = _get_pending_for_candidate(key)
    if not pending:
        console.print("[yellow]No eligible pending records for this candidate.[/yellow]")
        return

    console.print(f"Found [bold]{len(pending)}[/bold] eligible pending recruiters for [cyan]{key}[/cyan].")
    mode = Prompt.ask("Mode", choices=["test", "live"], default="test")
    limit = IntPrompt.ask("Daily send limit", default=min(DEFAULT_DAILY_LIMIT, len(pending)))

    dry_run = mode == "test"
    if not dry_run:
        confirm = Prompt.ask('Type "SEND" to confirm LIVE email dispatch')
        if confirm.strip() != "SEND":
            console.print("[yellow]Live outreach cancelled.[/yellow]")
            return

    results = send_outreach_batch(key, pending, dry_run=dry_run, daily_limit=limit)
    ok_count = sum(1 for r in results if r.success)
    fail_count = len(results) - ok_count
    console.print(f"[green]Completed:[/green] {ok_count} succeeded, {fail_count} failed (dry_run={dry_run}).")


def option_send_followups() -> None:
    """Option 6: Send threaded follow-ups."""
    days = IntPrompt.ask("Days since initial send", default=DEFAULT_FOLLOWUP_DAYS)
    exact = Confirm.ask("Match EXACT day only? (No = >= X days catch-up)", default=False)
    mode = Prompt.ask("Mode", choices=["test", "live"], default="test")
    dry_run = mode == "test"
    if not dry_run:
        confirm = Prompt.ask('Type "SEND" to confirm LIVE follow-up dispatch')
        if confirm.strip() != "SEND":
            console.print("[yellow]Follow-up dispatch cancelled.[/yellow]")
            return

    results = send_followups(days_threshold=days, exact_day=exact, dry_run=dry_run)
    ok_count = sum(1 for r in results if r.success)
    console.print(f"[green]Follow-ups complete:[/green] {ok_count}/{len(results)} succeeded (dry_run={dry_run}).")


def option_sync_replies() -> None:
    """Option 7: Scan Gmail inbox (read-only IMAP) for recruiter replies."""
    try:
        updated = check_replies()
        console.print(f"[green]IMAP sync complete.[/green] Newly marked replies: {updated}")
    except Exception as exc:
        logger.exception("IMAP sync failed")
        console.print(f"[red]IMAP sync failed:[/red] {exc}")


def option_batch_all_candidates() -> None:
    """Option 8: Run full automated pipeline for ALL registered candidates."""
    mode = Prompt.ask("Batch sending mode", choices=["test", "live"], default="test")
    global_limit = IntPrompt.ask("Global daily email limit", default=DEFAULT_DAILY_LIMIT)
    dry_run = mode == "test"

    if not dry_run:
        confirm = Prompt.ask('Type "SEND" to confirm LIVE batch outreach for ALL candidates')
        if confirm.strip() != "SEND":
            console.print("[yellow]Batch run cancelled.[/yellow]")
            return

    from playwright.sync_api import sync_playwright

    remaining = global_limit
    keys = list_candidate_keys()
    console.print(f"Starting batch pipeline for {len(keys)} candidate(s) (mode={mode}, limit={global_limit}).")

    with sync_playwright() as p:
        try:
            browser, context = create_authenticated_context(p, session_path=SESSION_PATH)
        except Exception as exc:
            console.print(f"[red]Could not initialize LinkedIn session:[/red] {exc}")
            return

        try:
            for key in keys:
                if remaining <= 0:
                    console.print("[yellow]Global daily limit reached; ending batch.[/yellow]")
                    break
                console.rule(f"[bold cyan]Candidate: {key}[/bold cyan]")
                try:
                    cand = get_candidate(key)
                    if not cand.resolve_resume_path() and not dry_run:
                        console.print(f"[yellow]Skipping {key}: resume template missing.[/yellow]")
                        continue

                    scrape_for_candidate(key, context=context)
                    pending = _get_pending_for_candidate(key)
                    if not pending:
                        console.print(f"[dim]No pending recruiters for {key}.[/dim]")
                        continue

                    results = send_outreach_batch(
                        candidate_key=key,
                        records=pending,
                        dry_run=dry_run,
                        daily_limit=remaining,
                    )
                    sent_now = sum(1 for r in results if r.success)
                    remaining -= sent_now
                    console.print(
                        f"[green]{key}:[/green] {sent_now} sent/simulated, remaining quota: {remaining}"
                    )
                except Exception as exc:
                    logger.exception("Batch error for candidate %s", key)
                    console.print(f"[red]Error processing {key}:[/red] {exc} (continuing)")
        finally:
            context.close()
            browser.close()

    console.print("[bold green]Automated batch pipeline finished.[/bold green]")


def option_generate_analytics() -> None:
    """Option 9: Generate dark-themed analytics_report.html dashboard."""
    out = generate_html_report(RECRUITERS_CSV, HISTORY_CSV, ANALYTICS_OUTPUT)
    console.print(f"[green]Analytics dashboard generated:[/green] {out.resolve()}")


def main() -> None:
    """Launch the interactive terminal menu."""
    menu_text = (
        "[cyan]1.[/cyan] Validate Setup & Configuration\n"
        "[cyan]2.[/cyan] Setup / Test LinkedIn Login Session\n"
        "[cyan]3.[/cyan] Scrape LinkedIn Posts for Candidate\n"
        "[cyan]4.[/cyan] Review Pending Recruiter Records\n"
        "[cyan]5.[/cyan] Customize Resume & Send Outreach\n"
        "[cyan]6.[/cyan] Send Threaded Follow-Ups\n"
        "[cyan]7.[/cyan] Sync Recruiter Replies (Gmail IMAP)\n"
        "[cyan]8.[/cyan] Run Full Pipeline for ALL Candidates (Batch Mode)\n"
        "[cyan]9.[/cyan] Generate Analytics Dashboard (HTML)\n"
        "[cyan]0.[/cyan] Exit"
    )
    actions = {
        "1": option_validate_setup,
        "2": option_setup_linkedin,
        "3": option_scrape_candidate,
        "4": option_review_pending,
        "5": option_send_outreach,
        "6": option_send_followups,
        "7": option_sync_replies,
        "8": option_batch_all_candidates,
        "9": option_generate_analytics,
    }

    while True:
        console.print()
        console.print(
            Panel(
                menu_text,
                title="[bold white]Recruitment & Outreach Automation System[/bold white]",
                border_style="blue",
            )
        )
        choice = Prompt.ask("Select option", choices=[*actions.keys(), "0"], default="1")
        if choice == "0":
            console.print("Goodbye.")
            break
        actions[choice]()


if __name__ == "__main__":
    main()
"""Root CLI entry point for the Recruitment & Outreach Automation System."""

from __future__ import annotations

import sys
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from outreach.cli.app import main  # noqa: E402

if __name__ == "__main__":
    main()

