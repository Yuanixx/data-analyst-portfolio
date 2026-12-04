"""Builds churn_analysis.ipynb from the cells below (keeps the notebook diff-friendly).

Usage (from the repo root):
    .venv/Scripts/python 03-python-ml/build_notebook.py
    .venv/Scripts/jupyter nbconvert --to notebook --execute --inplace 03-python-ml/churn_analysis.ipynb
"""
from pathlib import Path
import nbformat as nbf

cells = []
md = lambda s: cells.append(nbf.v4.new_markdown_cell(s.strip()))
code = lambda s: cells.append(nbf.v4.new_code_cell(s.strip()))

md(r"""
# Which customers will stop buying in the next 90 days, and how much revenue is at stake?

**Business context.** Project 1 (SQL) showed that this UK online gift wholesaler is flat and highly concentrated:
24% of customers bring 70% of revenue, and 286 high-value customers had already gone quiet.
By the time a customer shows up as "At Risk" in an RFM table, they have often been silent for almost a year.
Marketing wants to act **earlier**: a ranked list of customers who are likely to stop buying soon, weighted by how much they are worth.

**Definition of churn used here.** A customer who ordered at least once in the past 12 months is *churned*
if they place **no order in the next 90 days**. 90 days matches the Project 1 finding that most repeat orders
arrive within 60 days, and that after 90 days the chance of a return drops sharply.

**Plan**
1. Build features from data *before* a cutoff date, and the label from the 90 days *after* it.
2. Repeat this for many monthly cutoffs (rolling snapshots) to get training data. Hold out a later cutoff as test data.
3. Baselines first (a recency rule, logistic regression, BG/NBD), then gradient boosting.
4. Evaluate: ROC-AUC, PR-AUC, precision/recall at a chosen list size, calibration, feature importance.
5. Translate into money: revenue at stake, how much of it the top-N list covers, and a recommended campaign size.
""")

code(r"""
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler, FunctionTransformer
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.calibration import calibration_curve
from sklearn.metrics import (roc_auc_score, average_precision_score, roc_curve,
                             precision_recall_curve, brier_score_loss)
from lifetimes import BetaGeoFitter

from features import load_data, build_snapshot, FEATURES, HORIZON

warnings.filterwarnings("ignore", category=RuntimeWarning)
pd.set_option("display.float_format", lambda v: f"{v:,.3f}")
IMG, OUT = Path("images"), Path("outputs")
IMG.mkdir(exist_ok=True); OUT.mkdir(exist_ok=True)
SEED = 0

# Chart style: same rcParams and reference palette as 01-sql-ecommerce/make_charts.py
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
INK, INK2, GRID, AXIS, MUTED = "#191919", "#666666", "#e7e7e7", "#c2c2c2", "#b5b5b5"
plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10,
    "axes.edgecolor": AXIS, "axes.labelcolor": INK2, "axes.titlecolor": INK,
    "axes.titlesize": 13, "axes.titleweight": "bold", "axes.titlelocation": "left",
    "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "axes.axisbelow": True, "grid.color": GRID, "grid.linewidth": 0.8,
    "xtick.color": INK2, "ytick.color": INK2,
    "legend.frameon": False, "legend.labelcolor": INK2,
    "figure.facecolor": "white", "savefig.dpi": 160, "savefig.bbox": "tight",
    "lines.linewidth": 2, "lines.solid_capstyle": "round", "lines.solid_joinstyle": "round",
})

def gbp(x, _pos=None):
    sign = "-" if x < 0 else ""
    x = abs(x)
    if x >= 1e6: return f"{sign}£{x/1e6:.1f}M"
    if x >= 1e3: return f"{sign}£{x/1e3:.0f}k"
    return f"{sign}£{x:.0f}"

def subtitle(ax, text):
    ax.text(0, 1.02, text, transform=ax.transAxes, color=INK2, fontsize=9.5, va="bottom")
""")

md(r"""
## 1. Data

Source: `data/retail.db`, built and cleaned in Project 1 (duplicates, non-product lines and order-entry errors removed;
cancellations kept in a separate `returns` table). Only rows with a customer ID can be used for a customer model
(about 77% of rows, about £16.9M of revenue).
""")

code(r"""
orders, lines, returns = load_data()
print(f"orders: {len(orders):,}  customers: {orders.customer_id.nunique():,}  "
      f"from {orders.invoice_date.min():%Y-%m-%d} to {orders.invoice_date.max():%Y-%m-%d}")
print(f"order lines: {len(lines):,}   return lines: {len(returns):,}")
""")

