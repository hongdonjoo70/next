from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.security import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.db.database import get_db
from app.db.user_cache_db import clear_assistant_chat_history, record_user_login_event
from app.models.user import User
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse, UserResponse
from app.services.email_policy import validate_email_for_registration

router = APIRouter(prefix="/api/auth", tags=["Auth"])


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    username = payload.username.strip()
    name = payload.name.strip()
    if not username or not name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="사용자 ID와 이름은 필수 입력 항목입니다.",
        )

    normalized_email = validate_email_for_registration(db, payload.email)

    existing_user = db.query(User).filter(User.username == username).first()
    if existing_user is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="이미 사용 중인 사용자 ID입니다.",
        )

    user = User(
        username=username,
        name=name,
        email=normalized_email,
        password_hash=hash_password(payload.password),
        role="USER",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    username = payload.username.strip()
    user = db.query(User).filter(User.username == username).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="사용자 ID 또는 비밀번호가 올바르지 않습니다.",
        )

    previous_login_at = user.last_login_at
    now_utc = datetime.now(timezone.utc)
    user.last_login_at = now_utc
    db.add(user)
    db.commit()
    db.refresh(user)

    record_user_login_event(
        user_id=user.id,
        previous_login_at=previous_login_at,
        current_login_at=now_utc,
    )
    clear_assistant_chat_history(user.id)

    token = create_access_token(
        data={"sub": str(user.id), "username": user.username, "role": user.role}
    )
    return TokenResponse(access_token=token, user=UserResponse.model_validate(user))


@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)):
    return current_user
