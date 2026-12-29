from datetime import date

from app.models import SalaryRate, Shift, Users  # укажите ваши импорты
from sqlalchemy import func, select
from sqlalchemy.orm import Session


def calculate_payroll(
    db: Session,
    start: date,
    end: date,
) -> list[dict]:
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
        .where(
            func.date(Shift.date).between(start, end),
        )
        .group_by(Shift.user_id, Users.last_name, Users.first_name)
        .order_by(Users.last_name.asc(), Users.first_name.asc())
    )

    return [dict(row) for row in db.execute(stmt).mappings().all()]