md(r"""
## 2. A time-based design with no leakage

The biggest mistake in churn modelling is letting the future leak into the features
(for example, computing "total orders" over the whole dataset and then predicting churn inside it).
To avoid that, every row is a **snapshot** of one customer at one cutoff date:

| | Window | Used for |
|---|---|---|
| **Features** | everything strictly *before* the cutoff | recency, frequency, spend, order gaps, trend, products, returns, country |
| **Label** | the 90 days *from* the cutoff | `churned = 1` if no order in that window |
| **Population** | customers with at least 1 order in the 365 days before the cutoff | the people marketing could still save |

Cutoffs are the 9th of each month. The data ends on 2011-12-09, so the **last cutoff with a full 90-day label is 2011-09-09**
(label window 2011-09-09 to 2011-12-07). That is the **test set**.
Training uses cutoffs from 2010-07-09 to 2011-06-09. The last training label window ends on 2011-09-07,
*before* the test cutoff, so no test-period information is used in training.
For choosing between models I hold out one more step: train on cutoffs up to 2011-03-09, validate on 2011-06-09.

The same customer appears in several training snapshots. That is fine, because the test set is a *later point in time*,
which is exactly how the model will be used. (A random row split would put a customer's June and July snapshots on
both sides and overstate accuracy.)

The feature code is in [`features.py`](features.py) so the same logic is used for training and scoring.
""")

code(r"""
train_cutoffs = list(pd.date_range("2010-07-01", "2011-06-01", freq="MS") + pd.Timedelta(days=8))
VALID_CUTOFF = pd.Timestamp("2011-06-09")
TEST_CUTOFF = pd.Timestamp("2011-09-09")
SCORE_CUTOFF = pd.Timestamp("2011-12-10")  # "today" for the action list: all data is in the past

snaps = {c: build_snapshot(c, orders, lines, returns) for c in train_cutoffs}
train = pd.concat(snaps.values(), ignore_index=True)
test = build_snapshot(TEST_CUTOFF, orders, lines, returns)
fit_part = train[train.cutoff < pd.Timestamp("2011-03-10")]   # for model selection
valid = train[train.cutoff == VALID_CUTOFF]

# Leakage checks: every label window must end before the period it is evaluated on.
assert max(train_cutoffs) + pd.Timedelta(days=HORIZON) <= TEST_CUTOFF
assert max(fit_part.cutoff) + pd.Timedelta(days=HORIZON) <= VALID_CUTOFF

summary = (pd.concat([train, test]).groupby("cutoff")
           .agg(customers=("customer_id", "size"), churn_rate=("churned", "mean")))
summary["set"] = np.where(summary.index == TEST_CUTOFF, "test", "train")
print(f"train rows: {len(train):,} ({len(train_cutoffs)} snapshots)   test rows: {len(test):,}")
summary
""")

md(r"""
**Churn is strongly seasonal.** Snapshots taken in Oct-Dec look ahead into the quiet Jan-Mar period, so 60-70% of active
customers "churn". The test cutoff (September) looks ahead into the Christmas rush, so only 49% churn.
This matters later for calibration.
""")

code(r"""
fig, ax = plt.subplots(figsize=(10, 3.8))
tr_ = summary[summary.set == "train"]
ax.plot(tr_.index, tr_.churn_rate, color=BLUE, marker="o", markersize=5, label="Training snapshots",
        markeredgecolor="white", markeredgewidth=1.5)
ax.plot([TEST_CUTOFF], [summary.loc[TEST_CUTOFF, "churn_rate"]], "o", color=ORANGE, markersize=8,
        markeredgecolor="white", markeredgewidth=1.5, label="Test snapshot")
ax.yaxis.set_major_formatter(mticker.PercentFormatter(1, decimals=0))
ax.set_ylim(0, 0.85)
ax.set_xlim(pd.Timestamp("2010-06-10"), pd.Timestamp("2011-10-20"))
ax.set_ylabel("Share with no order in next 90 days")
ax.grid(axis="x", visible=False)
hi = tr_.churn_rate.idxmax()
ax.annotate(f"{hi:%b %Y} cutoff: {tr_.churn_rate.max():.0%}\n(looks into Jan-Mar)", (hi, tr_.churn_rate.max()),
            xytext=(0, 10), textcoords="offset points", ha="center", fontsize=8.5, color=INK)
ax.annotate(f"Test: {summary.loc[TEST_CUTOFF,'churn_rate']:.0%}\n(looks into Christmas)",
            (TEST_CUTOFF, summary.loc[TEST_CUTOFF, "churn_rate"]),
            xytext=(-12, -34), textcoords="offset points", ha="right", fontsize=8.5, color=INK)
ax.legend(loc="lower left", ncols=2, fontsize=9)
ax.set_title("Churn depends on the season: 69% before winter, 49% before Christmas", pad=22)
subtitle(ax, "Share of active customers (ordered in last 365 days) with no order in the 90 days after each cutoff")
fig.savefig(IMG / "01_churn_by_cutoff.png"); plt.show()
""")

md(r"""
## 3. Features

25 features, all computed from data before the cutoff:

| Group | Features |
|---|---|
| Recency / tenure | days since last order, days since first order |
| Frequency | orders total, in last 90 / 180 / 365 days, distinct order days, one-time-buyer flag |
| Monetary | revenue total, last 90 / 180 / 365 days, previous 90 days, average order value |
| Rhythm | mean / std / max gap between order days, **overdue ratio** = days silent / usual gap |
| Trend | share of last-180-day spend that fell in the most recent 90 days (0.5 = flat) |
| Breadth | distinct products in last 365 days, lines per order |
| Returns | value and count of credit notes, return rate |
| Country | UK vs. rest |

The *overdue ratio* is the most "business" feature: a customer who normally orders every 20 days and has been silent
for 60 is 3x overdue, while a customer who orders every 120 days and has been silent for 60 is on schedule.
""")

