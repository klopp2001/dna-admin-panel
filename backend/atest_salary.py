from datetime import date, datetime

from sqlalchemy import (
    DateTime,
    Double,
    ForeignKey,
    Numeric,
    String,
    create_engine,
    func,
    select,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship

# 1. Поднимаем базу прямо в оперативной памяти (без файлов и серверов)
engine = create_engine("sqlite:///:memory:", echo=False)


class Base(DeclarativeBase):
    pass


# 2. Копируем ваши модели
class Users(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    first_name: Mapped[str] = mapped_column(String(64))
    last_name: Mapped[str] = mapped_column(String(64))


class SalaryRate(Base):
    __tablename__ = "salary_rates"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    point: Mapped[str] = mapped_column(String(64), nullable=False)
    rate_per_full_shift: Mapped[float] = mapped_column(
        Numeric(12, 2), nullable=False, default=0
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class Shift(Base):
    __tablename__ = "shifts"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    date: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    part_of_shift: Mapped[float] = mapped_column(Double, nullable=False)
    shop_name: Mapped[str] = mapped_column(String(255), nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    user: Mapped["Users"] = relationship()


# Создаём таблицы в памяти
Base.metadata.create_all(engine)

# 3. Заполняем тестовыми данными (имитируем смену ставки в середине месяца!)
with Session(engine) as db:
    user1 = Users(first_name="Иван", last_name="Иванов")
    db.add(user1)
    db.flush()  # получаем user1.id до коммита

    # До 15 декабря ставка была 3000, с 15 декабря стала 4000
    db.add_all(
        [
            SalaryRate(
                user_id=user1.id,
                point="Точка А",
                rate_per_full_shift=3000,
                updated_at=datetime(2026, 12, 1),
            ),
            SalaryRate(
                user_id=user1.id,
                point="Точка А",
                rate_per_full_shift=4000,
                updated_at=datetime(2026, 12, 15),
            ),
        ]
    )

    # Добавляем 2 смены: 10 декабря (1.0 смена по 3000) и 20 декабря (0.5 смены по 4000)
    # Итого должно получиться: 3000 * 1.0 + 4000 * 0.5 = 5000.0
    db.add_all(
        [
            Shift(
                user_id=user1.id,
                shop_name="Точка А",
                part_of_shift=1.0,
                date=datetime(2026, 12, 10, 9, 0),
            ),
            Shift(
                user_id=user1.id,
                shop_name="Точка А",
                part_of_shift=0.5,
                date=datetime(2026, 12, 20, 9, 0),
            ),
        ]
    )
    db.commit()

    # 4. Запускаем ваш боевой запрос
    start = date(2026, 12, 1)
    end = date(2026, 12, 31)

    actual_rate_subq = (
        select(SalaryRate.rate_per_full_shift)
        .where(
            SalaryRate.user_id == Shift.user_id,
            SalaryRate.point == Shift.shop_name,
            func.date(SalaryRate.updated_at) <= func.date(Shift.date),
        )
        .order_by(SalaryRate.updated_at.desc(), SalaryRate.id.desc())
        .limit(1)
        .correlate(Shift)
        .scalar_subquery()
    )

    stmt = (
        select(
            Shift.user_id,
            Users.last_name,
            Users.first_name,
            func.sum(Shift.part_of_shift).label("total_shifts"),
            func.sum(func.coalesce(actual_rate_subq, 0) * Shift.part_of_shift).label(
                "total_salary"
            ),
        )
        .join(Shift.user)
        .where(func.date(Shift.date).between(start, end))
        .group_by(Shift.user_id, Users.last_name, Users.first_name)
    )

    result = db.execute(stmt).mappings().all()
    print(result)
