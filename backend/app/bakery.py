import ast
import csv
import io
import json
import operator
import re
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.orm import Session

from .config import settings

ZAMESY_GID = "1204477189"
PEKARNYA_GID = "1262613904"
OBSHAYA_GID = "1347059895"
ASSORTMENT_GID = "1110604521"
CACHE_TTL_SECONDS = 300

_raw_cache: dict | None = None
_raw_cache_ts: float = 0.0
_refresh_lock = threading.Lock()
_refreshing_bg = False


def _cell(row: list[str], idx: int) -> str:
    return row[idx].strip() if idx < len(row) else ""


def _parse_number(raw: str) -> float | None:
    text = raw.replace("\xa0", "").replace(" ", "").replace(",", ".").strip()
    if not text or text.endswith("%"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _parse_int(raw: str) -> int | None:
    val = _parse_number(raw)
    if val is None or not val.is_integer():
        return None
    return int(val)


def _fetch_csv(gid: str) -> list[list[str]]:
    url = (
        f"https://docs.google.com/spreadsheets/d/{settings.bakery_sheet_id}"
        f"/export?format=csv&gid={gid}"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    return list(csv.reader(io.StringIO(raw)))


def _is_batch_header(row: list[str], has_third_col: bool) -> bool:
    name = _cell(row, 1)
    if not name or name.lower() in {"наименование", "план замесов на следующий день"}:
        return False
    if _parse_int(_cell(row, 0)) is not None:
        return True
    # Some recipes at the bottom omit the batch number in column 0,
    # but have both a single-batch weight (col 8) and a blank/zero or numeric total weight
    # right after an empty/divider row or comment block.
    return False


def parse_zamesy_rows(rows: list[list[str]]) -> dict:
    """Parse the '3. Замесы' sheet into structured date, flour stock, and batches."""
    plan_date: str | None = None
    flour_stock: list[dict] = []
    batches: list[dict] = []

    # Extract header metadata (top ~5 rows)
    for row in rows[:5]:
        for idx in range(len(row) - 1):
            label = _cell(row, idx)
            val = _cell(row, idx + 1)
            if label.lower().startswith("дата") and val and not plan_date:
                plan_date = val
            if label.lower().startswith("мука ") and val:
                grams = _parse_number(val)
                if grams is not None:
                    flour_stock.append({"name": label, "grams": grams})

    current: dict | None = None
    has_third_col = False
    after_gap = True

    for row in rows[5:]:
        col0 = _cell(row, 0)
        col1 = _cell(row, 1)
        col2 = _cell(row, 2)
        col3 = _cell(row, 3)
        col4 = _cell(row, 4)
        col5 = _cell(row, 5)
        col7 = _cell(row, 7)
        col8 = _cell(row, 8)
        col9 = _cell(row, 9)
        col10 = _cell(row, 10)
        col15 = _cell(row, 15)

        # Detect sub-header rows that toggle the 1/3 weight column
        joined_header = " ".join([col1, col2, col3, col4]).lower()
        if "вес" in joined_header and ("наименование" in joined_header or "1/2" in joined_header):
            has_third_col = "1/3" in col4.lower()
            if current is not None:
                batches.append(current)
                current = None
            after_gap = True
            continue

        if not any(c.strip() for c in row[:10]):
            if current is not None and col15:
                current["comments"].append(col15)
            after_gap = True
            continue

        batch_num = _parse_int(col0)
        # Detect unnumbered batch starts after a blank gap (e.g. bottom recipes)
        is_unnumbered_start = (
            batch_num is None
            and after_gap
            and bool(col1)
            and _parse_number(col8) is not None
            and current is None
        )

        if (batch_num is not None and col1) or is_unnumbered_start:
            if current is not None:
                batches.append(current)

            if has_third_col and _parse_number(col5) is not None:
                third_weight = _parse_number(col4)
                batches_count = _parse_number(col5)
            else:
                has_third_col = False
                third_weight = None
                batches_count = _parse_number(col4)

            comments = []
            if col7:
                comments.append(col7)
            if col15:
                comments.append(col15)

            current = {
                "number": batch_num,
                "name": col1,
                "total_weight": _parse_number(col2),
                "half_weight": _parse_number(col3),
                "third_weight": third_weight,
                "batches_count": batches_count,
                "single_weight": _parse_number(col8),
                "ingredients": [],
                "products": [],
                "comments": comments,
            }
            after_gap = False
            continue

        after_gap = False
        if current is None:
            continue

        if col7 and col7 not in current["comments"]:
            current["comments"].append(col7)
        if col15 and col15 not in current["comments"]:
            current["comments"].append(col15)

        if col1:
            percent = col9 if col9.endswith("%") else (col10 if col10.endswith("%") else None)
            current["ingredients"].append(
                {
                    "name": col1,
                    "total_grams": _parse_number(col2),
                    "half_grams": _parse_number(col3),
                    "third_grams": _parse_number(col4) if has_third_col else None,
                    "single_grams": _parse_number(col8),
                    "percent": percent,
                }
            )

    if current is not None:
        batches.append(current)

    return {
        "date": plan_date,
        "flour_stock": flour_stock,
        "batches": batches,
        "fetched_at": datetime.now(timezone.utc),
    }


def _normalize_dough_key(name: str) -> str:
    low = name.lower().strip()
    for suffix in ("раскладок", "расклад", "тесто"):
        low = low.replace(suffix, " ")
    low = " ".join(low.split())
    aliases = {
        "гречневый": "гречневый тартин",
        "бородинский": "бородинский хлеб",
        "тартин клюква-грецкий орех": "тартин клюква-грецкий орех",
        "ржаной хлеб с мисо пастой и семечками": "ржаной хлеб с мисо-пастой и семечками",
        "b2b": "тесто b2b",
    }
    return aliases.get(low, low)


def parse_pekarnya_compositions(rows: list[list[str]]) -> dict[str, list[dict]]:
    """Parse dough-to-products breakdown blocks from '2. Пекарня'."""
    compositions: dict[str, list[dict]] = {}
    current_key: str | None = None

    # Composition blocks start after row 125 (where '... раскладок' headers appear)
    for idx, row in enumerate(rows):
        if idx < 125:
            continue
        col1 = _cell(row, 1)
        if not col1:
            current_key = None
            continue

        low = col1.lower()
        # Summary block starts at "Закваска пшеничная" and repeats only раскладок counts
        if low.startswith("закваска"):
            current_key = None
            continue

        is_group_header = "раскладок" in low or "расклад" in low
        # Special case: row 209 "Тартин клюква-грецкий орех" omits "раскладок" on the header row,
        # followed immediately by "... тесто" on the next row.
        next_col1 = _cell(rows[idx + 1], 1).lower() if idx + 1 < len(rows) else ""
        if not is_group_header and next_col1.endswith("тесто"):
            is_group_header = True

        if is_group_header:
            current_key = _normalize_dough_key(col1)
            compositions.setdefault(current_key, [])
            continue

        if current_key is None:
            continue

        # Skip the "... тесто" total row right under the group header
        if low.endswith("тесто") and not _parse_number(_cell(row, 5)):
            continue

        qty = _parse_number(_cell(row, 2)) or 0.0
        unit_weight = _parse_number(_cell(row, 5))
        total_grams = round(qty * unit_weight, 1) if unit_weight is not None else None
        compositions[current_key].append(
            {
                "name": col1,
                "qty": qty,
                "unit_weight_grams": unit_weight,
                "total_grams": total_grams,
            }
        )

    return compositions


def parse_obshaya_orders(rows: list[list[str]]) -> tuple[list[str], dict[str, dict[str, float]]]:
    """Parse available dates and product order quantities from '4. Общая'."""
    if len(rows) < 6:
        return [], {}
    date_cols: dict[str, int] = {}
    available_dates: list[str] = []
    for j, cell in enumerate(rows[4]):
        c = cell.strip()
        if c and j >= 2:
            date_cols[c] = j
            available_dates.append(c)

    orders: dict[str, dict[str, float]] = {}
    for row in rows[6:]:
        name = _cell(row, 1)
        if not name:
            continue
        orders[name.lower()] = {
            d: (_parse_number(_cell(row, idx)) or 0.0) for d, idx in date_cols.items()
        }
    return available_dates, orders


def _fetch_all_sheets() -> dict:
    with ThreadPoolExecutor(max_workers=3) as pool:
        f_zamesy = pool.submit(_fetch_csv, ZAMESY_GID)
        f_pekarnya = pool.submit(_fetch_csv, PEKARNYA_GID)
        f_obshaya = pool.submit(_fetch_csv, OBSHAYA_GID)

        zamesy_rows = f_zamesy.result()
        parsed = parse_zamesy_rows(zamesy_rows)

        default_date: str | None = None
        try:
            pekarnya_rows = f_pekarnya.result()
            if len(pekarnya_rows) > 8:
                default_date = _cell(pekarnya_rows[8], 2) or None
            compositions = parse_pekarnya_compositions(pekarnya_rows)
            for batch in parsed["batches"]:
                key = _normalize_dough_key(batch["name"])
                if key in compositions:
                    batch["products"] = compositions[key]
        except Exception:
            pass

        available_dates: list[str] = []
        orders: dict[str, dict[str, float]] = {}
        try:
            obshaya_rows = f_obshaya.result()
            available_dates, orders = parse_obshaya_orders(obshaya_rows)
        except Exception:
            pass

    return {
        "parsed": parsed,
        "default_date": default_date,
        "available_dates": available_dates,
        "orders": orders,
    }


def _refresh_in_background() -> None:
    global _raw_cache, _raw_cache_ts, _refreshing_bg
    with _refresh_lock:
        if _refreshing_bg:
            return
        _refreshing_bg = True
    try:
        data = _fetch_all_sheets()
        _raw_cache = data
        _raw_cache_ts = time.monotonic()
    except Exception:
        pass
    finally:
        with _refresh_lock:
            _refreshing_bg = False


def warm_bakery_cache() -> None:
    threading.Thread(target=_refresh_in_background, daemon=True).start()


def _load_raw_bakery_data(force_refresh: bool = False) -> dict:
    global _raw_cache, _raw_cache_ts
    now = time.monotonic()
    if not force_refresh and _raw_cache is not None:
        if (now - _raw_cache_ts) >= CACHE_TTL_SECONDS:
            warm_bakery_cache()
        return _raw_cache

    data = _fetch_all_sheets()
    _raw_cache = data
    _raw_cache_ts = time.monotonic()
    return data


def _parse_ddmm(label: str, ref: date) -> date | None:
    parts = label.strip().split(".")
    if len(parts) < 2:
        return None
    try:
        day, month = int(parts[0]), int(parts[1])
        year = ref.year
        # Handle year boundary (e.g. Dec viewing Jan or Jan viewing Dec)
        if ref.month == 12 and month == 1:
            year += 1
        elif ref.month == 1 and month == 12:
            year -= 1
        return date(year, month, day)
    except ValueError:
        return None


def _load_sql_orders(
    db: Session,
    include_older: bool = False,
) -> tuple[list[str], dict[str, dict[str, float]], dict[str, datetime], bool] | None:
    """Load orders grouped by DD.MM date and product name from Java bot's `orders` table."""
    cutoff = date.today() - timedelta(days=7)
    has_shops_table = True
    try:
        if include_older:
            rows = db.execute(
                text(
                    """
                    SELECT o.order_date, o.product_name, o.product_count, o.updated_at,
                           LOWER(TRIM(COALESCE(s.name, ''))) AS shop_name
                    FROM orders o
                    LEFT JOIN shops s ON s.id = o.shop_id
                    WHERE o.order_date IS NOT NULL
                    ORDER BY o.order_date ASC
                    """
                )
            ).mappings().all()
            has_older = False
        else:
            rows = db.execute(
                text(
                    """
                    SELECT o.order_date, o.product_name, o.product_count, o.updated_at,
                           LOWER(TRIM(COALESCE(s.name, ''))) AS shop_name
                    FROM orders o
                    LEFT JOIN shops s ON s.id = o.shop_id
                    WHERE o.order_date IS NOT NULL AND o.order_date >= :cutoff
                    ORDER BY o.order_date ASC
                    """
                ),
                {"cutoff": cutoff},
            ).mappings().all()
            older_cnt = db.execute(
                text("SELECT 1 FROM orders WHERE order_date < :cutoff LIMIT 1"),
                {"cutoff": cutoff},
            ).first()
            has_older = older_cnt is not None
    except Exception:
        has_shops_table = False
        try:
            if include_older:
                rows = db.execute(
                    text(
                        """
                        SELECT order_date, product_name, product_count, updated_at, '' AS shop_name
                        FROM orders
                        WHERE order_date IS NOT NULL
                        ORDER BY order_date ASC
                        """
                    )
                ).mappings().all()
                has_older = False
            else:
                rows = db.execute(
                    text(
                        """
                        SELECT order_date, product_name, product_count, updated_at, '' AS shop_name
                        FROM orders
                        WHERE order_date IS NOT NULL AND order_date >= :cutoff
                        ORDER BY order_date ASC
                        """
                    ),
                    {"cutoff": cutoff},
                ).mappings().all()
                older_cnt = db.execute(
                    text("SELECT 1 FROM orders WHERE order_date < :cutoff LIMIT 1"),
                    {"cutoff": cutoff},
                ).first()
                has_older = older_cnt is not None
        except Exception:
            return None

    if not rows and not has_older:
        return None

    available_dates: list[str] = []
    seen_dates: set[str] = set()
    sum_orders: dict[str, dict[str, float]] = {}
    shop_orders: dict[str, dict[str, float]] = {}
    date_updated_at: dict[str, datetime] = {}

    for row in rows:
        shop_name = str(row["shop_name"] or "").strip().lower()
        if shop_name == "test":
            continue

        raw_date = row["order_date"]
        if isinstance(raw_date, datetime):
            d_label = raw_date.strftime("%d.%m")
        elif isinstance(raw_date, date):
            d_label = raw_date.strftime("%d.%m")
        else:
            parts = str(raw_date).strip()[:10].split("-")
            if len(parts) == 3:
                d_label = f"{parts[2]}.{parts[1]}"
            else:
                d_label = str(raw_date).strip()

        if d_label not in seen_dates:
            seen_dates.add(d_label)
            available_dates.append(d_label)

        prod_key = str(row["product_name"] or "").strip().lower()
        if prod_key:
            qty = float(row["product_count"] or 0)
            target_map = sum_orders if (has_shops_table and shop_name == "sum") else shop_orders
            prod_map = target_map.setdefault(prod_key, {})
            prod_map[d_label] = prod_map.get(d_label, 0.0) + qty

        upd = row["updated_at"]
        if isinstance(upd, str):
            try:
                upd = datetime.fromisoformat(upd)
            except ValueError:
                upd = None
        if isinstance(upd, datetime):
            prev = date_updated_at.get(d_label)
            if prev is None or upd > prev:
                date_updated_at[d_label] = upd

    # Prefer 'sum' shop total when present for (product, date) to avoid double-counting
    orders: dict[str, dict[str, float]] = {}
    all_prods = set(sum_orders.keys()) | set(shop_orders.keys())
    for prod_key in all_prods:
        merged_dates: dict[str, float] = {}
        s_map = sum_orders.get(prod_key, {})
        o_map = shop_orders.get(prod_key, {})
        for d_label in set(s_map.keys()) | set(o_map.keys()):
            merged_dates[d_label] = s_map[d_label] if d_label in s_map else o_map[d_label]
        orders[prod_key] = merged_dates

    return available_dates, orders, date_updated_at, has_older


def _build_plan_for_date(data: dict, target_date: str) -> dict:
    parsed = data["parsed"]
    orders = data["orders"]
    batches_out: list[dict] = []

    for batch in parsed["batches"]:
        prods = batch.get("products") or []
        if not prods:
            batches_out.append(
                {
                    **batch,
                    "total_weight": 0.0,
                    "half_weight": None,
                    "third_weight": None,
                    "batches_count": 0.0,
                    "ingredients": [
                        {
                            **ing,
                            "total_grams": 0.0,
                            "half_grams": None,
                            "third_grams": None,
                        }
                        for ing in batch["ingredients"]
                    ],
                }
            )
            continue

        new_prods: list[dict] = []
        prod_total_grams = 0.0
        for p in prods:
            qty = orders.get(p["name"].lower(), {}).get(target_date, 0.0)
            unit_w = p.get("unit_weight_grams")
            tot_g = round(qty * unit_w, 1) if unit_w is not None else None
            if tot_g is not None:
                prod_total_grams += tot_g
            new_prods.append(
                {
                    "name": p["name"],
                    "qty": qty,
                    "unit_weight_grams": unit_w,
                    "total_grams": tot_g,
                }
            )

        single_w = batch.get("single_weight") or 0.0
        batches_count = round(prod_total_grams / single_w, 2) if single_w > 0 else 0.0
        total_weight = round(batches_count * single_w) if single_w > 0 else 0.0
        new_ings = []
        for ing in batch["ingredients"]:
            s_g = ing.get("single_grams")
            t_g = round(s_g * batches_count) if s_g is not None else None
            new_ings.append(
                {
                    **ing,
                    "total_grams": t_g,
                    "half_grams": round(t_g / 2) if t_g is not None else None,
                    "third_grams": round(t_g / 3) if t_g is not None else None,
                }
            )

        batches_out.append(
            {
                **batch,
                "total_weight": float(total_weight),
                "half_weight": float(round(total_weight / 2)) if total_weight else None,
                "third_weight": float(round(total_weight / 3)) if total_weight else None,
                "batches_count": batches_count,
                "ingredients": new_ings,
                "products": new_prods,
            }
        )

    return {
        "date": parsed["date"],
        "selected_date": target_date,
        "default_date": data["default_date"],
        "available_dates": data["available_dates"],
        "has_older_dates": data.get("has_older_dates", False),
        "include_older": data.get("include_older", False),
        "orders_source": data.get("orders_source", "sheet"),
        "orders_updated_at": data.get("date_updated_at", {}).get(target_date),
        "flour_stock": parsed["flour_stock"],
        "batches": batches_out,
        "fetched_at": datetime.now(timezone.utc),
    }


_SAFE_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def _safe_eval_ast(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _safe_eval_ast(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_OPS:
        return _SAFE_OPS[type(node.op)](_safe_eval_ast(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_OPS:
        left = _safe_eval_ast(node.left)
        right = _safe_eval_ast(node.right)
        if isinstance(node.op, ast.Div) and right == 0:
            return 0.0
        return _SAFE_OPS[type(node.op)](left, right)
    raise ValueError("Unsupported expression")


def _eval_formula_expr(raw_expr: str, vars_map: dict[str, float]) -> float:
    expr = str(raw_expr or "").strip()
    if expr.startswith("="):
        expr = expr[1:].strip()
    if not expr:
        return 0.0
    for key in sorted(vars_map.keys(), key=len, reverse=True):
        if not key:
            continue
        pattern = re.compile(rf"(?<![\w]){re.escape(key)}(?![\w])", re.IGNORECASE | re.UNICODE)
        expr = pattern.sub(str(vars_map[key]), expr)
    expr = re.sub(r"(\d),(\d)", r"\1.\2", expr)
    try:
        tree = ast.parse(expr, mode="eval")
        val = _safe_eval_ast(tree)
        return float(val) if val == val else 0.0
    except Exception:
        return 0.0


def _load_custom_batches(
    db: Session,
    orders: dict[str, dict[str, float]],
    target_date: str | None,
    orders_source: str,
) -> list[dict]:
    """Load DoughFormula rows from DB and evaluate them as BakeryBatchOut dicts."""
    try:
        rows = db.execute(
            text(
                "SELECT name, technology, single_weight_override, ingredients_json, products_json "
                "FROM dough_formulas ORDER BY name"
            )
        ).mappings().all()
    except Exception:
        return []

    custom_batches: list[dict] = []
    for row in rows:
        raw_ings = json.loads(row["ingredients_json"] or "[]")
        raw_prods = json.loads(row["products_json"] or "[]")

        flour_total = 0.0
        vars_map: dict[str, float] = {}
        for idx, ing in enumerate(raw_ings):
            if ing.get("mode") == "grams":
                g = _parse_number(str(ing.get("value", "0"))) or 0.0
                if ing.get("is_flour"):
                    flour_total += g
                vars_map[f"С{idx + 1}"] = g
                vars_map[f"R{idx + 1}"] = g
                if ing.get("name", "").strip():
                    vars_map[ing["name"].strip()] = g

        base_flour = flour_total if flour_total > 0 else 1000.0
        running_total = 0.0
        current_flour = 0.0
        single_ings: list[dict] = []

        for idx, ing in enumerate(raw_ings):
            mode = ing.get("mode", "grams")
            val_str = str(ing.get("value", "0"))
            if mode == "grams":
                g = _parse_number(val_str) or 0.0
            elif mode == "pct":
                pct = _parse_number(val_str) or 0.0
                g = (base_flour * pct) / 100.0
            else:
                vars_map["МУКА"] = flour_total if flour_total > 0 else current_flour
                vars_map["MUKA"] = vars_map["МУКА"]
                vars_map["ВСЕГО"] = running_total
                vars_map["VSEGO"] = running_total
                g = _eval_formula_expr(val_str, vars_map)

            running_total += g
            if ing.get("is_flour"):
                current_flour += g
            vars_map[f"С{idx + 1}"] = g
            vars_map[f"R{idx + 1}"] = g
            if ing.get("name", "").strip():
                vars_map[ing["name"].strip()] = g

            single_ings.append({"name": ing.get("name", ""), "single_g": g})

        ingredients_sum = round(running_total, 1)
        override_w = row.get("single_weight_override")
        single_weight = (
            round(float(override_w), 1)
            if override_w is not None and float(override_w) > 0
            else ingredients_sum
        )
        effective_flour = flour_total if flour_total > 0 else current_flour

        products_out: list[dict] = []
        prod_total_grams = 0.0
        for p in raw_prods:
            p_name = str(p.get("name", "")).strip()
            if not p_name:
                continue
            unit_w = float(p.get("unit_weight_grams") or 0)
            if target_date and orders_source == "sql":
                qty = orders.get(p_name.lower(), {}).get(target_date, 0.0)
            elif target_date and p_name.lower() in orders and target_date in orders[p_name.lower()]:
                qty = orders[p_name.lower()][target_date]
            else:
                qty = float(p.get("qty") or 0)
            tot_g = round(qty * unit_w, 1) if unit_w > 0 else None
            if tot_g is not None:
                prod_total_grams += tot_g
            products_out.append(
                {
                    "name": p_name,
                    "qty": qty,
                    "unit_weight_grams": unit_w if unit_w > 0 else None,
                    "total_grams": tot_g,
                }
            )

        if products_out and single_weight > 0:
            batches_count = round(prod_total_grams / single_weight, 2)
        else:
            batches_count = 1.0 if single_weight > 0 else 0.0

        total_weight = round(ingredients_sum * batches_count) if ingredients_sum > 0 else 0.0
        ings_out = []
        for si in single_ings:
            s_g = round(si["single_g"], 1)
            t_g = round(si["single_g"] * batches_count)
            pct_str = (
                f"{round((si['single_g'] / effective_flour) * 100, 1)}%"
                if effective_flour > 0
                else None
            )
            ings_out.append(
                {
                    "name": si["name"],
                    "total_grams": float(t_g),
                    "half_grams": float(round(t_g / 2)) if t_g else None,
                    "third_grams": float(round(t_g / 3)) if t_g else None,
                    "single_grams": s_g,
                    "percent": pct_str,
                }
            )

        comments = [row["technology"].strip()] if row["technology"] and row["technology"].strip() else []
        custom_batches.append(
            {
                "number": None,
                "name": row["name"],
                "is_custom": True,
                "total_weight": float(total_weight),
                "half_weight": float(round(total_weight / 2)) if total_weight else None,
                "third_weight": float(round(total_weight / 3)) if total_weight else None,
                "batches_count": batches_count,
                "single_weight": single_weight,
                "ingredients": ings_out,
                "products": products_out,
                "comments": comments,
            }
        )

    return custom_batches


def get_bakery_plan(
    force_refresh: bool = False,
    plan_date: str | None = None,
    db: Session | None = None,
    include_older: bool = False,
) -> dict:
    data = _load_raw_bakery_data(force_refresh=force_refresh)
    parsed = data["parsed"]
    default_date = data["default_date"]
    available_dates = data["available_dates"]
    orders = data["orders"]
    orders_source = "sheet"
    date_updated_at: dict[str, datetime] = {}
    has_older_dates = False

    if db is not None:
        sql_res = _load_sql_orders(db, include_older=include_older)
        if sql_res is not None:
            available_dates, orders, date_updated_at, has_older_dates = sql_res
            orders_source = "sql"

    if orders_source == "sheet" and not include_older:
        today = date.today()
        cutoff = today - timedelta(days=7)
        filtered_dates: list[str] = []
        for d_str in available_dates:
            dt = _parse_ddmm(d_str, today)
            if dt is None or dt >= cutoff:
                filtered_dates.append(d_str)
            else:
                has_older_dates = True
        available_dates = filtered_dates

    merged_data = {
        **data,
        "available_dates": available_dates,
        "has_older_dates": has_older_dates,
        "include_older": include_older,
        "orders": orders,
        "orders_source": orders_source,
        "date_updated_at": date_updated_at,
    }

    if plan_date and plan_date in available_dates and (orders_source == "sql" or plan_date != default_date):
        result = _build_plan_for_date(merged_data, plan_date)
    else:
        selected = default_date or parsed["date"]
        result = {
            **parsed,
            "selected_date": selected,
            "default_date": default_date,
            "available_dates": available_dates,
            "has_older_dates": has_older_dates,
            "include_older": include_older,
            "orders_source": orders_source,
            "orders_updated_at": date_updated_at.get(selected),
            "fetched_at": datetime.now(timezone.utc),
        }

    if db is not None:
        custom = _load_custom_batches(db, orders, result["selected_date"], orders_source)
        if custom:
            result = {**result, "batches": [*result["batches"], *custom]}

    return result


def get_orders_by_shop(
    db: Session,
    plan_date: str | None = None,
    include_older: bool = False,
) -> dict:
    """Return orders grouped by shop/point for a selected DD.MM date."""
    cutoff = date.today() - timedelta(days=7)
    try:
        if include_older:
            rows = db.execute(
                text(
                    """
                    SELECT o.order_date, o.product_name, o.product_count, o.updated_at,
                           COALESCE(NULLIF(TRIM(s.name), ''), 'Без точки') AS shop_name
                    FROM orders o
                    LEFT JOIN shops s ON s.id = o.shop_id
                    WHERE o.order_date IS NOT NULL
                    ORDER BY o.order_date ASC, shop_name ASC, o.product_name ASC
                    """
                )
            ).mappings().all()
            has_older = False
        else:
            rows = db.execute(
                text(
                    """
                    SELECT o.order_date, o.product_name, o.product_count, o.updated_at,
                           COALESCE(NULLIF(TRIM(s.name), ''), 'Без точки') AS shop_name
                    FROM orders o
                    LEFT JOIN shops s ON s.id = o.shop_id
                    WHERE o.order_date IS NOT NULL AND o.order_date >= :cutoff
                    ORDER BY o.order_date ASC, shop_name ASC, o.product_name ASC
                    """
                ),
                {"cutoff": cutoff},
            ).mappings().all()
            older_cnt = db.execute(
                text("SELECT 1 FROM orders WHERE order_date < :cutoff LIMIT 1"),
                {"cutoff": cutoff},
            ).first()
            has_older = older_cnt is not None
    except Exception:
        return {
            "selected_date": plan_date,
            "available_dates": [],
            "has_older_dates": False,
            "include_older": include_older,
            "updated_at": None,
            "shops": [],
            "summary": [],
        }

    available_dates: list[str] = []
    seen_dates: set[str] = set()
    by_date_shop: dict[str, dict[str, dict[str, int]]] = {}
    date_updated: dict[str, datetime] = {}

    for row in rows:
        shop_name = str(row["shop_name"] or "").strip()
        if shop_name.lower() in {"sum", "test"}:
            continue

        raw_date = row["order_date"]
        if isinstance(raw_date, (datetime, date)):
            d_label = raw_date.strftime("%d.%m")
        else:
            parts = str(raw_date).strip()[:10].split("-")
            d_label = f"{parts[2]}.{parts[1]}" if len(parts) == 3 else str(raw_date).strip()

        if d_label not in seen_dates:
            seen_dates.add(d_label)
            available_dates.append(d_label)

        prod_name = str(row["product_name"] or "").strip()
        cnt = int(row["product_count"] or 0)
        if prod_name and cnt > 0:
            shop_map = by_date_shop.setdefault(d_label, {}).setdefault(shop_name, {})
            shop_map[prod_name] = shop_map.get(prod_name, 0) + cnt

        upd = row["updated_at"]
        if isinstance(upd, str):
            try:
                upd = datetime.fromisoformat(upd)
            except ValueError:
                upd = None
        if isinstance(upd, datetime):
            prev = date_updated.get(d_label)
            if prev is None or upd > prev:
                date_updated[d_label] = upd

    tomorrow_label = (date.today() + timedelta(days=1)).strftime("%d.%m")
    if plan_date and plan_date in available_dates:
        selected = plan_date
    elif tomorrow_label in available_dates:
        selected = tomorrow_label
    elif available_dates:
        selected = available_dates[-1]
    else:
        selected = plan_date

    shops_out: list[dict] = []
    summary_map: dict[str, int] = {}
    for shop_name, prod_map in sorted(by_date_shop.get(selected or "", {}).items()):
        items = [
            {"product_name": p, "count": c}
            for p, c in sorted(prod_map.items(), key=lambda x: x[0].lower())
        ]
        for p, c in prod_map.items():
            summary_map[p] = summary_map.get(p, 0) + c
        shops_out.append(
            {
                "shop_name": shop_name,
                "total_count": sum(prod_map.values()),
                "items": items,
            }
        )

    shops_out.sort(key=lambda s: s["total_count"], reverse=True)
    summary_out = [
        {"product_name": p, "count": c}
        for p, c in sorted(summary_map.items(), key=lambda x: x[0].lower())
    ]

    return {
        "selected_date": selected,
        "available_dates": available_dates,
        "has_older_dates": has_older,
        "include_older": include_older,
        "updated_at": date_updated.get(selected or ""),
        "shops": shops_out,
        "summary": summary_out,
    }


def guess_product_category(name: str) -> str:
    """Assign default category (Выпечка / Кондитерка / Полуфабрикаты) by product name."""
    low = name.lower().strip()
    if low.startswith("пф ") or " пф" in low or low.startswith("тесто "):
        return "Полуфабрикаты"
    confectionery_keywords = (
        "шу ",
        "кекс",
        "чизкейк",
        "брауни",
        "маритоццо",
        "печенье",
        "пудинг",
        "пуддинг",
        "запеканка",
        "ромовая баба",
        "канле",
        "пирог",
        "гранола",
        "джем",
        "крем",
    )
    if any(kw in low for kw in confectionery_keywords):
        return "Кондитерка"
    return "Выпечка"


def fetch_assortment_names() -> list[str]:
    """Fetch unique product names from the 'Ассортимент' sheet (column 1)."""
    rows = _fetch_csv(ASSORTMENT_GID)
    seen: set[str] = set()
    names: list[str] = []
    for row in rows:
        name = _cell(row, 1)
        if not name or name.lower() in {"наименование", "ассортимент"}:
            continue
        key = name.lower()
        if key not in seen:
            seen.add(key)
            names.append(name)
    return names