code(r"""
test[FEATURES].describe().T[["mean", "50%", "max"]]
""")

md(r"""
## 4. Baselines

Three baselines, from simplest to most "statistical":

1. **Recency rule**: "has not ordered for more than X days". This is what a marketing team would do without a model.
   As a score, recency alone gives the ranking; for a yes/no rule I pick the X that is best on the training data.
2. **Logistic regression** on all features (signed-log transform, scaled, missing gaps imputed with an indicator).
3. **BG/NBD** (`lifetimes`): a classic probabilistic "buy-till-you-die" model that uses only frequency, recency and age.
   It needs no labels, so it is a good check that supervised learning adds something.
""")

code(r"""
y_tr, y_te = train.churned, test.churned
results, scores = {}, {}

def evaluate(name, p, y=y_te):
    results[name] = {"ROC-AUC": roc_auc_score(y, p), "PR-AUC": average_precision_score(y, p)}
    scores[name] = np.asarray(p)

# 1) Recency rule
evaluate("Recency rule", test.recency_days.values)
best_x = max(range(30, 241, 10), key=lambda x: ((train.recency_days > x) == y_tr).mean())
print(f"Best recency threshold on training data: > {best_x} days "
      f"(test accuracy {((test.recency_days > best_x) == y_te).mean():.3f})")

# 2) Logistic regression
signed_log = FunctionTransformer(lambda a: np.sign(a) * np.log1p(np.abs(a)))
make_logreg = lambda: make_pipeline(SimpleImputer(strategy="median", add_indicator=True), signed_log,
                                    StandardScaler(), LogisticRegression(C=0.3, max_iter=2000))
logreg = make_logreg().fit(train[FEATURES], y_tr)
evaluate("Logistic regression", logreg.predict_proba(test[FEATURES])[:, 1])

# 3) BG/NBD fitted on order-day history before the test cutoff (no labels used)
def bgnbd_expected(cutoff, horizon=HORIZON):
    p = orders[orders.invoice_date < cutoff].assign(d=lambda d: d.invoice_date.dt.normalize())
    g = p.drop_duplicates(["customer_id", "d"]).groupby("customer_id").d.agg(["min", "max", "count"])
    rfm = pd.DataFrame({"frequency": g["count"] - 1,
                        "recency": (g["max"] - g["min"]).dt.days,
                        "T": (cutoff.normalize() - g["min"]).dt.days})
    bg = BetaGeoFitter(penalizer_coef=0.01).fit(rfm["frequency"], rfm["recency"], rfm["T"])
    exp = bg.conditional_expected_number_of_purchases_up_to_time(horizon, rfm["frequency"], rfm["recency"], rfm["T"])
    # lifetimes returns NaN for some one-time buyers (numerical issue); use the median of other one-time buyers
    one = rfm["frequency"] == 0
    exp[one & exp.isna()] = exp[one].median()
    return exp

bg_exp = bgnbd_expected(TEST_CUTOFF).reindex(test.customer_id).values
evaluate("BG/NBD", -bg_exp)   # fewer expected purchases = more likely to churn
pd.DataFrame(results).T
""")

md(r"""
## 5. Gradient boosting, and choosing between models honestly

I use scikit-learn's `HistGradientBoostingClassifier` (same family as LightGBM; handles missing values natively).
Hyper-parameters are chosen on the **validation** cutoff (2011-06-09), never on the test set. The grid is kept deliberately small.
""")

code(r"""
grid = [dict(learning_rate=lr, max_iter=it, max_leaf_nodes=lv)
        for lr, it, lv in [(0.03, 300, 7), (0.05, 300, 15), (0.1, 100, 15), (0.05, 150, 31)]]
rows = []
for g in grid:
    m = HistGradientBoostingClassifier(**g, min_samples_leaf=100, l2_regularization=1.0, random_state=SEED)
    p = m.fit(fit_part[FEATURES], fit_part.churned).predict_proba(valid[FEATURES])[:, 1]
    rows.append({**g, "model": "GBM", "val ROC-AUC": roc_auc_score(valid.churned, p),
                 "val PR-AUC": average_precision_score(valid.churned, p)})
p = make_logreg().fit(fit_part[FEATURES], fit_part.churned).predict_proba(valid[FEATURES])[:, 1]
rows.append({"model": "Logistic regression", "val ROC-AUC": roc_auc_score(valid.churned, p),
             "val PR-AUC": average_precision_score(valid.churned, p)})
rows.append({"model": "Recency rule", "val ROC-AUC": roc_auc_score(valid.churned, valid.recency_days),
             "val PR-AUC": average_precision_score(valid.churned, valid.recency_days)})
val_table = pd.DataFrame(rows).sort_values("val ROC-AUC", ascending=False)
val_table
""")

