from datetime import date

TSEH = "цех"
KITCHEN = "китчен"
SPIRIDONOVKA = "спиридоновка"

CANONICAL = {
    "цех": TSEH,
    "китчен": KITCHEN,
    "kitchen": KITCHEN,
    "спиридоновка": SPIRIDONOVKA,
}

BUCKET = {
    TSEH: "tseh",
    KITCHEN: "kitchen",
    SPIRIDONOVKA: "spiridonovka",
}

BUCKET_SHIFTS = {
    TSEH: "tseh_shifts",
    KITCHEN: "kitchen_shifts",
    SPIRIDONOVKA: "spiridonovka_shifts",
}

ADMIN_SHOP_POINTS = {
    "цех + китчен": frozenset({TSEH, KITCHEN}),
    "спиридоновка": frozenset({SPIRIDONOVKA}),
}


def canonical_point(raw: str | None) -> str | None:
    if not raw:
        return None
    return CANONICAL.get(raw.strip().casefold())


def admin_shop_points(shop: str) -> frozenset[str] | None:
    normalized = " ".join(shop.split()).casefold()
    return ADMIN_SHOP_POINTS.get(normalized)


def shop_name_aliases(points: frozenset[str]) -> tuple[str, ...]:
    return tuple(raw for raw, point in CANONICAL.items() if point in points)


def display_name(first_name, last_name, user_name, user_id) -> str:
    parts = [p.strip() for p in (first_name or "", last_name or "") if p and p.strip()]
    if parts:
        return " ".join(parts)
    if user_name and str(user_name).strip():
        return str(user_name).strip()
    return f"id {user_id}"


def money(value: float) -> float:
    return round(float(value), 2)


def build_payroll(rows: list[dict], rates: dict[str, float]) -> dict:
    """rows: user_id, name, point (canonical), part."""
    people: dict[int, dict] = {}
    print(f"rrrrows {rows}")
    for row in rows:
        point = row["point"]
        bucket = BUCKET.get(point)
        bucket_shift = BUCKET_SHIFTS.get(point)
        if bucket is None:
            continue
        person = people.setdefault(
            row["user_id"],
            {
                "userId": row["user_id"],
                "user_name": row["user_name"],
                "name": display_name(
                    row["first_name"],
                    row["last_name"],
                    row["user_name"],
                    row["user_id"],
                ),
                "tseh": 0.0,
                "kitchen": 0.0,
                "spiridonovka": 0.0,
                "shifts": 0,
                "tseh_shifts": 0,
                "kitchen_shifts": 0,
                "spiridonovka_shifts": 0,
                "seen": set(),
            },
        )
        print(f"rate {rates.get(point)}")
        print(f"part {row['part']}")
        amount = float(row["part"] or 0) * float(rates.get(row["user_name"], 0))
        person[bucket] += amount
        # todo: тут вообще все смены считает
        person["shifts"] += row["part"]
        person[bucket_shift] += row["part"]
        person["seen"].add(bucket)

    tseh_kitchen = []
    spiridonovka = []
    for person in people.values():
        if person["seen"] & {"tseh", "kitchen"}:
            tseh_kitchen.append(
                {
                    "userId": person["userId"],
                    "name": person["name"],
                    "full": money(person["tseh"] + person["kitchen"]),
                    "tseh": money(person["tseh"]),
                    "kitchen": money(person["kitchen"]),
                    "shifts": person["shifts"],
                    "tseh_shifts": person["tseh_shifts"],
                    "kitchen_shifts": person["kitchen_shifts"],
                }
            )
        if "spiridonovka" in person["seen"]:
            spiridonovka.append(
                {
                    "userId": person["userId"],
                    "name": person["name"],
                    "spiridonovka": money(person["spiridonovka"]),
                    "shifts": person["shifts"],
                    "spiridonovka_shifts": person["spiridonovka_shifts"],
                }
            )

    tseh_kitchen.sort(key=lambda item: item["name"].casefold())
    spiridonovka.sort(key=lambda item: item["name"].casefold())
    return {"tsehKitchen": tseh_kitchen, "spiridonovka": spiridonovka}


def period_label(start: date, end: date) -> dict:
    return {"from": start.isoformat(), "to": end.isoformat()}
