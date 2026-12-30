"""Configuration for client candidates, target roles, filters, and runtime defaults."""

from __future__ import annotations

import os
from dotenv import load_dotenv

from outreach.core.models import CandidateProfile, RoleConfig

load_dotenv()

# ---------------------------------------------------------------------------
# Runtime Defaults
# ---------------------------------------------------------------------------
GLOBAL_EMAIL_SLEEP_SECONDS: float = 3.0
DEFAULT_FOLLOWUP_DAYS: int = 7
DEFAULT_IMAP_LOOKBACK_DAYS: int = 30
DEFAULT_DAILY_LIMIT: int = 50
DEDUP_MODE: str = "per_candidate"  # "per_candidate" | "global"
ALLOW_UNCUSTOMIZED_FALLBACK: bool = True

RECRUITERS_CSV: str = "recruiters.csv"
HISTORY_CSV: str = "email_sent_history.csv"
SESSION_PATH: str = "session.json"
SCRATCH_DIR: str = "scratch"
LOGS_DIR: str = "logs"
ANALYTICS_OUTPUT: str = "analytics_report.html"

ADMIN_BCC_EMAIL: str = os.getenv("ADMIN_BCC_EMAIL", "").strip()
TEAM_LEAD_CC_EMAILS: list[str] = [
    e.strip()
    for e in os.getenv("TEAM_LEAD_CC_EMAILS", "").split(",")
    if e.strip()
]

# ---------------------------------------------------------------------------
# Strict Filtering Lists
# ---------------------------------------------------------------------------
NON_USA_INDICATORS: list[str] = [
    "india",
    "pune",
    "noida",
    "hyderabad",
    "bangalore",
    "bengaluru",
    "chennai",
    "mumbai",
    "gurgaon",
    "gurugram",
    "kolkata",
    "ahmedabad",
    "chandigarh",
    "jaipur",
    "remote india",
    "ist shift",
    "ist hours",
    "canada",
    "toronto",
    "vancouver",
    "montreal",
    "calgary",
    "ottawa",
    "uk only",
    "united kingdom",
    "london",
    "manchester",
    "singapore",
    "dubai",
    "philippines",
    "manila",
    "pakistan",
    "lahore",
    "karachi",
    "europe only",
    "eu only",
    "australia",
    "sydney",
    "melbourne",
]

USA_EXPLICIT_INDICATORS: list[str] = [
    "united states",
    "usa",
    "u.s.a",
    "u.s.",
    "us citizen",
    "usc",
    "green card",
    "gc ead",
    "h1b",
    "h-1b",
    "opt ead",
    "cpt",
    "tn visa",
    "c2c",
    "corp to corp",
    "corp-to-corp",
    "w2/c2c",
    "c2c/w2",
    "est",
    "cst",
    "pst",
    "mst",
    "new york",
    "nyc",
    "dallas",
    "austin",
    "houston",
    "san antonio",
    "atlanta",
    "chicago",
    "seattle",
    "san francisco",
    "san jose",
    "los angeles",
    "san diego",
    "boston",
    "charlotte",
    "raleigh",
    "phoenix",
    "denver",
    "miami",
    "tampa",
    "orlando",
    "minneapolis",
    "detroit",
    "columbus",
    "philadelphia",
    "pittsburgh",
    "nashville",
    "richmond",
    "jersey city",
    "newark",
    "irving",
    "plano",
    "frisco",
    "reston",
    "herndon",
    "mclean",
    "texas",
    "california",
    "florida",
    "virginia",
    "new jersey",
    "north carolina",
    "georgia",
    "illinois",
    "washington",
    "massachusetts",
    "ohio",
    "pennsylvania",
    "michigan",
    "arizona",
    "colorado",
    "maryland",
    "minnesota",
    "tennessee",
]

US_STATE_CODES: set[str] = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA",
    "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD",
    "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ",
    "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC",
    "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
    "DC",
}

BENCH_EXCLUSION_PHRASES: list[str] = [
    "on my bench",
    "candidate available",
    "available consultants",
    "available consultant",
    "marketing my consultant",
    "hotlist",
    "hot list",
    "bench sales",
    "c2c list",
    "available resources",
    "consultants available",
    "following consultants",
    "please share requirements for my",
    "kindly share requirements for my",
    "looking for c2c requirements for my",
]

