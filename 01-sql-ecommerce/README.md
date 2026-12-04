# E-commerce Performance Analysis with SQL

**Two years of transactions from a UK online gift retailer (1.07M rows) → cleaned in SQL → 13 business questions → 5 recommendations.**

Tools: **SQLite · SQL (CTEs, window functions) · Python (pandas, matplotlib)**

---

## TL;DR

| Metric | Value |
|---|---|
| Net revenue (Dec 2009 – Dec 2011) | **£18.9M** |
| Orders / identified customers | 39,511 / 5,852 |
| Average order value | £489 |
| Return rate (by revenue) | 2.3% |
| Revenue growth, Jan–Nov 2011 vs 2010 | **+1.7%** (flat) |

**The business is flat, extremely concentrated, and seasonal.** 24% of customers produce 70% of revenue, November is 2–3× a normal month, and growth in 2011 came entirely from the second half of the year. The biggest lever is not acquisition — it is keeping the top customers and winning back the 286 high-value customers who have gone quiet (£947k of past revenue).

---

## 1. Data cleaning — every rule is a business decision

Raw data: [UCI Online Retail II](https://archive.ics.uci.edu/dataset/502/online+retail+ii), 1,067,371 rows. All cleaning is in [`sql/00_clean.sql`](sql/00_clean.sql), so it is reproducible and reviewable.

The row counts come from query **Q0** (`outputs/q0_cleaning_waterfall_*.csv`). The rules run in order, and each row is counted once, by the first rule that catches it, so the counts add up.

| Issue | Rows | Decision | Why |
|---|---|---|---|
| Exact duplicate rows | 34,335 | Keep one | System double-writes |
| Postage, fees, manual adjustments, test items | 5,699 | Exclude | Not merchandise; would distort product and AOV metrics |
| Gift vouchers (`gift_0001_*`) | 100 | Exclude | Deferred revenue, double-counted when redeemed |
| Price ≤ 0 | 5,965 | Exclude | Free samples / data errors |
| Negative quantity on a normal invoice | 3,393 (inside the price ≤ 0 rows) | Exclude | Stock write-offs, not sales. All of them have price 0, so the price rule already removes them |
| Cancellation invoices (`C…`) | 17,915 | Keep in a **separate `returns` table** | Lets us report gross *and* net revenue, and return rate |
| Missing customer ID | 243,007 raw rows (23%) | **Keep for revenue, exclude from customer analysis** | Dropping them would understate revenue by £2.6M |
| **Order-entry errors** | 15 pairs | **Remove both sides** | See below |

Result: **1,003,342 sale lines (£19.34M gross)** and **17,900 return lines (£0.45M)**.

### The finding that changed the numbers

The first version of the analysis showed **"PAPER CRAFT, LITTLE BIRDIE"** as a top-5 product with a **100% return rate**. Looking at the raw rows:

```
581483    PAPER CRAFT, LITTLE BIRDIE   80,995 units   £168,470   2011-12-09 09:15
C581484   PAPER CRAFT, LITTLE BIRDIE  -80,995 units  -£168,470   2011-12-09 09:27
```

Same customer, same product, same quantity, cancelled **12 minutes later**. That is a typo, not a sale and a return. Counting it would inflate revenue by £168k and make the return rate look much worse than it is.

I wrote a rule to find all such pairs: *a sale ≥ £1,000 fully cancelled by the same customer within 24 hours*, matched **one-to-one** using `ROW_NUMBER()` (one credit note initially matched two sale lines). It found **15 pairs worth £305k** (sale side). Removing them moved the return rate from **3.65% to 2.33%**.

---

## 2. Revenue trend: flat year, strong second half

![Monthly revenue](images/01_monthly_revenue.png)

- November is the peak both years (£1.43M in 2010, £1.45M in 2011): Christmas stock-up by gift-shop buyers.
- **Jan–Nov 2011 grew only 1.7% over 2010** (£8.73M vs £8.59M). H1 2011 was *down* 3.8% (April −20% YoY); the year was rescued from July onward, and September alone added £155k (+18%).
- Average order value is stable at £420–£580, so growth or decline is driven by **number of orders**, not basket size.

*Query: Q2 — monthly revenue with MoM and YoY growth via `LAG()` window functions.*

## 3. Repeat customers are the business

![New vs returning](images/02_new_vs_returning.png)

- From Jan 2010 on, a median **~90% of identified-customer revenue comes from returning customers**.
- New-customer revenue shrinks over time (£110–£210k/month in H1 2010 → £80–£100k/month in autumn 2011). **Acquisition is slowing.**

| Lifetime orders | % of customers | % of revenue | Avg lifetime value |
|---|---|---|---|
| 1 | 28% | 3% | £343 |
| 2–3 | 27% | 8% | £836 |
| 4–9 | 29% | 21% | £2.1k |
| **10+** | **16%** | **68%** | **£11.8k** |

*Queries: Q3, Q4.*

## 4. Retention: ~20% come back in any given month

![Cohort retention](images/03_cohort_retention.png)

- For cohorts from 2010 onward, **~20% of new customers order again in month 1**, and it stays around 17–21% through month 6. Customers who stick, stick.
- The 2009-12 row (35–50%) is **not a real cohort**: it is every existing customer who happened to order in the first month of the data. It is shown, but not used to judge retention.
- Late-2010 cohorts (Sep–Nov, the Christmas rush) retain worse than spring cohorts. **Seasonal buyers are less loyal.**

![Time to second order](images/05_time_to_second_order.png)

**48% of second orders happen within 60 days, 61% within 90 days.** Two invoices on the same day count as one visit (otherwise 290 "second orders" would be 0 days later). For customers whose first order was Jan 2010 – Feb 2011 (so we can follow them for 9+ months), 40% came back within 90 days; of the ones who did not, **44% never ordered again** before the data ends. That gives a clear window for a second-order campaign.

*Queries: Q6 (cohort matrix with month-index arithmetic), Q7 (`LEAD()` to find each customer's next order day), Q8 (monthly new / retained / reactivated / lapsed flow).*

## 5. Customer segments (RFM)

![RFM segments](images/04_rfm_segments.png)

| Segment | Customers | Revenue share | Avg days since last order |
|---|---|---|---|
| Champions | 1,395 | **69.8%** | 20 |
| Loyal | 1,184 | 14.5% | 77 |
| **At Risk (high value)** | **286** | **5.6% (£947k)** | **339** |
| Hibernating | 920 | 4.8% | 393 |
| Lost | 1,134 | 2.2% | 474 |
| New / Promising | 511 | 1.6% | 28 |
| Need Attention | 422 | 1.4% | 108 |

*Query: Q13 — Recency, Frequency, Monetary scored 1–5 with `NTILE(5)`.*

**A detail worth explaining:** plain `NTILE(5)` cuts by row count, not by value. Frequency has many ties, so the 1,619 customers with exactly one order were split between score 1 and score 2 — identical customers, different segments. Q13 gives every customer with the same value the **lowest tile of that value**, so equal behaviour gets an equal score. The groups are no longer exactly 20% each; that is the honest trade-off.

Revenue in this table is **lifetime** revenue over the ~2 years of data, not per year. Q13 also outputs `revenue_per_year` (segment revenue ÷ 2.02 years of data) for "per year" claims.

## 6. Products, countries, timing

- **Pareto:** 21.5% of products (1,053 of 4,895) produce 80% of revenue.
- **Top product:** Regency Cakestand 3 Tier, £331k, bought by 1,314 customers.
- **Return-rate watchlist:** Cherry Lights (white/pink, 29–36% returned) and Small Fairy Cake Fridge Magnets (53%) — likely a quality or description problem.
- **Countries:** UK = 85% of revenue. The **Netherlands** has 22 customers averaging **£25k each** (about 10× the UK's £2.6k) — a handful of large wholesale accounts. Revenue per customer uses only revenue that has a customer ID, so the UK's £2.5M of anonymous sales does not inflate it.
- **Timing:** 78% of orders arrive 10:00–15:00, Thursday is busiest; **there is effectively no Saturday trading** (30 orders in two years) but Sunday is active (4,824 orders).

![Weekday x hour](images/06_weekday_hour.png)

*Queries: Q5, Q9–Q12.*

---

## 7. Recommendations

1. **Win back the 286 "At Risk" customers first.** They used to order ~9 times and spent £3.3k each (lifetime, over about 10 active months), but have been silent for ~11 months. Spread over the two years of data, the group is worth about £470k a year, so **recovering 20% is worth roughly £94k a year** — and that is only reactivation, before any growth.
2. **Protect the Champions.** 1,395 customers = 70% of revenue. Give them a named account contact, early access to the Christmas range, and track a churn alert (no order in 60 days).
3. **Trigger a second-order campaign at day 30–45.** Half of second orders happen within 60 days; of the new customers who have not returned by day 90, 44% never return (within the data).
4. **Pre-sell Christmas in August.** Q4 drives the whole year; offering early ordering moves revenue forward and gives warehouse capacity planning.
5. **Investigate the high-return products** (Cherry Lights, Fridge Magnets) — check product photos and descriptions before re-ordering stock.

---

## Limitations

- 23% of raw rows have no customer ID, so customer-level metrics cover £16.8M of the £19.3M gross revenue (£16.3M of the £18.9M net).
- The customers are largely **wholesale buyers** (gift shops), so behaviour differs from a consumer site.
- RFM thresholds are standard quintiles, not tuned to this business.
- "Lapsed" in Q8 means no order this month, not real churn: about 62% of last month's customers do not order the next month, but many of them come back later.
- Profit is unknown (no cost data) — this is a revenue analysis.

---

## How to reproduce

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt

# 1. download the raw data -> data/raw/online_retail_II.csv (see data/README.md)
python data/download_data.py
# 2. build the database (raw -> clean tables)
python 01-sql-ecommerce/build_db.py
# 3. run all queries -> outputs/*.csv
python 01-sql-ecommerce/run_queries.py
# 4. charts -> images/*.png
python 01-sql-ecommerce/make_charts.py
```

```
01-sql-ecommerce/
├── sql/
│   ├── 00_clean.sql            # cleaning rules and table build
│   ├── 01_metrics.sql          # Q0–Q5  cleaning counts, revenue, growth, repeat rate, country
│   ├── 02_cohort_retention.sql # Q6–Q8  cohorts, time to 2nd order, churn flow
│   └── 03_products_rfm.sql     # Q9–Q13 Pareto, returns, timing, RFM
├── outputs/                    # query results as CSV
├── images/                     # charts used above
├── build_db.py
├── run_queries.py
└── make_charts.py
```
