from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class DispatchRecord:
    settlement_date: str
    region_id: str
    total_demand: float | None = None
    dispatchable_generation: float | None = None
    dispatchable_forecast: float | None = None
    rrp: float | None = None
    intervention: int | None = None
    raw: dict[str, Any] | None = None


@dataclass(slots=True)
class PIWriteResult:
    tag: str
    success: bool
    message: str = ""
