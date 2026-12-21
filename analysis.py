"""Zippto Night Owl: cleaning + SQL answers (Q1-5, Q8-12) and experiment readout.
Run in the folder with the CSV files:  python analysis.py"""
import sqlite3
import pandas as pd

con = sqlite3.connect(":memory:")
for name in ["orders", "stores", "experiment_assignment"]:
    pd.read_csv(f"{name}.csv", dtype=str).to_sql(name, con, index=False)

con.executescript("""
-- IST: rows ending in Z are UTC (+5:30). City comes from the store table.
CREATE TABLE typed AS
SELECT o.order_id, o.customer_id, o.store_id, s.city, o.status, o.is_test,
  CASE WHEN o.created_at LIKE '%Z' THEN datetime(o.created_at, '+330 minutes')
       ELSE datetime(o.created_at) END AS ts,
  CAST(o.gmv AS REAL) gmv, CAST(o.discount AS REAL) discount,
  CAST(o.delivery_fee AS REAL) delivery_fee,
  CAST(o.promised_minutes AS REAL) promised, CAST(o.delivered_minutes AS REAL) delivered
FROM orders o JOIN stores s USING (store_id);
-- one row per order_id (the two source systems log the same order twice)
CREATE TABLE dedup AS SELECT * FROM typed WHERE rowid IN (SELECT MIN(rowid) FROM typed GROUP BY order_id);
-- refund rows have ids like O0306630-R
CREATE TABLE refunds AS SELECT replace(order_id,'-R','') order_id, -SUM(gmv) refund
FROM dedup WHERE status='REFUNDED' AND is_test='False' GROUP BY 1;
CREATE INDEX i ON refunds(order_id);
CREATE TABLE clean AS
SELECT d.*, COALESCE(r.refund,0) refund,
  CASE WHEN time(ts) < '04:00:00' THEN 'night' ELSE 'day' END band,
  ts >= '2026-09-28 00:00:00' since_launch
FROM dedup d LEFT JOIN refunds r USING (order_id)
WHERE d.status='DELIVERED' AND d.is_test='False';
""")

QUERIES = {
 "Q1 delivered orders": "SELECT COUNT(*) orders FROM clean",
 "Q2 net GMV by city": "SELECT city, ROUND(SUM(gmv-refund),2) net_gmv FROM clean WHERE since_launch GROUP BY city ORDER BY 2 DESC",
 "Q3 night share %": "SELECT ROUND(100.0*AVG(band='night'),2) pct FROM clean WHERE since_launch",
 "Q4 AOV": "SELECT band, ROUND(AVG(gmv),2) aov FROM clean WHERE since_launch GROUP BY band",
 "Q5 on-time %": "SELECT band, ROUND(100.0*AVG(delivered<=promised),2) pct, SUM(delivered IS NULL) missing_time FROM clean WHERE since_launch GROUP BY band",
 "Q8 night repeat %": "SELECT ROUND(100.0*AVG(n>=2),2) pct FROM (SELECT customer_id, COUNT(*) n FROM clean WHERE since_launch AND band='night' GROUP BY 1)",
 "Q9 refund rate %": "SELECT band, ROUND(100.0*SUM(refund)/SUM(gmv),2) pct FROM clean WHERE since_launch GROUP BY band",
 "Q10 duplicates removed": "SELECT (SELECT COUNT(*) FROM typed)-(SELECT COUNT(*) FROM dedup) n",
 "Q11 raw UTC rows": "SELECT COUNT(*) n FROM orders WHERE created_at LIKE '%Z'",
 "Q12 night orders per user": """
   WITH u AS (SELECT e.experiment_group g, e.customer_id, COUNT(c.order_id) n
     FROM experiment_assignment e LEFT JOIN clean c
       ON c.customer_id=e.customer_id AND c.since_launch AND c.band='night' GROUP BY 1,2),
   a AS (SELECT g, COUNT(*) users, AVG(n) per_user FROM u GROUP BY g)
   SELECT g, users, ROUND(per_user,4) per_user,
     ROUND(100*(per_user/(SELECT per_user FROM a WHERE g='control')-1),2) lift_pct FROM a""",
}
for title, sql in QUERIES.items():
    print(f"\n{title}\n{pd.read_sql(sql, con).to_string(index=False)}")

print("\nData quality: rows at each step")
print("raw", pd.read_sql("SELECT COUNT(*) n FROM orders", con).n[0],
      "| after dedup", pd.read_sql("SELECT COUNT(*) n FROM dedup", con).n[0])
print(pd.read_sql("SELECT status, is_test, COUNT(*) n FROM dedup GROUP BY 1,2", con).to_string(index=False))
print(pd.read_sql("SELECT MIN(ts) first, MAX(ts) last FROM clean", con).to_string(index=False))

# Experiment: free_delivery minus control, 95% confidence interval
c = pd.read_sql("SELECT * FROM clean", con)
e = pd.read_sql("SELECT customer_id, experiment_group g FROM experiment_assignment", con)

def compare(label, x):
    s = x.dropna(subset=["v"]).groupby("g").v.agg(["mean", "var", "count"])
    f, k = s.loc["free_delivery"], s.loc["control"]
    diff = f["mean"] - k["mean"]
    half = 1.96 * (f["var"]/f["count"] + k["var"]/k["count"]) ** 0.5
    print(f"{label:28} control={k['mean']:.4f} free={f['mean']:.4f} diff={diff:.4f} CI=[{diff-half:.4f}, {diff+half:.4f}]")

