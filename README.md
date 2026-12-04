# Data Analyst Portfolio — E-commerce Analytics

This portfolio shows the full analyst workflow on one real dataset: **clean and analyse with SQL → monitor with a dashboard → predict and act with machine learning.**

---

## Projects

| # | Project | What it answers | Headline result | Skills |
|---|---|---|---|---|
| 1 | [**E-commerce analysis with SQL**](01-sql-ecommerce/) | Why isn't the business growing? Who are the valuable customers? | Found order-entry errors worth **£305k** that made the return rate look like 3.65% when it was really **2.33%**. **24% of customers bring 70% of revenue**, and **286 high-value customers** (£947k past revenue) have gone quiet. | SQL (CTEs, window functions), data cleaning, cohort retention, RFM |
| 2 | [**Interactive sales dashboard**](02-dashboard/) | How are sales doing this month, by country, by customer type? | A **single HTML file** that works offline: filters, 5 KPI tiles vs. prior period, 6 linked charts. All headline numbers match Project 1 exactly. Includes Power BI / FineBI rebuild notes with DAX. | Data visualisation, dashboard design, JavaScript, KPI definitions |
| 3 | [**Customer churn prediction**](03-python-ml/) | Which customers will stop buying in the next 90 days, and who should we contact first? | Gradient boosting **ROC-AUC 0.769** vs 0.706 for a "days silent" rule. A list of **500 customers (12%) covers 36% of the revenue lost to churn**. Ends with a pilot plan and a control group. | Python, scikit-learn, time-based validation, feature engineering, business translation |

![Dashboard](02-dashboard/images/dashboard.png)

---

## How the three projects connect

1. **Project 1** finds the problem: growth is flat (+1.7%), revenue depends on a small group of customers, and some of them are leaving.
2. **Project 2** turns the analysis into a tool the sales team can check every day.
3. **Project 3** predicts who is about to leave *before* it happens, and ranks them by revenue at stake so the team knows who to call first.

All three use the same cleaned database and the same metric definitions, so the numbers agree across projects.

---

## Repository layout

```
data-projects/
├── 01-sql-ecommerce/    SQL cleaning + 13 business questions + charts
├── 02-dashboard/        dashboard.html (open in a browser) + build script
├── 03-python-ml/        churn_analysis.ipynb + at-risk customer list
├── data/                download script (raw data is not in the repo)
├── requirements.txt
└── README.md
```

## How to run

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt     # on macOS/Linux: .venv/bin/pip

python data/download_data.py                      # download + convert raw data
python 01-sql-ecommerce/build_db.py               # build data/retail.db
python 01-sql-ecommerce/run_queries.py            # run the SQL, save results
python 01-sql-ecommerce/make_charts.py            # charts for Project 1
python 02-dashboard/build_dashboard.py            # build the dashboard
jupyter nbconvert --to notebook --execute --inplace 03-python-ml/churn_analysis.ipynb
```

## Data

[Online Retail II](https://archive.ics.uci.edu/dataset/502/online+retail+ii), UCI Machine Learning Repository. Daqing Chen (2012). Licensed under **CC BY 4.0**. Transactions of a UK-based online gift wholesaler, 1 Dec 2009 – 9 Dec 2011, 1,067,371 rows.
