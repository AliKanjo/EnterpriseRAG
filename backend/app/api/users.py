"""User and department management (administrators only)."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.schemas import DepartmentCreate, DepartmentOut, UserCreate, UserOut, UserUpdate
from app.database.audit import audit
from app.database.models import Department, User
from app.database.session import get_db
from app.dependencies import get_current_user, require_admin
from app.security.passwords import hash_password, password_problem

router = APIRouter(tags=["users"])


def _department_or_422(db: Session, department_id: int | None) -> None:
    if department_id is not None and db.get(Department, department_id) is None:
        raise HTTPException(status_code=422, detail="Unknown department.")


@router.get("/departments", response_model=list[DepartmentOut])
def list_departments(db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> list[Department]:
    """Department names, for any logged-in user (needed to label documents)."""
    return list(db.scalars(select(Department).order_by(Department.name)))


@router.post("/departments", response_model=DepartmentOut, status_code=201)
def create_department(
    body: DepartmentCreate, db: Session = Depends(get_db), admin: User = Depends(require_admin)
) -> Department:
    name = body.name.strip()
    if db.scalar(select(Department).where(func.lower(Department.name) == name.lower())):
        raise HTTPException(status_code=409, detail="Department already exists.")
    department = Department(name=name)
    db.add(department)
    db.flush()
    audit(db, "department_created", actor_id=admin.id, target_type="department", target_id=department.id,
          details={"name": name})
    db.commit()
    return department


@router.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), _: User = Depends(require_admin)) -> list[User]:
    return list(db.scalars(select(User).order_by(User.email)))


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(body: UserCreate, db: Session = Depends(get_db), admin: User = Depends(require_admin)) -> User:
    problem = password_problem(body.password)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    _department_or_422(db, body.department_id)
    user = User(
        email=body.email.lower(), full_name=body.full_name.strip(), password_hash=hash_password(body.password),
        role=body.role, department_id=body.department_id,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A user with this e-mail already exists.") from None
    audit(db, "user_created", actor_id=admin.id, target_type="user", target_id=user.id,
          details={"email": user.email, "role": user.role, "department_id": user.department_id})
    db.commit()
    return user


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: int, body: UserUpdate, db: Session = Depends(get_db), admin: User = Depends(require_admin)
) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    changes = body.model_dump(exclude_unset=True)
    if user.id == admin.id and (changes.get("role") == "employee" or changes.get("is_active") is False):
        raise HTTPException(status_code=400, detail="You cannot remove your own administrator access.")
    if "department_id" in changes:
        _department_or_422(db, changes["department_id"])
    if "password" in changes:
        problem = password_problem(changes["password"] or "")
        if problem:
            raise HTTPException(status_code=422, detail=problem)
        user.password_hash = hash_password(changes.pop("password"))
        changes["password"] = "reset"
    for field in ("full_name", "role", "department_id", "is_active"):
        if field in changes:
            setattr(user, field, changes[field])
    audit(db, "user_updated", actor_id=admin.id, target_type="user", target_id=user.id, details=changes)
    db.commit()
    return user