code(r"""
best = val_table[val_table.model == "GBM"].iloc[0]
GBM_PARAMS = dict(learning_rate=best.learning_rate, max_iter=int(best.max_iter), max_leaf_nodes=int(best.max_leaf_nodes),
                  min_samples_leaf=100, l2_regularization=1.0, random_state=SEED)
print("Chosen on validation:", GBM_PARAMS)
gbm = HistGradientBoostingClassifier(**GBM_PARAMS).fit(train[FEATURES], y_tr)
evaluate("Gradient boosting", gbm.predict_proba(test[FEATURES])[:, 1])

res = pd.DataFrame(results).T
res["Brier"] = [brier_score_loss(y_te, scores[k]) if k in ("Logistic regression", "Gradient boosting") else np.nan
                for k in res.index]
print(f"Test cutoff {TEST_CUTOFF:%Y-%m-%d}: {len(test):,} customers, churn rate {y_te.mean():.1%} "
      f"(PR-AUC of a random score = {y_te.mean():.3f})")
res.round(3)
""")

md(r"""
**Reading the results (test cutoff 2011-09-09):**

- Recency alone is already a strong signal (ROC-AUC about 0.71). Any model has to beat this to be worth the effort.
- Both learned models add about **+0.06 ROC-AUC** over the rule. That is a real gain, not noise: on about 4,300 customers
  the standard error of AUC is about 0.007.
- **Gradient boosting and logistic regression are almost tied on the test set.** Boosting was better on the
  validation cutoff, but most of the signal here is monotonic (longer silence means more churn), which a linear model on
  log-features captures well. I keep boosting as the final model because it was chosen on validation and handles
  missing gaps and interactions without manual work, but **the honest conclusion is that a well-built logistic regression
  would be almost as good**, and easier to explain.
- BG/NBD, with no labels and only 3 inputs, gets surprisingly close to the supervised models: a useful sanity check.
""")

code(r"""
show = ["Recency rule", "Logistic regression", "Gradient boosting"]
colors = {"Recency rule": ORANGE, "Logistic regression": AQUA, "Gradient boosting": BLUE}
fig, axes = plt.subplots(1, 2, figsize=(11, 4.6))
for k in show:
    fpr, tpr, _ = roc_curve(y_te, scores[k])
    axes[0].plot(fpr, tpr, color=colors[k], label=f"{k} (AUC {results[k]['ROC-AUC']:.2f})")
    pr, rc, _ = precision_recall_curve(y_te, scores[k])
    axes[1].plot(rc, pr, color=colors[k], label=f"{k} (AP {results[k]['PR-AUC']:.2f})")
axes[0].plot([0, 1], [0, 1], color=MUTED, linewidth=1, label="Random")
axes[1].axhline(y_te.mean(), color=MUTED, linewidth=1, label=f"Random ({y_te.mean():.2f})")
axes[0].set(xlabel="False positive rate (staying customers flagged)", ylabel="True positive rate (churners caught)")
axes[1].set(xlabel="Recall (share of churners caught)", ylabel="Precision (share of list that churns)", ylim=(0.3, 1.02))
axes[0].set_title("ROC curve", fontsize=11); axes[1].set_title("Precision-recall curve", fontsize=11)
axes[0].legend(loc="lower right", fontsize=8.5); axes[1].legend(loc="lower left", fontsize=8.5)
fig.suptitle("Both models beat the 'days since last order' rule; boosting and logistic regression are close",
             x=0.01, ha="left", fontsize=13, fontweight="bold", color=INK, y=1.02)
fig.tight_layout()
fig.savefig(IMG / "02_roc_pr.png"); plt.show()
""")

md(r"""
### Precision and recall at a usable operating point

A score is only useful once it becomes a decision. Marketing cannot call 4,300 customers, so the natural operating
point is a **list size**. Below: what happens if we contact the top 10%, 20%, 30% or 50% of customers ranked by churn
probability, plus the default 0.5 threshold.
""")

code(r"""
p_te = scores["Gradient boosting"]
order_ = np.argsort(-p_te)
rows = []
for share in (0.1, 0.2, 0.3, 0.5):
    n = int(round(share * len(test)))
    flag = np.zeros(len(test), bool); flag[order_[:n]] = True
    rows.append({"operating point": f"top {share:.0%} (n={n:,})", "min probability": p_te[order_[n-1]],
                 "precision": y_te[flag].mean(), "recall": y_te[flag].sum() / y_te.sum()})
flag = p_te >= 0.5
rows.append({"operating point": f"p >= 0.5 (n={flag.sum():,})", "min probability": 0.5,
             "precision": y_te[flag].mean(), "recall": y_te[flag].sum() / y_te.sum()})
ops = pd.DataFrame(rows).set_index("operating point")
ops
""")

md(r"""
### Calibration: can we trust the probabilities as probabilities?

Ranking quality (AUC) and calibration are different things. For the revenue-at-stake number we multiply probability by value,
so calibration matters.
""")

