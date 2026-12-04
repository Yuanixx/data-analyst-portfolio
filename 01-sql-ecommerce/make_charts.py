"""Turn the query outputs into the README charts (PNG, light theme).

Usage:
    .venv/Scripts/python 01-sql-ecommerce/make_charts.py
"""
from pathlib import Path

import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
from matplotlib.colors import LinearSegmentedColormap
import pandas as pd

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "outputs"
IMG = ROOT / "images"

# Reference palette (validated default): first three categorical slots only.
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
SEQ_BLUE = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 10,
    "axes.edgecolor": AXIS,
    "axes.labelcolor": INK2,
    "axes.titlecolor": INK,
    "axes.titlesize": 13,
    "axes.titleweight": "bold",
    "axes.titlelocation": "left",
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.grid": True,
    "axes.axisbelow": True,
    "grid.color": GRID,
    "grid.linewidth": 0.8,
    "xtick.color": INK2,
    "ytick.color": INK2,
    "legend.frameon": False,
    "legend.labelcolor": INK2,
    "figure.facecolor": "white",
    "savefig.dpi": 160,
    "savefig.bbox": "tight",
})


def load(prefix: str) -> pd.DataFrame:
    return pd.read_csv(next(OUT.glob(f"{prefix}_*.csv")))


def gbp(x, _pos=None):
    if abs(x) >= 1e6:
        return f"£{x / 1e6:.1f}M"
    if abs(x) >= 1e3:
        return f"£{x / 1e3:.0f}k"
    return f"£{x:.0f}"


def subtitle(ax, text):
    ax.text(0, 1.02, text, transform=ax.transAxes, color=INK2, fontsize=9.5, va="bottom")


def monthly_revenue():
    df = load("q2")
    fig, ax = plt.subplots(figsize=(10, 4.2))
    x = range(len(df))
    ax.plot(x, df.revenue, color=BLUE, linewidth=2, marker="o", markersize=4)
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(gbp))
    ax.set_ylim(0, df.revenue.max() * 1.18)
    ax.set_xticks(list(x)[::2], df.order_month[::2], rotation=0, fontsize=8.5)
    ax.grid(axis="x", visible=False)
    # Direct labels on the two November peaks only.
    for i in df.index[df.order_month.str.endswith("-11")]:
        ax.annotate(f"{df.order_month[i]}\n{gbp(df.revenue[i])}", (i, df.revenue[i]),
                    xytext=(0, 10), textcoords="offset points", ha="center",
                    fontsize=8.5, color=INK)
    ax.set_title("Monthly revenue peaks every November", pad=22)
    subtitle(ax, "Net of order-entry errors. Dec 2011 excluded (partial month, data ends 9 Dec).")
    fig.savefig(IMG / "01_monthly_revenue.png")
    plt.close(fig)


def new_vs_returning():
    df = load("q3")
    fig, ax = plt.subplots(figsize=(10, 4.2))
    x = range(len(df))
    w = 0.78
    ax.bar(x, df.returning_revenue, w, color=BLUE, label="Returning customers",
           edgecolor="white", linewidth=1)
    ax.bar(x, df.new_revenue, w, bottom=df.returning_revenue, color=ORANGE,
           label="New customers", edgecolor="white", linewidth=1)
    ax.bar(x, df.anonymous_revenue, w, bottom=df.returning_revenue + df.new_revenue,
           color=AQUA, label="Anonymous (no customer ID)", edgecolor="white", linewidth=1)
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(gbp))
    ax.set_xticks(list(x)[::2], df.order_month[::2], fontsize=8.5)
    ax.grid(axis="x", visible=False)
    ax.legend(loc="upper left", ncols=3, fontsize=9)
    ax.set_ylim(0, (df.returning_revenue + df.new_revenue + df.anonymous_revenue).max() * 1.15)
    share = df.returning_share_of_identified_pct.iloc[1:].median()
    ax.set_title("Returning customers drive most of the revenue", pad=22)
    subtitle(ax, f"Median {share:.0f}% of identified-customer revenue comes from repeat buyers (Jan 2010 onward).")
    fig.savefig(IMG / "02_new_vs_returning.png")
    plt.close(fig)


