"""Load the raw CSV into SQLite, then build the clean tables with SQL.

Usage (from the data-projects folder):
    .venv/Scripts/python 01-sql-ecommerce/build_db.py
"""
from pathlib import Path
import sqlite3
import time

import pandas as pd

ROOT = Path(__file__).resolve().parent
RAW_CSV = ROOT.parent / "data" / "raw" / "online_retail_II.csv"
DB_PATH = ROOT.parent / "data" / "retail.db"
CLEAN_SQL = ROOT / "sql" / "00_clean.sql"


def main() -> None:
    t0 = time.time()
    df = pd.read_csv(RAW_CSV, dtype={"Invoice": str, "StockCode": str})
    df = df.rename(columns={
        "Invoice": "invoice",
        "StockCode": "stock_code",
        "Description": "description",
        "Quantity": "quantity",
        "InvoiceDate": "invoice_date",
        "Price": "price",
        "Customer ID": "customer_id",
        "Country": "country",
    })
    # Customer ID arrives as float (12346.0) because of the missing values.
    df["customer_id"] = df["customer_id"].astype("Int64")
    df["invoice_date"] = pd.to_datetime(df["invoice_date"]).dt.strftime("%Y-%m-%d %H:%M:%S")

    DB_PATH.unlink(missing_ok=True)
    with sqlite3.connect(DB_PATH) as con:
        df.to_sql("raw_transactions", con, index=False)
        con.executescript(CLEAN_SQL.read_text(encoding="utf-8"))
        for table in ["raw_transactions", "sales", "returns", "orders", "customers"]:
            n = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            print(f"{table:<18}{n:>10,} rows")
    print(f"Built {DB_PATH.name} in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
