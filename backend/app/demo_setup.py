"""Prepare a public demo when the app starts (used by the Hugging Face Space, docs/huggingface.md).

Run from the backend folder, after `alembic upgrade head`:
    python -m app.demo_setup

1. Loads the sample documents, if no documents are there yet.
2. Creates the administrator from ADMIN_EMAIL (default admin@example.com) and ADMIN_PASSWORD.
3. Creates the demo employee from DEMO_EMAIL and DEMO_PASSWORD, in the HR department.
A demo without a terminal needs this: its disk is wiped on every restart.
Each step is skipped when its settings are missing; running it again only resets the passwords.
"""

import os

from sqlalchemy import func, select

from app.config import get_settings
from app.database.create_admin import save_user
from app.database.models import Department, Document
from app.database.session import get_session_factory
from app.ingestion import seed_samples
from app.security.passwords import password_problem

DEMO_DEPARTMENT = "HR"


def _usable(label: str, password: str) -> bool:
    if not password:
        print(f"{label}: no password set, skipped.")
        return False
    problem = password_problem(password)
    if problem:
        print(f"{label}: password not accepted, skipped. {problem}")
        return False
    return True


def main() -> None:
    settings = get_settings()
    factory = get_session_factory()

    with factory() as db:
        has_documents = db.scalar(select(func.count()).select_from(Document)) > 0
    if has_documents:
        print("Documents already loaded.")
    else:
        seed_samples.main()

    with factory() as db:
        admin_email = os.environ.get("ADMIN_EMAIL", "admin@example.com")
        if _usable("Administrator", os.environ.get("ADMIN_PASSWORD", "")):
            save_user(db, admin_email, "Administrator", os.environ["ADMIN_PASSWORD"],
                      role="admin", source="startup")
            print(f"Administrator ready: {admin_email}")
        if settings.demo_email and _usable("Demo account", settings.demo_password):
            department = db.scalar(select(Department).where(Department.name == DEMO_DEPARTMENT))
            save_user(db, settings.demo_email, "Demo Employee", settings.demo_password, role="employee",
                      department_id=department.id if department else None, source="startup")
            print(f"Demo account ready: {settings.demo_email} ({DEMO_DEPARTMENT})")
        db.commit()


if __name__ == "__main__":
    main()
