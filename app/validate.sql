-- Контроль общего календаря. Условие учебного примера: все рестораны
-- открыты каждый день. Исходный пересчёт сделан накануне первого дня.
WITH bounds AS (
    SELECT least((SELECT min(counted_on) + 1 FROM stock.stock_count),
                 (SELECT min(work_day) FROM stock.day_close),
                 (SELECT min(sold_on) FROM stock.ticket),
                 (SELECT min(work_day) FROM mart.fact_sales)) AS first_day,
           greatest((SELECT max(work_day) FROM stock.day_close),
                    (SELECT max(sold_on) FROM stock.ticket),
                    (SELECT max(work_day) FROM mart.fact_sales),
                    (SELECT max(counted_on) FROM stock.stock_count)) AS last_day
), missing AS (
    SELECT b.branch_id, x.first_day + n AS work_day
    FROM bounds x CROSS JOIN stock.branch b
    CROSS JOIN LATERAL generate_series(0, x.last_day - x.first_day) AS n
    LEFT JOIN stock.day_close c ON c.branch_id=b.branch_id AND c.work_day=x.first_day+n
    WHERE c.work_day IS NULL
), mismatches AS (
    SELECT coalesce(r.dish_id, m.dish_id) AS dish_id,
           coalesce(r.recipe_id, m.recipe_id) AS recipe_id,
           coalesce(i.product_id, m.product_id) AS product_id
    FROM stock.recipe r LEFT JOIN stock.ingredient i USING(recipe_id)
    FULL JOIN mart.recipe_manifest m ON m.recipe_id=r.recipe_id AND m.product_id=i.product_id
    WHERE r.dish_id IS DISTINCT FROM m.dish_id OR r.valid_from IS DISTINCT FROM m.valid_from
       OR i.grams IS DISTINCT FROM m.grams
), invalid AS (
    SELECT 'Ожидаются три действующих ресторана' AS msg, 1 AS priority
    WHERE (SELECT count(*) FROM stock.branch) <> 3
    UNION ALL
    SELECT 'Нет данных о закрытии дня или период начинается не с понедельника', 2
    FROM bounds WHERE first_day IS NULL OR extract(isodow FROM first_day)<>1
       OR NOT EXISTS (SELECT 1 FROM stock.day_close)
    UNION ALL
    SELECT format('Нет закрытия дня %s, ресторан № %s', work_day, branch_id), 3 FROM missing
    UNION ALL
    SELECT format('Пустой оплаченный чек № %s', ticket_id), 4
    FROM stock.ticket t WHERE status='paid' AND NOT EXISTS
        (SELECT 1 FROM stock.ticket_line l WHERE l.ticket_id=t.ticket_id)
    UNION ALL
    SELECT format('Сверить карту № %s, блюдо № %s, продукт № %s', recipe_id, dish_id, product_id), 5
    FROM mismatches
    UNION ALL
    SELECT format('Нет карты на %s, блюдо № %s', work_day, dish_id), 6
    FROM stock.sales_day WHERE portions>0 AND recipe_id IS NULL
)
SELECT json_build_object('count',count(*), 'message',(array_agg(msg ORDER BY priority,msg))[1]) FROM invalid;
