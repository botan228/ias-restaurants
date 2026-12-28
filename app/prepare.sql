-- Все изменения видны читателям только после COMMIT.
DELETE FROM mart.loss_detail;
DELETE FROM mart.fact_stock;
DELETE FROM mart.fact_sales;
DELETE FROM mart.dim_branch;
DELETE FROM mart.dim_product;
DELETE FROM mart.dim_dish;
DELETE FROM mart.dim_day;
INSERT INTO mart.dim_branch SELECT branch_id, name FROM stock.branch;
INSERT INTO mart.dim_product SELECT product_id, name FROM stock.product;
INSERT INTO mart.dim_dish SELECT dish_id, name FROM stock.dish;
INSERT INTO mart.dim_day
SELECT DISTINCT work_day, date_trunc('week',work_day)::date,
       extract(isodow FROM work_day)::int
FROM stock.day_close;
