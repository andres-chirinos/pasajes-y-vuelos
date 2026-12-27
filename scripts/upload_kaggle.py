#!/usr/bin/env python3
"""Backward-compatible CLI wrapper around ``pasajes_y_vuelos.kaggle``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
_SRC_DIR = PROJECT_DIR / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from pasajes_y_vuelos.kaggle import (  # noqa: E402
    _load_dotenv,
    _resolve_credentials,
    _write_kaggle_json,
    publish,
    resolve_kaggle_id,
    upload_dataset,
)


def _resolve_kaggle_id(args: argparse.Namespace) -> str:
    return resolve_kaggle_id(args.kaggle_id, args.repo_root)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Sube un directorio a Kaggle como nueva versión de dataset.",
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=Path("output"),
        help="Directorio a subir. Default: output",
    )
    parser.add_argument(
        "--kaggle-id",
        type=str,
        default=None,
        help="ID del dataset en Kaggle (ej: sociest/transporte). "
        "Si no se especifica, se lee de dataset-metadata.json.",
    )
    parser.add_argument(
        "--version-message",
        type=str,
        default="automatic update",
        help="Mensaje de versión. Default: 'automatic update'",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=PROJECT_DIR,
        help=f"Raíz del repositorio. Default: {PROJECT_DIR}",
    )
    parser.add_argument(
        "--skip-upload",
        action="store_true",
        help="Solo valida credenciales y argumentos; no sube nada.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    try:
        upload_dataset(
            input_dir=args.input_dir,
            kaggle_id=args.kaggle_id,
            version_message=args.version_message,
            repo_root=args.repo_root,
            skip_upload=args.skip_upload,
        )
    except (FileNotFoundError, EnvironmentError, PermissionError, ValueError, RuntimeError) as exc:
        raise SystemExit(str(exc)) from exc


__all__ = [
    "_load_dotenv",
    "_resolve_credentials",
    "_resolve_kaggle_id",
    "_write_kaggle_json",
    "main",
    "parse_args",
    "publish",
]

if __name__ == "__main__":
    main()
