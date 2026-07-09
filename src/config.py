from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping


@dataclass(slots=True)
class AppConfig:
    region: str = "SA1"
    source_url: str = "https://nemweb.com.au/Reports/CURRENT/DispatchIS_Reports/"
    archive_url: str = "https://nemweb.com.au/Reports/ARCHIVE/DispatchIS_Reports/"
    poll_latest_only: bool = True
    max_downloads_per_run: int = 1
    poll_interval_seconds: int = 300


@dataclass(slots=True)
class PathConfig:
    output_dir: Path = Path("output")
    log_path: Path = Path("logs/app.log")


@dataclass(slots=True)
class LoggingConfig:
    level: str = "INFO"
    rotation: str = "10 MB"
    retention: str = "14 days"
    compression: str = "zip"


@dataclass(slots=True)
class PiWebApiConfig:
    base_url: str = ""
    verify_ssl: bool = False
    timeout_seconds: int = 30
    username: str = ""
    password: str = ""
    pi_server: str = ""
    point_path_template: str = r"\\{pi_server}\{point_name}"
    search_mode: str = "path"
    write_mode: str = "single_value"


@dataclass(slots=True)
class PipelineConfig:
    app: AppConfig = field(default_factory=AppConfig)
    paths: PathConfig = field(default_factory=PathConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    pi_web_api: PiWebApiConfig = field(default_factory=PiWebApiConfig)
    tags: dict[str, str] = field(default_factory=dict)


def _merge_section(section: Mapping[str, Any], target: Any) -> Any:
    for key, value in section.items():
        if hasattr(target, key):
            current = getattr(target, key)
            if isinstance(current, Path) and value is not None:
                setattr(target, key, Path(os.path.expandvars(str(value))))
            else:
                setattr(target, key, value)
    return target


def load_config(path: str | Path) -> PipelineConfig:
    path = Path(path)
    with path.open("rb") as fh:
        raw = tomllib.load(fh)

    cfg = PipelineConfig()

    if "app" in raw:
        _merge_section(raw["app"], cfg.app)
    if "paths" in raw:
        _merge_section(raw["paths"], cfg.paths)
        # The SCM starts the Windows service with cwd = System32, not the
        # config file's folder, so relative paths must be resolved against
        # the config file itself rather than the process cwd.
        config_dir = path.resolve().parent
        if not cfg.paths.output_dir.is_absolute():
            cfg.paths.output_dir = (config_dir / cfg.paths.output_dir).resolve()
        if not cfg.paths.log_path.is_absolute():
            cfg.paths.log_path = (config_dir / cfg.paths.log_path).resolve()
    if "logging" in raw:
        _merge_section(raw["logging"], cfg.logging)
    if "pi_web_api" in raw:
        _merge_section(raw["pi_web_api"], cfg.pi_web_api)

    tags = raw.get("tags", {})
    if isinstance(tags, dict):
        cfg.tags = {str(k): str(v) for k, v in tags.items()}

    return cfg


def ensure_dirs(cfg: PipelineConfig) -> None:
    cfg.paths.output_dir.mkdir(parents=True, exist_ok=True)
    cfg.paths.log_path.parent.mkdir(parents=True, exist_ok=True)
