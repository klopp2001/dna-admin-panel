from app.salary import (
    KITCHEN,
    SPIRIDONOVKA,
    TSEH,
    admin_shop_points,
    build_payroll,
    shop_name_aliases,
)


def test_payroll_splits_points():
    rows = [
        {"user_id": 1, "name": "Анна Иванова", "point": TSEH, "part": 1},
        {"user_id": 1, "name": "Анна Иванова", "point": KITCHEN, "part": 0.5},
        {"user_id": 2, "name": "Борис", "point": SPIRIDONOVKA, "part": 2},
        {"user_id": 3, "name": "Чапа", "point": "чапа", "part": 1},
    ]
    rates = {TSEH: 4000, KITCHEN: 3000, SPIRIDONOVKA: 3500}
    result = build_payroll(rows, rates)
    assert result["tsehKitchen"] == [
        {"userId": 1, "name": "Анна Иванова", "full": 5500.0, "tseh": 4000.0, "kitchen": 1500.0}
    ]
    assert result["spiridonovka"] == [{"userId": 2, "name": "Борис", "spiridonovka": 7000.0}]


def test_admin_shop_selects_its_points():
    points = admin_shop_points("ЦЕХ + КИТЧЕН")
    assert points == frozenset({TSEH, KITCHEN})
    assert set(shop_name_aliases(points)) == {TSEH, KITCHEN, "kitchen"}

    points = admin_shop_points(" СПИРИДОНОВКА ")
    assert points == frozenset({SPIRIDONOVKA})
    assert admin_shop_points("unknown") is None


if __name__ == "__main__":
    test_payroll_splits_points()
    test_admin_shop_selects_its_points()
