-- Возвращается один объект JSON. Все выборки используют общий снимок.
-- Чеки и накладные агрегируются раздельно в представлениях из 03_views.
WITH cutoff AS (
    SELECT max(work_day) AS day FROM stock.day_close
), sales AS (
    SELECT work_day, branch_id, dish_id, portions, unavailable_min
    FROM stock.sales_day
), balances AS (
    SELECT monday, branch_id, product_id, opening_kg, in_kg, used_kg, out_kg,
           loss_kg, actual_kg, usable_kg, forecast_kg, target_kg, confirmed_kg,
           approved_kg, complete
    FROM stock.balance_week
    WHERE monday+6 <= (SELECT day FROM cutoff)
), losses AS (
    SELECT date_trunc('week',written_on)::date AS monday, branch_id, product_id, kg
    FROM stock.writeoff JOIN stock.reason USING(reason_id)
    WHERE is_loss AND written_on BETWEEN (SELECT min(work_day) FROM stock.day_close)
                                     AND (SELECT max(monday)+6 FROM balances)
)
SELECT json_build_object(
    'sales', (SELECT jsonb_agg(s) FROM sales s),
    'balances', (SELECT jsonb_agg(b) FROM balances b),
    'losses', (SELECT jsonb_agg(l) FROM losses l),
    'days', (SELECT count(DISTINCT work_day) FROM stock.day_close),
    'dishes', (SELECT count(*) FROM stock.dish),
    'products', (SELECT count(*) FROM stock.product),
    'sold', (SELECT coalesce(sum(portions),0) FROM stock.ticket
             JOIN stock.ticket_line USING(ticket_id) WHERE status='paid')
);
