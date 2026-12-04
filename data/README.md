# Data

The raw data and the database are **not stored in this repository** (they are too large). Rebuild them with:

```bash
python data/download_data.py         # -> data/raw/online_retail_II.csv
python 01-sql-ecommerce/build_db.py  # -> data/retail.db
```

Source: [Online Retail II](https://archive.ics.uci.edu/dataset/502/online+retail+ii), UCI Machine Learning Repository (CC BY 4.0).
Direct download: https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip

| File | Size | Made by |
|---|---|---|
| `raw/online_retail_ii.zip` | ~45 MB | download |
| `raw/online_retail_II.xlsx` | ~45 MB | unzip |
| `raw/online_retail_II.csv` | ~95 MB | `download_data.py` (both sheets, 1,067,371 rows) |
| `retail.db` | SQLite | `build_db.py` (raw table + cleaned `sales`, `returns`, `orders`, `customers`) |