# 60+ technology keywords for dynamic email hook generation
JD_KEYWORDS: list[str] = [
    "Java", "Spring Boot", "Spring Cloud", "Microservices", "REST API",
    "GraphQL", "Python", "Django", "FastAPI", "Flask",
    "JavaScript", "TypeScript", "React", "Angular", "Vue",
    "Next.js", "Node.js", "Express", "HTML5", "CSS3",
    "Tailwind", "Redux", "SQL", "PostgreSQL", "MySQL",
    "Oracle", "SQL Server", "MongoDB", "Redis", "Cassandra",
    "DynamoDB", "Snowflake", "Databricks", "BigQuery", "Redshift",
    "AWS", "Azure", "GCP", "Kubernetes", "Docker",
    "Terraform", "Ansible", "Jenkins", "GitHub Actions", "CI/CD",
    "Kafka", "RabbitMQ", "Spark", "PySpark", "Airflow",
    "Hadoop", "ETL", "dbt", "Power BI", "Tableau",
    "Machine Learning", "Deep Learning", "TensorFlow", "PyTorch", "Scikit-learn",
    "NLP", "LLM", "Generative AI", "RAG", "LangChain",
    "C++", "C#", ".NET", "Go", "Scala",
    "Hibernate", "JPA", "Maven", "Gradle", "Git",
    "Linux", "Elasticsearch", "Prometheus", "Grafana", "Splunk",
    "Agile", "Scrum", "JUnit", "Pytest", "Selenium",
]

# ---------------------------------------------------------------------------
# Candidate Role Search Definitions
# ---------------------------------------------------------------------------
CANDIDATE_ROLES: dict[str, dict] = {
    "sample_java_dev": {
        "primary_role": "Java Developer",
        "search_roles": ["Java Developer", "Senior Java Developer", "Java Backend Engineer"],
        "exclusion_keywords": ["hotlist", "fulltime", "available consultants"],
        "domain_blocklist": ["qa", "sdet", "salesforce", "sap", "servicenow", "workday", "cobol", "mainframe"],
    },
    "sample_data_scientist": {
        "primary_role": "Data Scientist",
        "search_roles": ["Data Scientist", "Machine Learning Engineer", "AI Engineer"],
        "exclusion_keywords": ["hotlist", "fulltime", "available consultants"],
        "domain_blocklist": ["qa", "sdet", "salesforce", "sap", "servicenow", "ios", "android"],
    },
}

# ---------------------------------------------------------------------------
# Registered Client Candidate Profiles
# ---------------------------------------------------------------------------
CLIENTS: dict[str, dict] = {
    "sample_java_dev": {
        "name": "Alex Morgan",
        "email": "alex.morgan@example.com",
        "phone": "555-010-1234",
        "linkedin": "https://www.linkedin.com/in/alex-morgan-example",
        "location": "Dallas, TX",
        "relocation": "Yes",
        "work_auth": "H1B",
        "availability": "Immediate",
        "experience": "7+ Years",
        "resume_candidates": [
            "clients/alex_morgan_resume.docx",
            "clients/alex_morgan_resume.pdf",
        ],
        "cc_emails": [],
        "bcc_emails": [],
        "customizer_key": None,
    },
    "sample_data_scientist": {
        "name": "Jane Doe",
        "email": "jane.doe@example.com",
        "phone": "555-019-2834",
        "linkedin": "https://www.linkedin.com/in/jane-doe-example",
        "location": "Austin, TX",
        "relocation": "Yes",
        "work_auth": "GC EAD",
        "availability": "Immediate",
        "experience": "5+ Years",
        "resume_candidates": [
            "clients/jane_doe_resume.docx",
            "clients/jane_doe_resume.pdf",
        ],
        "cc_emails": [],
        "bcc_emails": [],
        "customizer_key": None,
    },
}


def get_candidate(candidate_key: str) -> CandidateProfile:
    """Return a typed CandidateProfile for the given key."""
    if candidate_key not in CLIENTS:
        raise KeyError(f"Unknown candidate key: {candidate_key!r}")
    data = CLIENTS[candidate_key]
    cc_list = list(dict.fromkeys([*data.get("cc_emails", []), *TEAM_LEAD_CC_EMAILS]))
    bcc_list = list(data.get("bcc_emails", []))
    if ADMIN_BCC_EMAIL and ADMIN_BCC_EMAIL not in bcc_list:
        bcc_list.append(ADMIN_BCC_EMAIL)
    return CandidateProfile(
        key=candidate_key,
        name=data["name"],
        email=data["email"],
        phone=data["phone"],
        linkedin=data["linkedin"],
        location=data["location"],
        relocation=data["relocation"],
        work_auth=data["work_auth"],
        availability=data["availability"],
        experience=data["experience"],
        resume_candidates=list(data.get("resume_candidates", [])),
        cc_emails=cc_list,
        bcc_emails=bcc_list,
        customizer_key=data.get("customizer_key"),
    )


def get_role_config(candidate_key: str) -> RoleConfig:
    """Return a typed RoleConfig for the given candidate key."""
    if candidate_key not in CANDIDATE_ROLES:
        raise KeyError(f"Unknown role config for candidate key: {candidate_key!r}")
    data = CANDIDATE_ROLES[candidate_key]
    return RoleConfig(
        primary_role=data["primary_role"],
        search_roles=list(data.get("search_roles", [data["primary_role"]])),
        exclusion_keywords=list(data.get("exclusion_keywords", [])),
        domain_blocklist=list(data.get("domain_blocklist", [])),
    )


def list_candidate_keys() -> list[str]:
    """Return all registered candidate keys."""
    return list(CLIENTS.keys())
