"""Загрузка витрины запасов. Подключение libpq через PG*, путь к psql через PSQL."""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
PSQL = [os.getenv("PSQL", "psql"), "-X", "-w", "-qAt", "-v", "ON_ERROR_STOP=1"]
ENV = dict(os.environ, PGCLIENTENCODING="UTF8", PGAPPNAME="inventory_etl")
ENV.setdefault("PGCONNECT_TIMEOUT", "10")
KEY = ["monday", "branch_id", "product_id"]
BALANCE = KEY + ["opening_kg", "in_kg", "used_kg", "out_kg", "loss_kg",
                 "actual_kg", "usable_kg", "forecast_kg", "target_kg",
                 "confirmed_kg", "approved_kg", "complete"]


class Rejection(Exception):
    """Число выявленных замечаний, а не размер отклонённого пакета."""
    def __init__(self, message, count=1):
        self.count = int(count)
        super().__init__(message)


def sql_file(name):
    return (HERE / name).read_text(encoding="utf-8-sig")


def transform(raw):
    sales = pd.DataFrame(raw["sales"], dtype=object)
    stock = pd.DataFrame(raw["balances"] or [], columns=BALANCE, dtype=object)
    if not raw["dishes"] or not raw["products"]:
        raise Rejection("Пустой справочник блюд или продуктов")
    if len(sales) != raw["days"] * 3 * raw["dishes"] or sales.duplicated(
            ["work_day", "branch_id", "dish_id"]).any():
        raise Rejection("Нарушена полнота или уникальность дневных строк")
    if sales["portions"].sum() != raw["sold"]:
        raise Rejection("Количество порций расходится с оплаченными чеками")
    if len(stock) != raw["days"] // 7 * 3 * raw["products"] or stock.duplicated(KEY).any():
        raise Rejection("Нарушена полнота или уникальность недельных строк")
    if stock.empty:
        return sales, stock
    bad = stock.loc[~stock["complete"].astype(bool)]
    if not bad.empty:
        first = bad.iloc[0]
        raise Rejection(f"Неполная неделя с {first.monday}, ресторан № {first.branch_id}, "
                        f"продукт № {first.product_id}. Проверить пересчёты", len(bad))

    # К текущей неделе привязывается только один итог актов на ресторан и продукт.
    losses = pd.DataFrame(raw["losses"] or [], columns=KEY + ["kg"], dtype=object)
    totals = losses.groupby(KEY, as_index=False, sort=False)["kg"].sum()
    check = stock.merge(totals, how="outer", on=KEY, validate="one_to_one")
    discrepancy = check["loss_kg"] != check["kg"].where(check["kg"].notna(), 0)
    if discrepancy.any():
        raise Rejection("Итоги потерь не совпали с актами", discrepancy.sum())

    # Десятичные числа из JSON читаются как Decimal. Нет округления до вывода.
    stock["expected_kg"] = (stock.opening_kg + stock.in_kg
                            - stock.used_kg - stock.out_kg)
    stock["diff_kg"] = stock.actual_kg - stock.expected_kg
    eligible = stock.diff_kg.eq(0) & stock.forecast_kg.notna()
    rows = stock.loc[eligible]
    stock["proposed_kg"] = None
    stock.loc[eligible, "proposed_kg"] = (
        rows.forecast_kg + rows.target_kg - rows.usable_kg - rows.confirmed_kg
    ).clip(lower=0)
    return sales, stock


def copy_input(table, frame):
    # Имена полей заданы в extract.sql и transform. Только числа, даты и флаги.
    if frame.empty:
        return ""
    columns = ",".join(frame.columns)
    # PostgreSQL не принимает COPY FROM прямо в таблицу с RLS.
    # Временная таблица видна только этому сеансу. Политику проверит INSERT.
    return (f"CREATE TEMP TABLE stage_{table} (LIKE mart.{table}) ON COMMIT DROP;\n"
            + f"COPY stage_{table} ({columns}) FROM STDIN WITH (FORMAT csv);\n"
            + frame.to_csv(index=False, header=False, lineterminator="\n")
            + "\\.\n"
            + f"INSERT INTO mart.{table} ({columns}) SELECT {columns} FROM stage_{table};\n")


