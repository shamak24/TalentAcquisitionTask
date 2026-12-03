from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.security import verify_password
from app.templating import flash, redirect, render

router = APIRouter(include_in_schema=False)


def _safe_next(url: str | None) -> str:
    return url if url and url.startswith("/") and not url.startswith("//") else "/dashboard"


@router.get("/")
def root(request: Request):
    return redirect("/dashboard" if request.session.get("user_id") else "/careers")


@router.get("/login")
def login_page(request: Request, next: str | None = None):
    if request.session.get("user_id"):
        return redirect(_safe_next(next))
    return render(request, "login.html", {"next": next or ""})


@router.post("/login")
def login(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    next: str = Form(""),
    db: Session = Depends(get_db),
):
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    if not user or not user.is_active or not verify_password(password, user.password_hash):
        return render(request, "login.html", {"error": "Invalid email or password.", "email": email,
                                              "next": next}, status_code=401)
    request.session.clear()
    request.session["user_id"] = user.id
    flash(request, f"Welcome back, {user.full_name.split()[0]}!")
    return redirect(_safe_next(next))


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return redirect("/login")
