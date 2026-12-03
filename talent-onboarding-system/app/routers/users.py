from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Department, Role, User
from app.security import current_user, hash_password, require_admin, verify_password
from app.templating import flash, redirect, render

router = APIRouter(include_in_schema=False)


@router.get("/users")
def list_users(request: Request, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    return render(request, "staff/users.html", {
        "users": db.scalars(select(User).order_by(User.role, User.full_name)).all(),
        "departments": db.scalars(select(Department).order_by(Department.name)).all(),
        "roles": list(Role), "active": "users",
    })


@router.post("/users")
def create_user(request: Request, full_name: str = Form(...), email: str = Form(...),
                role: str = Form(...), designation: str = Form(""), password: str = Form(...),
                user: User = Depends(require_admin), db: Session = Depends(get_db)):
    email = email.strip().lower()
    if db.scalar(select(User).where(User.email == email)):
        flash(request, "A user with that email already exists.", "error")
    elif len(password) < 8:
        flash(request, "Password must be at least 8 characters.", "error")
    else:
        db.add(User(full_name=full_name.strip(), email=email, role=Role(role),
                    designation=designation.strip() or None, password_hash=hash_password(password)))
        db.commit()
        flash(request, f"User {full_name} created.")
    return redirect("/users")


@router.post("/users/{user_id}/toggle")
def toggle_user(user_id: int, request: Request, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(404, "User not found")
    if target.id == user.id:
        flash(request, "You cannot deactivate yourself.", "error")
    else:
        target.is_active = not target.is_active
        db.commit()
        flash(request, f"{target.full_name} {'activated' if target.is_active else 'deactivated'}.")
    return redirect("/users")


@router.post("/departments")
def add_department(request: Request, name: str = Form(...), user: User = Depends(require_admin),
                   db: Session = Depends(get_db)):
    name = name.strip()
    if name and not db.scalar(select(Department).where(Department.name == name)):
        db.add(Department(name=name))
        db.commit()
        flash(request, f"Department “{name}” added.")
    return redirect("/users")


@router.get("/profile")
def profile(request: Request, user: User = Depends(current_user)):
    return render(request, "staff/profile.html", {"active": "profile"})


@router.post("/profile/password")
def change_password(request: Request, current: str = Form(...), new: str = Form(...),
                    user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(current, user.password_hash):
        flash(request, "Current password is incorrect.", "error")
    elif len(new) < 8:
        flash(request, "New password must be at least 8 characters.", "error")
    else:
        user.password_hash = hash_password(new)
        db.commit()
        flash(request, "Password updated.")
    return redirect("/profile")
