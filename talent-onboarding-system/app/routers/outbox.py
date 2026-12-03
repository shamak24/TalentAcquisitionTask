from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import EmailLog, User
from app.security import require_recruiter
from app.templating import render

router = APIRouter(prefix="/outbox", include_in_schema=False)


@router.get("")
def outbox(request: Request, category: str = "", q: str = "", user: User = Depends(require_recruiter),
           db: Session = Depends(get_db)):
    query = select(EmailLog).order_by(EmailLog.created_at.desc(), EmailLog.id.desc())
    if category:
        query = query.where(EmailLog.category == category)
    if q:
        query = query.where(EmailLog.to_email.like(f"%{q}%") | EmailLog.subject.like(f"%{q}%"))
    emails = db.scalars(query.limit(200)).all()
    categories = db.execute(select(EmailLog.category, func.count()).group_by(EmailLog.category)).all()
    return render(request, "staff/outbox.html", {
        "emails": emails, "category": category, "q": q, "categories": categories, "active": "outbox",
    })


@router.get("/{email_id}/body", response_class=HTMLResponse)
def email_body(email_id: int, user: User = Depends(require_recruiter), db: Session = Depends(get_db)):
    entry = db.get(EmailLog, email_id)
    if not entry:
        raise HTTPException(404, "Email not found")
    # Served into a sandboxed iframe on the outbox page.
    return HTMLResponse(entry.body_html, headers={"Content-Security-Policy": "script-src 'none'"})
