from pathlib import Path
from urllib.parse import quote_plus

from pydantic_settings import BaseSettings, SettingsConfigDict

_parents = Path(__file__).resolve().parents
ROOT = _parents[3] if len(_parents) > 3 else _parents[-1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(ROOT / ".env", Path(__file__).resolve().parents[1] / ".env"),
        extra="ignore",
    )

    db_url: str = ""
    db_username: str = ""
    db_password: str = ""

    jwt_secret: str = "change-me-in-env"
    jwt_hours: int = 24 * 7

    owner_login: str = "owner"
    owner_password: str = ""
    owner_name: str = "Владелец"

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    bakery_sheet_id: str = "1cwXN1aYoXrHSE14sJJgV_MZCA4ZNCxZTSyWwBH70ES4"
    bot_token: str = ""


settings = Settings()


def sqlalchemy_url() -> str:
    raw = settings.db_url.strip()
    if not raw:
        raise RuntimeError("Задайте DB_URL — тот же, что у Java-бота")
    if raw.startswith("sqlite"):
        return raw
    if raw.startswith("jdbc:"):
        raw = raw[len("jdbc:") :]
    if raw.startswith("mysql://"):
        raw = "mysql+pymysql://" + raw[len("mysql://") :]
    if "?" in raw:
        raw = raw.split("?", 1)[0]
    if "@" not in raw.split("://", 1)[1]:
        if not settings.db_username:
            raise RuntimeError("В DB_URL нет логина — задайте DB_USERNAME и DB_PASSWORD")
        scheme, rest = raw.split("://", 1)
        user = quote_plus(settings.db_username)
        password = quote_plus(settings.db_password)
        raw = f"{scheme}://{user}:{password}@{rest}"
    return raw
