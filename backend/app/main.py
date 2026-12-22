import json
import secrets
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import bindparam, select, text
from sqlalchemy.orm import Session

from .bakery import (
    fetch_assortment_names,
    get_bakery_plan,
    get_orders_by_shop,
    guess_product_category,
    warm_bakery_cache,
)
from .bootstrap import ensure_seed
from .config import settings
from .database import Base, engine, get_db
from .models import DoughFormula, PanelAdmin, ProductInfo, SalaryRate, Users
from .salary import (
    admin_shop_points,
    build_payroll,
    canonical_point,
    display_name,
    period_label,
    shop_name_aliases,
)
from .schemas import (
    AdminOut,
    BakeryPlanOut,
    DoughFormulaIn,
    DoughFormulaOut,
    FormulaIngredientIn,
    FormulaProductIn,
    LoginIn,
    OrdersByDateOut,
    PayrollOut,
    ProductIn,
    ProductOut,
    ProductSyncOut,
    RateIn,
    RateOut,
    RegisterIn,
    StatusIn,
    TelegramAuthIn,
    TelegramAuthOut,
    TokenOut,
)
from .security import (
    create_token,
    get_current_admin,
    hash_password,
    require_admin_or_owner,
    require_approved,
    require_owner,
    verify_password,
    verify_telegram_init_data,
)

app = FastAPI(title="Админ-панель смен")
UPLOAD_DIR = Path(__file__).resolve().parents[1] / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/api/uploads", StaticFiles(directory=str(UPLOAD_DIR)), name="uploads")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup() -> None:
    Base.metadata.create_all(bind=engine)
    with Session(engine) as db:
        for ddl in (
            "ALTER TABLE product_info ADD COLUMN image_url TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE dough_formulas ADD COLUMN products_json TEXT NOT NULL DEFAULT '[]'",
            "ALTER TABLE dough_formulas ADD COLUMN single_weight_override FLOAT NULL",
            "ALTER TABLE panel_admins ADD COLUMN telegram_id BIGINT NULL UNIQUE",
        ):
            try:
                db.execute(text(ddl))
                db.commit()
            except Exception:
                db.rollback()
        ensure_seed(db)
    warm_bakery_cache()


def admin_out(admin: PanelAdmin) -> AdminOut:
    return AdminOut.model_validate(admin)


@app.get("/api/health")
def health():
    return {"ok": True}


@app.post("/api/auth/register", response_model=AdminOut, status_code=201)
def register(body: RegisterIn, db: Session = Depends(get_db)):
    login = body.login.strip().lower()
    role = body.role.strip().lower()
    if role not in {"admin", "baker"}:
        raise HTTPException(status_code=400, detail="Неизвестная роль")
    taken = db.scalar(select(PanelAdmin).where(PanelAdmin.login == login))
    if taken:
        raise HTTPException(status_code=409, detail="Такой логин уже занят")
    admin = PanelAdmin(
        full_name=body.full_name.strip(),
        login=login,
        password_hash=hash_password(body.password),
        shop=body.shop,
        role=role,
        status="pending",
    )
    db.add(admin)
    db.commit()
    db.refresh(admin)
    return admin_out(admin)


@app.post("/api/auth/login", response_model=TokenOut)
def login(body: LoginIn, db: Session = Depends(get_db)):
    admin = db.scalar(
        select(PanelAdmin).where(PanelAdmin.login == body.login.strip().lower())
    )
    if admin is None or not verify_password(body.password, admin.password_hash):
        raise HTTPException(status_code=401, detail="Неверный логин или пароль")
    if admin.status == "rejected":
        raise HTTPException(status_code=403, detail="Профиль отклонён")
    return TokenOut(token=create_token(admin), admin=admin_out(admin))


@app.get("/api/auth/me", response_model=AdminOut)
def me(admin: PanelAdmin = Depends(get_current_admin)):
    return admin_out(admin)


@app.post("/api/auth/telegram", response_model=TelegramAuthOut)
def auth_telegram(body: TelegramAuthIn, db: Session = Depends(get_db)):
    if not settings.bot_token:
        raise HTTPException(status_code=503, detail="Telegram-авторизация не настроена")
    tg_user = verify_telegram_init_data(body.init_data, settings.bot_token)
    if tg_user is None:
        raise HTTPException(status_code=401, detail="Недействительная подпись Telegram")

    tg_id = int(tg_user["id"])
    admin = db.scalar(select(PanelAdmin).where(PanelAdmin.telegram_id == tg_id))
    if admin is not None:
        if admin.status == "rejected":
            raise HTTPException(status_code=403, detail="Профиль отклонён")
        return TelegramAuthOut(
            status="ok",
            token=create_token(admin),
            admin=admin_out(admin),
            telegram_user=tg_user,
        )

    if not body.role:
        return TelegramAuthOut(status="need_register", telegram_user=tg_user)

    role = body.role.strip().lower()
    if role not in {"admin", "baker"}:
        raise HTTPException(status_code=400, detail="Неизвестная роль")

    full_name = f"{tg_user.get('first_name', '')} {tg_user.get('last_name', '')}".strip()
    if not full_name:
        full_name = tg_user.get("username") or f"TG {tg_id}"

    base_login = f"tg_{tg_id}"
    admin = PanelAdmin(
        full_name=full_name[:255],
        login=base_login,
        password_hash=hash_password(secrets.token_hex(16)),
        shop=(body.shop or "ЦЕХ + КИТЧЕН").strip(),
        role=role,
        status="pending",
        telegram_id=tg_id,
    )
    db.add(admin)
    db.commit()
    db.refresh(admin)
    return TelegramAuthOut(
        status="ok",
        token=create_token(admin),
        admin=admin_out(admin),
        telegram_user=tg_user,
    )


@app.post("/api/auth/link-telegram", response_model=AdminOut)
def link_telegram(
    body: TelegramAuthIn,
    admin: PanelAdmin = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    if not settings.bot_token:
        raise HTTPException(status_code=503, detail="Telegram-авторизация не настроена")
    tg_user = verify_telegram_init_data(body.init_data, settings.bot_token)
    if tg_user is None:
        raise HTTPException(status_code=401, detail="Недействительная подпись Telegram")
    tg_id = int(tg_user["id"])
    taken = db.scalar(
        select(PanelAdmin).where(PanelAdmin.telegram_id == tg_id, PanelAdmin.id != admin.id)
    )
    if taken:
        raise HTTPException(status_code=409, detail="Этот Telegram уже привязан к другому профилю")
    admin.telegram_id = tg_id
    db.commit()
    db.refresh(admin)
    return admin_out(admin)


@app.get("/api/admins", response_model=list[AdminOut])
def list_admins(_: PanelAdmin = Depends(require_owner), db: Session = Depends(get_db)):
    rows = db.scalars(select(PanelAdmin).order_by(PanelAdmin.created_at.desc())).all()
    return [admin_out(row) for row in rows]


@app.patch("/api/admins/{admin_id}", response_model=AdminOut)
def set_status(
    admin_id: int,
    body: StatusIn,
    actor: PanelAdmin = Depends(require_owner),
    db: Session = Depends(get_db),
):
    if body.status not in {"approved", "rejected", "pending"}:
        raise HTTPException(status_code=400, detail="Неизвестный статус")
    admin = db.get(PanelAdmin, admin_id)
    if admin is None:
        raise HTTPException(status_code=404, detail="Админ не найден")
    if admin.role == "owner" and admin.id != actor.id:
        raise HTTPException(status_code=400, detail="Нельзя менять владельца")
    if admin.role == "owner":
        raise HTTPException(status_code=400, detail="Статус владельца не меняется")
    admin.status = body.status
    db.commit()
    db.refresh(admin)
    return admin_out(admin)


@app.delete("/api/admins/{admin_id}", status_code=204)
def delete_admin(
    admin_id: int,
    actor: PanelAdmin = Depends(require_owner),
    db: Session = Depends(get_db),
):
    admin = db.get(PanelAdmin, admin_id)
    if admin is None:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    if admin.role == "owner" or admin.id == actor.id:
        raise HTTPException(status_code=400, detail="Нельзя удалить владельца")
    db.delete(admin)
    db.commit()


@app.get("/api/rates", response_model=list[RateOut])
def list_rates(
    _: PanelAdmin = Depends(require_admin_or_owner), db: Session = Depends(get_db)
):
    rows = db.scalars(select(SalaryRate).order_by(SalaryRate.point)).all()
    return [
        RateOut(point=row.point, rate_per_full_shift=float(row.rate_per_full_shift))
        for row in rows
    ]


@app.put("/api/rates/{point}", response_model=RateOut)
def update_rate(
    point: str,
    body: RateIn,
    _: PanelAdmin = Depends(require_owner),
    db: Session = Depends(get_db),
):
    canonical = canonical_point(point)
    if canonical is None:
        raise HTTPException(status_code=404, detail="Неизвестная точка")
    row = db.scalar(select(SalaryRate).where(SalaryRate.point == canonical))
    if row is None:
        row = SalaryRate(point=canonical, rate_per_full_shift=body.rate_per_full_shift)
        db.add(row)
    else:
        row.rate_per_full_shift = body.rate_per_full_shift
    db.commit()
    db.refresh(row)
    return RateOut(point=row.point, rate_per_full_shift=float(row.rate_per_full_shift))


@app.get("/api/payroll", response_model=PayrollOut)
def payroll(
    date_from: date | None = Query(default=None, alias="from"),
    date_to: date | None = Query(default=None, alias="to"),
    admin: PanelAdmin = Depends(require_admin_or_owner),
    db: Session = Depends(get_db),
):
    today = date.today()
    start = date_from or today.replace(day=1)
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

    raw_rows = db.execute(
        text("""
            SELECT s.user_id, s.part_of_shift, s.shop_name,
                   u.first_name, u.last_name, u.user_name
            FROM shifts s
            JOIN users u ON u.id = s.user_id
            WHERE s.date BETWEEN :start AND :end
              AND LOWER(TRIM(s.shop_name)) IN :shop_names
            """).bindparams(bindparam("shop_names", expanding=True)),
        {
            "start": start,
            "end": end,
            "shop_names": shop_name_aliases(points),
        },
    ).mappings()

    prepared = []
    for row in raw_rows:
        point = canonical_point(row["shop_name"])
        print(point)
        if point is None:
            continue
        prepared.append(
            {
                "user_id": row["user_id"],
                "user_name": row["user_name"],
                "first_name": row["first_name"],
                "last_name": row["last_name"],
                "point": point,
                "part": row["part_of_shift"],
            }
        )
    print(prepared)

    user_rows = db.scalars(select(Users)).all()
    rates = {row.user_name: float(row.salary) for row in user_rows}
    name_to_rates = {
        row.last_name + " " + row.first_name: float(row.salary) for row in user_rows
    }
    result = build_payroll(prepared, rates)
    return {
        "period": period_label(start, end),
        "rate": [
            RateOut(name=name, rate_per_full_shift=amount)
            for name, amount in sorted(name_to_rates.items())
        ],
        "date_from": start,
        "date_to": end,
        "shop": admin.shop,
        **result,
    }


@app.get("/api/bakery/batches", response_model=BakeryPlanOut)
def bakery_batches(
    refresh: bool = Query(default=False),
    plan_date: str | None = Query(default=None),
    include_older: bool = Query(default=False),
    _: PanelAdmin = Depends(require_approved),
    db: Session = Depends(get_db),
):
    try:
        return get_bakery_plan(
            force_refresh=refresh,
            plan_date=plan_date,
            db=db,
            include_older=include_older,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Не удалось загрузить таблицу замесов: {exc}",
        ) from exc


@app.get("/api/bakery/orders", response_model=OrdersByDateOut)
def bakery_orders(
    plan_date: str | None = Query(default=None),
    include_older: bool = Query(default=False),
    _: PanelAdmin = Depends(require_approved),
    db: Session = Depends(get_db),
):
    return get_orders_by_shop(db=db, plan_date=plan_date, include_older=include_older)


def _sync_assortment_into_db(db: Session) -> int:
    names = fetch_assortment_names()
    existing = {
        name.lower() for name in db.scalars(select(ProductInfo.name)).all()
    }
    added = 0
    for name in names:
        if name.lower() not in existing:
            db.add(ProductInfo(name=name, category=guess_product_category(name)))
            existing.add(name.lower())
            added += 1
    if added:
        db.commit()
    return added


@app.get("/api/bakery/products", response_model=list[ProductOut])
def list_products(
    _: PanelAdmin = Depends(require_approved),
    db: Session = Depends(get_db),
):
    rows = db.scalars(select(ProductInfo).order_by(ProductInfo.name)).all()
    if not rows:
        try:
            if _sync_assortment_into_db(db):
                rows = db.scalars(select(ProductInfo).order_by(ProductInfo.name)).all()
        except Exception:
            pass
    else:
        updated_cats = False
        for row in rows:
            if not row.category:
                row.category = guess_product_category(row.name)
                updated_cats = True
        if updated_cats:
            db.commit()
    return [ProductOut.model_validate(row) for row in rows]


@app.post("/api/bakery/products/sync", response_model=ProductSyncOut)
def sync_products(
    _: PanelAdmin = Depends(require_admin_or_owner),
    db: Session = Depends(get_db),
):
    try:
        added = _sync_assortment_into_db(db)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Не удалось загрузить ассортимент из таблицы: {exc}",
        ) from exc
    total = len(db.scalars(select(ProductInfo.id)).all())
    return ProductSyncOut(added=added, total=total)


@app.post("/api/bakery/products/upload")
async def upload_product_image(
    request: Request,
    _: PanelAdmin = Depends(require_admin_or_owner),
):
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    ext_map = {
        "image/jpeg": ".jpg",
        "image/jpg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "image/gif": ".gif",
    }
    ext = ext_map.get(content_type)
    if not ext:
        raise HTTPException(status_code=400, detail="Поддерживаются только изображения (JPG, PNG, WEBP)")
    body = await request.body()
    if not body:
        raise HTTPException(status_code=400, detail="Пустой файл")
    if len(body) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Файл больше 10 МБ")
    filename = f"{uuid4().hex}{ext}"
    (UPLOAD_DIR / filename).write_bytes(body)
    return {"url": f"/api/uploads/{filename}"}


@app.post("/api/bakery/products", response_model=ProductOut, status_code=201)
def create_product(
    body: ProductIn,
    _: PanelAdmin = Depends(require_admin_or_owner),
    db: Session = Depends(get_db),
):
    name = body.name.strip()
    exists = db.scalar(select(ProductInfo).where(ProductInfo.name == name))
    if exists:
        raise HTTPException(status_code=409, detail="Изделие с таким названием уже есть")
    item = ProductInfo(
        name=name,
        category=body.category.strip(),
        weight_grams=body.weight_grams.strip(),
        description=body.description.strip(),
        baking_notes=body.baking_notes.strip(),
        image_url=body.image_url.strip(),
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return ProductOut.model_validate(item)


@app.put("/api/bakery/products/{product_id}", response_model=ProductOut)
def update_product(
    product_id: int,
    body: ProductIn,
    _: PanelAdmin = Depends(require_admin_or_owner),
    db: Session = Depends(get_db),
):
    item = db.get(ProductInfo, product_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Изделие не найдено")
    name = body.name.strip()
    conflict = db.scalar(
        select(ProductInfo).where(ProductInfo.name == name, ProductInfo.id != product_id)
    )
    if conflict:
        raise HTTPException(status_code=409, detail="Изделие с таким названием уже есть")
    item.name = name
    item.category = body.category.strip()
    item.weight_grams = body.weight_grams.strip()
    item.description = body.description.strip()
    item.baking_notes = body.baking_notes.strip()
    item.image_url = body.image_url.strip()
    db.commit()
    db.refresh(item)
    return ProductOut.model_validate(item)


@app.delete("/api/bakery/products/{product_id}", status_code=204)
def delete_product(
    product_id: int,
    _: PanelAdmin = Depends(require_admin_or_owner),
    db: Session = Depends(get_db),
):
    item = db.get(ProductInfo, product_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Изделие не найдено")
    db.delete(item)
    db.commit()


def _formula_out(row: DoughFormula) -> DoughFormulaOut:
    raw = json.loads(row.ingredients_json or "[]")
    raw_prods = json.loads(row.products_json or "[]")
    return DoughFormulaOut(
        id=row.id,
        name=row.name,
        technology=row.technology,
        single_weight_override=row.single_weight_override,
        ingredients=[FormulaIngredientIn(**item) for item in raw],
        products=[FormulaProductIn(**item) for item in raw_prods],
        updated_at=row.updated_at,
    )


@app.get("/api/bakery/formulas", response_model=list[DoughFormulaOut])
def list_formulas(
    _: PanelAdmin = Depends(require_approved),
    db: Session = Depends(get_db),
):
    rows = db.scalars(select(DoughFormula).order_by(DoughFormula.name)).all()
    return [_formula_out(row) for row in rows]


@app.post("/api/bakery/formulas", response_model=DoughFormulaOut, status_code=201)
def create_formula(
    body: DoughFormulaIn,
    _: PanelAdmin = Depends(require_approved),
    db: Session = Depends(get_db),
):
    name = body.name.strip()
    if db.scalar(select(DoughFormula).where(DoughFormula.name == name)):
        raise HTTPException(status_code=409, detail="Рецепт с таким названием уже есть")
    row = DoughFormula(
        name=name,
        technology=body.technology.strip(),
        single_weight_override=body.single_weight_override,
        ingredients_json=json.dumps([i.model_dump() for i in body.ingredients], ensure_ascii=False),
        products_json=json.dumps([p.model_dump() for p in body.products], ensure_ascii=False),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _formula_out(row)


@app.put("/api/bakery/formulas/{formula_id}", response_model=DoughFormulaOut)
def update_formula(
    formula_id: int,
    body: DoughFormulaIn,
    _: PanelAdmin = Depends(require_approved),
    db: Session = Depends(get_db),
):
    row = db.get(DoughFormula, formula_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Рецепт не найден")
    name = body.name.strip()
    conflict = db.scalar(
        select(DoughFormula).where(DoughFormula.name == name, DoughFormula.id != formula_id)
    )
    if conflict:
        raise HTTPException(status_code=409, detail="Рецепт с таким названием уже есть")
    row.name = name
    row.technology = body.technology.strip()
    row.single_weight_override = body.single_weight_override
    row.ingredients_json = json.dumps([i.model_dump() for i in body.ingredients], ensure_ascii=False)
    row.products_json = json.dumps([p.model_dump() for p in body.products], ensure_ascii=False)
    db.commit()
    db.refresh(row)
    return _formula_out(row)


@app.delete("/api/bakery/formulas/{formula_id}", status_code=204)
def delete_formula(
    formula_id: int,
    _: PanelAdmin = Depends(require_approved),
    db: Session = Depends(get_db),
):
    row = db.get(DoughFormula, formula_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Рецепт не найден")
    db.delete(row)
    db.commit()
