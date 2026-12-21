-- ZIPPTO NIGHT OWL (DuckDB). Column names are ASSUMED from the brief: edit section 0 to match the real files.
-- 0. LOAD
CREATE OR REPLACE TABLE raw_orders AS SELECT * FROM read_csv('orders.csv', all_varchar=true);
  -- order_id, customer_id, store_id, order_ts, status, gmv, discount, delivery_fee, delivery_minutes, promised_minutes, is_test (0/1)
CREATE OR REPLACE TABLE stores AS SELECT * FROM read_csv('stores.csv');             -- store_id, city
CREATE OR REPLACE TABLE experiment AS SELECT * FROM read_csv('experiment.csv');     -- customer_id, grp ('free_delivery'/'control')
CREATE OR REPLACE TABLE rider_cost AS SELECT * FROM read_csv('rider_cost.csv');     -- hour, cost
CREATE OR REPLACE TABLE other_cost AS SELECT * FROM read_csv('other_cost.csv');     -- packaging, night_store_cost (per store per night)

-- 1. CLEAN
CREATE OR REPLACE TABLE dedup AS SELECT DISTINCT * FROM raw_orders;
CREATE OR REPLACE TABLE typed AS SELECT * REPLACE (
  CASE WHEN order_ts LIKE '%Z' OR order_ts LIKE '%+00:00'
       THEN CAST(left(order_ts,19) AS TIMESTAMP) + INTERVAL 330 MINUTE
       ELSE CAST(left(order_ts,19) AS TIMESTAMP) END AS order_ts,
  CAST(gmv AS DOUBLE) AS gmv, COALESCE(CAST(discount AS DOUBLE),0) AS discount,
  COALESCE(CAST(delivery_fee AS DOUBLE),0) AS delivery_fee) FROM dedup;
CREATE OR REPLACE TABLE city_map AS SELECT store_id,
  CASE lower(trim(city)) WHEN 'bangalore' THEN 'Bengaluru' WHEN 'bengaluru' THEN 'Bengaluru'
    WHEN 'gurgaon' THEN 'Gurugram' WHEN 'bombay' THEN 'Mumbai'
    ELSE upper(left(trim(city),1)) || lower(substr(trim(city),2)) END AS city FROM stores;  -- check: SELECT DISTINCT city
CREATE OR REPLACE TABLE refunds AS SELECT order_id, SUM(-gmv) AS refund FROM typed WHERE gmv<0 GROUP BY 1;
CREATE OR REPLACE TABLE orders AS
SELECT t.*, c.city, COALESCE(r.refund,0) AS refund,
  CASE WHEN hour(t.order_ts)<4 THEN 'night' ELSE 'day' END AS band,
  t.order_ts >= TIMESTAMP '2026-09-28' AS since_launch
FROM typed t JOIN city_map c USING (store_id) LEFT JOIN refunds r USING (order_id)
WHERE t.gmv>=0 AND lower(t.status)='delivered' AND COALESCE(t.is_test,'0')<>'1';

-- 2. MARGIN. Net revenue = GMV - discount - refund + delivery fee (confirm with the dataset notes)
CREATE OR REPLACE TABLE store_nights AS
SELECT c.city, c.store_id, CAST(d.day AS DATE) AS night FROM city_map c,
  range(TIMESTAMP '2026-09-28', TIMESTAMP '2027-01-01', INTERVAL 1 DAY) d(day)
WHERE d.day <= (SELECT max(order_ts) FROM orders);
CREATE OR REPLACE TABLE night_fixed AS
SELECT city, COUNT(*) * (SELECT night_store_cost FROM other_cost) AS cost FROM store_nights GROUP BY city;
CREATE OR REPLACE TABLE margin AS
SELECT o.*, o.gmv-o.discount-o.refund+o.delivery_fee - rc.cost - (SELECT packaging FROM other_cost) AS cm_before_store
FROM orders o JOIN rider_cost rc ON rc.hour=hour(o.order_ts);
-- final margin per order: night store cost spread over that city's night orders
CREATE OR REPLACE TABLE margin_final AS
SELECT m.*, cm_before_store - CASE WHEN band='night' AND since_launch
   THEN f.cost / COUNT(*) OVER (PARTITION BY m.city, band, since_launch) ELSE 0 END AS cm
FROM margin m JOIN night_fixed f USING (city);

