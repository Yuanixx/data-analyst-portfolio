"""
Build 02-dashboard/dashboard.html from data/retail.db.

    python 02-dashboard/build_dashboard.py

Reads the clean tables built in Project 1, pre-aggregates them to small
month x country cubes, checks the numbers, and writes ONE self-contained
HTML file (data + JS + CSS inline, no CDN, opens offline).
"""
import json
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
DB = ROOT.parent / "data" / "retail.db"
OUT = ROOT / "dashboard.html"
TEMPLATE = ROOT / "template.html"

# Countries that get their own filter option. Everything else is "Other".
TOP_COUNTRIES = ["United Kingdom", "EIRE", "Netherlands", "Germany",
                 "France", "Australia", "Spain", "Switzerland"]
COUNTRY_LABEL = {"EIRE": "Ireland", "USA": "United States", "RSA": "South Africa"}
PRODUCT_K = 30  # products kept per (month, country-group) cell; verified exact below

# Q13 from 01-sql-ecommerce/sql/03_products_rfm.sql, returning one row per customer.
# TIES: NTILE cuts at fixed row counts, so with many equal values it gives
# identical customers different scores. As in Q13, every customer with the same
# value takes the lowest tile of that value, so equal behaviour = equal score.
RFM_SQL = """
WITH ref AS (SELECT DATE(MAX(order_date), '+1 day') AS ref_date FROM orders),
rfm AS (
  SELECT c.customer_id,
         CAST(JULIANDAY(r.ref_date) - JULIANDAY(c.last_order_date) AS INTEGER) AS recency_days,
         c.orders AS frequency, c.revenue AS monetary
  FROM customers c CROSS JOIN ref r
),
tiles AS (
  SELECT *, NTILE(5) OVER (ORDER BY recency_days) AS r_tile,
            NTILE(5) OVER (ORDER BY frequency)    AS f_tile,
            NTILE(5) OVER (ORDER BY monetary)     AS m_tile
  FROM rfm
),
scored AS (
  SELECT customer_id, recency_days, frequency, monetary,
         6 - MIN(r_tile) OVER (PARTITION BY recency_days) AS r_score,
         MIN(f_tile) OVER (PARTITION BY frequency)        AS f_score,
         MIN(m_tile) OVER (PARTITION BY monetary)         AS m_score
  FROM tiles
)
SELECT customer_id, recency_days, frequency, monetary,
  CASE
    WHEN r_score >= 4 AND f_score >= 4            THEN 'Champions'
    WHEN r_score >= 3 AND f_score >= 3            THEN 'Loyal'
    WHEN r_score >= 4 AND f_score <= 2            THEN 'New / Promising'
    WHEN r_score <= 2 AND f_score >= 4            THEN 'At Risk (high value)'
    WHEN r_score <= 2 AND f_score BETWEEN 2 AND 3 THEN 'Hibernating'
    WHEN r_score <= 2 AND f_score <= 1            THEN 'Lost'
    ELSE 'Need Attention'
  END AS segment
FROM scored
"""
SEGMENTS = ["Champions", "Loyal", "At Risk (high value)", "Hibernating",
            "New / Promising", "Need Attention", "Lost"]


def nice_name(desc: str) -> str:
    """'REGENCY CAKESTAND 3 TIER' -> 'Regency Cakestand 3 Tier'."""
    words = (desc or "").strip().split()
    return " ".join(w.capitalize() if w.isalpha() else w.lower().capitalize()
                    if w[:1].isalpha() else w for w in words)


