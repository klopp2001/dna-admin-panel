from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    Double,
    ForeignKey,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


class PanelAdmin(Base):
    __tablename__ = "panel_admins"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    login: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    shop: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="admin")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    telegram_id: Mapped[int | None] = mapped_column(
        BigInteger, unique=True, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )


class Users(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    first_name: Mapped[str] = mapped_column(String(255), nullable=False)
    last_name: Mapped[str] = mapped_column(String(255), nullable=False)
    user_name: Mapped[str] = mapped_column(String(255), nullable=False)
    salary_rates: Mapped[list["SalaryRate"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class SalaryRate(Base):
    """Ставка за полную смену (part_of_shift = 1) на точке."""

    __tablename__ = "salary_rates"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    point: Mapped[str] = mapped_column(String(64), nullable=False)
    rate_per_full_shift: Mapped[float] = mapped_column(
        Numeric(12, 2), nullable=False, default=0
    )
    fix_rate: Mapped[float | None] = mapped_column(
        Numeric(12, 2), nullable=True, default=None
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )
    user: Mapped["Users"] = relationship(back_populates="salary_rates")


class Shift(Base):
    """Смена работника на точке"""

    __tablename__ = "shifts"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    date: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    part_of_shift: Mapped[float] = mapped_column(Double, nullable=False)
    shop_name: Mapped[str] = mapped_column(String(255), nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))

    user: Mapped["Users"] = relationship()


class ProductInfo(Base):
    """Описание изделий пекарни для отдельной страницы."""

    __tablename__ = "product_info"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    category: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    weight_grams: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    baking_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    image_url: Mapped[str] = mapped_column(Text, nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )


class DoughFormula(Base):
    """Формульный конструктор замесов (ингредиенты в г, % или формулах)."""

    __tablename__ = "dough_formulas"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    technology: Mapped[str] = mapped_column(Text, nullable=False, default="")
    ingredients_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    products_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    single_weight_override: Mapped[float | None] = mapped_column(
        nullable=True, default=None
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )
