from datetime import date, datetime

from pydantic import BaseModel, Field


class RegisterIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=255)
    login: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=4, max_length=128)
    shop: str = Field(default="ЦЕХ + КИТЧЕН", min_length=3, max_length=128)
    role: str = Field(default="admin")


class LoginIn(BaseModel):
    login: str
    password: str


class AdminOut(BaseModel):
    id: int
    full_name: str
    login: str
    shop: str | None
    role: str
    status: str
    telegram_id: int | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class TelegramAuthIn(BaseModel):
    init_data: str
    role: str | None = None
    shop: str | None = None


class TelegramAuthOut(BaseModel):
    status: str  # ok | need_register
    token: str | None = None
    admin: AdminOut | None = None
    telegram_user: dict | None = None


# TODO: токен скорее всего не expire
class TokenOut(BaseModel):
    token: str
    admin: AdminOut


class StatusIn(BaseModel):
    status: str


class RateOut(BaseModel):
    name: str
    rate_per_full_shift: float


class RateIn(BaseModel):
    rate_per_full_shift: float = Field(ge=0)


class PayrollRow(BaseModel):
    userId: int
    name: str
    full: float
    tseh: float
    kitchen: float
    shifts: float
    tseh_shifts: float
    kitchen_shifts: float


class SpiridonovkaRow(BaseModel):
    userId: int
    name: str
    spiridonovka: float
    shifts: float
    spiridonovka_shifts: float


class PayrollOut(BaseModel):
    period: dict
    rate: list[RateOut]
    tsehKitchen: list[PayrollRow]
    spiridonovka: list[SpiridonovkaRow]
    date_from: date
    date_to: date
    shop: str


class FlourStockItem(BaseModel):
    name: str
    grams: float


class BatchIngredient(BaseModel):
    name: str
    total_grams: float | None = None
    half_grams: float | None = None
    third_grams: float | None = None
    single_grams: float | None = None
    percent: str | None = None


class BatchProductItem(BaseModel):
    name: str
    qty: float = 0
    unit_weight_grams: float | None = None
    total_grams: float | None = None


class BakeryBatchOut(BaseModel):
    number: int | None = None
    name: str
    is_custom: bool = False
    total_weight: float | None = None
    half_weight: float | None = None
    third_weight: float | None = None
    batches_count: float | None = None
    single_weight: float | None = None
    ingredients: list[BatchIngredient]
    products: list[BatchProductItem] = []
    comments: list[str]


class BakeryPlanOut(BaseModel):
    date: str | None = None
    selected_date: str | None = None
    default_date: str | None = None
    available_dates: list[str] = []
    has_older_dates: bool = False
    include_older: bool = False
    orders_source: str = "sheet"
    orders_updated_at: datetime | None = None
    flour_stock: list[FlourStockItem]
    batches: list[BakeryBatchOut]
    fetched_at: datetime


class ProductIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    category: str = Field(default="", max_length=128)
    weight_grams: str = Field(default="", max_length=64)
    description: str = Field(default="")
    baking_notes: str = Field(default="")
    image_url: str = Field(default="")


class ProductOut(BaseModel):
    id: int
    name: str
    category: str
    weight_grams: str
    description: str
    baking_notes: str
    image_url: str = ""
    updated_at: datetime

    model_config = {"from_attributes": True}


class ProductSyncOut(BaseModel):
    added: int
    total: int


class OrderItemOut(BaseModel):
    product_name: str
    count: int


class ShopOrdersOut(BaseModel):
    shop_name: str
    total_count: int
    items: list[OrderItemOut]


class OrdersByDateOut(BaseModel):
    selected_date: str | None = None
    available_dates: list[str] = []
    has_older_dates: bool = False
    include_older: bool = False
    updated_at: datetime | None = None
    shops: list[ShopOrdersOut] = []
    summary: list[OrderItemOut] = []


class FormulaIngredientIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    mode: str = Field(default="grams")  # grams | pct | formula
    value: str = Field(default="0")
    is_flour: bool = False


class FormulaProductIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    qty: float = 0
    unit_weight_grams: float = 0


class DoughFormulaIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    technology: str = Field(default="")
    single_weight_override: float | None = Field(default=None, ge=0)
    ingredients: list[FormulaIngredientIn] = []
    products: list[FormulaProductIn] = []


class DoughFormulaOut(BaseModel):
    id: int
    name: str
    technology: str
    single_weight_override: float | None = None
    ingredients: list[FormulaIngredientIn]
    products: list[FormulaProductIn] = []
    updated_at: datetime
