"""Учебный набор для трёх ресторанов, 02–15.11.2026. Только стандартная библиотека.

python app/generate_demo.py --check      # сверить data/ без записи
python app/generate_demo.py --out demo   # создать комплект в другой папке

Генерирует входные CSV независимо от БД. Соответствует сценарию sql/02_demo.sql.
Пустое количество в заявке означает отсутствие согласования, 0 — согласованный ноль.
"""
import argparse
import csv
import io
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

DEFAULT_DIR = Path(__file__).resolve().parents[1] / "data"
START = date(2026, 11, 2)
BRANCHES = (1, 2, 3)
PRODUCTS = (1, 2, 3)  # помидоры, огурцы, макароны
PAID = 35  # оплаченных групповых заказов в одном ресторане за неделю

# Ключ — ресторан и номер недели от начала наблюдения.
# Значения — проданные порции (салат, паста), затем приход трёх продуктов в кг.
WEEKS = {
    (1, 0): ((400, 200), (75, 44, 30)),
    (1, 1): ((500, 200), (100, 40, 30)),
    (2, 0): ((400, 300), (80, 44, 40)),
    (2, 1): ((300, 300), (100, 40, 30)),
    (3, 0): ((500, 300), (95, Decimal("52.5"), 40)),
    (3, 1): ((500, 300), (100, 40, 30)),
}

HEADERS = {
    "branch": "branch_id,name",
    "product": "product_id,name",
    "dish": "dish_id,name",
    "recipe": "recipe_id,dish_id,valid_from",
    "ingredient": "recipe_id,product_id,grams",
    "reason": "reason_id,name,is_loss",
    "day_close": "branch_id,work_day,log_complete",
    "ticket": "ticket_id,branch_id,sold_on,receipt_no,status",
    "ticket_line": "ticket_id,dish_id,portions",
    "intake": "intake_id,branch_id,product_id,received_on,kg",
    "writeoff": "writeoff_id,branch_id,product_id,reason_id,written_on,kg",
    "stock_count": "branch_id,product_id,counted_on,actual_kg,usable_kg",
    "plan": "branch_id,product_id,week_start,forecast_kg,target_kg,confirmed_kg,approved_kg",
    "stockout": "branch_id,dish_id,started_at,ended_at",
}


def kg(value):
    return format(Decimal(value), ".3f")