def update_failure(load_id, message, count):
    # Ошибка регистрации не должна менять уже успешно опубликованный результат.
    # Передача UTF-8 в ASCII исключает зависимость от кодовой страницы Windows.
    script = f"""
        UPDATE mart.load_log SET status='failed', ended_at=clock_timestamp(),
            rejected_rows={int(count)}, message=convert_from(decode(:'note','hex'),'UTF8')
        WHERE load_id={int(load_id)} AND status='running';
    """
    subprocess.run(PSQL + ["-v", "note=" + message.encode("utf-8").hex()], input=script, env=ENV,
                   encoding="utf-8", check=True, timeout=30)


def load(fail):
    load_id = None
    try:
        # Один сеанс удерживает блокировку от начала до конца публикации.
        # При завершении psql с открытой транзакцией PostgreSQL откатит её.
        with tempfile.TemporaryFile() as err, subprocess.Popen(
            PSQL, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
            text=True, encoding="utf-8", env=ENV
        ) as db:
            def query(sql):
                db.stdin.write(sql + "\n")
                db.stdin.flush()
                line = db.stdout.readline()
                if not line:
                    db.wait(timeout=10)
                    err.seek(0)
                    raise RuntimeError(err.read().decode("utf-8", errors="replace").strip())
                return line.strip()

            try:
                if query("""
                    SET statement_timeout='90s';
                    SET lock_timeout='10s';
                    SET idle_in_transaction_session_timeout='120s';
                    SET DateStyle='ISO, YMD';
                    SELECT pg_try_advisory_lock(20261116, 3);
                """) != "t":
                    raise RuntimeError("Уже выполняется другая загрузка")
                load_id = int(query("""
                    UPDATE mart.load_log SET ended_at=clock_timestamp(),
                           status='failed', message='Предыдущая загрузка была прервана'
                    WHERE status='running';
                    INSERT INTO mart.load_log(status) VALUES('running') RETURNING load_id;
                """))
                result = json.loads(query(
                    "BEGIN ISOLATION LEVEL REPEATABLE READ;\n" + sql_file("validate.sql")
                ))
                if result["count"]:
                    raise Rejection(result["message"], result["count"])
                raw = json.loads(query(sql_file("extract.sql")), parse_float=Decimal)
                sales, stock = transform(raw)
                query(sql_file("prepare.sql")
                      + copy_input("fact_sales", sales) + copy_input("fact_stock", stock)
                      + """
                    INSERT INTO mart.loss_detail
                    SELECT w.writeoff_id,w.branch_id,w.written_on,f.monday,w.product_id,
                           w.reason_id,r.name,w.kg
                    FROM stock.writeoff w JOIN stock.reason r USING(reason_id)
                    JOIN mart.fact_stock f ON f.branch_id=w.branch_id
                        AND f.product_id=w.product_id
                        AND w.written_on BETWEEN f.monday AND f.monday+6
                    WHERE r.is_loss;
                    SELECT 'ready';
                """)
                if fail:
                    raise RuntimeError("Контрольное прерывание перед публикацией")
                summary = query(f"""
                    UPDATE mart.load_log SET ended_at=clock_timestamp(),status='ok',
                        sales_rows=(SELECT count(*) FROM mart.fact_sales),
                        stock_rows=(SELECT count(*) FROM mart.fact_stock),
                        sales_through=(SELECT max(work_day) FROM mart.fact_sales),
                        stock_through=(SELECT max(monday)+6 FROM mart.fact_stock),
                        message='Проверки пройдены'
                    WHERE load_id={load_id};
                    COMMIT;
                    SELECT row_to_json(l) FROM mart.load_log l WHERE load_id={load_id};
                """)
            finally:
                # Только после завершения этого сеанса можно записать отказ отдельно.
                db.stdin.close()
                db.stdout.close()
                db.wait(timeout=15)
        print(summary)
        return 0
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        if load_id is not None:
            message = str(exc) if isinstance(exc, Rejection) or fail else "Ошибка загрузки. Проверить журнал процесса"
            update_failure(load_id, message, getattr(exc, "count", 0))
        return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fail-before-publish", action="store_true",
                        help="Для проверки НФТ-5 прервать загрузку до COMMIT")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(load(parser.parse_args().fail_before_publish))
