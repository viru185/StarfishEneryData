from __future__ import annotations

import csv
import io
import zipfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

from loguru import logger

from src.models import DispatchRecord

KNOWN_TABLES = {"DISPATCHREGIONSUM", "DISPATCHPRICE"}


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


def _find_col_index(columns: list[str], candidates: list[str]) -> int | None:
    normalized = [_normalize_col(c) for c in columns]
    for cand in candidates:
        nc = _normalize_col(cand)
        if nc in normalized:
            return normalized.index(nc)
    return None


def parse_dispatchis_zip(zip_path: Path, region: str = "SA1") -> list[DispatchRecord]:
    records: list[DispatchRecord] = []
    current_table: str | None = None
    current_columns: list[str] = []
    region = region.upper().strip()

    with zipfile.ZipFile(zip_path, "r") as zf:
        csv_members = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if not csv_members:
            raise ValueError(f"No CSV found in {zip_path.name}")
        member = csv_members[0]
        with zf.open(member, "r") as raw:
            text = io.TextIOWrapper(raw, encoding="utf-8-sig", newline="")
            reader = csv.reader(text)
            for row in reader:
                if not row:
                    continue
                row_type = row[0].strip().upper()

                if row_type == "I":
                    current_table, table_idx = _detect_table_name(row)
                    if current_table is None:
                        current_columns = []
                        continue
                    # assume columns follow the table name; if not, use everything after the row type
                    if table_idx is not None and table_idx + 1 < len(row):
                        current_columns = [c for c in row[table_idx + 1 :] if c.strip()]
                    else:
                        current_columns = [c for c in row[1:] if c.strip()]
                    logger.debug("Detected table {} with {} columns", current_table, len(current_columns))
                    continue

                if row_type != "D" or current_table not in KNOWN_TABLES or not current_columns:
                    continue

                # Row layout varies a bit between MMS CSV forms. Try the most common layouts first.
                if len(row) == len(current_columns):
                    data = row
                elif len(row) - 1 == len(current_columns):
                    data = row[1:]
                elif len(row) - 2 == len(current_columns):
                    data = row[2:]
                else:
                    # fall back to the longest matching suffix
                    data = row[-len(current_columns) :] if len(row) > len(current_columns) else row

                values = {current_columns[i]: data[i] if i < len(data) else "" for i in range(len(current_columns))}
                norm = {_normalize_col(k): v for k, v in values.items()}

                settlement = norm.get("SETTLEMENTDATE")
                region_id = (norm.get("REGIONID") or "").strip().upper()

                if not settlement or not region_id:
                    continue
                if region_id != region:
                    continue

                intervention = _parse_int(norm.get("INTERVENTION"))
                if intervention is not None and intervention != 0:
                    continue

                if current_table == "DISPATCHREGIONSUM":
                    rec = DispatchRecord(
                        settlement_date=settlement.strip(),
                        region_id=region_id,
                        total_demand=_parse_number(norm.get("TOTALDEMAND")),
                        dispatchable_generation=_parse_number(norm.get("DISPATCHABLEGENERATION")),
                        dispatchable_forecast=_parse_number(norm.get("DEMANDFORECAST")),
                        intervention=intervention,
                        raw=values,
                    )
                    records.append(rec)

                elif current_table == "DISPATCHPRICE":
                    rrp = _parse_number(norm.get("RRP"))
                    # find existing record or create a stub to join later
                    found = None
                    for rec in records:
                        if rec.settlement_date == settlement.strip() and rec.region_id == region_id:
                            found = rec
                            break
                    if found is None:
                        found = DispatchRecord(settlement_date=settlement.strip(), region_id=region_id, raw={})
                        records.append(found)
                    found.rrp = rrp
                    if found.intervention is None:
                        found.intervention = intervention
                    if found.raw is None:
                        found.raw = {}
                    found.raw.update(values)

    # de-duplicate by settlement + region, keep latest row
    dedup: dict[tuple[str, str], DispatchRecord] = {}
    for rec in records:
        key = (rec.settlement_date, rec.region_id)
        existing = dedup.get(key)
        if existing is None:
            dedup[key] = rec
            continue
        # merge missing fields from existing/rec
        for field in ("total_demand", "dispatchable_generation", "dispatchable_forecast", "rrp", "intervention"):
            if getattr(existing, field) is None and getattr(rec, field) is not None:
                setattr(existing, field, getattr(rec, field))
        if existing.raw is None:
            existing.raw = rec.raw
        elif rec.raw:
            existing.raw.update(rec.raw)
    return sorted(dedup.values(), key=lambda r: r.settlement_date)


def records_to_rows(records: list[DispatchRecord]) -> list[dict[str, Any]]:
    return [asdict(r) for r in records]
