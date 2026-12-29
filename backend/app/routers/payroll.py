from datetime import date

from fastapi import APIRouter, Depends, Query
from pytest import Session

from backend.app.database import get_db
from backend.app.models import PanelAdmin
from backend.app.schemas import PayrollOut
from backend.app.security import require_admin_or_owner
from backend.app.services import payroll

router = APIRouter(prefix="/api/payroll", tags=["Payroll"])


@router.get("", response_model=PayrollOut)
def get_payroll(
    date_from: date | None = Query(default=None, alias="from"),
    date_to: date | None = Query(default=None, alias="to"),
    admin: PanelAdmin = Depends(require_admin_or_owner),
    # db: Session = Depends(get_db),
    create_payroll=Depends(payroll.calculate_payroll),
):
    today = date.today()
    start = date_from or today.replace(day=1)
    create_payroll()
    if date_to:
        end = date_to
    else:
        next_month = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
        end = next_month - timedelta(days=1)
    if end < start:
        raise HTTPException(status_code=400, detail="Конец периода раньше начала")

    points = admin_shop_points(admin.shop)
    if points is None:
        raise HTTPException(
            status_code=400, detail="Магазин администратора не настроен для payroll"
        )

    actual_rate_subq = (
        select(SalaryRate.rate_per_full_shift)
        .where(
            SalaryRate.user_id == Shift.user_id,
            SalaryRate.point == Shift.shop_name,
            func.date(SalaryRate.updated_at) <= Shift.date,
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
            func.sum(actual_rate_subq * Shift.part_of_shift).label("total_salary"),
        )
        .join(Shift.user)
        .where(Shift.date.between(start, end))
        .group_by(Shift.user_id, Users.last_name, Users.first_name)
    )
    result = db.execute(stmt).mappings().all()
    return result
