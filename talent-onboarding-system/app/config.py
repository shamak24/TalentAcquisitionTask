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


_PLACEHOLDER_SECRETS = {"", "change-me", "change-me-in-production", "replace-with-a-long-random-string"}


class Settings:
    # "development" (default) keeps demo conveniences on. "production" turns them off and
    # refuses to start with unsafe settings (see check_production_settings below).
    APP_ENV: str = os.getenv("APP_ENV", "development").strip().lower()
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


    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"

    @property
    def uses_https(self) -> bool:
        return self.BASE_URL.startswith("https://")

    @property
    def show_demo_logins(self) -> bool:
        """Show the demo account list on the login page (development only)."""
        return not self.is_production and os.getenv("SHOW_DEMO_LOGINS", "true").lower() == "true"


def check_production_settings(s: "Settings") -> list[str]:
    """Return a list of problems that make the current config unsafe for production."""
    problems = []
    if s.SECRET_KEY in _PLACEHOLDER_SECRETS or len(s.SECRET_KEY) < 32:
        problems.append("SECRET_KEY is missing, a placeholder, or shorter than 32 characters. "
                        "Generate one with: python -c \"import secrets; print(secrets.token_urlsafe(48))\"")
    if "localhost" in s.BASE_URL or "127.0.0.1" in s.BASE_URL:
        problems.append("BASE_URL points to localhost; set it to the public address, e.g. https://careers.example.com")
    elif not s.uses_https:
        problems.append("BASE_URL should use https:// in production")
    if s.DATABASE_URL.startswith("sqlite"):
        problems.append("DATABASE_URL uses SQLite; use MySQL in production")
    return problems


settings = Settings()
settings.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