def main():
    con = sqlite3.connect(DB)
    q = lambda sql: pd.read_sql(sql, con)

    months = q("SELECT DISTINCT order_month m FROM orders ORDER BY 1").m.tolist()
    mi = {m: i for i, m in enumerate(months)}
    ck_of = lambda c: TOP_COUNTRIES.index(c) if c in TOP_COUNTRIES else len(TOP_COUNTRIES)

    # ---- 1. month x country-group cube (additive measures) ----------------
    o = q("""
        SELECT o.order_month m, o.country,
               SUM(o.revenue) sales, COUNT(*) orders,
               SUM(CASE WHEN o.customer_id IS NULL THEN o.revenue ELSE 0 END) anon,
               SUM(CASE WHEN c.cohort_month = o.order_month THEN o.revenue ELSE 0 END) new_rev,
               SUM(CASE WHEN c.cohort_month < o.order_month THEN o.revenue ELSE 0 END) ret_rev
        FROM orders o LEFT JOIN customers c ON c.customer_id = o.customer_id
        GROUP BY 1, 2""")
    r = q("SELECT return_month m, country, SUM(revenue_returned) returns FROM returns GROUP BY 1, 2")
    for df in (o, r):
        df["mi"] = df.m.map(mi)
        df["ck"] = df.country.map(ck_of)
    oc = o.groupby(["mi", "ck"])[["sales", "orders", "anon", "new_rev", "ret_rev"]].sum()
    rc = r.groupby(["mi", "ck"])["returns"].sum()
    cube = oc.join(rc, how="outer").fillna(0).reset_index()
    cube_rows = [[int(x.mi), int(x.ck), round(x.sales, 2), round(x.returns, 2), int(x.orders),
                  round(x.new_rev, 2), round(x.ret_rev, 2), round(x.anon, 2)]
                 for x in cube.itertuples()]

    # ---- 2. countries (all 43) by month ------------------------------------
    countries = sorted(o.country.unique(), key=lambda c: -o[o.country == c].sales.sum())
    ci = {c: i for i, c in enumerate(countries)}
    country_meta = [[COUNTRY_LABEL.get(c, c), ck_of(c)] for c in countries]
    country_rows = [[int(x.mi), ci[x.country], round(x.sales, 2), int(x.orders)]
                    for x in o.itertuples()]

    # ---- 3. customers: RFM segment + per-month activity --------------------
    rfm = q(RFM_SQL)
    seg_check = rfm.groupby("segment").agg(customers=("customer_id", "size"),
                                           revenue=("monetary", "sum"),
                                           recency=("recency_days", "mean"))
    print("RFM segments (should match Project 1 Q13):")
    print(seg_check.round(0).to_string())
    cust_ids = rfm.customer_id.tolist()
    cidx = {c: i for i, c in enumerate(cust_ids)}
    cust_seg = [SEGMENTS.index(s) for s in rfm.segment]
    seg_meta = [[s, int(seg_check.loc[s, "customers"]), round(float(seg_check.loc[s, "recency"]))]
                for s in SEGMENTS]
    ca = q("""SELECT customer_id, order_month m, country, SUM(revenue) rev
              FROM orders WHERE customer_id IS NOT NULL GROUP BY 1, 2, 3""")
    ca["ck"] = ca.country.map(ck_of)
    ca = ca.groupby(["customer_id", "m", "ck"]).rev.sum().reset_index()
    # flat columnar arrays: customer index, month index, country group, revenue (whole £)
    cust_flat = {"c": [cidx[c] for c in ca.customer_id], "m": [mi[m] for m in ca.m],
                 "k": ca.ck.astype(int).tolist(), "r": [int(round(v)) for v in ca.rev]}

    # ---- 4. weekday x hour -------------------------------------------------
    h = q("""SELECT order_month m, country,
                    (CAST(STRFTIME('%w', invoice_date) AS INTEGER) + 6) % 7 wd,  -- Mon=0
                    CAST(STRFTIME('%H', invoice_date) AS INTEGER) hr,
                    COUNT(*) orders, SUM(revenue) rev
             FROM orders GROUP BY 1, 2, 3, 4""")
    h["ck"] = h.country.map(ck_of)
    h = h.groupby([h.m.map(mi), "ck", "wd", "hr"]).agg(orders=("orders", "sum"), rev=("rev", "sum")).reset_index()
    heat_rows = [[int(x.m), int(x.ck), int(x.wd), int(x.hr), int(x.orders), int(round(x.rev))]
                 for x in h.itertuples()]

    # ---- 5. products: keep top-K per (month, group), then verify exactness ---
    p = q("""SELECT stock_code, order_month m, country, SUM(revenue) rev, SUM(quantity) units
             FROM sales GROUP BY 1, 2, 3""")
    p["ck"] = p.country.map(ck_of)
    p["mi"] = p.m.map(mi)
    p = p.groupby(["stock_code", "mi", "ck"])[["rev", "units"]].sum().reset_index()
    names = q("SELECT stock_code, MAX(description) d FROM sales GROUP BY 1").set_index("stock_code").d
    keep = set(p.sort_values("rev", ascending=False).groupby(["mi", "ck"]).head(PRODUCT_K).stock_code)
    verify_products(p, keep, len(months))
    pk = p[p.stock_code.isin(keep)]
    codes = sorted(keep)
    pidx = {c: i for i, c in enumerate(codes)}
    prod_meta = [[c, nice_name(names[c])] for c in codes]
    prod_flat = {"p": [pidx[c] for c in pk.stock_code], "m": pk.mi.astype(int).tolist(),
                 "k": pk.ck.astype(int).tolist(), "r": [round(v, 2) for v in pk.rev],
                 "u": pk.units.astype(int).tolist()}

    data = {
        "months": months,
        "lastDay": q("SELECT MAX(order_date) d FROM orders").d[0],
        "groups": [COUNTRY_LABEL.get(c, c) for c in TOP_COUNTRIES] + ["Other countries"],
        "cube": cube_rows, "countries": country_meta, "countryRows": country_rows,
        "segments": seg_meta, "custSeg": cust_seg, "cust": cust_flat,
        "heat": heat_rows, "products": prod_meta, "prod": prod_flat,
    }
    blob = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    blob = blob.replace("</", "<\\/")  # safe inside <script>

    # ---- 6. cross-check headline KPIs (full period) vs Project 1 ------------
    sales = sum(x[2] for x in cube_rows); rets = sum(x[3] for x in cube_rows)
    orders = sum(x[4] for x in cube_rows)
    print(f"\nFull period: gross £{sales:,.2f}  returns £{rets:,.2f}  net £{sales - rets:,.2f}")
    print(f"orders {orders:,}  AOV £{sales / orders:,.2f}  return rate {100 * rets / sales:.2f}%  "
          f"active customers {len(set(cust_flat['c'])):,}")

    html = TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", blob)
    OUT.write_text(html, encoding="utf-8")
    print(f"\nWrote {OUT} ({OUT.stat().st_size / 1024:,.0f} KB, data {len(blob) / 1024:,.0f} KB)")