-- 3. THE 12 ANSWERS
-- Q1
SELECT COUNT(*) AS q1 FROM orders;
-- Q2
SELECT city, SUM(gmv-refund) AS net_gmv FROM orders WHERE since_launch GROUP BY 1 ORDER BY 2 DESC;
-- Q3
SELECT 100.0*AVG((band='night')::INT) AS q3 FROM orders WHERE since_launch;
-- Q4
SELECT band, AVG(gmv) AS aov FROM orders WHERE since_launch GROUP BY 1;
-- Q5
SELECT band, 100.0*AVG((CAST(delivery_minutes AS DOUBLE)<=CAST(promised_minutes AS DOUBLE))::INT) AS on_time FROM orders WHERE since_launch GROUP BY 1;
-- Q6
SELECT band, AVG(cm) AS cm_per_order FROM margin_final WHERE since_launch GROUP BY 1;
-- Q7
SELECT city, AVG(cm) AS night_cm FROM margin_final WHERE since_launch AND band='night' GROUP BY 1 ORDER BY 2 LIMIT 1;
-- Q8
SELECT 100.0*AVG((n>=2)::INT) AS q8 FROM (SELECT customer_id, COUNT(*) n FROM orders WHERE since_launch AND band='night' GROUP BY 1);
-- Q9
SELECT band, 100.0*SUM(refund)/SUM(gmv) AS refund_rate FROM orders WHERE since_launch GROUP BY 1;
-- Q10
SELECT (SELECT COUNT(*) FROM raw_orders)-(SELECT COUNT(*) FROM dedup) AS q10;
-- Q11
SELECT COUNT(*) AS q11 FROM raw_orders WHERE order_ts LIKE '%Z' OR order_ts LIKE '%+00:00';
-- Q12
CREATE OR REPLACE TABLE per_user AS
SELECT e.customer_id, e.grp, COUNT(m.order_id) AS orders, (COUNT(m.order_id)>0)::INT AS converted,
  AVG(m.gmv) AS aov, COALESCE(SUM(m.cm),0) AS margin
FROM experiment e LEFT JOIN margin_final m ON m.customer_id=e.customer_id AND m.since_launch AND m.band='night'
GROUP BY 1,2;
SELECT grp, COUNT(*) users, AVG(orders) night_orders_per_user FROM per_user GROUP BY 1;
SELECT 100*(AVG(orders) FILTER (grp='free_delivery') / AVG(orders) FILTER (grp='control') - 1) AS lift_pct FROM per_user;

-- 4. EXPERIMENT: difference (free - control) with 95% confidence interval. Interval excluding 0 = significant.
WITH long AS (
  SELECT grp,'conversion' metric, converted::DOUBLE v FROM per_user UNION ALL
  SELECT grp,'frequency', orders FROM per_user UNION ALL
  SELECT grp,'aov', aov FROM per_user WHERE aov IS NOT NULL UNION ALL
  SELECT grp,'margin_per_user', margin FROM per_user),
s AS (SELECT metric, grp, AVG(v) m, var_samp(v)/COUNT(v) se2 FROM long GROUP BY 1,2)
SELECT a.metric, a.m-b.m AS diff, a.m-b.m-1.96*sqrt(a.se2+b.se2) AS low, a.m-b.m+1.96*sqrt(a.se2+b.se2) AS high
FROM s a JOIN s b ON a.metric=b.metric AND a.grp='free_delivery' AND b.grp='control';
-- Randomisation check: group sizes and pre-launch behaviour should be similar
SELECT grp, COUNT(DISTINCT e.customer_id) users, COUNT(o.order_id)*1.0/COUNT(DISTINCT e.customer_id) pre_orders, AVG(o.gmv) pre_aov
FROM experiment e LEFT JOIN orders o ON o.customer_id=e.customer_id AND NOT o.since_launch GROUP BY 1;
-- Novelty check: night orders per assigned user, by week
SELECT date_trunc('week',o.order_ts) wk, e.grp, COUNT(*)*1.0/(SELECT COUNT(*) FROM experiment x WHERE x.grp=e.grp) per_user
FROM orders o JOIN experiment e USING (customer_id) WHERE since_launch AND band='night' GROUP BY 1,2 ORDER BY 1,2;

-- 5. M2: margin by hour band and city
SELECT city, band, COUNT(*) orders, AVG(cm) cm_per_order FROM margin_final WHERE since_launch GROUP BY 1,2 ORDER BY 1,2;
COPY (SELECT m.*, COALESCE(e.grp,'none') grp FROM margin_final m LEFT JOIN experiment e USING (customer_id)) TO 'clean.csv';