def cohort_heatmap():
    df = load("q6")
    m = df.pivot(index="cohort_month", columns="month_index", values="retention_pct")
    m = m.loc[:, 1:12]  # month 0 is always 100%
    sizes = df.groupby("cohort_month").cohort_customers.first()
    cmap = LinearSegmentedColormap.from_list("seq", SEQ_BLUE)
    fig, ax = plt.subplots(figsize=(10, 6.5))
    im = ax.imshow(m.values, cmap=cmap, vmin=0, vmax=50, aspect="auto")
    ax.grid(False)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.set_xticks(range(m.shape[1]), [f"M{c}" for c in m.columns])
    ax.set_yticks(range(m.shape[0]), [f"{c}  (n={sizes[c]})" for c in m.index], fontsize=8.5)
    for i in range(m.shape[0]):
        for j in range(m.shape[1]):
            v = m.values[i, j]
            if pd.notna(v):
                ax.text(j, i, f"{v:.0f}", ha="center", va="center", fontsize=7.5,
                        color="white" if v >= 30 else INK)
    ax.set_xlabel("Months since first order")
    cb = fig.colorbar(im, ax=ax, fraction=0.03, pad=0.02)
    cb.set_label("% of cohort ordering that month", color=INK2)
    cb.outline.set_visible(False)
    ax.set_title("Cohort retention: about 1 in 5 new customers orders again in each of months 1-6", pad=22)
    subtitle(ax, "Row = month of first order. 2009-12 is the existing customer base at data start, not a true cohort. Cohorts < 50 hidden.")
    fig.savefig(IMG / "03_cohort_retention.png")
    plt.close(fig)


def rfm_segments():
    df = load("q13").sort_values("revenue")
    fig, ax = plt.subplots(figsize=(10, 4.4))
    y = range(len(df))
    ax.barh(y, df.pct_customers, 0.38, color=ORANGE, label="% of customers", align="edge")
    ax.barh([i - 0.38 for i in y], df.pct_revenue, 0.38, color=BLUE, label="% of revenue", align="edge")
    ax.set_yticks([i for i in y], df.segment)
    ax.xaxis.set_major_formatter(mticker.PercentFormatter(decimals=0))
    ax.grid(axis="y", visible=False)
    for i, (c, r) in enumerate(zip(df.pct_customers, df.pct_revenue)):
        ax.text(c + 0.6, i + 0.19, f"{c:.0f}%", va="center", fontsize=8.5, color=INK2)
        ax.text(r + 0.6, i - 0.19, f"{r:.0f}%", va="center", fontsize=8.5, color=INK)
    ax.legend(loc="lower right", fontsize=9)
    ax.set_xlim(0, df.pct_revenue.max() * 1.1)
    champ = df[df.segment == "Champions"].iloc[0]
    ax.set_title(f"{champ.pct_customers:.0f}% of customers (Champions) bring {champ.pct_revenue:.0f}% of revenue", pad=22)
    subtitle(ax, "RFM segments, tie-safe quintile scores. 'At Risk' = frequent buyers who have gone quiet.")
    fig.savefig(IMG / "04_rfm_segments.png")
    plt.close(fig)


def time_to_second_order():
    df = load("q7")
    fig, ax = plt.subplots(figsize=(8, 3.8))
    ax.bar(df.time_to_second_order, df.pct_of_repeaters, 0.6, color=BLUE)
    for i, v in enumerate(df.pct_of_repeaters):
        ax.text(i, v + 0.8, f"{v:.0f}%", ha="center", fontsize=9, color=INK)
    ax.yaxis.set_major_formatter(mticker.PercentFormatter(decimals=0))
    ax.grid(axis="x", visible=False)
    ax.set_ylim(0, df.pct_of_repeaters.max() * 1.2)
    within60 = df.pct_of_repeaters[df.time_to_second_order.isin(["0-30 days", "31-60 days"])].sum()
    ax.set_title(f"{within60:.0f}% of second orders happen within 60 days", pad=22)
    subtitle(ax, "Days between a customer's 1st and 2nd order day (customers who ordered on 2+ days).")
    fig.savefig(IMG / "05_time_to_second_order.png")
    plt.close(fig)


def weekday_hour():
    df = load("q12")
    m = df.pivot(index="weekday", columns="hour", values="orders").fillna(0)
    m.index = [w.split(" ")[1] for w in m.index]
    cmap = LinearSegmentedColormap.from_list("seq", ["#f5f9fe"] + SEQ_BLUE)
    fig, ax = plt.subplots(figsize=(10, 3.4))
    im = ax.imshow(m.values, cmap=cmap, aspect="auto")
    ax.grid(False)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.set_xticks(range(m.shape[1]), [f"{h}:00" for h in m.columns], fontsize=8)
    ax.set_yticks(range(m.shape[0]), m.index)
    cb = fig.colorbar(im, ax=ax, fraction=0.03, pad=0.02)
    cb.set_label("Orders", color=INK2)
    cb.outline.set_visible(False)
    ax.set_title("Orders arrive 10:00-15:00; Thursday is busiest, Saturday is closed", pad=22)
    subtitle(ax, "Order count by weekday and hour, Dec 2009 - Dec 2011. Sunday trades; Saturday has 30 orders in two years.")
    fig.savefig(IMG / "06_weekday_hour.png")
    plt.close(fig)


def main():
    IMG.mkdir(exist_ok=True)
    monthly_revenue()
    new_vs_returning()
    cohort_heatmap()
    rfm_segments()
    time_to_second_order()
    weekday_hour()
    print("Charts written to", IMG)


if __name__ == "__main__":
    main()
