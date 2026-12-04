# Predicting customer churn (Python + machine learning)

**"Which customers will stop buying in the next 90 days, and how much revenue is at stake?"**
A churn model the marketing team can act on, built on the same UK gift-wholesaler data as Project 1.

Tools: **Python - pandas, scikit-learn (HistGradientBoosting, logistic regression), lifetimes (BG/NBD), matplotlib**

---

## TL;DR

- A time-based, leakage-free model ranks active customers by their chance of going silent in the next 90 days,
  weighted by how much they are worth.
- **Gradient boosting reaches ROC-AUC 0.77 / PR-AUC 0.72 on a held-out later quarter**, beating the "days since last order"
  rule (0.71 / 0.66). A plain logistic regression is almost as good (0.77 / 0.71) and easier to explain.
- The strongest signal is **timing relative to each customer's own rhythm** (the "overdue ratio"), not how much they spend.
- A ranked list of **500 customers (12% of the active base) covers 36% of the revenue lost to churn** on the test quarter,
  and holds about **£147k of revenue at stake**. Recommendation: a tiered win-back pilot on that list, with a control group.

| Model | ROC-AUC | PR-AUC | Brier |
|---|---|---|---|
| Recency rule ("silent > 50 days") | 0.706 | 0.661 | - |
| BG/NBD (lifetimes, no labels) | 0.746 | 0.674 | - |
| Logistic regression | 0.769 | 0.714 | 0.208 |
| **Gradient boosting (final)** | **0.769** | **0.721** | 0.210 |

*Test cutoff 2011-09-09, 4,312 customers, 49.5% churned. A random score scores PR-AUC = 0.495.*

---

## The question and why it matters

Project 1 found that 24% of customers bring 70% of revenue, and that 286 high-value customers had already gone quiet
(about £1.07M of past revenue). By the time a customer is flagged "At Risk" in an RFM table they have usually been silent
for almost a year - too late. Marketing wants to act **earlier**: a forward-looking, ranked list of who is about to lapse,
and how much money is on the line.

**Churn definition.** A customer who ordered in the last 12 months is *churned* if they place **no order in the next 90 days**.
90 days follows Project 1: most repeat orders arrive within 60 days, and after 90 days the chance of a return drops sharply.

## Approach - honest, leakage-free ML

Every training row is a **snapshot** of one customer at one cutoff date:

- **Features** use only data strictly *before* the cutoff.
- **Label** looks only at the 90 days *after* the cutoff.
- **Population** is customers with at least one order in the 365 days before the cutoff (the people still worth saving).

Cutoffs are the 9th of each month from 2010-07 to 2011-06 for **training** (rolling snapshots), and the last cutoff with a
full 90-day future window - **2011-09-09** - for **testing**. The last training label window ends before the test cutoff,
so no future information leaks in. Model choice and tuning use an earlier validation cutoff (2011-06-09), never the test set.

The feature-building code is in [`features.py`](features.py), so training and scoring use exactly the same logic.
25 features cover recency, frequency, monetary value (multiple windows), order-gap statistics, a spend trend
(last 90 days vs the prior 90), product breadth, return behaviour and country. The headline feature is the
**overdue ratio** = days silent / the customer's usual gap between orders.

Baselines first (a recency rule, logistic regression, and BG/NBD "buy-till-you-die"), then gradient boosting.

## Results

**Churn is strongly seasonal**, which shapes everything else. A snapshot taken in December looks into the quiet Jan-Mar
period (69% churn); the September test snapshot looks into Christmas (49%).

![Churn by cutoff](images/01_churn_by_cutoff.png)

Both learned models clearly beat the recency rule, and **gradient boosting and logistic regression finish almost tied**.
Most of the signal is monotonic (longer silence means more churn), which a linear model on log-features captures well.
Boosting is kept as the final model (chosen on validation, handles missing gaps and interactions automatically), but the
honest takeaway is that a simple logistic regression would do nearly as well.

![ROC and PR curves](images/02_roc_pr.png)

