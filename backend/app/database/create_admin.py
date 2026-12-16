"""Create the first administrator (or reset an administrator's password).

Run from the backend folder, after `alembic upgrade head`:
    python -m app.database.create_admin --email admin@example.com --name "Admin"
The password is typed in, never passed on the command line (it would stay in the shell history).
"""

import argparse
import getpass
import sys

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.audit import audit
from app.database.models import User
from app.database.session import get_session_factory
from app.security.passwords import hash_password, password_problem


def save_user(
    db: Session, email: str, name: str, password: str, *, role: str,
    department_id: int | None = None, source: str = "cli",
) -> str:
    """Create the account, or reset its password, role and department and reactivate it."""
    email = email.strip().lower()
    user = db.scalar(select(User).where(func.lower(User.email) == email))
    action = "reset"
    if user is None:
        user = User(email=email, full_name=name)
        db.add(user)
        action = "created"
    user.role, user.is_active, user.password_hash = role, True, hash_password(password)
    if department_id is not None:
        user.department_id = department_id
    db.flush()
    audit(db, f"{role}_{action}_from_{source}", actor_id=None, target_type="user", target_id=user.id)
    return email


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", default="Administrator")
    args = parser.parse_args()

    password = getpass.getpass("Password: ")
    if password != getpass.getpass("Repeat password: "):
        sys.exit("Passwords do not match.")
    problem = password_problem(password)
    if problem:
        sys.exit(problem)

    with get_session_factory()() as db:
        email = save_user(db, args.email, args.name, password, role="admin", source="cli")
        db.commit()
    print(f"Administrator ready: {email}")

if __name__ == "__main__":
    main()
