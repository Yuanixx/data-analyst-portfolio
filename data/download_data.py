"""Download the UCI Online Retail II dataset and convert it to the CSV that
01-sql-ecommerce/build_db.py expects (both Excel sheets concatenated).

Usage (from the data-projects folder):
    python data/download_data.py
"""
from pathlib import Path
import urllib.request
import zipfile

import pandas as pd

URL = "https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip"
RAW = Path(__file__).resolve().parent / "raw"
ZIP_PATH = RAW / "online_retail_ii.zip"
XLSX_PATH = RAW / "online_retail_II.xlsx"
CSV_PATH = RAW / "online_retail_II.csv"


def main() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    if not XLSX_PATH.exists():
        if not ZIP_PATH.exists():
            print(f"Downloading {URL} ...")
            urllib.request.urlretrieve(URL, ZIP_PATH)
        with zipfile.ZipFile(ZIP_PATH) as zf:
            zf.extract(XLSX_PATH.name, RAW)

    print("Reading Excel (two sheets, ~1 minute) ...")
    sheets = pd.read_excel(XLSX_PATH, sheet_name=None,
                           dtype={"Invoice": str, "StockCode": str})
    df = pd.concat(sheets.values(), ignore_index=True)
    df.to_csv(CSV_PATH, index=False)
    print(f"Wrote {CSV_PATH} ({len(df):,} rows)")


if __name__ == "__main__":
    main()