code(r"""
fig, ax = plt.subplots(figsize=(6.2, 5))
for k in ["Logistic regression", "Gradient boosting"]:
    frac, mean_p = calibration_curve(y_te, scores[k], n_bins=10, strategy="quantile")
    ax.plot(mean_p, frac, color=colors[k], marker="o", markersize=5, markeredgecolor="white",
            markeredgewidth=1.5, label=k)
ax.plot([0, 1], [0, 1], color=MUTED, linewidth=1, label="Perfect calibration")
ax.set(xlabel="Predicted churn probability", ylabel="Actual churn rate", xlim=(0, 1), ylim=(0, 1))
ax.legend(loc="upper left", fontsize=9)
ax.set_title("Probabilities run high in a Christmas quarter", pad=22)
subtitle(ax, f"Test cutoff {TEST_CUTOFF:%Y-%m-%d}: predicted {p_te.mean():.0%} average churn, actual {y_te.mean():.0%}")
fig.savefig(IMG / "03_calibration.png"); plt.show()
print(f"Mean predicted {p_te.mean():.3f} vs actual {y_te.mean():.3f}")
""")

code(r"""
# Can we fix calibration using only data from before the test cutoff?
# Leave-one-snapshot-out predictions on the training snapshots, then Platt scaling on those.
logit = lambda p: np.log(np.clip(p, 1e-6, 1 - 1e-6) / (1 - np.clip(p, 1e-6, 1 - 1e-6)))
oof = []
for c in train_cutoffs:
    other = train[train.cutoff != c]
    m = HistGradientBoostingClassifier(**GBM_PARAMS).fit(other[FEATURES], other.churned)
    oof.append(pd.DataFrame({"p": m.predict_proba(snaps[c][FEATURES])[:, 1], "y": snaps[c].churned.values}))
oof = pd.concat(oof)
platt = LogisticRegression().fit(logit(oof.p.values).reshape(-1, 1), oof.y)
p_platt = platt.predict_proba(logit(p_te).reshape(-1, 1))[:, 1]
pd.DataFrame({"mean predicted": [p_te.mean(), p_platt.mean()], "actual": y_te.mean(),
              "Brier": [brier_score_loss(y_te, p_te), brier_score_loss(y_te, p_platt)]},
             index=["raw model", "Platt (leave-one-snapshot-out)"])
""")

md(r"""
The curve has the right *shape* (higher predicted means higher actual) but sits **below** the diagonal: the model predicts
about 62% churn on average while 49% actually churned. The cause is the seasonality from section 2: the training set mixes
all seasons (average 59% churn), and the test quarter is the busiest of the year.

Recalibrating on earlier snapshots does not help (table above), because no earlier snapshot "knew" that autumn 2011
would be unusually strong. So the honest approach is:

- **use the model for ranking** (who first), which is what the action list needs;
- treat the probability-weighted £ figure as an **estimate that is too high in a busy season and about right in a quiet one**,
  and re-check calibration every quarter once outcomes are in.

### What drives the prediction?

Permutation importance on the **test** set: how much ROC-AUC drops when one feature is shuffled. Correlated features
share credit (for example the three revenue windows), so read the groups, not the exact order.
""")

code(r"""
pi = permutation_importance(gbm, test[FEATURES], y_te, scoring="roc_auc", n_repeats=10, random_state=SEED)
imp = pd.Series(pi.importances_mean, index=FEATURES).sort_values(ascending=False)
top = imp.head(10)[::-1]
nice = {"overdue_ratio": "Overdue ratio (days silent / usual gap)", "recency_days": "Days since last order",
        "gap_mean": "Average gap between orders", "orders_365d": "Orders in last 365 days",
        "return_value": "Value of returns", "revenue_180d": "Revenue, last 180 days",
        "revenue_365d": "Revenue, last 365 days", "gap_std": "Variability of gaps",
        "order_days": "Distinct order days", "gap_max": "Longest gap", "revenue_90d": "Revenue, last 90 days",
        "products_365d": "Distinct products, last 365 days", "tenure_days": "Days since first order",
        "spend_trend": "Spend trend (last 90 vs prior 90 days)", "aov": "Average order value",
        "revenue_total": "Revenue, all time", "orders_total": "Orders, all time",
        "lines_per_order": "Lines per order", "return_count": "Number of returns", "is_uk": "UK customer",
        "orders_90d": "Orders in last 90 days", "orders_180d": "Orders in last 180 days",
        "revenue_prev_90d": "Revenue, 91-180 days ago", "return_rate": "Return rate",
        "one_time_buyer": "One-time buyer"}
fig, ax = plt.subplots(figsize=(8.5, 4.6))
ax.barh(range(len(top)), top.values, height=0.6, color=BLUE)
ax.set_yticks(range(len(top)), [nice[k] for k in top.index])
for i, v in enumerate(top.values):
    ax.text(v + top.max() * 0.01, i, f"{v:.3f}", va="center", fontsize=8.5, color=INK2)
ax.grid(axis="y", visible=False)
ax.set_xlabel("Drop in test ROC-AUC when the feature is shuffled")
ax.set_xlim(0, top.max() * 1.15)
ax.set_title("Timing beats spend: how overdue a customer is matters most", pad=22)
subtitle(ax, "Permutation importance, gradient boosting, test cutoff 2011-09-09, top 10 of 25 features")
fig.savefig(IMG / "04_feature_importance.png"); plt.show()
imp.round(4).head(12)
""")

