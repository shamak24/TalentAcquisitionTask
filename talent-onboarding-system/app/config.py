"""Application configuration, read from environment variables (and an optional .env file)."""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader so we don't need an extra dependency."""
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(BASE_DIR / ".env")


class Settings:
    APP_NAME: str = os.getenv("APP_NAME", "TalentFlow")
    COMPANY_NAME: str = os.getenv("COMPANY_NAME", "Acme Technologies Pvt. Ltd.")
    COMPANY_ADDRESS: str = os.getenv("COMPANY_ADDRESS", "4th Floor, Tech Park, Bengaluru, India")
    BASE_URL: str = os.getenv("BASE_URL", "http://localhost:8000").rstrip("/")
    SECRET_KEY: str = os.getenv("SECRET_KEY", "change-me-in-production")

    # MySQL connection (mysql+pymysql://user:password@host:3306/dbname)
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL", "mysql+pymysql://talent:talent@localhost:3306/talentflow"
    )

    # SMTP — when SMTP_HOST is empty, emails are only recorded in the in-app Outbox.
    SMTP_HOST: str = os.getenv("SMTP_HOST", "")
    SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USER: str = os.getenv("SMTP_USER", "")
    SMTP_PASSWORD: str = os.getenv("SMTP_PASSWORD", "")
    SMTP_USE_TLS: bool = os.getenv("SMTP_USE_TLS", "true").lower() == "true"
    MAIL_FROM: str = os.getenv("MAIL_FROM", "careers@acme.example")

    UPLOAD_DIR: Path = Path(os.getenv("UPLOAD_DIR", str(BASE_DIR / "uploads")))
    MAX_UPLOAD_MB: int = int(os.getenv("MAX_UPLOAD_MB", "5"))

    # Background automation loop (reminders, offer expiry)
    SCHEDULER_INTERVAL_SECONDS: int = int(os.getenv("SCHEDULER_INTERVAL_SECONDS", "300"))
    ENABLE_SCHEDULER: bool = os.getenv("ENABLE_SCHEDULER", "true").lower() == "true"


settings = Settings()
settings.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
