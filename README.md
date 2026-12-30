# Recruitment & Outreach Automation System

CLI-driven pipeline for automating US Corp-to-Corp (C2C) recruiter outreach from LinkedIn using Playwright, Generative AI resume customization (Gemini / Groq / OpenRouter), Gmail SMTP/IMAP, and dark-themed HTML analytics.

## Documentation
- [SRS & Low-Level Design](docs/SRS_and_LLD.md)

## Project Structure
```text
LinkedinScrapper/
├── main.py                      # Root entry point (runs outreach.cli.app.main)
├── pyproject.toml               # Packaging & pytest configuration
├── requirements.txt
├── .env.example
├── .gitignore
├── docs/
│   └── SRS_and_LLD.md
├── src/
│   └── outreach/
│       ├── config/              # client_config.py
│       ├── core/                # models.py, csv_store.py, logger_util.py, lock_util.py
│       ├── scrapers/            # linkedin_login.py, linkedin_scraper.py
│       ├── ai/                  # llm_client.py, resume_customizer.py, customizers/
│       ├── mail/                # gmail_sender.py, followup_sender.py, imap_reply_detector.py
│       ├── reporting/           # analytics.py
│       └── cli/                 # app.py
└── tests/
    └── test_pipeline.py
```

## Quick Start (Windows / Python 3.10+)

1. **Install dependencies:**
   ```powershell
   pip install -r requirements.txt
   playwright install chromium
   ```
2. **Configure environment variables:**
   ```powershell
   Copy-Item .env.example .env
   ```
   Fill in your Gmail App Password, LinkedIn credentials (optional pre-fill), and AI API keys (`GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`).
3. **Add candidate profiles & resumes:**
   - Place base resumes (`.docx` recommended, or `.pdf`) under `clients/`.
   - Update `CANDIDATE_ROLES` and `CLIENTS` in `src/outreach/config/client_config.py`.
4. **Launch the CLI:**
   ```powershell
   python main.py
   ```
   - Run **Option 1** to validate setup.
   - Run **Option 2** once to sign into LinkedIn and save `session.json`.
   - Use **Option 8** for automated batch mode (Test or Live).

## Running Tests
```powershell
pytest -v
```
