import hashlib
import hmac
import json
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl

import bcrypt
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import settings
from .database import get_db
from .models import PanelAdmin

bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode(), password_hash.encode())


def create_token(admin: PanelAdmin) -> str:
    payload = {
        "sub": str(admin.id),
        "exp": datetime.now(timezone.utc) + timedelta(hours=settings.jwt_hours),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def get_current_admin(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> PanelAdmin:
    if credentials is None:
        raise HTTPException(status_code=401, detail="Нужна авторизация")
    try:
        payload = jwt.decode(credentials.credentials, settings.jwt_secret, algorithms=["HS256"])
        admin_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(status_code=401, detail="Сессия недействительна")
    admin = db.get(PanelAdmin, admin_id)
    if admin is None:
        raise HTTPException(status_code=401, detail="Профиль не найден")
    return admin


def require_approved(admin: PanelAdmin = Depends(get_current_admin)) -> PanelAdmin:
    if admin.status != "approved":
        raise HTTPException(status_code=403, detail="Профиль ещё не верифицирован")
    return admin


def require_admin_or_owner(admin: PanelAdmin = Depends(require_approved)) -> PanelAdmin:
    if admin.role not in {"admin", "owner"}:
        raise HTTPException(status_code=403, detail="Только для администратора или владельца")
    return admin


def require_owner(admin: PanelAdmin = Depends(require_approved)) -> PanelAdmin:
    if admin.role != "owner":
        raise HTTPException(status_code=403, detail="Только владелец")
    return admin


def verify_telegram_init_data(init_data: str, bot_token: str, max_age_seconds: int = 86400) -> dict | None:
    """Verify Telegram Mini App initData HMAC-SHA256 signature and return user dict."""
    if not init_data or not bot_token:
        return None
    pairs = parse_qsl(init_data, keep_blank_values=True)
    data = dict(pairs)
    received_hash = data.pop("hash", None)
    if not received_hash:
        return None

    auth_date_raw = data.get("auth_date")
    if auth_date_raw:
        try:
            if time.time() - int(auth_date_raw) > max_age_seconds:
                return None
        except ValueError:
            return None

    check_str = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    computed = hmac.new(secret_key, check_str.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(computed, received_hash):
        return None

    user_raw = data.get("user")
    if not user_raw:
        return None
    try:
        user = json.loads(user_raw)
        if not isinstance(user, dict) or "id" not in user:
            return None
        return user
    except json.JSONDecodeError:
        return None
