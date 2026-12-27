#!/usr/bin/env python3
"""Backward-compatible wrapper delegating dashboard sync to ``pasajes_y_vuelos.explorer``."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Sequence

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
DATA_DIR = PROJECT_DIR / "data"
DOCS_DIR = PROJECT_DIR / "docs"
OUTPUT_JSON = DOCS_DIR / "data_dashboard.json"

_SRC_DIR = PROJECT_DIR / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from pasajes_y_vuelos.explorer import sync_dashboard  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)


def _find_parquet(filename: str) -> Path | None:
    for candidate in (
        DATA_DIR / "processed" / filename,
        DATA_DIR / filename,
        PROJECT_DIR / filename,
    ):
        if candidate.exists():
            return candidate
    return None


def build_dataset() -> None:
    """Delegate dashboard data sync to ``pasajes_y_vuelos.explorer.sync_dashboard``."""
    try:
        sync_dashboard(
            data_dir=DATA_DIR,
            knowledge_dir=PROJECT_DIR / "knowledge",
            output_dir=PROJECT_DIR / "dashboard" / "public" / "data",
        )
    except NotImplementedError as exc:
        logging.warning("build_dashboard_dataset.py está deprecado: %s", exc)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Wrapper retrocompatible que delega la sincronización de datos del "
            "explorador público a pasajes_y_vuelos.explorer.sync_dashboard."
        ),
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    build_parser().parse_args(argv)
    try:
        build_dataset()
    except (FileNotFoundError, EnvironmentError, PermissionError, ValueError, RuntimeError) as exc:
        raise SystemExit(str(exc)) from exc
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