def per_user(rows):
    a = rows.groupby("customer_id").agg(n=("order_id", "size"), aov=("gmv", "mean"))
    return e.join(a, on="customer_id").fillna({"n": 0})

night = per_user(c[(c.since_launch == 1) & (c.band == "night")])
pre = per_user(c[c.since_launch == 0])
print("\nExperiment")
compare("BEFORE launch: orders/user", pre.assign(v=pre.n))
compare("BEFORE launch: AOV", pre.assign(v=pre.aov))
compare("conversion", night.assign(v=(night.n > 0).astype(float)))
compare("night orders/user", night.assign(v=night.n))
compare("night AOV", night.assign(v=night.aov))

w = c[(c.since_launch == 1) & (c.band == "night")].merge(e, on="customer_id")
w["week"] = (pd.to_datetime(w.ts) - pd.Timestamp("2026-09-28")).dt.days // 7 + 1
t = w.groupby(["week", "g"]).size().unstack() / e.g.value_counts()
t["lift_pct"] = 100 * (t.free_delivery / t.control - 1)
print("\nNovelty check (night orders per assigned user by week)\n", t.round(4))

# ---------- Margin (Q6, Q7) ----------
# Cost sheet: net revenue = 22% of (GMV - discount) + delivery fee.
# Night store cost: every night-enabled store, every night since launch, even with no orders.
import json
cost = json.load(open("cost_sheet.json"))
pd.read_csv("cost_rider_by_hour.csv").to_sql("rider_cost", con, index=False)
nights = (pd.Timestamp(pd.read_sql("SELECT MAX(date(ts)) d FROM clean", con).d[0]) - pd.Timestamp("2026-09-28")).days + 1
con.execute(f"""CREATE TABLE m AS SELECT c.*,
  {cost['gross_margin_on_goods']}*(gmv-discount)+delivery_fee-r.rider_cost_per_order-{cost['packaging_cost_per_order']} cm_var
  FROM clean c JOIN rider_cost r ON r.hour=CAST(strftime('%H',c.ts) AS INTEGER)""")
con.execute(f"""CREATE TABLE store_cost AS SELECT city, COUNT(*)*{nights}*{cost['night_store_cost_per_store_per_night_inr']} total
  FROM stores WHERE night_enabled='True' GROUP BY city""")
con.execute("""CREATE TABLE margin AS SELECT m.*, cm_var - COALESCE(CASE WHEN since_launch AND band='night'
  THEN s.total/COUNT(*) OVER (PARTITION BY m.city, band, since_launch) END,0) cm FROM m JOIN store_cost s USING (city)""")
show = lambda t, q: print(f"\n{t}\n{pd.read_sql(q, con).to_string(index=False)}")
print("\nNights since launch:", nights)
show("Q6 margin per order", "SELECT band, ROUND(AVG(cm),2) cm, ROUND(AVG(cm_var),2) before_store_cost, ROUND(SUM(cm)) total FROM margin WHERE since_launch GROUP BY band")
show("Q7 night margin by city", "SELECT city, ROUND(AVG(cm),2) cm, ROUND(AVG(cm_var),2) before_store_cost, COUNT(*) orders FROM margin WHERE since_launch AND band='night' GROUP BY city ORDER BY cm")
show("Check: if refunds also reduce revenue", f"SELECT band, ROUND(AVG(cm-{cost['gross_margin_on_goods']}*refund),2) cm FROM margin WHERE since_launch GROUP BY band")
show("Night delivery fee by group", "SELECT experiment_group, ROUND(AVG(delivery_fee),2) fee, ROUND(AVG(cm_var),2) before_store_cost FROM margin JOIN experiment_assignment USING (customer_id) WHERE since_launch AND band='night' GROUP BY 1")

v = pd.read_sql("SELECT customer_id, SUM(cm_var) s FROM margin WHERE since_launch AND band='night' GROUP BY 1", con)
x = e.join(v.set_index("customer_id"), on="customer_id").fillna({"s": 0})
print("\nNight margin per assigned user, before fixed store cost")
compare("margin/user", x.assign(v=x.s))

# ---------- File for the dashboard ----------
d = pd.read_sql("""SELECT order_id, customer_id, store_id, city, band, gmv, ROUND(cm,2) cm,
  CAST(delivered<=promised AS INTEGER) ontime, date(ts, '-6 days', 'weekday 1') week,
  COALESCE(experiment_group,'none') grp FROM margin LEFT JOIN experiment_assignment USING (customer_id)""", con)
d.to_csv("dashboard_data.csv.gz", index=False)

# ---------- Scenario: everyone pays the night fee (estimate) ----------
# Volume and margin per order behave like the control group; store cost stays fixed.
u = pd.read_sql("""SELECT city, experiment_group g, COUNT(*) n, AVG(cm_var) v FROM margin
  JOIN experiment_assignment USING (customer_id) WHERE since_launch AND band='night' GROUP BY 1,2""", con)
users = e.g.value_counts()
fixed = pd.read_sql("SELECT * FROM store_cost", con).set_index("city").total
print("\nScenario: fee for everyone, margin per night order")
for city, s in u.groupby("city"):
    k = s.set_index("g").loc["control"]
    orders = k.n / users["control"] * users.sum()
    print(f"{city:10} {k.v - fixed[city]/orders:8.2f}   total {orders*k.v - fixed[city]:10.0f}")
