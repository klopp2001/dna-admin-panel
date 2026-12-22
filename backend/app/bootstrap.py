from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .models import PanelAdmin, SalaryRate
from .salary import KITCHEN, SPIRIDONOVKA, TSEH
from .security import hash_password

DEFAULT_POINTS = (TSEH, KITCHEN, SPIRIDONOVKA)


def ensure_seed(db: Session) -> None:
    existing_points = set(db.scalars(select(SalaryRate.point)).all())
    for point in DEFAULT_POINTS:
        if point not in existing_points:
            db.add(SalaryRate(point=point, rate_per_full_shift=0))

    owner = db.scalar(select(PanelAdmin).where(PanelAdmin.role == "owner"))
    if owner is None and settings.owner_password:
        db.add(
            PanelAdmin(
                full_name=settings.owner_name,
                login=settings.owner_login.strip().lower(),
                password_hash=hash_password(settings.owner_password),
                shop="ЦЕХ + КИТЧЕН",
                role="owner",
                status="approved",
            )
        )
    db.commit()