md(r"""
The top features are all about **timing relative to the customer's own rhythm** (overdue ratio, recency, usual gap,
number of orders). Spend matters less for *whether* someone churns, but it matters a lot for *how much it costs us*,
which is the next section.

## 6. From probability to money

**Revenue at stake** for one customer = P(churn in next 90 days) x expected 90-day revenue if they stay.

For "expected 90-day revenue" I use the customer's **last 365 days of revenue / 4** (one average quarter).
Among customers who did stay in the test window, this simple estimate correlated 0.87 with what they actually spent,
better than the last-90 or last-180-day versions (checked below). It is conservative: it ignores the Q4 uplift.

To judge the *ranking* in money terms, the "revenue lost" on the test set is the expected-90-day value of the customers who
actually churned. A good list captures most of that value with few customers.
""")

code(r"""
stay = test.next90_revenue > 0
print("Correlation with actual next-90-day revenue (customers who stayed):")
for name, v in [("last 365d / 4", test.revenue_365d / 4), ("last 180d / 2", test.revenue_180d / 2),
                ("last 90d", test.revenue_90d)]:
    print(f"  {name:14s} {np.corrcoef(v[stay], test.next90_revenue[stay])[0, 1]:.2f}")

test["value_90d"] = test.revenue_365d / 4
test["p_churn"] = p_te
test["at_stake"] = test.p_churn * test.value_90d
lost = test.churned * test.value_90d
total_lost = lost.sum()

def gains(score):
    o = np.argsort(-np.asarray(score))
    return np.r_[0, np.cumsum(lost.values[o]) / total_lost]

g_model = gains(test.at_stake)
g_rule = gains(test.recency_days * test.value_90d)   # rule-based list, also weighted by value
g_value = gains(test.value_90d)                      # "call the biggest customers" list
x = np.arange(len(test) + 1)

gains_tbl = pd.DataFrame([{"top N": n, "share of customers": n / len(test), "model x value": g_model[n],
                           "recency x value": g_rule[n], "biggest customers": g_value[n], "random": n / len(test)}
                          for n in (250, 500, 1000)]).set_index("top N")
print(f"\nValue of customers who actually churned in the test window: {gbp(total_lost)} "
      f"({int(test.churned.sum()):,} customers)")
gains_tbl
""")

code(r"""
fig, ax = plt.subplots(figsize=(9, 4.8))
ax.plot(x, g_model, color=BLUE, label="Model: P(churn) x value")
ax.plot(x, g_rule, color=ORANGE, label="Rule: days silent x value")
ax.plot(x, g_value, color=AQUA, label="Biggest customers first")
ax.plot([0, len(test)], [0, 1], color=MUTED, linewidth=1, label="Random list")
n = 500
ax.plot([n], [g_model[n]], "o", color=BLUE, markersize=7, markeredgecolor="white", markeredgewidth=1.5)
ax.annotate(f"Top {n} customers ({n/len(test):.0%})\ncover {g_model[n]:.0%} of revenue lost",
            (n, g_model[n]), xytext=(1900, 0.13), textcoords="data", fontsize=9, color=INK,
            va="center", ha="left", arrowprops=dict(arrowstyle="-", color=AXIS, linewidth=0.8))
ax.yaxis.set_major_formatter(mticker.PercentFormatter(1, decimals=0))
ax.xaxis.set_major_formatter(mticker.StrMethodFormatter("{x:,.0f}"))
ax.set(xlabel="Customers contacted (ranked by each list)", ylabel="Share of revenue lost to churn",
       xlim=(0, len(test)), ylim=(0, 1.02))
ax.legend(loc="lower right", fontsize=9)
ax.set_title(f"A list of {n} customers reaches {g_model[n]:.0%} of the revenue that churned", pad=22)
subtitle(ax, f"Cumulative gains, test cutoff {TEST_CUTOFF:%Y-%m-%d}. Revenue lost = usual quarterly spend "
             f"of customers who did not return ({gbp(total_lost)})")
fig.savefig(IMG / "05_cumulative_gains.png"); plt.show()
""")

md(r"""
The model-ranked list beats "call whoever has been silent longest" and "call the biggest accounts".
It deliberately puts large-but-wobbling accounts near the top: a 50% risk on a £20k customer is worth more than
a 95% risk on a £200 customer. That is why the share of *customers* on the list who churn is lower than for a pure
probability ranking, while the share of *revenue* covered is much higher.

## 7. The action list (scored on all data up to 2011-12-09)

Now retrain on **all** labelled snapshots (including the test cutoff) and score every active customer as of
the last day of data. This is the list marketing would receive.
""")