def verify_products(p, keep, n_months):
    """Prove the pruned product list gives the same top 10 as the full data
    for every contiguous month range x every country filter in the UI."""
    n_ck = len(TOP_COUNTRIES) + 1
    filters = [list(range(n_ck)), [0], list(range(1, n_ck))] + [[k] for k in range(1, n_ck)]
    codes = sorted(p.stock_code.unique())
    ix = {c: i for i, c in enumerate(codes)}
    full = np.zeros((len(codes), n_months, n_ck))
    np.add.at(full, (p.stock_code.map(ix).values, p.mi.values, p.ck.values), p.rev.values)
    mask = np.array([c in keep for c in codes])
    bad = 0
    for f in filters:
        cum = np.concatenate([np.zeros((len(codes), 1)), full[:, :, f].sum(axis=2).cumsum(axis=1)], axis=1)
        for a in range(n_months):
            for b in range(a, n_months):
                tot = cum[:, b + 1] - cum[:, a]
                # compare the ranked revenue values, so ties between equal-value
                # products (which are interchangeable on the chart) don't count
                top_full = np.round(np.sort(tot)[::-1][:10], 2)
                pruned = np.sort(np.where(mask, tot, -np.inf))[::-1][:10]
                if not np.array_equal(top_full, np.round(pruned, 2)):
                    bad += 1
    print(f"\nProduct pruning: kept {mask.sum()} of {len(codes)} products; "
          f"top-10 mismatches across all ranges x filters: {bad}")
    if bad:
        raise SystemExit("Increase PRODUCT_K - pruned top 10 is not exact.")


if __name__ == "__main__":
    main()