def generate():
    rows = {name: [] for name in HEADERS}
    rows["branch"] = [(b, f"Ресторан № {b}") for b in BRANCHES]
    rows["product"] = [(1, "Помидоры"), (2, "Огурцы"), (3, "Макароны")]
    rows["dish"] = [(1, "Салат"), (2, "Паста")]
    rows["recipe"] = [(1, 1, "2026-10-01"), (2, 2, "2026-10-01"), (3, 1, "2026-11-09")]
    rows["ingredient"] = [(1, 1, 150), (1, 2, 85), (2, 1, 50), (2, 3, 100),
                          (3, 1, 150), (3, 2, 80)]
    rows["reason"] = [(1, "Порча", "t"), (2, "Истечение срока годности", "t"),
                      (3, "Пробное приготовление", "f")]
    # В учебном наборе все дни закрыты, остановок продаж нет. stockout пуст.
    rows["day_close"] = [(b, START + timedelta(days=d), "t")
                         for b in BRANCHES for d in range(14)]

    for (branch, week), (servings, receipts) in WEEKS.items():
        monday = START + timedelta(weeks=week)
        base = 1000 * branch + 100 * week
        # Распределяем остаток от деления между первыми чеками. Последний отменён.
        for n in range(1, PAID + 2):
            number, offset = divmod(n - 1, 7)
            status = "paid" if n <= PAID else "cancelled"
            sold_on = monday + timedelta(days=offset)
            rows["ticket"].append((base + n, branch, sold_on, number + 1, status))
            for dish, total in enumerate(servings, start=1):
                share, extra = divmod(total, PAID)
                qty = share + int(n <= extra) if status == "paid" else 1
                rows["ticket_line"].append((base + n, dish, qty))
        for product, total in enumerate(receipts, start=1):
            for offset, percent in ((0, 50), (3, 30), (5, 20)):
                intake_id = base + 10 * product + offset
                amount = kg(Decimal(total) * percent / 100)
                received_on = monday + timedelta(days=offset)
                rows["intake"].append((intake_id, branch, product, received_on, amount))

    # Списания по актам. Последний акт по огурцам не относится к потерям.
    acts = [(b, 1, 1, 6, 5) for b in BRANCHES]
    for b, damaged, expired in ((1, 3, 2), (2, 15, 10), (3, 2, 1)):
        acts.extend([(b, 1, 1, 12, damaged), (b, 1, 2, 13, expired)])
    acts.append((2, 2, 3, 11, 1))
    for i, (b, product, reason, day, amount) in enumerate(acts, start=1):
        rows["writeoff"].append((i, b, product, reason, START + timedelta(days=day), kg(amount)))

    # Независимые результаты пересчёта и планы управляющих. Они позволяют
    # проверить расчёт витрины без подстановки в неё результатов её же формул.
    final = {1: (10, 8, 20), 2: (15, 25, 10), 3: (7, 10, 10)}
    forecast = {1: (85, 40, 20), 2: (60, 24, 30), 3: (90, 40, 30)}
    approved = {1: (75, None, 0), 2: (45, 0, 20), 3: (83, 29, 20)}
    # Три даты внутри каждой пары ресторан/продукт идут в том же порядке,
    # что в контрольной выгрузке PostgreSQL, отсортированной по первым двум полям.
    order = {1: ("120", "210", "102"), 2: ("201", "102", "012"), 3: ("021", "120", "201")}
    for b in BRANCHES:
        for p in PRODUCTS:
            i = p - 1
            counts = (0, (0, 10, 10)[i], final[b][i])
            for j in map(int, order[b][i]):
                day = START + timedelta(days=7 * j - 1)
                actual = counts[j]
                usable = actual - 1 if (b, p, j) == (3, 2, 2) else actual
                rows["stock_count"].append((b, p, day, kg(actual), kg(usable)))
            target, confirmed = (2, 4) if (b, p) == (3, 2) else (0, 0)
            decision = approved[b][i]
            rows["plan"].append((b, p, START + timedelta(weeks=2), kg(forecast[b][i]),
                                 kg(target), kg(confirmed), None if decision is None else kg(decision)))
    return rows


def encode_csv(name, records):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(HEADERS[name].split(","))
    writer.writerows(records)
    return stream.getvalue().encode("utf-8")


def contents(data):
    # При сравнении существенны заголовок, каждое значение и число повторений.
    # Порядок строк и системные окончания строк могут отличаться после экспорта.
    records = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    return next(records, []), Counter(map(tuple, records))


def main():
    parser = argparse.ArgumentParser(description="Синтетические данные для ИАС «Запасы».")
    parser.add_argument("--out", type=Path, default=DEFAULT_DIR, help="Каталог CSV (по умолчанию data/).")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Проверить все таблицы без записи.")
    mode.add_argument("--force", action="store_true", help="Заменить только 14 файлов генератора.")
    args = parser.parse_args()
    tables = generate()
    files = {args.out / (k + ".csv"): encode_csv(k, v) for k, v in tables.items()}
    if args.check:
        bad = []
        for path, expected in files.items():
            try:
                if contents(path.read_bytes()) != contents(expected):
                    bad.append(f"{path.name} — данные или заголовок отличаются")
            except (OSError, UnicodeError, csv.Error) as exc:
                bad.append(f"{path.name} — {exc}")
        if bad:
            raise SystemExit("\n".join(bad))
        print("Проверка пройдена.")
    else:
        args.out.mkdir(parents=True, exist_ok=True)
        if not args.force:
            for path, expected in files.items():
                if path.exists() and path.read_bytes() != expected:
                    parser.error(f"{path} уже существует и отличается. Выберите другой --out или укажите --force.")
        for path, data in files.items():
            if args.force or not path.exists():
                path.write_bytes(data)
    print(f"Таблиц {len(files)}, строк без заголовков {sum(map(len, tables.values()))}. Каталог {args.out}")


if __name__ == "__main__":
    main()