code(r"""
all_labelled = pd.concat([train, test[train.columns]], ignore_index=True)
final_model = HistGradientBoostingClassifier(**GBM_PARAMS).fit(all_labelled[FEATURES], all_labelled.churned)

now = build_snapshot(SCORE_CUTOFF, orders, lines, returns, with_label=False)
now["p_churn"] = final_model.predict_proba(now[FEATURES])[:, 1]
now["value_90d"] = now.revenue_365d / 4
now["revenue_at_stake"] = now.p_churn * now.value_90d
now = now.sort_values("revenue_at_stake", ascending=False).reset_index(drop=True)
now["rank"] = np.arange(1, len(now) + 1)
now["cum_share_at_stake"] = now.revenue_at_stake.cumsum() / now.revenue_at_stake.sum()

seg = pd.cut(now.p_churn, [0, 0.4, 0.7, 1], labels=["low (<40%)", "medium (40-70%)", "high (>=70%)"])
print(f"Active customers scored: {len(now):,}")
print(f"Expected 90-day revenue of active customers: {gbp(now.value_90d.sum())}")
print(f"Revenue at stake (sum of P x value): {gbp(now.revenue_at_stake.sum())}")
print(f"Top 500 hold {gbp(now.revenue_at_stake[:500].sum())} = {now.cum_share_at_stake[499]:.0%} of it")
now.groupby(seg, observed=True).agg(customers=("customer_id", "size"), value_90d=("value_90d", "sum"),
                                    at_stake=("revenue_at_stake", "sum"))
""")

md(r"""
**Caveat for this number.** The scoring date is in December, which looks ahead into Jan-Mar, the quietest quarter.
The model learned from the December 2010 snapshot that churn is high at this time of year (about 69%), so many customers
get a high probability partly because of the season. Some of that "churn" is customers who will come back in spring.
That is why the list is ranked and sized by **budget**, not acted on by a probability threshold.

### How big should the campaign be?

The model does not know what a campaign achieves, so this step needs explicit, testable **assumptions**:

| Assumption | Value | Why |
|---|---|---|
| Cost per contacted customer | £15 | account-manager call or email, plus voucher handling |
| Share of at-risk revenue a campaign saves | 15% | a typical win-back response; must be measured with a control group |
| Discount given on saved orders | 10% | cost of the incentive |

Expected net gain of contacting the top N = sum of (revenue at stake x 15% x 90%) - £15 x N.
""")

code(r"""
COST, SAVE, DISC = 15, 0.15, 0.10
now["net_gain_if_contacted"] = now.revenue_at_stake * SAVE * (1 - DISC) - COST
cum_gain = now.net_gain_if_contacted.cumsum()
best_n = int(cum_gain.idxmax()) + 1
pick = sorted({100, 250, 500, 1000, best_n})
budget = pd.DataFrame({"N": pick,
                       "revenue at stake covered": [now.revenue_at_stake[:n].sum() for n in pick],
                       "share of total at stake": [now.cum_share_at_stake[n-1] for n in pick],
                       "campaign cost": [COST * n for n in pick],
                       "expected net gain": [cum_gain[n-1] for n in pick]}).set_index("N")
print(f"Gain peaks at N = {best_n:,}: after that, each extra contact costs more than it is expected to save")
budget.style.format({"revenue at stake covered": gbp, "campaign cost": gbp, "expected net gain": gbp,
                     "share of total at stake": "{:.0%}"})
""")

code(r"""
fig, ax = plt.subplots(figsize=(9, 4.4))
xs = np.arange(1, len(now) + 1)
ax.plot(xs, cum_gain.values, color=BLUE)
ax.axhline(0, color=AXIS, linewidth=1)
ax.plot([500], [cum_gain[499]], "o", color=BLUE, markersize=7, markeredgecolor="white", markeredgewidth=1.5)
ax.annotate(f"Recommended: top 500\nnet {gbp(cum_gain[499])}", (500, cum_gain[499]),
            xytext=(60, -60), textcoords="offset points", fontsize=9, color=INK,
            arrowprops=dict(arrowstyle="-", color=AXIS, linewidth=0.8))
ax.plot([best_n], [cum_gain[best_n-1]], "o", color=BLUE, markersize=7, markeredgecolor="white", markeredgewidth=1.5)
ax.annotate(f"Peak: top {best_n:,}\nnet {gbp(cum_gain[best_n-1])}", (best_n, cum_gain[best_n-1]),
            xytext=(0, 16), textcoords="offset points", fontsize=9, color=INK, ha="center")
ax.yaxis.set_major_formatter(mticker.FuncFormatter(gbp))
ax.xaxis.set_major_formatter(mticker.StrMethodFormatter("{x:,.0f}"))
ax.set_ylim(min(0, cum_gain.min()) * 1.1, cum_gain.max() * 1.4)
ax.set(xlabel="Customers contacted (ranked by revenue at stake)", ylabel="Expected net gain")
ax.grid(axis="x", visible=False)
ax.set_title("Most of the gain comes from the first few hundred customers", pad=22)
subtitle(ax, f"Assumes £{COST} per contact, {SAVE:.0%} of at-risk revenue saved, {DISC:.0%} discount; scored at 2011-12-09")
fig.savefig(IMG / "06_campaign_size.png"); plt.show()
""")

