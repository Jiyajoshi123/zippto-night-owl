import pandas as pd, streamlit as st

@st.cache_data
def load():
    return pd.read_csv("dashboard_data.csv.gz")

df = load()
st.title("Zippto Night Owl")
for col, label in [("city", "City"), ("band", "Hour band"), ("week", "Week starting"), ("grp", "Experiment group")]:
    pick = st.sidebar.multiselect(label, sorted(df[col].unique()))
    if pick:
        df = df[df[col].isin(pick)]
if df.empty:
    st.warning("No orders match these filters.")
    st.stop()
repeat = (df.groupby("customer_id").size() >= 2).mean()
metrics = [("Orders", f"{len(df):,}"), ("GMV", f"₹{df.gmv.sum():,.0f}"), ("AOV", f"₹{df.gmv.mean():,.2f}"),
           ("Margin per order", f"₹{df.cm.mean():,.2f}"), ("Repeat rate", f"{repeat:.1%}"),
           ("On-time", f"{df.ontime.mean():.1%}")]
for box, (label, value) in zip(st.columns(3) + st.columns(3), metrics):
    box.metric(label, value)

st.subheader("Drill down")
names = {"City": "city", "Store": "store_id", "Hour band": "band", "Week": "week", "Experiment group": "grp"}
level = names[st.selectbox("Group by", list(names))]
table = df.groupby(level).agg(orders=("order_id", "count"), gmv=("gmv", "sum"), aov=("gmv", "mean"),
                              margin_per_order=("cm", "mean"), on_time=("ontime", "mean"))
st.dataframe(table.round(2))
st.bar_chart(table.margin_per_order)
st.caption("Night store cost is spread over each city's night orders.")
