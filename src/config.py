"""Configuration loader and default academic/immigration classification rules."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Tuple

from .models import Priority

BASE_DIR = Path(__file__).resolve().parent.parent


def load_dotenv_file(env_path: Path) -> None:
    """Load key=value pairs from a .env file without overriding existing env vars."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class Settings:
    """Runtime settings parsed from environment variables and .env."""

    telegram_bot_token: str
    telegram_owner_id: int
    gmail_address: str
    mail_backend: str
    gmail_app_password: str
    imap_host: str
    imap_port: int
    imap_mailbox: str
    smtp_host: str
    smtp_port: int
    gmail_credentials_file: Path
    gmail_token_file: Path
    poll_interval_seconds: int
    lookback_days: int
    auto_polling_enabled: bool
    min_notify_priority: Priority
    sqlite_db_path: Path

    @classmethod
    def from_env(cls, env_file: Path | None = None) -> "Settings":
        """Build Settings after loading .env if present."""
        target_env = env_file or (BASE_DIR / ".env")
        load_dotenv_file(target_env)

        raw_priority = os.getenv("MIN_NOTIFY_PRIORITY", "NORMAL").strip().upper()
        try:
            min_priority = Priority(raw_priority)
        except ValueError:
            min_priority = Priority.NORMAL

        def resolve_path(env_key: str, default_rel: str) -> Path:
            val = Path(os.getenv(env_key, default_rel))
            return val if val.is_absolute() else (BASE_DIR / val)

        owner_raw = os.getenv("TELEGRAM_OWNER_ID", "0").strip()
        auto_poll_raw = os.getenv("AUTO_POLLING_ENABLED", "true").strip().lower()
        auto_polling_enabled = auto_poll_raw not in {"0", "false", "no", "off"}
        return cls(
            telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
            telegram_owner_id=int(owner_raw) if owner_raw.isdigit() else 0,
            gmail_address=os.getenv("GMAIL_ADDRESS", "").strip(),
            mail_backend=os.getenv("MAIL_BACKEND", "auto").strip().lower(),
            gmail_app_password=os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "").strip(),
            imap_host=os.getenv("IMAP_HOST", "imap.gmail.com").strip(),
            imap_port=int(os.getenv("IMAP_PORT", "993")),
            imap_mailbox=os.getenv("IMAP_MAILBOX", "INBOX").strip(),
            smtp_host=os.getenv("SMTP_HOST", "smtp.gmail.com").strip(),
            smtp_port=int(os.getenv("SMTP_PORT", "465")),
            gmail_credentials_file=resolve_path("GMAIL_CREDENTIALS_FILE", "credentials.json"),
            gmail_token_file=resolve_path("GMAIL_TOKEN_FILE", "token.json"),
            poll_interval_seconds=max(30, int(os.getenv("POLL_INTERVAL_SECONDS", "120"))),
            lookback_days=max(1, int(os.getenv("LOOKBACK_DAYS", "7"))),
            auto_polling_enabled=auto_polling_enabled,
            min_notify_priority=min_priority,
            sqlite_db_path=resolve_path("SQLITE_DB_PATH", "data/google_automation.db"),
        )


# Domain -> (weight, category, country_or_region_tag)
WATCHED_DOMAINS: Dict[str, Tuple[int, str, str]] = {
    # Immigration & Visa Agencies
    "migri.fi": (75, "Immigration / Visa", "FI Finland"),
    "enterfinland.fi": (75, "Immigration / Visa", "FI Finland"),
    "opintopolku.fi": (65, "University Portal", "FI Finland"),
    "studyinfo.fi": (65, "University Portal", "FI Finland"),
    "udi.no": (75, "Immigration / Visa", "NO Norway"),
    "fsweb.no": (65, "University Portal", "NO Norway"),
    "samordnaopptak.no": (65, "University Portal", "NO Norway"),
    "universitaly.it": (70, "University / Visa Portal", "IT Italy"),
    "esteri.it": (75, "Embassy / Visa", "IT Italy"),
    "cimea.it": (65, "Credential Verification", "IT Italy"),
    "vfsglobal.com": (75, "Visa Center (VFS)", "EU Schengen"),
    "migrationsverket.se": (75, "Immigration / Visa", "SE Sweden"),
    "universityadmissions.se": (65, "University Portal", "SE Sweden"),
    "nyidanmark.dk": (75, "Immigration / Visa", "DK Denmark"),
    "uni-assist.de": (65, "University Portal", "DE Germany"),
    "daad.de": (60, "Scholarship / Academic", "DE Germany"),
    # Target European & Nordic Universities
    "aalto.fi": (60, "University Admission", "FI Finland"),
    "helsinki.fi": (60, "University Admission", "FI Finland"),
    "tuni.fi": (60, "University Admission", "FI Finland"),
    "oulu.fi": (60, "University Admission", "FI Finland"),
    "utu.fi": (60, "University Admission", "FI Finland"),
    "lut.fi": (60, "University Admission", "FI Finland"),
    "abo.fi": (60, "University Admission", "FI Finland"),
    "uef.fi": (60, "University Admission", "FI Finland"),
    "jyu.fi": (60, "University Admission", "FI Finland"),
    "polimi.it": (60, "University Admission", "IT Italy"),
    "polito.it": (60, "University Admission", "IT Italy"),
    "unibo.it": (60, "University Admission", "IT Italy"),
    "unipd.it": (60, "University Admission", "IT Italy"),
    "uniroma1.it": (60, "University Admission", "IT Italy"),
    "unitn.it": (60, "University Admission", "IT Italy"),
    "unimi.it": (60, "University Admission", "IT Italy"),
    "ntnu.no": (60, "University Admission", "NO Norway"),
    "uio.no": (60, "University Admission", "NO Norway"),
    "uib.no": (60, "University Admission", "NO Norway"),
    "uit.no": (60, "University Admission", "NO Norway"),
    "uis.no": (60, "University Admission", "NO Norway"),
    "kth.se": (60, "University Admission", "SE Sweden"),
    "chalmers.se": (60, "University Admission", "SE Sweden"),
    "lu.se": (60, "University Admission", "SE Sweden"),
    "uu.se": (60, "University Admission", "SE Sweden"),
    # Language & Standardized Tests
    "idp.com": (60, "Language Exam", "IELTS / IDP"),
    "ielts.org": (65, "Language Exam", "IELTS"),
    "britishcouncil.org": (60, "Language Exam", "IELTS / BC"),
    "ets.org": (60, "Standardized Exam", "ETS / GRE"),
    "duolingo.com": (55, "Language Exam", "DET"),
    "wes.org": (60, "Credential Evaluation", "WES"),
}

