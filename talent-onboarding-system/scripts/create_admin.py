"""Create (or reset) a staff account without loading demo data. Use this for production.

    python -m scripts.create_admin --email you@company.com --name "Your Name"
    python -m scripts.create_admin --email you@company.com --name "Your Name" --role recruiter

The password is asked for interactively (or read from the ADMIN_PASSWORD environment variable,
which is useful in a deploy pipeline). Running it again for an existing email resets that
user's password, role and name, and re-activates the account.
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys

from sqlalchemy import select

from app.database import SessionLocal, init_db
from app.models import Role, User
from app.security import hash_password


def main() -> None:
    parser = argparse.ArgumentParser(description="Create or update a staff account.")
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--role", default="admin", choices=[r.value for r in Role])
    parser.add_argument("--designation", default=None)
    args = parser.parse_args()

    password = os.getenv("ADMIN_PASSWORD") or getpass.getpass("Password (min 10 characters): ")
    if len(password) < 10:
        sys.exit("Password must be at least 10 characters.")
    if not os.getenv("ADMIN_PASSWORD") and getpass.getpass("Repeat password: ") != password:
        sys.exit("Passwords do not match.")

    init_db()
    db = SessionLocal()
    try:
        email = args.email.strip().lower()
        user = db.scalar(select(User).where(User.email == email))
        created = user is None
        if created:
            user = User(email=email)
            db.add(user)
        user.full_name = args.name.strip()
        user.role = Role(args.role)
        user.designation = args.designation
        user.password_hash = hash_password(password)
        user.is_active = True
        db.commit()
        print(f"{'Created' if created else 'Updated'} {user.role.value} account for {email}.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
