"""Read CSV/XLSX exports into lists of string-valued row dicts.

All values are read as strings (no type inference); coercion happens later in
the builder per the mapping. Empty cells / NaN become None.
"""
import os

import pandas as pd


def _df_to_rows(df: pd.DataFrame) -> list[dict]:
    df = df.astype(object).where(pd.notnull(df), None)
    rows: list[dict] = []
    for rec in df.to_dict(orient="records"):
        row = {}
        for k, v in rec.items():
            row[str(k)] = None if v is None else str(v)
        rows.append(row)
    return rows


def read_rows(path: str) -> list[dict]:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".csv":
        df = pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""])
    elif ext in (".xlsx", ".xls"):
        df = pd.read_excel(path, dtype=str, keep_default_na=False, na_values=[""])
    else:
        raise ValueError(f"Unsupported file extension '{ext}' for {path}")
    return _df_to_rows(df)