# Academic domain suffixes when exact domain is not listed above
ACADEMIC_DOMAIN_SUFFIXES: Tuple[str, ...] = (
    ".edu",
    ".edu.",
    ".ac.",
    ".gov.",
    ".fi",
    ".no",
    ".it",
    ".se",
    ".dk",
)

# High-urgency decision / immigration / action phrases (weight, action hint label)
CRITICAL_PHRASES: Dict[str, Tuple[int, str]] = {
    "decision has been made": (45, "Decision Released"),
    "decision ready": (45, "Decision Released"),
    "admission offer": (45, "Admission Offer"),
    "conditional offer": (45, "Conditional Offer"),
    "unconditional offer": (45, "Unconditional Offer"),
    "letter of acceptance": (45, "Acceptance Letter"),
    "you have been admitted": (45, "Admitted"),
    "offer of admission": (45, "Admission Offer"),
    "residence permit": (40, "Residence Permit"),
    "request for further information": (45, "Additional Docs Requested"),
    "additional documents required": (45, "Additional Docs Requested"),
    "supplemental request": (40, "Action Required"),
    "interview invitation": (40, "Interview Invitation"),
    "invited to an interview": (40, "Interview Invitation"),
    "visa approved": (45, "Visa Decision"),
    "visa decision": (40, "Visa Decision"),
    "passport is ready": (45, "Passport Ready"),
    "biometric appointment": (40, "Biometrics"),
    "scholarship awarded": (45, "Scholarship"),
    "tuition fee waiver": (40, "Scholarship / Waiver"),
    "dsu scholarship": (40, "DSU Scholarship"),
    "edisu": (35, "EDISU Scholarship"),
    "laziodisco": (35, "LazioDiSCo"),
    "dichiarazione di valore": (40, "DOV / Embassy"),
    "test report form": (35, "IELTS TRF"),
}

# General academic / application tracking keywords
ACADEMIC_KEYWORDS: Dict[str, int] = {
    "migri": 40,
    "enter finland": 40,
    "maahanmuuttovirasto": 45,
    "utlendingsdirektoratet": 45,
    "soknadsweb": 35,
    "universitaly": 40,
    "opintopolku": 35,
    "pre-enrollment": 35,
    "prenot@mi": 35,
    "admissions": 25,
    "applicant": 20,
    "application status": 30,
    "application number": 25,
    "application submitted": 25,
    "tuition fee": 25,
    "scholarship": 25,
    "phd position": 30,
    "doctoral": 20,
    "master's programme": 20,
    "deadline": 20,
    "action required": 25,
    "recommendation letter": 25,
    "transcript": 20,
    "ielts": 25,
    "embassy": 30,
    "consulate": 30,
    "vfs global": 35,
    "waitlist": 30,
    "unsuccessful": 35,
    "rejected": 35,
    "enrolled": 25,
    "enrolment": 25,
}

# Promotional noise keywords that suppress generic `.edu`/newsletter blasts
NOISE_INDICATORS: Tuple[str, ...] = (
    "webinar",
    "virtual fair",
    "open day",
    "register now for our",
    "unsubscribe from this list",
    "top universities ranked",
    "qs world university",
    "marketing communication",
    "student ambassador chat",
    "join our live session",
)
