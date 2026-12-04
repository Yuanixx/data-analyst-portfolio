"""Run every query in sql/01..03, save each result to outputs/<name>.csv,
and print a short preview. Each query is preceded by a '-- Qn. Title' comment.

Usage:
    .venv/Scripts/python 01-sql-ecommerce/run_queries.py
"""
from pathlib import Path
import re
import sqlite3

import pandas as pd

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT.parent / "data" / "retail.db"
OUT = ROOT / "outputs"
SQL_FILES = ["01_metrics.sql", "02_cohort_retention.sql", "03_products_rfm.sql"]

QUERY_HEADER = re.compile(r"^-- (Q\d+)\. (.+)$", re.MULTILINE)


def split_queries(text: str):
    """Yield (qid, title, sql) for each '-- Qn. Title' block."""
    heads = list(QUERY_HEADER.finditer(text))
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        yield h.group(1), h.group(2).strip(), text[h.start():end].strip()


def slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")[:40]


def main() -> None:
    OUT.mkdir(exist_ok=True)
    pd.set_option("display.width", 200)
    pd.set_option("display.max_columns", 20)
    with sqlite3.connect(DB_PATH) as con:
        for fname in SQL_FILES:
            text = (ROOT / "sql" / fname).read_text(encoding="utf-8")
            for qid, title, sql in split_queries(text):
                df = pd.read_sql_query(sql, con)
                path = OUT / f"{qid.lower()}_{slug(title)}.csv"
                df.to_csv(path, index=False)
                print(f"\n=== {qid}. {title}  ->  {path.name} ({len(df)} rows)")
                print(df.head(12).to_string(index=False))


if __name__ == "__main__":
    main()