md(r"""
The assumptions drive the answer, so here is how the best list size and the gain change if they are wrong:
""")

code(r"""
sens = []
for save in (0.05, 0.10, 0.15, 0.25):
    row = {"save rate": f"{save:.0%}"}
    for cost in (5, 15, 30):
        g = (now.revenue_at_stake * save * (1 - DISC) - cost).cumsum()
        row[f"best N (£{cost}/contact)"] = int(g.idxmax()) + 1 if g.max() > 0 else 0
        row[f"net at N=500 (£{cost}/contact)"] = g[499]
    sens.append(row)
sens = pd.DataFrame(sens).set_index("save rate")
sens = sens[[c for c in sens.columns if c.startswith("best")] + [c for c in sens.columns if c.startswith("net")]]
sens.style.format({c: ("{:,.0f}" if c.startswith("best") else gbp) for c in sens.columns})
""")

md(r"""
The top of the list is profitable in almost every scenario, but **how far down to go depends on the save rate**, which
nobody knows yet. A personal call (about £15-30) to the top 500 pays off if the campaign saves at least 10-15% of
at-risk revenue; at a 5% save rate only a cheap email (about £5) pays. So the first campaign should be a **measured pilot**:
call the top 500, email ranks 501-1,000, hold out a random control group, and use the measured save rate to set the size
of the next campaign.

### Save the action list

Columns marketing needs: who, how risky, how valuable, and *why* (the main drivers in plain numbers), so an account manager
can open the conversation ("we noticed you usually order every 3 weeks...").
""")

code(r"""
action = now.head(1000)[["rank", "customer_id", "p_churn", "value_90d", "revenue_at_stake", "cum_share_at_stake",
                          "recency_days", "gap_mean", "overdue_ratio", "orders_365d", "revenue_365d",
                          "spend_trend", "is_uk"]].copy()
action["priority"] = np.where(action["rank"] <= 500, "1 - call (account manager)", "2 - email offer")
action = action.round({"p_churn": 3, "value_90d": 2, "revenue_at_stake": 2, "cum_share_at_stake": 3,
                       "recency_days": 0, "gap_mean": 1, "overdue_ratio": 2, "revenue_365d": 2, "spend_trend": 2})
action.to_csv(OUT / "at_risk_customers.csv", index=False)
res.round(3).to_csv(OUT / "model_metrics.csv")
print(f"Saved {len(action):,} rows to outputs/at_risk_customers.csv")
action.head(10)
""")

md(r"""
## 8. Recommendation

1. **Run a retention programme on the top 500 customers by revenue at stake** (about 12% of active customers,
   37% of all revenue at stake). Tier 1 (ranks 1-500): personal call from an account manager.
   Tier 2 (ranks 501-1,000): a cheaper automated email with a time-limited offer. Under the base assumptions the
   expected gain peaks at about 1,000 contacts; beyond that, each contact costs more than it is expected to save.
   On the test quarter, a list built this way reached 36% of the revenue that actually churned with 12% of customers
   (random: 12%), and beat both "longest silent" and "biggest accounts" lists.
2. **Keep a random 20% of the list as a control group.** The model predicts who will leave; it does not prove a campaign
   will keep them. Only a control group tells us the real save rate (the 15% above is an assumption).
3. **Use "overdue ratio" as a simple CRM trigger**, even without the model: alert when a customer's silence is more
   than 2x their usual gap. It is the strongest single driver and easy to explain.
4. **Re-score monthly, re-train quarterly, and check calibration each quarter**, because churn swings from 49% to 69%
   with the season.

## 9. Limitations

- **Seasonality.** Probabilities rank well but are not well calibrated across seasons (predicted 62% vs actual 49% in the
  test quarter). The £ figures are estimates; the *ranking* is the reliable part.
- **One test period.** Only one cutoff (2011-09-09) has a full future window after the training data ends. Another year
  of data would allow several test periods.
- **Churn is not "lost forever".** Wholesale gift shops buy seasonally; "no order in 90 days" includes customers who come back
  in spring. A longer horizon would be cleaner but leaves fewer labelled snapshots.
- **The value estimate is simple.** Last-year revenue / 4 ignores growth and seasonality. There is no margin data, so this is revenue, not profit.
- **Only customers with an ID** (about 77% of rows) can be modelled; guest checkouts are invisible.
- **Prediction, not causation.** The model does not tell us *which* customers a campaign can change. Uplift modelling would,
  once there is campaign data with a control group.
""")

nb = nbf.v4.new_notebook()
nb["cells"] = cells
nb["metadata"]["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
Path(__file__).with_name("churn_analysis.ipynb").write_text(nbf.writes(nb), encoding="utf-8")
print("notebook written")
