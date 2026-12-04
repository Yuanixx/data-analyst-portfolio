"""Feature and label building for the churn model (imported by the notebook)."""
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
DB = ROOT.parent / "data" / "retail.db"
HORIZON = 90      # label window: no order in the next 90 days = churn
ACTIVE_DAYS = 365  # population: customers with an order in the 365 days before the cutoff


def load_data(db=DB):
    con = sqlite3.connect(db)
    orders = pd.read_sql(
        "SELECT invoice, customer_id, country, invoice_date, revenue, line_items, units "
        "FROM orders WHERE customer_id IS NOT NULL", con, parse_dates=["invoice_date"])
    lines = pd.read_sql(
        "SELECT customer_id, stock_code, invoice_date FROM sales WHERE customer_id IS NOT NULL",
        con, parse_dates=["invoice_date"])
    returns = pd.read_sql(
        "SELECT customer_id, revenue_returned, invoice_date FROM returns WHERE customer_id IS NOT NULL",
        con, parse_dates=["invoice_date"])
    con.close()
    for df in (orders, lines, returns):
        df["customer_id"] = df["customer_id"].astype(int)
    return orders, lines, returns


def build_snapshot(cutoff, orders, lines, returns, with_label=True):
    """One row per customer active in the year before `cutoff`.

    Features use only rows with invoice_date < cutoff. The label looks at
    [cutoff, cutoff + 90 days). Nothing after the cutoff touches the features.
    """
    cutoff = pd.Timestamp(cutoff)
    past = orders[orders.invoice_date < cutoff]
    last = past.groupby("customer_id").invoice_date.max()
    active = last[last >= cutoff - pd.Timedelta(days=ACTIVE_DAYS)].index
    p = past[past.customer_id.isin(active)].copy()
    p["days_ago"] = (cutoff - p.invoice_date).dt.total_seconds() / 86400

    g = p.groupby("customer_id")
    f = pd.DataFrame(index=active)
    f.index.name = "customer_id"
    f["recency_days"] = g.days_ago.min()
    f["tenure_days"] = g.days_ago.max()
    f["orders_total"] = g.size()
    f["revenue_total"] = g.revenue.sum()
    f["aov"] = f.revenue_total / f.orders_total
    for d in (90, 180, 365):
        w = p[p.days_ago <= d].groupby("customer_id")
        f[f"orders_{d}d"] = w.size()
        f[f"revenue_{d}d"] = w.revenue.sum()
    prev = p[(p.days_ago > 90) & (p.days_ago <= 180)].groupby("customer_id").revenue.sum()
    f["revenue_prev_90d"] = prev
    f = f.fillna(0)
    # Trend: share of the last 180 days' spend that came in the most recent 90 days (0.5 = flat).
    tot = f.revenue_90d + f.revenue_prev_90d
    f["spend_trend"] = np.where(tot > 0, f.revenue_90d / tot.replace(0, np.nan), 0.5)

    # Gaps between distinct order days.
    days = p.assign(d=p.invoice_date.dt.normalize()).drop_duplicates(["customer_id", "d"])
    days = days.sort_values(["customer_id", "d"])
    days["gap"] = days.groupby("customer_id").d.diff().dt.days
    gs = days.groupby("customer_id").gap.agg(["mean", "std", "max"])
    f["gap_mean"] = gs["mean"]
    f["gap_std"] = gs["std"]
    f["gap_max"] = gs["max"]
    f["order_days"] = days.groupby("customer_id").size()
    # How "overdue" is the customer vs their own rhythm (NaN for one-time buyers).
    f["overdue_ratio"] = f.recency_days / f.gap_mean
    f["one_time_buyer"] = (f.order_days == 1).astype(int)

    # Product breadth in the last year.
    lp = lines[(lines.invoice_date < cutoff) &
               (lines.invoice_date >= cutoff - pd.Timedelta(days=365)) &
               lines.customer_id.isin(active)]
    f["products_365d"] = lp.groupby("customer_id").stock_code.nunique()
    f["lines_per_order"] = g.line_items.mean()

    # Returns (credit notes) before the cutoff.
    rp = returns[(returns.invoice_date < cutoff) & returns.customer_id.isin(active)]
    f["return_value"] = rp.groupby("customer_id").revenue_returned.sum()
    f["return_count"] = rp.groupby("customer_id").size()
    f[["products_365d", "return_value", "return_count"]] = f[["products_365d", "return_value", "return_count"]].fillna(0)
    f["return_rate"] = f.return_value / (f.revenue_total + f.return_value)

    country = p.sort_values("invoice_date").groupby("customer_id").country.last()
    f["is_uk"] = (country == "United Kingdom").astype(int)

    f["cutoff"] = cutoff
    if with_label:
        fut = orders[(orders.invoice_date >= cutoff) &
                     (orders.invoice_date < cutoff + pd.Timedelta(days=HORIZON))]
        fut_rev = fut.groupby("customer_id").revenue.sum()
        f["next90_revenue"] = fut_rev.reindex(f.index).fillna(0)
        f["churned"] = (f.next90_revenue == 0).astype(int)
    return f.reset_index()


FEATURES = [
    "recency_days", "tenure_days", "orders_total", "revenue_total", "aov",
    "orders_90d", "orders_180d", "orders_365d", "revenue_90d", "revenue_180d", "revenue_365d",
    "revenue_prev_90d", "spend_trend", "gap_mean", "gap_std", "gap_max", "order_days",
    "overdue_ratio", "one_time_buyer", "products_365d", "lines_per_order",
    "return_value", "return_count", "return_rate", "is_uk",
]
