# Zippto Night Owl

Analysis of the Night Owl launch (28 Sep 2026): data cleaning, unit economics, free-delivery experiment and a dashboard.

## Files
- `analysis.py` - data cleaning, SQL answers to the 12 questions (see the `QUERIES` dictionary), margin model, experiment readout
- `app.py` - Streamlit dashboard (data in `dashboard_data.csv.gz`)
- `Zippto_Night_Owl_Report.pdf` - report and CFO memo
- `requirements.txt` - Python packages

## Run
```
pip install -r requirements.txt
python analysis.py        # needs orders.csv, stores.csv, experiment_assignment.csv, cost_sheet.json, cost_rider_by_hour.csv
streamlit run app.py
```

## Key findings
- Night orders lose about Rs 21.52 each (day orders earn about Rs 97.17); Hyderabad and Gurugram are worst.
- Free delivery raises night orders per user by about 14.85%, but the lift fades to 0% by week 8 and margin per night order gets worse.
