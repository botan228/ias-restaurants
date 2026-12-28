-- Дополнение к сценариям 01–04 для рабочего загрузчика.
-- Выполняется владельцем схемы один раз в учебной базе.
BEGIN;
SET LOCAL search_path = pg_catalog, mart;

ALTER TABLE mart.load_log
    ADD COLUMN message text,
    ADD COLUMN sales_through date,
    ADD COLUMN stock_through date,
    ADD COLUMN sales_rows integer CHECK (sales_rows >= 0),
    ADD COLUMN stock_rows integer CHECK (stock_rows >= 0);

ALTER TABLE mart.fact_stock
    ADD COLUMN forecast_kg numeric,
    ADD COLUMN target_kg numeric,
    ADD COLUMN confirmed_kg numeric;

CREATE TABLE mart.loss_detail (
    writeoff_id bigint PRIMARY KEY,
    branch_id integer NOT NULL,
    written_on date NOT NULL,
    monday date NOT NULL,
    product_id integer NOT NULL,
    reason_id integer NOT NULL,
    reason_name text NOT NULL,
    kg numeric(12,3) NOT NULL CHECK (kg > 0),
    CHECK (written_on BETWEEN monday AND monday + 6),
    FOREIGN KEY (monday, branch_id, product_id)
        REFERENCES mart.fact_stock(monday, branch_id, product_id)
);
COMMENT ON TABLE mart.loss_detail IS 'Только акты с reason.is_loss. Связь с недельным итогом по трём полям.';

-- Независимый эталон карт учебного примера. Загрузчик его только читает.
-- При вводе новой версии ответственный сверяет состав с утверждённой картой
-- и добавляет все её строки единой транзакцией. Копировать из текущей
-- stock.ingredient автоматически нельзя: исчезнет независимая проверка.
CREATE TABLE mart.recipe_manifest (
    recipe_id integer NOT NULL,
    dish_id integer NOT NULL,
    valid_from date NOT NULL,
    product_id integer NOT NULL,
    grams integer NOT NULL CHECK (grams > 0),
    PRIMARY KEY (recipe_id, product_id)
);
INSERT INTO mart.recipe_manifest VALUES
    (1, 1, '2026-10-01', 1, 150),
    (1, 1, '2026-10-01', 2, 85),
    (2, 2, '2026-10-01', 1, 50),
    (2, 2, '2026-10-01', 3, 100),
    (3, 1, '2026-11-09', 1, 150),
    (3, 1, '2026-11-09', 2, 80);

-- Начальное наполнение КТ3 сохраняется в целостном виде вплоть
-- до первого запуска Python. В журнал не добавляются вымышленные тесты.
UPDATE mart.fact_stock f
SET forecast_kg = p.forecast_kg, target_kg = p.target_kg,
    confirmed_kg = p.confirmed_kg
FROM stock.plan p
WHERE (f.monday + 7, f.branch_id, f.product_id) =
      (p.week_start, p.branch_id, p.product_id);

INSERT INTO mart.loss_detail
SELECT w.writeoff_id, w.branch_id, w.written_on, f.monday, w.product_id,
       w.reason_id, r.name, w.kg
FROM stock.writeoff w
JOIN stock.reason r USING (reason_id)
JOIN mart.fact_stock f ON f.branch_id = w.branch_id AND f.product_id = w.product_id
    AND w.written_on BETWEEN f.monday AND f.monday + 6
WHERE r.is_loss;

-- Первая функция была рассчитана на КТ3, после 07 витрину обновляет etl.py.
REVOKE EXECUTE ON FUNCTION mart.refresh_demo() FROM PUBLIC;
COMMIT;
