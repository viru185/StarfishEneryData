from __future__ import annotations

import argparse
import json
import shutil
import traceback
from datetime import datetime, timezone
from pathlib import Path

from loguru import logger

from src.config import PipelineConfig, ensure_dirs, load_config
from src.dispatchis import parse_dispatchis_zip, records_to_rows
from src.logger import configure_logging
from src.nemweb import build_session, download_file, list_zip_files, pick_latest_file
from src.piwebapi import PIWebAPIClient
from src.state import PipelineState, load_state, save_state


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")


def run_pipeline(cfg: PipelineConfig) -> int:
    ensure_dirs(cfg)
    configure_logging(
        cfg.paths.log_path,
        level=cfg.logging.level,
        rotation=cfg.logging.rotation,
        retention=cfg.logging.retention,
        compression=cfg.logging.compression,
    )

    state = load_state(cfg.paths.state_path)
    logger.info("Loaded state: {}", state)

    session = build_session()

    verify_ssl = bool(cfg.pi_web_api.verify_ssl)
    timeout = int(cfg.pi_web_api.timeout_seconds)

    try:
        filenames = list_zip_files(session, cfg.app.source_url, timeout=timeout, verify_ssl=verify_ssl)
        if not filenames:
            logger.warning("No zip files found at {}", cfg.app.source_url)
            state.last_error = "No zip files found"
            state.last_processed_at = datetime.now(timezone.utc).isoformat()
            save_state(cfg.paths.state_path, state)
            return 1

        already_processed = {state.last_filename} if state.last_filename else set()
        latest = pick_latest_file(filenames, already_processed=already_processed)
        if latest is None:
            logger.info("No new files to process")
            state.last_processed_at = datetime.now(timezone.utc).isoformat()
            save_state(cfg.paths.state_path, state)
            return 0

        logger.info("Selected file: {}", latest)
        downloaded = download_file(
            session,
            cfg.app.source_url,
            latest,
            cfg.paths.output_dir / "raw",
            timeout=timeout,
            verify_ssl=verify_ssl,
        )

        staged_copy = cfg.paths.staging_dir / downloaded.filename
        shutil.copy2(downloaded.local_path, staged_copy)

        records = parse_dispatchis_zip(downloaded.local_path, region=cfg.app.region)
        if not records:
            logger.warning("No records found for region {} in {}", cfg.app.region, downloaded.filename)

        rows = records_to_rows(records)
        _write_json(
            cfg.paths.output_dir / "processed" / f"{downloaded.local_path.stem}.json",
            {
                "source_file": downloaded.filename,
                "region": cfg.app.region,
                "record_count": len(rows),
                "records": rows,
            },
        )

        # Keep only rows where we have all fields we want to write.
        write_candidates = [
            r
            for r in records
            if r.rrp is not None
            or r.total_demand is not None
            or r.dispatchable_generation is not None
            or r.dispatchable_forecast is not None
            or r.region_id
        ]

        client = PIWebAPIClient(
            base_url=cfg.pi_web_api.base_url,
            verify_ssl=cfg.pi_web_api.verify_ssl,
            timeout_seconds=cfg.pi_web_api.timeout_seconds,
            username=cfg.pi_web_api.username,
            password=cfg.pi_web_api.password,
            pi_server=cfg.pi_web_api.pi_server,
            point_path_template=cfg.pi_web_api.point_path_template,
        )

        if not cfg.tags:
            logger.warning("No tags configured; skipping PI Web API writes")
        else:
            # Write the latest record only, because the source file is a 5-minute snapshot.
            latest_record = write_candidates[-1] if write_candidates else None
            if latest_record is None:
                logger.warning("No usable record to write")
            else:
                timestamp = latest_record.settlement_date

                values = {
                    cfg.tags.get("settlement_date", "settlement_date"): latest_record.settlement_date,
                    cfg.tags.get("total_demand", "total_demand"): latest_record.total_demand,
                    cfg.tags.get("dispatchable_generation", "dispatchable_generation"): latest_record.dispatchable_generation,
                    cfg.tags.get("dispatchable_forecast", "dispatchable_forecast"): latest_record.dispatchable_forecast,
                    cfg.tags.get("region_id", "region_id"): latest_record.region_id,
                    cfg.tags.get("rrp", "rrp"): latest_record.rrp,
                }

                write_log = []
                for tag, value in values.items():
                    if value is None:
                        logger.warning("Skipping {} because value is None", tag)
                        continue
                    # If the point name is configured, write directly.
                    # If the tag value is already a full path, the PIWebAPI client can still resolve it if your template maps that way.
                    try:
                        result = client.write_point(tag, value, timestamp=timestamp)
                        write_log.append(
                            {
                                "tag": tag,
                                "success": result.success,
                                "message": result.message,
                            }
                        )
                        if result.success:
                            logger.info("Wrote {} successfully", tag)
                        else:
                            logger.error("Failed to write {}: {}", tag, result.message)
                    except Exception as exc:
                        msg = f"{type(exc).__name__}: {exc}"
                        write_log.append({"tag": tag, "success": False, "message": msg})
                        logger.exception("Failed to write {}", tag)

                _write_json(
                    cfg.paths.output_dir / "processed" / f"{downloaded.local_path.stem}_write_log.json",
                    {
                        "source_file": downloaded.filename,
                        "region": cfg.app.region,
                        "settlement_date": timestamp,
                        "write_log": write_log,
                    },
                )

        state.last_filename = downloaded.filename
        state.last_settlement_date = records[-1].settlement_date if records else state.last_settlement_date
        state.last_processed_at = datetime.now(timezone.utc).isoformat()
        state.last_error = None
        save_state(cfg.paths.state_path, state)
        return 0

    except Exception as exc:
        logger.exception("Pipeline failed")
        state.last_error = f"{type(exc).__name__}: {exc}"
        state.last_processed_at = datetime.now(timezone.utc).isoformat()
        save_state(cfg.paths.state_path, state)
        error_path = cfg.paths.output_dir / "error" / f"error_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.txt"
        error_path.parent.mkdir(parents=True, exist_ok=True)
        error_path.write_text("".join(traceback.format_exception(exc)), encoding="utf-8")
        return 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="DispatchIS -> SA1 -> PI Web API pipeline")
    p.add_argument("--config", required=True, help="Path to TOML config file")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg = load_config(args.config)
    return run_pipeline(cfg)


if __name__ == "__main__":
    main()
