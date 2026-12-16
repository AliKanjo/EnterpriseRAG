"""Login and the current user's own account."""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import PasswordChange, TokenOut, UserOut
from app.database.audit import audit
from app.database.models import User
from app.config import get_settings
from app.database.session import get_db
from app.dependencies import get_current_user
from app.security.passwords import hash_password, password_problem, verify_password
from app.security.rate_limit import login_limiter
from app.security.tokens import create_access_token

router = APIRouter(prefix="/auth", tags=["auth"])

_BAD_LOGIN = HTTPException(status_code=401, detail="Incorrect e-mail or password.")


@router.post("/login", response_model=TokenOut)
def login(request: Request, form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)) -> TokenOut:
    """OAuth2 password flow: the e-mail goes in the `username` field."""
    email = form.username.strip().lower()
    if login_limiter.is_blocked(email):
        raise HTTPException(status_code=429, detail="Too many failed attempts. Try again later.")

    user = db.scalar(select(User).where(func.lower(User.email) == email))
    # verify_password also runs for unknown e-mails, so timing does not reveal which exist.
    valid = verify_password(form.password, user.password_hash if user else None)
    if not valid or user is None or not user.is_active:
        login_limiter.record_failure(email)
        audit(db, "login_failed", actor_id=user.id if user else None, details={"email": email[:255]})
        db.commit()
        raise _BAD_LOGIN

    login_limiter.reset(email)
    audit(db, "login", actor_id=user.id, target_type="user", target_id=user.id)
    db.commit()
    return TokenOut(access_token=create_access_token(user.id), user=UserOut.model_validate(user))


def _is_demo(user: User) -> bool:
    demo = get_settings().demo_email.strip().lower()
    return bool(demo) and user.email.lower() == demo


@router.get("/demo-login")
def demo_login() -> dict[str, str]:
    """The shared demo account, shown on the login page of a public demo; empty otherwise."""
    settings = get_settings()
    if not (settings.demo_show_login and settings.demo_email and settings.demo_password):
        return {}
    return {"email": settings.demo_email, "password": settings.demo_password}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> User:
    return user


@router.post("/change-password", status_code=204)
def change_password(
    body: PasswordChange, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> None:
    if _is_demo(user):
        raise HTTPException(status_code=403, detail="The demo account's password cannot be changed.")
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    problem = password_problem(body.new_password)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    user.password_hash = hash_password(body.new_password)
    audit(db, "password_changed", actor_id=user.id, target_type="user", target_id=user.id)
    db.commit()
