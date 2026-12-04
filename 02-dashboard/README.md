# Interactive Sales Dashboard (single HTML file, works offline)

**One file, no internet, no install: open `dashboard.html` by double-click and a sales manager can answer "how are we doing, where, and with whom" for any month range and any country.**

Tools: **Python · SQLite · hand-written SVG + vanilla JavaScript** (no plotting library, no CDN)

![Dashboard](images/dashboard.png)

---

## What this dashboard answers

It is built for the person who runs the sales team, not for an analyst. Five questions, in the order they get asked:

| Question | Where it is answered |
|---|---|
| Are we up or down, and by how much? | KPI row — net revenue, orders, active customers, average order value, return rate, each with the change vs. the **prior period of the same length** |
| Is the trend seasonal, or is something breaking? | Monthly net revenue line (November is 2–3× a normal month both years) |
| Is growth coming from new customers or from the base? | Revenue by customer type — returning / new / no customer ID |
| What and where should we protect? | Top 10 products, revenue by country (UK is ~85%; the Netherlands has a handful of very large accounts) |
| Which customers deserve a phone call? | Revenue by RFM segment — Champions are ~70% of revenue; "At Risk (high value)" is £1.07M of past revenue gone quiet |
| When do we need people on the phones? | Weekday × hour heatmap — orders arrive 10:00–15:00 on weekdays, Thursday is busiest, and there is effectively no Saturday trading |

Every chart and every KPI responds to the two filters at the top: **date range** (presets, or any month-from / month-to) and **country** (all / UK only / non-UK only / one of the eight largest markets / other countries).

The data ends **9 December 2011**, so December 2011 is a partial month. It is never silently dropped: the "last 3 / 6 / 12 months" presets end at November 2011, and whenever the partial month is in range the trend draws it as an open point labelled *partial month* and the header says so.

---

## Figures cross-checked against Project 1

The dashboard is built from the same cleaned tables as [Project 1](../01-sql-ecommerce), so the headline numbers have to agree. With the filters set to **All data / All countries**:

| Measure | Project 1 (SQL) | This dashboard |
|---|---|---|
| Gross revenue | £19,338,619 | £19,338,619 |
| Returns | £449,893 | £449,893 |
| **Net revenue** | **£18,888,726** | **£18,888,726** |
| Orders | 39,511 | 39,511 |
| Average order value | £489.45 | £489.45 |
| Return rate (by revenue) | 2.33% | 2.33% |
| Identified customers | 5,852 | 5,852 |

Filtered slices were spot-checked against SQL too — e.g. Dec 2010 – Nov 2011: net £9,292,246 / 18,954 orders / 4,292 customers / AOV £502 / return rate 2.28%; non-UK Jan–Nov 2011: net £1,380,714 / 1,690 orders / AOV £834. The build script prints the full-period figures every time it runs, so a drift would be obvious.

---

## How to rebuild

```bash
# from the repo root, with the venv that Project 1 uses
python 02-dashboard/build_dashboard.py
```

`build_dashboard.py` reads `data/retail.db` (read-only — it never writes to it), pre-aggregates, runs its own self-checks, and injects the result into `template.html` to produce `dashboard.html`. There is nothing to serve and nothing to install: the file is opened straight from disk.

```
02-dashboard/
├── build_dashboard.py   # SQL -> aggregates -> self-checks -> HTML
├── template.html        # layout, CSS custom properties, chart code (data placeholder)
├── dashboard.html       # THE DELIVERABLE (~1.5 MB, self-contained)
└── images/dashboard.png # screenshot above
```

### Keeping the file small but the numbers exact

1.07M sales rows cannot go into the browser, and they do not need to. Every measure the dashboard shows is additive over **(month × country)**, so the script ships small cubes instead of rows:

| Embedded table | Rows | Used for |
|---|---|---|
| month × country-group cube | 221 | KPIs, trend, customer-type split |
| month × country | 562 | country ranking |
| customer × month × country-group | 25,507 | active customers, RFM revenue |
| month × group × weekday × hour | 3,982 | heatmap |
| product × month × group (pruned) | 61,539 | top 10 products |

Only the product cube needs pruning (120k rows at full detail, 1,372 of 4,895 products kept). The script keeps the top 30 products in each (month, country-group) cell, then **proves** the shortcut is safe: it recomputes the top 10 from the full data for *every* contiguous month range × *every* country filter the UI can produce (325 month ranges × 11 country filters = 3,575 combinations) and fails the build if the pruned ranking differs anywhere. It currently reports 0 mismatches. Customer counts and RFM are exact because they are distinct-counted in the browser from the customer-level cube, not summed.

---

## Design choices

**Charts follow a documented, pre-validated palette.** Colours, marks and interactions come from a reference design system rather than from taste:

