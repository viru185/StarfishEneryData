from __future__ import annotations

from pathlib import Path

from loguru import logger


def configure_logging(
    log_path: Path,
    level: str = "INFO",
    rotation: str = "10 MB",
    retention: str = "14 days",
    compression: str = "zip",
    console_sink: bool = True,
) -> None:
    logger.remove()
    if console_sink:
        logger.add(
            sink=lambda msg: print(msg, end=""),
            level=level,
            colorize=True,
            backtrace=False,
            diagnose=False,
        )
    logger.add(
        str(log_path),
        level=level,
        rotation=rotation,
        retention=retention,
        compression=compression,
        enqueue=True,
        backtrace=False,
        diagnose=False,
    )
