"""Email delivery. Every email is stored in `email_log` (visible in the in-app Outbox);
if SMTP is configured it is also delivered for real."""
from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage

from sqlalchemy.orm import Session

from app.config import settings
from app.models import EmailLog
from app.templating import templates

log = logging.getLogger("talentflow.email")


def render_email(template: str, **context) -> str:
    context.setdefault("settings", settings)
    return templates.env.get_template(f"emails/{template}").render(**context)


def send_email(
    db: Session,
    to: str,
    subject: str,
    template: str,
    context: dict,
    category: str = "general",
    attachment: tuple[str, bytes, str] | None = None,
) -> EmailLog:
    """Render `templates/emails/<template>` and send it.

    attachment: optional (filename, content bytes, mime type "type/subtype").
    """
    html = render_email(template, **context)
    entry = EmailLog(
        to_email=to,
        subject=subject,
        body_html=html,
        category=category,
        attachment_name=attachment[0] if attachment else None,
    )

    if settings.SMTP_HOST:
        try:
            msg = EmailMessage()
            msg["From"] = f"{settings.COMPANY_NAME} <{settings.MAIL_FROM}>"
            msg["To"] = to
            msg["Subject"] = subject
            msg.set_content("This email requires an HTML-capable email client.")
            msg.add_alternative(html, subtype="html")
            if attachment:
                name, data, mime = attachment
                maintype, subtype = mime.split("/", 1)
                msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)
            with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as smtp:
                if settings.SMTP_USE_TLS:
                    smtp.starttls()
                if settings.SMTP_USER:
                    smtp.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
                smtp.send_message(msg)
            entry.status = "sent"
        except Exception as exc:  # pragma: no cover - depends on external SMTP
            log.exception("SMTP delivery failed")
            entry.status = "failed"
            entry.error = str(exc)[:500]
    else:
        entry.status = "logged"
        log.info("Email logged (SMTP disabled): to=%s subject=%s", to, subject)

    db.add(entry)
    return entry