**Calibration.** The model ranks well but runs *high* in the test quarter (predicts 62% average churn vs 49% actual),
because training mixes high-churn winter snapshots with this unusually strong Christmas quarter. Recalibrating on earlier
snapshots does not fix it - no past snapshot knew autumn 2011 would be strong. So the probabilities are used for **ranking**,
and the probability-weighted £ figures are treated as estimates that run high in a busy season.

![Calibration](images/03_calibration.png)

**What drives it.** Timing relative to the customer's own rhythm dominates; raw spend matters less for *whether* someone
churns (it matters for *how much it costs us*).

![Feature importance](images/04_feature_importance.png)

## From probability to money

Revenue at stake per customer = P(churn) x expected 90-day revenue if they stay
(estimated as last-year revenue / 4; this correlated 0.87 with actual next-quarter spend for customers who stayed).
Ranking customers by this value, **the top 500 (12% of the base) cover 36% of the revenue that actually churned** -
better than ranking by longest silence or by biggest account.

![Cumulative gains](images/05_cumulative_gains.png)

Turning the ranking into a campaign needs explicit assumptions (£15 per contact, 15% of at-risk revenue saved, 10% discount).
Under those, expected net gain peaks at about 1,000 contacts and most of the gain comes from the first few hundred customers.
A sensitivity table in the notebook shows the top of the list is profitable in almost every scenario; how far down to go
depends on the real save rate, which is why the first campaign must be a measured pilot with a control group.

![Campaign size](images/06_campaign_size.png)

## Recommendation

1. **Run a tiered retention pilot on the top 500 customers by revenue at stake** (about £147k at stake, 37% of the total).
   Tier 1 (ranks 1-500): a personal account-manager call. Tier 2 (ranks 501-1,000): a cheaper automated email with an offer.
2. **Hold out a random 20% as a control group.** The model says who will leave, not whether a campaign keeps them;
   only a control group measures the real save rate.
3. **Add an "overdue ratio" trigger to the CRM** even without the model: alert when silence exceeds 2x a customer's usual gap.
   It is the single strongest driver and is easy to explain.
4. **Re-score monthly, re-train quarterly, re-check calibration** - churn swings from 49% to 69% with the season.

The ranked action list is in [`outputs/at_risk_customers.csv`](outputs/at_risk_customers.csv) (top 1,000 customers with risk,
value, and the plain-English reasons - recency, usual gap, overdue ratio - so an account manager can open the conversation).

## Limitations

- **Seasonality** makes the probabilities well-ranked but not well-calibrated across seasons; the £ figures are estimates.
- **One test period** only (2011-09-09 is the single cutoff with a full future window after training). A second year of data
  would allow several test periods.
- **"Churn" is not "lost forever"** for seasonal wholesale buyers; a 90-day window counts some customers who return in spring.
- **Value is revenue, not profit** (no cost data), and uses a simple last-year / 4 estimate.
- **Only customers with an ID** (about 77% of rows) can be modelled.
- **Prediction, not causation** - the model does not say which customers a campaign can actually change. That needs
  uplift modelling on campaign data.

## How to run

```bash
# from the repo root, with the project venv
.venv/Scripts/python 03-python-ml/build_notebook.py          # regenerate the notebook from source
.venv/Scripts/jupyter nbconvert --to notebook --execute --inplace 03-python-ml/churn_analysis.ipynb
```

The notebook runs top to bottom from `data/retail.db` and writes the charts to `images/` and the action list and metrics
to `outputs/`. `features.py` holds the snapshot/feature logic; `build_notebook.py` assembles the notebook (kept in a script
so the notebook stays diff-friendly in Git).

```
03-python-ml/
├── churn_analysis.ipynb     # the analysis, executed with outputs
├── features.py              # snapshot + feature building (no leakage)
├── build_notebook.py        # assembles the notebook
├── images/                  # 6 charts used above
├── outputs/
│   ├── at_risk_customers.csv  # ranked action list (top 1,000)
│   └── model_metrics.csv
└── README.md
```
