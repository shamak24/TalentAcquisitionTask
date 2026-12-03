"""Password hashing, session auth and role-based access control."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Role, User

_ITERATIONS = 260_000


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITERATIONS)
    return "pbkdf2_sha256${}${}${}".format(
        _ITERATIONS, base64.b64encode(salt).decode(), base64.b64encode(dk).decode()
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iterations, salt_b64, hash_b64 = stored.split("$")
        dk = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), base64.b64decode(salt_b64), int(iterations)
        )
        return hmac.compare_digest(dk, base64.b64decode(hash_b64))
    except (ValueError, TypeError):
        return False


class NotAuthenticated(Exception):
    """Raised when a staff page is opened without a session; handled by a redirect to /login."""


class Forbidden(Exception):
    """Raised when the logged-in user lacks the required role."""


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user_id = request.session.get("user_id")
    if not user_id:
        raise NotAuthenticated()
    user = db.get(User, user_id)
    if not user or not user.is_active:
        request.session.clear()
        raise NotAuthenticated()
    request.state.user = user
    return user


def require_roles(*roles: Role):
    def _checker(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise Forbidden()
        return user

    return _checker


# Shortcuts
require_recruiter = require_roles(Role.admin, Role.recruiter)
require_admin = require_roles(Role.admin)
require_staff = current_user

