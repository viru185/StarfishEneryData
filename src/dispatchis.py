from __future__ import annotations

import csv
import io
import zipfile
from datetime import timedelta, timezone
from pathlib import Path
from typing import Iterable

import pandas as pd
from loguru import logger

from src.models import DispatchRecord

KNOWN_TABLES = {"DISPATCHREGIONSUM", "DISPATCHPRICE"}

# AEMO settlement timestamps are in NEM "market time", a fixed UTC+10 offset
# year-round (no daylight saving), regardless of the region being reported.
NEM_TZ = timezone(timedelta(hours=10))


def _normalize_col(name: str) -> str:
    return name.strip().upper().replace(" ", "").replace("_", "")


def _detect_table_name(row: list[str]) -> tuple[str | None, int | None]:
    upper_row = [cell.strip().upper() for cell in row]
    for table in KNOWN_TABLES:
        if table in upper_row:
            return table, upper_row.index(table)
    return None, None


def _parse_number(value: str | None) -> float | None:
    if value is None:
        return None
    v = value.strip()
    if v == "":
        return None
    try:
        return float(v)
    except ValueError:
        return None


def _parse_int(value: str | None) -> int | None:
    if value is None:
        return None
    v = value.strip()
    if v == "":
        return None
    try:
        return int(float(v))
    except ValueError:
        return None


def get_csv_data(zip_path: Path) -> list[str]:
    """Read the first CSV file from a ZIP archive."""
    with zipfile.ZipFile(zip_path, "r") as zf:
        csv_members = [name for name in zf.namelist() if name.lower().endswith(".csv")]
        if not csv_members:
            raise ValueError(f"No CSV found in {zip_path.name}")
        member = csv_members[0]
        with zf.open(member, "r") as raw:
            text = io.TextIOWrapper(raw, encoding="utf-8-sig", newline="")
            return text.read().splitlines()


def parse_aemo_csv(csv_lines: Iterable[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Parse AEMO's interleaved DispatchIS CSV into REGIONSUM and PRICE dataframes."""

    regionsum_cols: list[str] | None = None
    price_cols: list[str] | None = None
    regionsum_data: list[list[str]] = []
    price_data: list[list[str]] = []

    reader = csv.reader(csv_lines)

    for row in reader:
        if not row:
            continue

        row_type = row[0].strip().upper()

        if row_type == "I":
            if len(row) < 5:
                continue

            table_name = row[2].strip().upper()
            cols = [c.strip() for c in row[4:]]

            if table_name == "REGIONSUM":
                regionsum_cols = cols
            elif table_name == "PRICE":
                price_cols = cols

        elif row_type == "D":
            if len(row) < 5:
                continue

            table_name = row[2].strip().upper()
            values = row[4:]

            if table_name == "REGIONSUM":
                regionsum_data.append(values)
            elif table_name == "PRICE":
                price_data.append(values)

    if regionsum_cols is None:
        raise ValueError("Could not find REGIONSUM header in AEMO CSV.")
    if price_cols is None:
        raise ValueError("Could not find PRICE header in AEMO CSV.")

    df_rs = pd.DataFrame(regionsum_data, columns=regionsum_cols)
    df_dp = pd.DataFrame(price_data, columns=price_cols)

    return df_rs, df_dp


def process_and_join_data(
    df_rs: pd.DataFrame,
    df_dp: pd.DataFrame,
    region_id: str = "SA1",
) -> pd.DataFrame:
    """Filter for SA1, INTERVENTION=0, and join the two tables."""

    rs_required = [
        "SETTLEMENTDATE",
        "RUNNO",
        "REGIONID",
        "INTERVENTION",
        "TOTALDEMAND",
        "DISPATCHABLEGENERATION",
        "DEMANDFORECAST",
    ]
    dp_required = [
        "SETTLEMENTDATE",
        "RUNNO",
        "REGIONID",
        "INTERVENTION",
        "RRP",
    ]

    missing_rs = [c for c in rs_required if c not in df_rs.columns]
    missing_dp = [c for c in dp_required if c not in df_dp.columns]

    if missing_rs:
        raise KeyError(f"Missing REGIONSUM columns: {missing_rs}")
    if missing_dp:
        raise KeyError(f"Missing PRICE columns: {missing_dp}")

    region_id = region_id.strip().upper()

    df_rs_clean = df_rs[rs_required].copy()
    df_dp_clean = df_dp[dp_required].copy()

    for df in (df_rs_clean, df_dp_clean):
        df["SETTLEMENTDATE"] = pd.to_datetime(df["SETTLEMENTDATE"], errors="coerce")
        df["REGIONID"] = df["REGIONID"].astype(str).str.strip().str.upper()
        df["INTERVENTION"] = df["INTERVENTION"].astype(str).str.strip()
        df["RUNNO"] = pd.to_numeric(df["RUNNO"], errors="coerce")

    df_rs_filtered = df_rs_clean[(df_rs_clean["REGIONID"] == region_id) & (df_rs_clean["INTERVENTION"] == "0")].copy()

    df_dp_filtered = df_dp_clean[(df_dp_clean["REGIONID"] == region_id) & (df_dp_clean["INTERVENTION"] == "0")].copy()

    final_df = pd.merge(
        df_rs_filtered,
        df_dp_filtered,
        on=["SETTLEMENTDATE", "RUNNO", "REGIONID", "INTERVENTION"],
        how="inner",
        suffixes=("_RS", "_PRICE"),
    )

    if final_df.empty:
        raise ValueError(f"No matching SA1 rows found for INTERVENTION=0 in {region_id}.")

    final_df = final_df.sort_values(["SETTLEMENTDATE", "RUNNO"]).reset_index(drop=True)

    return final_df


def parse_dispatchis_zip(zip_path: Path, region: str = "SA1") -> list[DispatchRecord]:
    df_rs, df_dp = parse_aemo_csv(get_csv_data(zip_path))
    joined = process_and_join_data(df_rs, df_dp, region_id=region)

    records: list[DispatchRecord] = []
    for _, row in joined.iterrows():
        settlement = row["SETTLEMENTDATE"]
        if pd.isna(settlement):
            continue
        if hasattr(settlement, "isoformat"):
            if settlement.tzinfo is None:
                settlement = settlement.tz_localize(NEM_TZ)
            settlement_value = settlement.isoformat()
        else:
            settlement_value = str(settlement)

        records.append(
            DispatchRecord(
                settlement_date=settlement_value,
                region_id=str(row["REGIONID"]),
                total_demand=float(row["TOTALDEMAND"]) if pd.notna(row["TOTALDEMAND"]) else None,
                dispatchable_generation=float(row["DISPATCHABLEGENERATION"]) if pd.notna(row["DISPATCHABLEGENERATION"]) else None,
                dispatchable_forecast=float(row["DEMANDFORECAST"]) if pd.notna(row["DEMANDFORECAST"]) else None,
                rrp=float(row["RRP"]) if pd.notna(row["RRP"]) else None,
                intervention=0,
                raw=row.to_dict(),
            )
        )

    return records


# records_to_rows removed because processed JSON output is no longer written in-memory-only pipeline
