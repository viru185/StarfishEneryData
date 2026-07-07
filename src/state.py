from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(slots=True)
class PipelineState:
    last_filename: str | None = None
    last_settlement_date: str | None = None
    last_processed_at: str | None = None
    last_error: str | None = None


def load_state(path: Path) -> PipelineState:
    if not path.exists():
        return PipelineState()
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    return PipelineState(**{k: data.get(k) for k in PipelineState.__annotations__.keys()})


def save_state(path: Path, state: PipelineState) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(asdict(state), fh, indent=2, sort_keys=True)
