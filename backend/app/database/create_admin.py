"""Create the first administrator (or reset an administrator's password).

Run from the backend folder, after `alembic upgrade head`:
    python -m app.database.create_admin --email admin@example.com --name "Admin"
The password is typed in, never passed on the command line (it would stay in the shell history).
"""

import argparse
import getpass
import sys

from sqlalchemy import func, select

from app.database.audit import audit
from app.database.models import User
from app.database.session import get_session_factory
from app.security.passwords import hash_password, password_problem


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

    email = args.email.strip().lower()
    with get_session_factory()() as db:
        user = db.scalar(select(User).where(func.lower(User.email) == email))
        if user is None:
            user = User(email=email, full_name=args.name, role="admin", password_hash=hash_password(password))
            db.add(user)
            db.flush()
            audit(db, "admin_created_from_cli", actor_id=None, target_type="user", target_id=user.id)
        else:
            user.role, user.is_active, user.password_hash = "admin", True, hash_password(password)
            audit(db, "admin_reset_from_cli", actor_id=None, target_type="user", target_id=user.id)
        db.commit()
        print(f"Administrator ready: {email}")


if __name__ == "__main__":
    main()