- **Light and dark mode**, both as CSS custom properties, with dark steps *selected* for the dark surface (`#191919`) rather than an automatic inversion. There is a toggle, and it also respects the OS setting.
- **Categorical colours in fixed order, following the entity.** The customer-type stack is always blue = returning, orange = new, aqua = no customer ID — filtering never repaints a series.
- **Sequential = one hue.** The heatmap is a single blue ramp, light → dark, with a scale legend. No rainbow.
- **No dual axes anywhere.** Revenue and orders are never put on one plot; orders live in the tooltip and the table view.
- **Thin marks, hairline solid gridlines, no borders on marks.** Bars cap at 16–24px with a 4px rounded data-end and a 2px surface gap between stacked segments.
- **Selective direct labels, never one per point.** The trend labels its peak and the partial month; the axis and tooltip carry the rest.
- **Text in text inks, never series colours**, so a pale orange is never used as type.
- **A legend wherever there are ≥2 series** (the single-series charts use their title instead, as the reference requires).
- **Hover and keyboard focus on every mark**, with a snapping crosshair on the line chart that reads out all series at once, and **"view as table"** on all six charts — so no value is reachable only by hovering.
- One **hero figure** (net revenue, 48px) and a KPI row rather than a chart for the headline numbers.
- A one-country selection shows a sentence instead of a one-bar bar chart.

**On the palette validator:** the reference skill ships `scripts/validate_palette.js`, which needs Node. Node is not installed in this environment, so rather than eyeball colourblind safety I used the **documented, pre-validated palette values unchanged** — the categorical order (blue, orange, aqua, …) and the blue sequential ramp exactly as published, which the reference reports as passing every gate in both modes (worst adjacent CVD ΔE 11.8 light / 10.1 dark against a ≥8 target). No colour was invented or re-stepped, and the chart uses only the first three categorical slots, which also pass the stricter all-pairs gate.

The filter state is written to the URL hash, so a particular view (e.g. `#preset=y2011&country=nonuk`) can be bookmarked or pasted into an email.

### Limitations

- 23% of sales rows have no customer ID. They are **included** in revenue, orders, AOV and return rate (dropping them would understate revenue by ~£2M) and **excluded** from customer counts and RFM. The customer-type chart shows that slice explicitly as "No customer ID" rather than hiding it.
- RFM segments are scored on each customer's **full lifetime**, not on the filtered window — a customer is a Champion or At Risk by their overall behaviour; the filter changes only how much of their revenue is counted. That is the standard reading of RFM and is stated on the card.
- Return rate is returns ÷ gross revenue for the same window, matched on return month. A return booked in a later month than the sale lands in the later month.
- The prior-period delta uses the immediately preceding window of equal length. Because the business is strongly seasonal, a 3-month view compares against the previous 3 months, not year-on-year; use the 2010 / 2011 presets for a like-for-like annual comparison.

---

## Rebuilding this in Power BI or FineBI

Mainland Chinese employers usually run **FineBI / Power BI / Tableau** rather than a hand-written HTML file. The model here is deliberately BI-shaped — a star schema over the Project 1 tables, with measures that translate one-to-one. Load `sales`, `returns`, `orders` and `customers`, add a date dimension (`Calendar`) joined to `order_date`, and a `Country` dimension; the slicers are then `Calendar[Month]` and `Country[Name]`.

Measures (Power BI DAX; FineBI's self-service calculated fields are the same logic in its formula editor):

```DAX
Gross Revenue   = SUM ( sales[revenue] )
Returns         = SUM ( returns[revenue_returned] )
Net Revenue     = [Gross Revenue] - [Returns]
Orders          = DISTINCTCOUNT ( sales[invoice] )
Active Customers= DISTINCTCOUNT ( orders[customer_id] )          -- blanks ignored
AOV             = DIVIDE ( [Gross Revenue], [Orders] )
Return Rate %   = DIVIDE ( [Returns], [Gross Revenue] )

-- prior period of the same length as the current selection
Days Selected   = COUNTROWS ( VALUES ( Calendar[Date] ) )
Net Revenue PP  =
    CALCULATE ( [Net Revenue],
        DATEADD ( Calendar[Date], - [Days Selected], DAY ) )
Net Revenue Δ%  = DIVIDE ( [Net Revenue] - [Net Revenue PP], [Net Revenue PP] )
Return Rate Δpp = [Return Rate %] - CALCULATE ( [Return Rate %],
                      DATEADD ( Calendar[Date], - [Days Selected], DAY ) )

-- new vs returning, using each customer's first-order month
New Revenue       =
    CALCULATE ( [Gross Revenue],
        FILTER ( sales, RELATED ( customers[cohort_month] ) = sales[order_month] ) )
Returning Revenue =
    CALCULATE ( [Gross Revenue],
        FILTER ( sales, RELATED ( customers[cohort_month] ) < sales[order_month] ) )
Anonymous Revenue = CALCULATE ( [Gross Revenue], ISBLANK ( sales[customer_id] ) )
```

Visual mapping: KPI cards for the measures above; a line chart of `[Net Revenue]` by `Calendar[Month]`; a stacked column of the three customer-type measures; `Top N = 10` filters on product and country bar charts; a matrix or heat-style table of `[Orders]` by weekday × hour; and a bar of `[Gross Revenue]` by an RFM segment column. RFM scoring itself (`NTILE(5)`) is best left in SQL as a view — it is already written in [`01-sql-ecommerce/sql/03_products_rfm.sql`](../01-sql-ecommerce/sql/03_products_rfm.sql) Q13 — so the BI layer only groups by the segment label.
