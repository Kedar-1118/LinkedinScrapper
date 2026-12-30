# Software Requirements Specification (SRS) & Low-Level Design (LLD)
## Recruitment and Outreach Automation System

| Document Control | Value |
| :--- | :--- |
| **System Name** | Recruitment and Outreach Automation System (LinkedIn & Gmail Automation) |
| **Version** | 1.0 |
| **Date** | 2026-12-30 |
| **Operating Mode** | Client Application Mode (US Corp-to-Corp / C2C Contract Outreach) |
| **Target Platform** | Windows 10/11, Python 3.10+, Microsoft Word (Licensed) |
| **Status** | Draft — Ready for Implementation |

---

## Table of Contents

- **Part I — Software Requirements Specification (SRS)**
  1. [Introduction](#1-introduction)
  2. [Overall Description](#2-overall-description)
  3. [Functional Requirements](#3-functional-requirements)
  4. [External Interface Requirements](#4-external-interface-requirements)
  5. [Non-Functional Requirements](#5-non-functional-requirements)
  6. [Constraints, Assumptions & Risks](#6-constraints-assumptions--risks)
- **Part II — Low-Level Design (LLD)**
  7. [System Architecture & Diagrams](#7-system-architecture--diagrams)
  8. [Directory & Module Layout](#8-directory--module-layout)
  9. [Data Models & Storage Schema](#9-data-models--storage-schema)
  10. [Detailed Module Specifications](#10-detailed-module-specifications)
  11. [Core Algorithms & Workflows](#11-core-algorithms--workflows)
  12. [Error Handling, Concurrency & Recovery](#12-error-handling-concurrency--recovery)
  13. [Configuration & Environment Specification](#13-configuration--environment-specification)
  14. [Security & Privacy Design](#14-security--privacy-design)
  15. [Extensibility Guidelines](#15-extensibility-guidelines)
  16. [Test Strategy & Acceptance Criteria](#16-test-strategy--acceptance-criteria)
  17. [Implementation Roadmap](#17-implementation-roadmap)

---

# Part I — Software Requirements Specification (SRS)

## 1. Introduction

### 1.1 Purpose
This document specifies the functional requirements, non-functional requirements, external interfaces, and detailed Low-Level Design (LLD) for the **Recruitment and Outreach Automation System**. It serves as the single engineering blueprint to build, test, maintain, and extend the application from scratch.

### 1.2 Scope
The system is a command-line driven (CLI) automation pipeline that manages cold email outreach to recruiters posting US-based Corp-to-Corp (C2C) contract jobs on LinkedIn. Operating in **Client Application Mode**, the system executes outreach on behalf of one or more registered client candidates.

**In Scope:**
- Interactive CLI console for manual and automated batch orchestration.
- Headful one-time LinkedIn authentication and persistent session cookie storage.
- Headless LinkedIn post scraping (last 24 hours, US geo-targeted) with strict spam, location, and domain filtering.
- Multi-provider Generative AI resume customization (DOCX/PDF input, formatting-preserving DOCX rewrite, PDF export via Word COM).
- Personalized cold outreach email dispatch via Gmail SMTP with deduplication and anti-throttling.
- Threaded follow-up email automation using `In-Reply-To` and `References` headers with AI-generated value propositions.
- Read-only Gmail IMAP inbox scanning for recruiter reply detection.
- Pipeline metrics aggregation and dark-themed HTML dashboard generation.
- CSV-based local persistence with runtime schema migration.

**Out of Scope (v1.0):**
- Web-based GUI or multi-user SaaS hosting.
- Automated CAPTCHA/2FA solving (handled manually by the operator during headful login).
- Cross-platform Linux/macOS PDF compilation via MS Word COM (Windows is required for v1.0).
- Direct LinkedIn DM/InMail automation or Easy Apply submission.
- CRM integrations (Salesforce, HubSpot, etc.).

### 1.3 Definitions & Acronyms

| Term | Definition |
| :--- | :--- |
| **C2C** | Corp-to-Corp — a B2B contract staffing arrangement between two corporations. |
| **JD** | Job Description — raw text content extracted from a recruiter's LinkedIn post. |
| **Bench Marketer** | Third-party staffing vendor advertising available consultants ("hotlist") rather than open hiring requirements. |
| **COM** | Component Object Model — Windows IPC mechanism used to automate Microsoft Word. |
| **SMTP / STARTTLS** | Simple Mail Transfer Protocol with opportunistic TLS upgrade (port 587) or implicit SSL (port 465). |
| **IMAP** | Internet Message Access Protocol (SSL port 993) used for reading inbox headers. |
| **LLM** | Large Language Model — Gemini (primary), Groq and OpenRouter (fallbacks). |
| **SRS / LLD** | Software Requirements Specification / Low-Level Design. |

---

## 2. Overall Description

### 2.1 System Context
The system runs locally on a Windows operator workstation and interacts with four external systems:
1. **LinkedIn** (via Playwright Chromium browser automation).
2. **Gmail SMTP / IMAP** (via Python `smtplib` / `imaplib` with Google App Password).
3. **LLM Providers** (Google Gemini API, OpenRouter API, Groq API over HTTPS).
4. **Microsoft Word Desktop** (via Windows COM / `docx2pdf`).

### 2.2 User Roles
- **Operator (Admin)**: Configures `.env` and `client_config.py`, completes first-time LinkedIn login (including 2FA/CAPTCHA), reviews scraped records, approves live outreach (`SEND`), triggers batch runs, syncs replies, and inspects analytics reports.
- **Client Candidate** *(passive)*: Represented by profile configuration and resume template; receives CC on outreach/follow-up emails.
- **Team Lead / Admin BCC** *(passive)*: Optionally CC'd/BCC'd on dispatched emails for visibility and audit.

### 2.3 Operating Environment
- **OS**: Windows 10/11 (64-bit) — required for Microsoft Word COM automation.
- **Runtime**: Python 3.10+.
- **Installed Software**: Licensed Microsoft Word desktop application; Playwright Chromium binaries (`playwright install`).
- **Storage**: Local filesystem (flat CSV databases, JSON browser session, resume assets, temporary scratch directory).

### 2.4 CLI Menu Overview
The interactive console (`main.py`) exposes a `rich`-formatted menu covering:

| Option | Action | Mode |
| :---: | :--- | :--- |
| `1` | Validate Setup & Configuration (`.env`, Word COM, CSV schemas, candidate resumes) | Diagnostic |
| `2` | Setup / Test LinkedIn Login Session (Headful login → `session.json`) | Auth |
| `3` | Scrape LinkedIn Posts for Selected Candidate | Scrape |
| `4` | Review Pending Recruiter Records | Inspect |
| `5` | Customize Resume & Send Outreach (requires typing `"SEND"` in Live mode) | Outreach |
| `6` | Send Threaded Follow-Ups (unanswered after X days, default 7) | Follow-Up |
| `7` | Sync Recruiter Replies via Gmail IMAP | Sync |
| `8` | Run Full Pipeline for ALL Candidates (Automated Batch Mode) | Batch |
| `9` | Generate Analytics Dashboard (`analytics_report.html`) | Reporting |
| `0` | Exit | Control |

---

## 3. Functional Requirements

### 3.1 FR-01: Authentication & Session Management
- **FR-01.1**: The system shall launch a headful Chromium browser window via Playwright to allow the operator to authenticate into LinkedIn.
- **FR-01.2**: The operator shall be able to manually complete credentials, 2FA prompts, or CAPTCHA challenges.
- **FR-01.3**: Once the LinkedIn global navigation element is detected, the system shall serialize cookies and local storage to `session.json` and close the browser cleanly.
- **FR-01.4**: Subsequent scraping runs shall load `session.json` in headless mode. If the session is expired or redirected to a login/checkpoint page, the system shall abort scraping with a clear prompt to re-run Option 2.

### 3.2 FR-02: Targeted LinkedIn Scraping
- **FR-02.1**: For each configured `search_role` of a candidate, the scraper shall construct the search query:
  `"<Role>" + C2C -hotlist -fulltime -"available consultants" -Bench`
- **FR-02.2**: Searches shall target LinkedIn content posts filtered to: **last 24 hours**, **sorted by date**, and **geo-targeted to United States (`geoUrn=103644278`)**.
- **FR-02.3**: The scraper shall scroll the feed **6 times** and click visible `"See more"` expanders to expose full post text.
- **FR-02.4**: The scraper shall extract the recruiter's name from the `/in/` profile link inside each post card.
- **FR-02.5**: The scraper shall extract the canonical post URL using the **Three-Dots Clipboard Interceptor** (scroll card to center → click `button[aria-label*='control menu for post']` → click `"Copy link"` → read cleared clipboard → strip tracking query params).
- **FR-02.6**: The scraper shall extract recruiter email(s) checking `mailto:` links first, then scanning whitespace-separated text nodes with regex:
  `[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}`
- **FR-02.7**: Scraped records shall be persisted to `recruiters.csv` with initial status `pending` (or `mismatched_role` if rejected by domain check when logged).

### 3.3 FR-03: Strict Filtering
- **FR-03.1 (Location Filter — `is_usa_job`)**: Reject posts matching `NON_USA_INDICATORS` (e.g., Pune, Noida, Hyderabad, Bangalore, Chennai, India, Canada, Toronto, UK, Remote India, IST). Accept posts matching explicit US indicators (major US cities, state abbreviations like `Dallas, TX`, `USA`, `United States`, `EST/CST/PST`).
- **FR-03.2 (Bench Marketer Exclusion)**: Exclude posts containing phrases such as `"on my bench"`, `"candidate available"`, `"available consultants"`, `"marketing my consultant"`, `"hotlist"`, `"bench sales"`, or candidate-specific `exclusion_keywords`.
- **FR-03.3 (Domain Mismatch Check — `matches_strict_filter`)**: Parse likely declared job title lines from the post and exclude posts whose target domain (e.g., QA, SDET, DevOps, Salesforce, SAP, ServiceNow) does not align with the candidate's configured `target_roles` / `search_roles`.

### 3.4 FR-04: AI Resume Customization
- **FR-04.1**: Support both `.docx` and `.pdf` source resumes. If input is `.pdf`, convert to temporary `.docx` via `pdf2docx`.
- **FR-04.2**: Extract three structural sections:
  - **Professional Summary** (under headings like `PROFESSIONAL SUMMARY`, `SUMMARY`, etc.)
  - **Project Experience** (paragraphs under experience/project headings until next major divider such as `EDUCATION`)
  - **Technical Skills** (tables or bullet lists)
- **FR-04.3**: Send extracted JSON structures and the target JD to the LLM provider chain: **Gemini (primary) → Groq (fallback 1) → OpenRouter (fallback 2)**.
- **FR-04.4**: Request strict structured JSON output containing:
  - `rewritten_summary` (string)
  - `rewritten_paragraphs` (array of strings aligned 1:1 with input experience paragraphs)
  - `rewritten_skills` (array/string structure aligned with input skills)
- **FR-04.5**: Prompt rules shall weave relevant JD technologies **2 to 3 times per project** while preserving authentic historical context, employers, dates, and candidate truthfulness.
- **FR-04.6**: Write rewritten text back **run-by-run** into the `.docx` XML nodes so original font family, font size, bold/italic, underline, color, alignment, and paragraph styles are preserved. Normalize consecutive blank spacing and continuous section boundaries.
- **FR-04.7**: Compile the modified `.docx` to `.pdf` using Windows Word COM (`docx2pdf`) guarded by a thread-safe file mutex (`lock_util.py`). Terminate hung `winword.exe` processes on timeout/failure and retry cleanly.
- **FR-04.8**: Support pluggable client-specific customizers (e.g., `safi_customizer.py`, `tanuja_customizer.py`) dispatched by candidate key from `gmail_sender.py`.

### 3.5 FR-05: Cold Outreach Email Dispatch
- **FR-05.1**: Support both **Test/Dry-Run mode** (logs/renders without sending or redirects to admin test email) and **Live mode**.
- **FR-05.2**: In interactive Live mode, require explicit operator confirmation by typing `"SEND"` before dispatching emails.
- **FR-05.3**: Build a dynamic hook sentence by scanning the JD against 60+ `JD_KEYWORDS`, selecting the **top 3 matches**, e.g.:
  `"My hands-on experience with Java, Spring Boot, and PostgreSQL maps directly to what you are looking for..."`
- **FR-05.4**: Connect to `smtp.gmail.com:587` with `STARTTLS`; on timeout or block, fall back to `smtp.gmail.com:465` with SSL.
- **FR-05.5**: Deduplicate before sending against `email_sent_history.csv`.
- **FR-05.6**: Enforce a minimum **3-second sleep delay** between consecutive email sends (anti-throttling).
- **FR-05.7**: Attach the customized PDF using a randomized/timestamped filename (`<CandidateName>_Resume_<epoch>.pdf`) to prevent Gmail preview caching, and sanitize non-ASCII characters in attachment headers to avoid `"noname"` attachments.
- **FR-05.8**: Support CC (client candidate and/or team lead) and BCC (admin) headers.
- **FR-05.9**: Record the SMTP `Message-ID`, subject, timestamp, status, and metadata in `email_sent_history.csv` and update `recruiters.csv`.
- **FR-05.10**: Respect global daily send limits configured by the operator.

### 3.6 FR-06: Threaded Follow-Up Pipeline
- **FR-06.1**: Scan `email_sent_history.csv` for records matching:
  - `email_sent_status == "sent"`
  - `followup_count == 0`
  - `replied == 0`
  - Sent `X` days ago (default `X = 7`; configurable, with optional `>= X` catch-up window to avoid missed runs).
- **FR-06.2**: Configure email threading headers using the original `message_id`:
  - `In-Reply-To: <original_message_id>`
  - `References: <original_message_id>`
  - Subject prefixed with `"Re: "` (if not already prefixed).
- **FR-06.3**: Call OpenRouter API (with Groq/Gemini fallback optional) to generate a concise **1–2 sentence value proposition** tying the client's core skills to the recruiter's JD.
- **FR-06.4**: Re-attach the candidate's resume PDF, CC candidate and team lead, BCC admin, and send via SMTP with the same 3-second throttling.
- **FR-06.5**: Increment `followup_count` and update `last_followup_at` in `email_sent_history.csv`.

### 3.7 FR-07: IMAP Reply Synchronization
- **FR-07.1**: Connect to `imap.gmail.com:993` via SSL and open `INBOX` in **read-only mode**.
- **FR-07.2**: Determine the search lower bound from the timestamp of the oldest unreplied sent email in `email_sent_history.csv` (defaulting to **30 days ago** if none exist).
- **FR-07.3**: Execute `SEARCH SINCE DD-Mon-YYYY` (e.g., `SINCE 12-Jun-2026`).
- **FR-07.4**: Fetch message headers in **batches of 100** to optimize memory and network latency.
- **FR-07.5**: Parse headers with `email.message_from_bytes`, extract clean lowercase sender email addresses (`email.utils.parseaddr`), and cross-reference against unreplied records.
- **FR-07.6**: For every match, update `replied = 1` in `email_sent_history.csv` (and optionally skip future follow-ups).

### 3.8 FR-08: Automated Batch Processing
- **FR-08.1**: Prompt operator for sending mode (`Test`/`Live`) and global daily email limit.
- **FR-08.2**: Initialize the LinkedIn browser session once and reuse it across candidates.
- **FR-08.3**: Iterate over all registered candidates in `client_config.py`:
  1. Validate candidate config and resume template availability.
  2. Run scraper headlessly for the candidate's roles.
  3. Load updated DB, deduplicate already-contacted recruiters for that candidate, and collect pending records.
  4. Customize resume per recruiter JD.
  5. Dispatch outreach emails (respecting remaining global daily quota).
  6. Persist send events to CSV databases.
- **FR-08.4**: If one candidate fails validation or hits an error, log the error and continue to the next candidate without crashing the entire batch.

### 3.9 FR-09: Analytics & Reporting
- **FR-09.1**: Compute pipeline KPIs from `recruiters.csv` and `email_sent_history.csv`:
  - Total scraped, pending, sent, failed, mismatched roles
  - Total follow-ups sent
  - Total replies & reply rate (%)
  - Breakdown by candidate, role, and daily outreach volume
- **FR-09.2**: Export a self-contained, dark-themed HTML report at `analytics_report.html` (responsive layout, KPI cards, breakdown tables, inline CSS/JS charts).

---

## 4. External Interface Requirements

### 4.1 User Interface
- Terminal UI rendered with `rich` (tables, panels, progress indicators, status badges, confirmation prompts).
- Static HTML dashboard (`analytics_report.html`) viewable in any modern browser.

### 4.2 Software & Network Interfaces

| Interface | Protocol / Endpoint | Auth Mechanism | Purpose |
| :--- | :--- | :--- | :--- |
| LinkedIn Web | HTTPS via Playwright Chromium | Session cookies (`session.json`) | Search & scrape C2C job posts |
| Gmail SMTP (Primary) | `smtp.gmail.com:587` (STARTTLS) | `GMAIL_EMAIL` + `GMAIL_APP_PASSWORD` | Send cold emails & follow-ups |
| Gmail SMTP (Fallback) | `smtp.gmail.com:465` (SSL) | `GMAIL_EMAIL` + `GMAIL_APP_PASSWORD` | Fallback if port 587 fails |
| Gmail IMAP | `imap.gmail.com:993` (SSL) | `GMAIL_EMAIL` + `GMAIL_APP_PASSWORD` | Read-only inbox reply scan |
| Google Gemini API | HTTPS REST (`generativelanguage.googleapis.com`) | `GEMINI_API_KEY` | Primary resume customization LLM |
| Groq API | HTTPS REST (`api.groq.com`) | `GROQ_API_KEY` | Fallback 1 LLM |
| OpenRouter API | HTTPS REST (`openrouter.ai/api/v1`) | `OPENROUTER_API_KEY` | Fallback 2 / follow-up value prop LLM |
| Microsoft Word | Windows COM (`docx2pdf`) | Local licensed desktop app | High-fidelity DOCX → PDF conversion |

### 4.3 Hardware Interfaces
- Standard x64 Windows workstation, minimum 4 GB RAM (8 GB+ recommended for Chromium + MS Word + `pdf2docx`).
- Reliable internet connection and disk space for temporary files in `scratch/`.

---

## 5. Non-Functional Requirements

| ID | Category | Requirement |
| :--- | :--- | :--- |
| **NFR-01** | Reliability | Atomic CSV writes (write to temp file + `os.replace`) to prevent corruption on unexpected termination. |
| **NFR-02** | Resilience | LLM calls must implement a 3-provider fallback chain with exponential backoff on HTTP 429/5xx. |
| **NFR-03** | Concurrency Safety | All MS Word COM calls must acquire `lock_util.py` file mutex; stale locks older than a configurable TTL (e.g., 120s) must be safely recoverable. |
| **NFR-04** | Anti-Spam / Compliance | Minimum 3-second delay between outbound emails; configurable daily send cap; Test/Live separation. |
| **NFR-05** | Performance | IMAP scans must window by oldest unreplied timestamp and fetch headers in batches of 100. |
| **NFR-06** | Maintainability | Modular architecture with clean separation of scraping, filtering, AI tailoring, emailing, IMAP sync, and analytics. Pluggable per-client resume customizers. |
| **NFR-07** | Schema Evolution | Runtime CSV header validation & automatic migration when new columns are added. |
| **NFR-08** | Security | Credentials stored exclusively in `.env` (never hardcoded or logged). `session.json`, `.env`, CSVs, and `scratch/` excluded from version control. |
| **NFR-09** | Observability | Structured logging to both console and rotating log file (`logs/pipeline.log`), redacting API keys and passwords. |
| **NFR-10** | Temp Hygiene | Temporary files in `scratch/` cleaned up or pruned by age after email dispatch. |

---

## 6. Constraints, Assumptions & Risks

### 6.1 Constraints
- **Windows-Only PDF Conversion**: `docx2pdf` requires Microsoft Word COM on Windows.
- **Gmail App Password**: Requires Google 2-Step Verification enabled on the sender Gmail account.
- **LinkedIn DOM Volatility**: CSS selectors and `aria-label` strings (`button[aria-label*='control menu for post']`) may change without notice.

### 6.2 Assumptions
- The operator has an active LinkedIn account and completes login/2FA/CAPTCHA manually during initial setup.
- Each client candidate has a valid base resume (`.docx` strongly preferred for highest fidelity) under `clients/`.
- Recruiter outreach respects applicable email/outreach laws (e.g., CAN-SPAM, accurate sender identity, honoring opt-outs).

### 6.3 Key Risks & Mitigations

| Risk | Impact | Mitigation |
| :--- | :--- | :--- |
| LinkedIn DOM changes break post-link clipboard interceptor | High | Centralize selectors in constants; fallback to regex/anchor extraction; log failed card counts clearly. |
| Hung `winword.exe` blocks all subsequent PDF conversions | High | Per-conversion timeout + `lock_util.py` mutex + targeted `taskkill /f /im winword.exe` recovery. |
| LLM returns malformed JSON or drops paragraphs | Medium | Strict JSON schema prompt, regex JSON fence stripping, length validation, fallback to next LLM provider, and fallback to original base resume on total failure. |
| Duplicate outreach across multiple candidates vs single candidate | Medium | Resolve blueprint ambiguity explicitly using configurable composite deduplication key `(recruiter_email, candidate)` (see Section 9.3). |
| Gmail rate limits / spam blocks | High | 3-second inter-email sleep, global daily limit, randomized PDF filenames, clean MIME encoding. |
| Credential or session leak | High | Strict `.gitignore`, `.env.example` template, log redaction. |

---

# Part II — Low-Level Design (LLD)

## 7. System Architecture & Diagrams

### 7.1 High-Level Component Architecture

```mermaid
flowchart TB
    OP["Operator (CLI)"] --> MAIN["main.py (Orchestrator & Rich Menu)"]

    MAIN --> CFG["client_config.py"]
    MAIN --> LOGIN["linkedin_login.py"]
    MAIN --> SCRAPER["linkedin_scraper.py"]
    MAIN --> SENDER["gmail_sender.py"]
    MAIN --> FOLLOW["followup_sender.py"]
    MAIN --> IMAP["imap_reply_detector.py"]
    MAIN --> ANALYTICS["analytics.py"]

    LOGIN --> SESSION[("session.json")]
    SCRAPER --> SESSION
    SCRAPER --> LI["LinkedIn Web (Playwright)"]
    SCRAPER --> REC_CSV[("recruiters.csv")]

    SENDER --> REC_CSV
    SENDER --> HIST_CSV[("email_sent_history.csv")]
    SENDER --> CUST["resume_customizer.py"]
    SENDER --> CUSTOM["Client Customizers<br/>(safi_, tanuja_, ...)"]
    CUST --> LOCK["lock_util.py (COM Mutex)"]
    CUSTOM --> LOCK
    LOCK --> WORD["MS Word COM (docx2pdf)"]
    CUST --> LLM["LLM Chain:<br/>Gemini → Groq → OpenRouter"]
    SENDER --> SMTP["Gmail SMTP (587 / 465)"]

    FOLLOW --> HIST_CSV
    FOLLOW --> LLM
    FOLLOW --> SMTP

    IMAP --> GMAIL_IMAP["Gmail IMAP (993 SSL)"]
    IMAP --> HIST_CSV

    ANALYTICS --> REC_CSV
    ANALYTICS --> HIST_CSV
    ANALYTICS --> HTML["analytics_report.html"]
```

### 7.2 End-to-End Execution Sequence

```mermaid
sequenceDiagram
    autonumber
    actor User as Operator
    participant Main as main.py
    participant Scraper as linkedin_scraper.py
    participant Cust as resume_customizer.py
    participant Lock as lock_util.py
    participant LLM as LLM Providers
    participant SMTP as gmail_sender.py
    participant DB as CSV Store
    participant IMAP as imap_reply_detector.py

    User->>Main: Select Candidate & Roles (or Option 8 Batch)
    Main->>Scraper: scrape_for_candidate(candidate_key, browser_ctx)
    Scraper->>Scraper: Load session.json & run US C2C query (last 24h)
    Scraper->>Scraper: Scroll 6x, expand "See more", clipboard-copy URL
    Scraper->>Scraper: Apply is_usa_job() & matches_strict_filter()
    Scraper->>DB: Upsert new records to recruiters.csv (status=pending)

    Main->>Main: Display pending table & stats
    User->>Main: Confirm Live send (Type "SEND")

    loop For Each Eligible Recruiter (up to daily limit)
        SMTP->>DB: Deduplicate against email_sent_history.csv
        SMTP->>Cust: customize_resume(candidate_key, jd_text, output_dir)
        Cust->>Cust: Convert PDF→DOCX if needed & extract sections
        Cust->>LLM: Structured JSON rewrite (Gemini→Groq→OpenRouter)
        LLM-->>Cust: rewritten_summary / paragraphs / skills
        Cust->>Cust: Run-by-run XML rewrite preserving styles
        Cust->>Lock: Acquire COM mutex
        Lock-->>Cust: Mutex acquired
        Cust->>Cust: docx2pdf → scratch/Candidate_Resume_<ts>.pdf
        Lock-->>Cust: Release mutex
        Cust-->>SMTP: Return customized PDF path
        SMTP->>SMTP: Build top-3 JD_KEYWORDS hook & MIME message
        SMTP->>SMTP: Send via smtp.gmail.com:587 (fallback 465 SSL)
        SMTP->>DB: Append email_sent_history.csv & mark recruiters.csv sent
        SMTP->>SMTP: Sleep 3s (anti-throttling)
    end

    User->>Main: Trigger Reply Sync (Option 7)
    Main->>IMAP: check_replies()
    IMAP->>DB: Query oldest unreplied timestamp (default 30d)
    IMAP->>IMAP: IMAP SSL INBOX read-only, fetch headers in batches of 100
    IMAP->>DB: Mark matched recruiters as replied=1
```

### 7.3 Recruiter Record State Machine

```mermaid
stateDiagram-v2
    [*] --> pending: Scraped & passed strict filters
    [*] --> mismatched_role: Scraped & rejected by domain filter
    pending --> sent: SMTP dispatch succeeded
    pending --> failed: SMTP / customization error
    failed --> pending: Operator retries failed records
    sent --> followup_sent: X days elapsed, replied=0, followup_count=0
    sent --> replied: IMAP detects incoming email from recruiter
    followup_sent --> replied: IMAP detects incoming email from recruiter
```

---

## 8. Directory & Module Layout

```text
LinkedinScrapper/
├── main.py                      # Interactive CLI menu, validation, orchestrator, batch runner
├── client_config.py             # CLIENTS, CANDIDATE_ROLES, JD_KEYWORDS, filter lists
├── csv_store.py                 # (Recommended helper) Atomic CSV read/write & schema migration
├── logger_util.py               # (Recommended helper) Structured rotating logger with secret redaction
├── lock_util.py                 # Thread-safe file mutex for MS Word COM operations
├── linkedin_login.py            # Headful browser auth → saves session.json
├── linkedin_scraper.py          # Headless Playwright scraper + clipboard interceptor + filters
├── llm_client.py                # (Recommended helper) Unified Gemini/Groq/OpenRouter fallback client
├── resume_customizer.py         # Default PDF/DOCX extractor, XML style-preserving rewriter, docx2pdf
├── safi_customizer.py           # Example client-specific customizer hook
├── tanuja_customizer.py         # Example client-specific customizer hook
├── gmail_sender.py              # Dynamic hook builder, SMTP 587/465, MIME composition, dispatcher
├── followup_sender.py           # Threaded follow-up engine (In-Reply-To / References + AI value prop)
├── imap_reply_detector.py       # Read-only Gmail IMAP reply scanner
├── analytics.py                 # Stats aggregator & dark-themed HTML generator
├── requirements.txt             # Python package dependencies
├── .env                         # Local secrets (gitignored)
├── .env.example                 # Template for environment variables
├── .gitignore                   # Ignore secrets, sessions, CSVs, scratch, logs
├── session.json                 # Playwright storage state (gitignored)
├── recruiters.csv               # Scraped recruiter database (gitignored)
├── email_sent_history.csv       # Outreach/follow-up/reply database (gitignored)
├── analytics_report.html        # Generated dashboard output
├── clients/                     # Client candidate base resumes (.docx / .pdf)
│   └── jane_doe_resume.docx
├── scratch/                     # Temporary DOCX/PDF artifacts (cleaned periodically)
├── logs/                        # Rotating application logs
├── docs/
│   └── SRS_and_LLD.md           # This document
└── tests/                       # Unit & integration tests (pytest)
```

> **Note:** `csv_store.py`, `llm_client.py`, and `logger_util.py` are small cohesive helper modules added in this LLD to avoid duplicating CSV locking, LLM retry/fallback logic, and logging across modules while preserving 100% of the blueprint's module layout.

---

## 9. Data Models & Storage Schema

### 9.1 `recruiters.csv`
Stores raw and filtered contacts collected from LinkedIn scraping.

| Column | Type | Nullable | Default | Description |
| :--- | :--- | :---: | :---: | :--- |
| `recruiter_name` | `str` | No | `""` | Name extracted from recruiter's `/in/` LinkedIn profile URL/anchor |
| `recruiter_email` | `str` | No | — | Lowercased, trimmed email address extracted from post body |
| `role` | `str` | No | — | Target role used in the search query (used for resume resolution) |
| `post_url` | `str` | Yes | `""` | Canonical LinkedIn post URL (query params stripped) |
| `job_description` | `str` | No | `""` | Full raw text content of the LinkedIn post |
| `email_sent_status` | `enum` | No | `"pending"` | One of: `pending`, `sent`, `failed`, `mismatched_role` |
| `timestamp` | `str` | No | now | ISO local timestamp `YYYY-MM-DD HH:MM:SS` |

### 9.2 `email_sent_history.csv`
Tracks cold outreach, threaded follow-ups, and detected replies.

| Column | Type | Nullable | Default | Description |
| :--- | :--- | :---: | :---: | :--- |
| `recruiter_name` | `str` | No | `""` | Name of the recruiter |
| `recruiter_email` | `str` | No | — | Lowercased recruiter email address |
| `role` | `str` | No | — | Role applied for |
| `post_url` | `str` | Yes | `""` | Reference LinkedIn post URL |
| `candidate` | `str` | No | — | Registered client candidate key/name who applied |
| `email_sent_status` | `enum` | No | `"sent"` | One of: `sent`, `failed` |
| `timestamp` | `str` | No | now | ISO timestamp `YYYY-MM-DD HH:MM:SS` of initial send |
| `subject` | `str` | No | `""` | Subject line of the sent email |
| `message_id` | `str` | Yes | `""` | Unique SMTP `Message-ID` header value (for threading) |
| `followup_count` | `int` | No | `0` | Number of follow-ups dispatched |
| `last_followup_at` | `str` | Yes | `""` | ISO timestamp of most recent follow-up |
| `replied` | `int` | No | `0` | Binary flag: `0` = no reply, `1` = reply detected |

### 9.3 Deduplication Key Resolution
The blueprint specifies `recruiter_email` as the primary key in Section 4.2, while Section 7.2 states batch mode *"filters out recruiters that have already been contacted by this specific candidate."*
- **LLD Resolution**: Support configurable deduplication via `DEDUP_MODE` in `client_config.py`:
  - `"per_candidate"` *(default, recommended for Client Application Mode)*: composite key `(recruiter_email.lower(), candidate.lower())`.
  - `"global"`: single key `recruiter_email.lower()`.

### 9.4 Runtime Schema Migration (`csv_store.py`)
```python
def ensure_csv_schema(path: Path, columns: list[str], defaults: dict[str, Any]) -> pd.DataFrame:
    """
    1. If file does not exist: create empty DataFrame with `columns`, write atomically.
    2. If file exists: read with dtype=str (keep_default_na=False).
    3. For each missing column in `columns`: add with `defaults.get(col, "")`.
    4. Reorder columns to canonical order (preserve any extra unknown columns at end).
    5. If migrated, atomically persist updated file via temp + os.replace().
    """
```

### 9.5 In-Memory Data Transfer Objects (Dataclasses)

```python
@dataclass(frozen=True)
class CandidateProfile:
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

@dataclass(frozen=True)
class RoleConfig:
    primary_role: str
    search_roles: list[str]
    exclusion_keywords: list[str]
    domain_blocklist: list[str]

@dataclass
class ScrapedPost:
    recruiter_name: str
    recruiter_email: str
    role: str
    post_url: str
    job_description: str
    email_sent_status: str = "pending"
    timestamp: str = ""

@dataclass
class CustomizationResult:
    output_pdf_path: Path
    output_docx_path: Path | None
    provider_used: str          # "gemini" | "groq" | "openrouter" | "fallback_original"
    rewritten_summary: str
    warnings: list[str] = field(default_factory=list)

@dataclass
class SendResult:
    success: bool
    recruiter_email: str
    candidate: str
    subject: str = ""
    message_id: str = ""
    error: str = ""
    timestamp: str = ""
```

---

## 10. Detailed Module Specifications

### 10.1 `client_config.py`
**Responsibilities:**
- Define `CLIENTS: dict[str, dict]` and `CANDIDATE_ROLES: dict[str, dict]` with helper getters returning typed `CandidateProfile` / `RoleConfig`.
- Define `JD_KEYWORDS: list[str]` (60+ technology/domain terms used for dynamic email hooks).
- Define `NON_USA_INDICATORS: list[str]` (e.g., `"india"`, `"pune"`, `"noida"`, `"hyderabad"`, `"bangalore"`, `"chennai"`, `"mumbai"`, `"canada"`, `"toronto"`, `"vancouver"`, `"uk"`, `"london"`, `"ist"`).
- Define `USA_CITY_INDICATORS` and US 2-letter state abbreviations regex (`\b(AL|AK|AZ|...|WY)\b` paired with comma/city/zip context to avoid false positives like `"OR"`, `"IN"`, `"ME"`).
- Define `BENCH_EXCLUSION_PHRASES: list[str]` (`"on my bench"`, `"candidate available"`, `"available consultants"`, `"marketing my consultant"`, `"hotlist"`, `"bench sales"`, `"c2c list"`).
- Define global settings: `GLOBAL_EMAIL_SLEEP_SECONDS = 3`, `DEFAULT_FOLLOWUP_DAYS = 7`, `DEFAULT_IMAP_LOOKBACK_DAYS = 30`, `DEDUP_MODE = "per_candidate"`, `ADMIN_BCC_EMAIL`, `TEAM_LEAD_CC_EMAILS`.

### 10.2 `lock_util.py`
**Responsibilities:**
- Provide a context manager `WordCOMLock(lock_path="scratch/.word_com.lock", timeout=120.0, stale_ttl=180.0)`.
- Combines an in-process `threading.Lock()` with an atomic OS file lock (`os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)`) writing PID and UTC epoch timestamp.
- If an existing lock file's mtime/timestamp exceeds `stale_ttl`, remove it with a warning and retry acquisition.
- Release always deletes the lock file inside `finally`.

### 10.3 `linkedin_login.py`
**Public API:**
- `setup_linkedin_session(session_path: str = "session.json", timeout_seconds: int = 300) -> bool`
- `validate_session(session_path: str = "session.json") -> bool`

**Behavior:**
1. Launch Playwright Chromium with `headless=False`.
2. Navigate to `https://www.linkedin.com/login`.
3. Optional: pre-fill `LINKEDIN_EMAIL` / `LINKEDIN_PASSWORD` from `.env` if fields are empty.
4. Poll for global navigation selector (`nav.global-nav` / `#global-nav`) until `timeout_seconds` elapses (allowing operator to complete 2FA/CAPTCHA manually).
5. Save `context.storage_state(path=session_path)`.
6. Close browser cleanly and return `True`.

### 10.4 `linkedin_scraper.py`
**Constants:**
- `US_GEO_URN = "103644278"`
- `EMAIL_REGEX = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")`
- `POST_MENU_SELECTOR = "button[aria-label*='control menu for post']"`

**Public API:**
- `build_search_query(role: str, extra_exclusions: list[str] | None = None) -> str`
- `extract_emails_from_card(card_locator) -> list[str]`
- `copy_post_url_via_clipboard(page, card_locator) -> str`
- `is_usa_job(text: str) -> bool`
- `matches_strict_filter(text: str, role_config: RoleConfig) -> tuple[bool, str]` *(returns `(is_match, reason)`)*
- `scrape_role(context, role: str, role_config: RoleConfig, scroll_count: int = 6) -> list[ScrapedPost]`
- `scrape_for_candidate(candidate_key: str, context=None) -> list[ScrapedPost]`

**Execution Pipeline (per role):**
1. Build query URL targeting content search, sorted by date (`datePosted="past-24h"`), `geoUrn=103644278`.
2. Grant clipboard permissions (`clipboard-read`, `clipboard-write`) on the browser context.
3. Scroll down `scroll_count = 6` times with short jittered waits (`1.2–2.5s`) and click visible `"See more"` buttons inside post cards.
4. For each post card:
   - Extract full text (whitespace-normalized).
   - Extract recruiter name from `a[href*='/in/']`.
   - Extract emails (`mailto:` links first, then `EMAIL_REGEX`). Skip card if no email found.
   - Run `is_usa_job(text)` and `matches_strict_filter(text, role_config)`.
   - If rejected for domain mismatch, optionally log with `email_sent_status="mismatched_role"`.
   - For accepted cards, invoke `copy_post_url_via_clipboard()` and strip query parameters (`?utm_...`, etc.).
5. Deduplicate within the scrape batch and append new records to `recruiters.csv` atomically.

### 10.5 `llm_client.py`
**Public API:**
- `generate_json(prompt: str, required_keys: list[str], preferred_chain: list[str] | None = None) -> tuple[dict, str]`
- `generate_text(prompt: str, preferred_chain: list[str] | None = None) -> tuple[str, str]`

**Provider Chain (default):**
1. **Gemini** (`GEMINI_API_KEY`, `GEMINI_MODEL`, default `gemini-2.0-flash`)
2. **Groq** (`GROQ_API_KEY`, `GROQ_MODEL`, default `llama-3.3-70b-versatile`)
3. **OpenRouter** (`OPENROUTER_API_KEY`, `OPENROUTER_MODEL`, default `meta-llama/llama-3.3-70b-instruct:free`)

**Safeguards:**
- HTTP request timeout: `45s`.
- Strip markdown code fences (` ```json ... ``` `) before `json.loads()`.
- Retry transient 429/5xx up to 2 times with exponential backoff (`2s`, `5s`) before advancing to the next provider.
- Validate all `required_keys` exist and match expected types.

### 10.6 `resume_customizer.py` & Client-Specific Customizers
**Public API:**
- `customize_resume(resume_path: str, jd_text: str, candidate: CandidateProfile, output_dir: str = "scratch") -> CustomizationResult`
- `extract_resume_sections(doc: docx.Document) -> dict`
- `apply_rewrites_preserving_style(doc: docx.Document, sections_map: dict, ai_payload: dict) -> None`
- `convert_docx_to_pdf(docx_path: Path, pdf_path: Path, timeout_s: int = 90) -> Path`

**PDF/DOCX Parsing Lifecycle:**
1. **Format Normalization**: If `resume_path` ends with `.pdf`, convert to `<scratch>/converted_<stem>_<epoch>.docx` using `pdf2docx.Converter`.
2. **Section Extraction**:
   - Locate `PROFESSIONAL SUMMARY` / `SUMMARY` heading → collect subsequent paragraphs until next heading.
   - Locate `EXPERIENCE` / `PROJECTS` / `PROFESSIONAL EXPERIENCE` heading → collect paragraphs until next major divider (`EDUCATION`, `CERTIFICATIONS`, etc.).
   - Locate `TECHNICAL SKILLS` / `SKILLS` → collect table rows or bullet paragraphs.
3. **AI Core Tailoring**:
   - Call `llm_client.generate_json(...)` requiring `["rewritten_summary", "rewritten_paragraphs", "rewritten_skills"]`.
   - Prompt instructs: weave key JD technologies **2–3 times per project**, preserve employers/dates/titles/metrics, keep paragraph count identical to input, return pure JSON.
4. **Style-Preserving XML Rewrite**:
   - For each paragraph being rewritten, overwrite text **run-by-run**:
     - If a paragraph has multiple styled runs (e.g., bold lead-in label `"Environment:"` + normal body), preserve run 0's bold label structure and replace body text in remaining runs; otherwise place new text in run 0 and clear residual run text nodes so run XML properties (`rPr`: font, size, color, bold, italic, underline) stay intact.
   - Remove excessive consecutive blank paragraphs while keeping section spacing consistent.
5. **COM Word Compilation (`convert_docx_to_pdf`)**:
   - Acquire `WordCOMLock()`.
   - Run `docx2pdf.convert(docx_path, pdf_path)` in a worker thread/subprocess with timeout.
   - On timeout or COM error: execute `taskkill /f /im winword.exe` and retry once.
   - Release `WordCOMLock()`.
6. **Client-Specific Customizers**:
   - Any file like `safi_customizer.py` implements the same signature `customize(resume_path, jd_text, candidate, output_dir) -> CustomizationResult`.
   - `gmail_sender.py` checks `CUSTOMIZER_REGISTRY.get(candidate.customizer_key)` before falling back to `resume_customizer.customize_resume`.

### 10.7 `gmail_sender.py`
**Public API:**
- `build_jd_hook(jd_text: str, keywords: list[str], top_n: int = 3) -> tuple[str, list[str]]`
- `sanitize_filename(name: str) -> str`
- `compose_email_message(candidate, recruiter_name, recruiter_email, role, jd_text, pdf_path, hook_sentence) -> EmailMessage`
- `connect_smtp(email_addr: str, app_password: str) -> smtplib.SMTP | smtplib.SMTP_SSL`
- `send_outreach_batch(candidate_key: str, records: list[ScrapedPost], dry_run: bool = True, daily_limit: int = 50) -> list[SendResult]`

**SMTP Negotiation:**
1. Try `smtplib.SMTP("smtp.gmail.com", 587, timeout=30)` → `ehlo()` → `starttls()` → `login()`.
2. On `TimeoutError`, `OSError`, or `SMTPException`, fall back to `smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30)` → `login()`.

**MIME Composition Rules:**
- Generate unique `Message-ID` via `email.utils.make_msgid(domain="gmail.com")` and save it to `email_sent_history.csv`.
- Attachment filename: `f"{sanitize_ascii(candidate.name)}_Resume_{int(time.time())}.pdf"` (bypass Gmail preview caching).
- Sanitize non-ASCII characters in `Content-Disposition` filename parameters to prevent `"noname"` attachment bugs.
- Sleep `GLOBAL_EMAIL_SLEEP_SECONDS` (3s) between sends in Live mode.

### 10.8 `followup_sender.py`
**Public API:**
- `find_eligible_followups(days_threshold: int = 7, exact_day: bool = False) -> pd.DataFrame`
- `generate_value_proposition(candidate: CandidateProfile, jd_text: str, role: str) -> str`
- `send_followups(days_threshold: int = 7, dry_run: bool = True, daily_limit: int = 30) -> list[SendResult]`

**Behavior:**
1. Load `email_sent_history.csv` and join with `recruiters.csv` (for original `job_description` if needed).
2. Filter rows where `email_sent_status == "sent"`, `followup_count == 0`, `replied == 0`, and elapsed days since `timestamp` meets threshold (default `>= 7` days; `--exact` flag supports `== 7`).
3. Call `llm_client.generate_text` with `preferred_chain=["openrouter", "groq", "gemini"]` to create a crisp 1–2 sentence value proposition.
4. Set headers:
   - `Subject`: `"Re: " + orig_subject` (unless already starts with `"re:"` case-insensitive)
   - `In-Reply-To`: `<original_message_id>`
   - `References`: `<original_message_id>`
5. Re-attach candidate's resume PDF, CC candidate + team lead, BCC admin.
6. Dispatch via `gmail_sender.connect_smtp()`, sleep 3s between emails, increment `followup_count`, set `last_followup_at`.

### 10.9 `imap_reply_detector.py`
**Public API:**
- `get_oldest_unreplied_date(history_df: pd.DataFrame, default_days: int = 30) -> date`
- `extract_sender_email(raw_from_header: str) -> str`
- `check_replies(batch_size: int = 100) -> int` *(returns count of newly marked replies)*

**Behavior:**
1. Compute `since_date = get_oldest_unreplied_date(history_df, default_days=30)`.
2. Collect set of target unreplied emails: `pending_set = set(history_df[replied == 0]["recruiter_email"].str.lower())`. Return early (`0`) if empty.
3. Connect `imaplib.IMAP4_SSL("imap.gmail.com", 993)`, login, `select("INBOX", readonly=True)`.
4. Execute `search(None, "SINCE", since_date.strftime("%d-%b-%Y"))`.
5. Split returned message IDs into chunks of `batch_size = 100`.
6. For each batch, fetch `(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])`.
7. Parse each header with `email.message_from_bytes`; extract normalized sender email via `email.utils.parseaddr`.
8. If sender email is in `pending_set`, mark all matching unreplied rows `replied = 1`.
9. Close/logout IMAP connection and atomically write `email_sent_history.csv`.

### 10.10 `analytics.py`
**Public API:**
- `compute_metrics(recruiters_df: pd.DataFrame, history_df: pd.DataFrame) -> dict`
- `generate_html_report(output_path: str = "analytics_report.html") -> Path`

**Dashboard Sections (Dark-Themed HTML):**
- Top KPI cards: Total Scraped, Pending, Sent, Failed, Follow-Ups Sent, Replies, Reply Rate (%).
- Candidate Performance table (sent, follow-ups, replies, reply rate per candidate).
- Role Breakdown table (count of posts & reply conversion per role).
- Daily Outreach Volume chart (inline SVG/CSS bar chart — zero external CDN dependency so it opens offline).
- Recent Outreach & Replies table (capped at latest 100 rows).

---

## 11. Core Algorithms & Workflows

### 11.1 `is_usa_job(text: str) -> bool`
```text
1. Normalize text to lowercase for indicator matching (keep original case for 2-letter state regex).
2. If any phrase in NON_USA_INDICATORS matches as a word boundary:
     - Check if an explicit US location also appears (rare edge case like "Client: US, vendor: India").
     - Default rule: REJECT (return False).
3. If explicit US keyword matches ("united states", "usa", "us citizen", "c2c", "est", "cst", "pst", "mst"):
     - Check for US city/state indicator -> return True.
4. If pattern `<City>, <US_STATE_2LETTER>` matches (e.g. "Dallas, TX", "Austin, TX", "New York, NY"):
     - return True.
5. Otherwise return False (conservative rejection).
```

### 11.2 `matches_strict_filter(text: str, role_config: RoleConfig) -> tuple[bool, str]`
```text
1. Check global BENCH_EXCLUSION_PHRASES + role_config.exclusion_keywords.
   If matched -> return (False, "bench_or_exclusion:<phrase>").
2. Extract candidate job-title lines (first 3 non-empty lines or lines prefixed by
   "role:", "title:", "position:", "hiring:", "looking for:").
3. Check title lines against role_config.domain_blocklist (e.g., QA, SDET, DevOps, Salesforce).
   If blocked domain appears AND none of role_config.search_roles appear in the title lines:
     -> return (False, "mismatched_role:<term>").
4. Confirm at least one target role term or primary skill keyword appears in text.
   If not -> return (False, "no_role_match").
5. return (True, "ok").
```

### 11.3 Dynamic JD Hook Extraction (`build_jd_hook`)
```text
1. Lowercase jd_text.
2. Match each keyword in JD_KEYWORDS using word-boundary regex (escaping +, #, . for C++, C#, .NET, Node.js).
3. Rank matches by occurrence frequency in jd_text (tie-break: earlier first appearance).
4. Pick top 3 matches: [k1, k2, k3].
5. If 3 matches:
     "My hands-on experience with {k1}, {k2}, and {k3} maps directly to what you are looking for."
   If 2 matches:
     "My hands-on experience with {k1} and {k2} maps directly to what you are looking for."
   If 1 match:
     "My hands-on experience with {k1} maps directly to what you are looking for."
   If 0 matches:
     "My background aligns closely with the technical requirements outlined in your posting."
```

### 11.4 Run-by-Run XML Style Preservation
```text
For a given python-docx Paragraph `p` and new text `new_str`:
1. If len(p.runs) == 0:
     p.add_run(new_str); return
2. Detect optional bold prefix run (e.g., "Project Description:", "Environment:") ending with ":".
   - If run[0].bold is True and run[0].text.strip().endswith(":") and new_str starts with that label:
       keep run[0].text intact
       put remainder into run[1] (create if needed copying formatting from run[0] minus bold)
       clear text of run[2:]
   - Else:
       put full `new_str` into run[0] (retaining font name, size, color, bold/italic/underline)
       clear text of run[1:]
```

---

## 12. Error Handling, Concurrency & Recovery

| Failure Scenario | Handling Strategy |
| :--- | :--- |
| `session.json` missing or expired | Abort scrape with clear message directing operator to Option 2. Never retry login headlessly. |
| Clipboard copy returns empty URL | Retry once after `300ms`; if still empty, store `post_url=""` and log warning (do not crash entire scrape). |
| `pdf2docx` fails on corrupt/scanned PDF | Log error, fall back to emailing original PDF uncustomized (or skip per config flag `ALLOW_UNCUSTOMIZED_FALLBACK`). |
| Primary LLM (Gemini) returns 429 / 5xx / invalid JSON | Exponential backoff (2 retries), then fall back to Groq → OpenRouter. On total failure, keep original resume and record warning. |
| `winword.exe` hangs during `docx2pdf` | Timeout at 90s → `taskkill /f /im winword.exe` → retry once inside `WordCOMLock`. |
| Stale `.word_com.lock` left after crash | Automatically broken if lock age > `stale_ttl` (180s). |
| Gmail SMTP port 587 blocked/timeout | Automatic fallback to port 465 SSL. |
| SMTP auth failure (bad App Password) | Halt sending batch immediately (do not mark records as `failed` permanently). |
| CSV file partially written on crash | Prevented by writing to `.tmp` sibling file and replacing via `os.replace()`. |
| One candidate fails in Option 8 Batch Mode | Catch exception, log traceback, continue to next candidate. |

---

## 13. Configuration & Environment Specification

### 13.1 `requirements.txt`
```text
playwright>=1.40.0
pandas>=2.0.0
python-dotenv>=1.0.0
beautifulsoup4>=4.12.0
rich>=13.0.0
pypdf>=3.17.0
python-docx>=1.0.0
pdf2docx>=0.5.6
docx2pdf>=0.1.8
requests>=2.31.0
```
Post-install command:
```powershell
playwright install chromium
```

### 13.2 `.env` Specification
```ini
# --- LinkedIn Credentials ---
LINKEDIN_EMAIL=your_linkedin_email@example.com
LINKEDIN_PASSWORD=your_linkedin_password

# --- Gmail Credentials (SMTP / IMAP) ---
# Must be a 16-character Google App Password (requires 2-Step Verification).
GMAIL_EMAIL=your_gmail_address@gmail.com
GMAIL_APP_PASSWORD=abcd efgh ijkl mnop

# --- AI API Keys & Models ---
# Primary model for resume customization
GEMINI_API_KEY=AIzaSyYourGeminiApiKeyHere
GEMINI_MODEL=gemini-2.0-flash

# Fallback model for value propositions & customization
OPENROUTER_API_KEY=sk-or-v1-yourOpenRouterApiKeyHere
OPENROUTER_MODEL=meta-llama/llama-3.3-70b-instruct:free

# Secondary fallback model
GROQ_API_KEY=gsk_yourGroqApiKeyHere
GROQ_MODEL=llama-3.3-70b-versatile
```

### 13.3 `client_config.py` Entry Example
```python
CANDIDATE_ROLES = {
    "jane_doe": {
        "primary_role": "React Developer",
        "search_roles": ["React Developer", "Frontend Engineer", "UI Developer"],
        "exclusion_keywords": ["hotlist", "fulltime", "available consultants"],
        "domain_blocklist": ["qa", "sdet", "devops", "salesforce", "sap"],
    }
}

CLIENTS = {
    "jane_doe": {
        "name": "Jane Doe",
        "email": "janedoe@example.com",
        "phone": "555-019-2834",
        "linkedin": "https://www.linkedin.com/in/janedoe",
        "location": "Dallas, TX",
        "relocation": "Yes",
        "work_auth": "H1B",
        "availability": "Immediate",
        "experience": "5+ Years",
        "resume_candidates": ["clients/jane_doe_resume.docx"],
        "cc_emails": ["janedoe@example.com"],
        "bcc_emails": [],
        "customizer_key": None,  # or "safi" / "tanuja" / "jane"
    }
}
```

---

## 14. Security & Privacy Design

1. **Secrets Management**: All credentials and API keys reside exclusively in `.env`. A redacted `.env.example` is committed to version control.
2. **Git Exclusions (`.gitignore`)**: Must ignore `.env`, `session.json`, `recruiters.csv`, `email_sent_history.csv`, `clients/`, `scratch/`, `logs/`, `analytics_report.html`.
3. **Log Redaction**: `logger_util.py` scrubs any string matching configured API keys, `GMAIL_APP_PASSWORD`, or `LINKEDIN_PASSWORD` before writing to console or disk.
4. **Safe IMAP Access**: `imap_reply_detector.py` always selects `INBOX` with `readonly=True` and uses `BODY.PEEK[...]` so unread status of recruiter emails is never altered.
5. **Explicit Human Gate**: Interactive Live email dispatch requires typing `"SEND"` verbatim.
6. **No CAPTCHA Bypass**: Login challenges are completed solely by the human operator in a visible browser window.

---

## 15. Extensibility Guidelines

### 15.1 Adding a New Client Candidate
1. Place the candidate's base resume (`.docx` preferred, or `.pdf`) in `clients/`.
2. Add an entry to `CANDIDATE_ROLES` in `client_config.py`.
3. Add a matching entry to `CLIENTS` in `client_config.py`.
4. Run `python main.py` → Option 1 to validate config and resume path.

### 15.2 Adding a Client-Specific Resume Customizer
1. Create `<candidate_key>_customizer.py` implementing:
   ```python
   def customize(resume_path: str, jd_text: str, candidate: CandidateProfile, output_dir: str) -> CustomizationResult:
       ...
   ```
2. Reuse `llm_client.generate_json` and `resume_customizer.convert_docx_to_pdf` (which enforces `WordCOMLock`).
3. Register the module in `CUSTOMIZER_REGISTRY` inside `gmail_sender.py`.
4. Set `"customizer_key": "<candidate_key>"` in `CLIENTS`.

---

## 16. Test Strategy & Acceptance Criteria

### 16.1 Unit Tests (`pytest`)
- **Filters**: `is_usa_job` accepts US cities/states (`"Dallas, TX"`, `"Remote - USA"`), rejects India/Canada/UK posts; `matches_strict_filter` rejects bench hotlists and mismatched domains (`QA` for `Java Developer`).
- **Email Extraction**: `EMAIL_REGEX` extracts clean emails and skips malformed tokens.
- **JD Hook**: `build_jd_hook` handles 0, 1, 2, 3+ matches and special chars (`C++`, `C#`, `.NET`).
- **CSV Store**: `ensure_csv_schema` creates missing files and migrates older schemas without losing rows.
- **LLM Client**: Mocked HTTP verifies JSON fence stripping and Gemini → Groq → OpenRouter fallback.
- **Follow-Up Eligibility**: Verifies `followup_count == 0`, `replied == 0`, `sent` status, and day-threshold filtering.
- **IMAP Header Parsing**: Verifies `parseaddr` normalizes `"John Doe <Recruiter@Corp.com>"` → `"recruiter@corp.com"`.
- **Word Lock**: Multi-threaded contention test verifying mutual exclusion and stale-lock recovery.

### 16.2 Integration / Acceptance Criteria
- **AC-01**: Option 2 opens headful Chromium, waits for operator login, writes valid `session.json`.
- **AC-02**: Option 3 scrapes at least one US C2C post, copies clean post URL, filters out bench spam, and writes `recruiters.csv`.
- **AC-03**: Resume customizer outputs a valid PDF preserving original fonts/styles with JD keywords woven naturally into summary/projects/skills.
- **AC-04**: Test mode completes full email composition and hook generation without calling SMTP `send_message`.
- **AC-05**: Live mode dispatches email via Gmail SMTP with timestamped PDF attachment, records `Message-ID` in `email_sent_history.csv`, and enforces 3s delay.
- **AC-06**: Follow-up email threads cleanly under original email in Gmail via `In-Reply-To` / `References`.
- **AC-07**: IMAP sync marks `replied = 1` for matching senders without changing inbox `\Seen` flags.
- **AC-08**: Option 9 generates a valid dark-themed `analytics_report.html` opening cleanly offline.

---

## 17. Implementation Roadmap

| Phase | Deliverables | Dependencies |
| :---: | :--- | :--- |
| **1. Foundation** | `requirements.txt`, `.env.example`, `.gitignore`, `client_config.py`, `csv_store.py`, `logger_util.py`, `lock_util.py` | None |
| **2. Scraping & Auth** | `linkedin_login.py`, `linkedin_scraper.py` + unit tests for filters/regex | Phase 1 |
| **3. AI & Resume Engine** | `llm_client.py`, `resume_customizer.py`, customizer registry interface | Phase 1 |
| **4. Email & Reply Loop** | `gmail_sender.py`, `followup_sender.py`, `imap_reply_detector.py` | Phases 1, 3 |
| **5. Orchestration & UI** | `analytics.py`, `main.py` (all 9 menu options + Option 8 Batch Mode) | Phases 2, 3, 4 |
| **6. Verification** | End-to-end Test mode run, sample DOCX→PDF fidelity check, pytest suite | Phase 5 |
