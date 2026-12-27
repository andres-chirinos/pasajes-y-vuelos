#!/usr/bin/env python3
"""Backward-compatible wrapper delegating data condensation to ``pasajes_y_vuelos.transform``."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Sequence

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
DATA_DIR = PROJECT_DIR / "data"

_SRC_DIR = PROJECT_DIR / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from pasajes_y_vuelos.transform import reconcile  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)


def condense() -> None:
    """Delegate reconciliation to ``pasajes_y_vuelos.transform.reconcile``."""
    res = reconcile(
        raw_dir=DATA_DIR / "raw",
        reference_dir=DATA_DIR / "reference",
        processed_dir=DATA_DIR / "processed",
    )
    totals = res.report["totals"]
    logging.info(
        "Reconciliación completada vía condense_data.py: %d filas -> %s",
        totals["input_rows"],
        res.report_path,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Wrapper retrocompatible que delega la reconciliación de datos crudos "
            "a pasajes_y_vuelos.transform.reconcile."
        ),
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    build_parser().parse_args(argv)
    try:
        condense()
    except (FileNotFoundError, EnvironmentError, PermissionError, ValueError, RuntimeError) as exc:
        raise SystemExit(str(exc)) from exc
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
