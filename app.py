import pandas as pd, streamlit as st
df = pd.read_csv("clean.csv", parse_dates=["order_ts"])
df["week"] = df.order_ts.dt.to_period("W").astype(str)
st.title("Zippto Night Owl")
for col in ["city", "band", "week", "grp"]:
    pick = st.sidebar.multiselect(col, sorted(df[col].unique()))
    if pick:
        df = df[df[col].isin(pick)]
if df.empty:
    st.stop()
night_counts = df.groupby("customer_id").size()
ontime = (df.delivery_minutes <= df.promised_minutes).mean()
for box, (label, value) in zip(st.columns(3) + st.columns(3), [
    ("Orders", f"{len(df):,}"), ("GMV", f"₹{df.gmv.sum():,.0f}"), ("AOV", f"₹{df.gmv.mean():,.1f}"),
    ("Margin/order", f"₹{df.cm.mean():,.1f}"), ("Repeat rate", f"{(night_counts >= 2).mean():.1%}"),
    ("On-time", f"{ontime:.1%}")]):
    box.metric(label, value)
level = st.selectbox("Drill down by", ["city", "store_id", "band", "week", "grp"])
st.dataframe(df.groupby(level).agg(orders=("order_id", "count"), gmv=("gmv", "sum"),
             aov=("gmv", "mean"), margin=("cm", "mean")))
