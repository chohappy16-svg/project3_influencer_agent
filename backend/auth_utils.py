"""
[InfluenceOps Phase 2 MVP] backend/auth_utils.py
==============================================================================
Bcrypt 단방향 비밀번호 해시 암호화 및 JWT(JSON Web Token) 발급·검증 유틸리티
==============================================================================
"""

import datetime
import os
import secrets
from pathlib import Path
from typing import Optional

import bcrypt
from dotenv import load_dotenv
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from sqlalchemy.orm import Session

import models
from database import get_db

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(dotenv_path=ROOT_DIR / ".env")

_ENV_JWT_SECRET = (os.getenv("JWT_SECRET_KEY") or "").strip()
if _ENV_JWT_SECRET:
    SECRET_KEY = _ENV_JWT_SECRET
else:
    # 코드에 고정 시크릿을 노출하지 않고 프로세스별 랜덤 키로 안전 폴백 (운영 .env에는 반드시 JWT_SECRET_KEY 설정)
    SECRET_KEY = secrets.token_urlsafe(48)
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24  # 24시간 유지


def hash_password(password: str) -> str:
    """평문 비밀번호를 Bcrypt($2b$12$...) 단방향 해시로 암호화합니다."""
    pwd_bytes = password.encode("utf-8")[:72]
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(pwd_bytes, salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """입력된 평문 비밀번호와 DB의 Bcrypt 해시값을 대조합니다."""
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8")[:72],
            hashed_password.encode("utf-8"),
        )
    except Exception:
        return False


def create_access_token(data: dict, expires_delta: Optional[datetime.timedelta] = None) -> str:
    """사용자 식별 정보가 담긴 JWT 액세스 토큰을 발급합니다."""
    to_encode = data.copy()
    expire = datetime.datetime.now(datetime.timezone.utc) + (
        expires_delta or datetime.timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def decode_access_token(token: str) -> Optional[dict]:
    """JWT 토큰을 검증하고 페이로드를 반환합니다."""
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        return None


security = HTTPBearer(description="로그인 API(/api/auth/login)에서 발급받은 access_token을 입력하세요.")


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db),
) -> models.User:
    """Authorization: Bearer <token> 헤더를 검증하여 현재 로그인한 User 객체를 반환합니다."""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="유효하지 않거나 만료된 인증 토큰입니다. 다시 로그인해 주세요.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    payload = decode_access_token(credentials.credentials)
    if payload is None:
        raise credentials_exception

    user_id_str = payload.get("sub")
    if user_id_str is None:
        raise credentials_exception

    try:
        user_id = int(user_id_str)
    except ValueError:
        raise credentials_exception

    user = db.query(models.User).filter(models.User.id == user_id).first()
    if user is None:
        raise credentials_exception
    if user.is_active is False:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="비활성화된 계정입니다. 관리자에게 문의해 주세요.",
        )
    return user


def is_configured_admin_email(email: str) -> bool:
    """환경변수 ADMIN_EMAILS(쉼표 구분)에 등록된 관리자 이메일인지 확인합니다."""
    raw = os.getenv("ADMIN_EMAILS", "")
    admin_emails = {e.strip().lower() for e in raw.split(",") if e.strip()}
    return (email or "").strip().lower() in admin_emails


def get_current_admin(current_user: models.User = Depends(get_current_user)) -> models.User:
    """관리자(ADMIN) 권한을 가진 사용자만 통과시키는 의존성입니다."""
    if (current_user.role or "USER").upper() != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="관리자 권한이 필요합니다.",
        )
    return current_user
