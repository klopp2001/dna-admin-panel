from datetime import date, datetime

from app.models import SalaryRate, Shift, Users
from app.services.payroll import calculate_payroll  # ваша функция с запросом


def test_salary_calculation(db_session):
    # Используем настоящие модели без копирования
    user = Users(first_name="Иван", last_name="Иванов")
    db_session.add(user)
    db_session.flush()

    db_session.add(
        SalaryRate(
            user_id=user.id,
            point="Точка А",
            rate_per_full_shift=3000,
            updated_at=datetime(2026, 12, 1),
        )
    )
    db_session.add(
        Shift(
            user_id=user.id,
            shop_name="Точка А",
            part_of_shift=1.0,
            date=datetime(2026, 12, 10),
        )
    )
    db_session.commit()

    # Вызываем вашу боевую функцию
    res = calculate_payroll(db_session, date(2026, 12, 1), date(2026, 12, 31))

    assert len(res) == 1
    assert res[0]["total_salary"] == 3000.0
