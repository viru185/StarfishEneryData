from __future__ import annotations

import argparse
import traceback
from datetime import datetime, timezone

from loguru import logger

from src.config import PipelineConfig, ensure_dirs, load_config
from src.dispatchis import parse_dispatchis_zip
from src.logger import configure_logging
from src.nemweb import build_session, download_file, list_zip_files, pick_latest_file
from src.piwebapi import PIWebAPIClient


def run_pipeline(cfg: PipelineConfig, console_sink: bool = True) -> int:
    ensure_dirs(cfg)
    configure_logging(
        cfg.paths.log_path,
        level=cfg.logging.level,
        rotation=cfg.logging.rotation,
        retention=cfg.logging.retention,
        compression=cfg.logging.compression,
        console_sink=console_sink,
    )

    session = build_session()

    verify_ssl = bool(cfg.pi_web_api.verify_ssl)
    timeout = int(cfg.pi_web_api.timeout_seconds)

    try:
        filenames = list_zip_files(session, cfg.app.source_url, timeout=timeout, verify_ssl=verify_ssl)
        if not filenames:
            logger.warning("No zip files found at {}", cfg.app.source_url)
            return 1

        latest = pick_latest_file(filenames)
        if latest is None:
            logger.error("Unable to determine latest file from the available list")
            return 1

        logger.info("Selected file: {}", latest)
        downloaded = download_file(
            session,
            cfg.app.source_url,
            latest,
            cfg.paths.output_dir / "raw",
            timeout=timeout,
            verify_ssl=verify_ssl,
        )

        records = parse_dispatchis_zip(downloaded.local_path, region=cfg.app.region)
        logger.debug("Parsed records: {}", records)
        if not records:
            logger.warning("No records found for region {} in {}", cfg.app.region, downloaded.filename)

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
                                "timestamp": timestamp,
                                "value": value,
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

                logger.debug(f"PI write log: {write_log}")

        return 0

    except Exception as exc:
        logger.exception("Pipeline failed")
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
