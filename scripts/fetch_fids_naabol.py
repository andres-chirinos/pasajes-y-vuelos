#!/usr/bin/env python3
"""Backward-compatible CLI wrapper around ``pasajes_y_vuelos.extract`` (NAABOL FIDS)."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
_SRC_DIR = PROJECT_DIR / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from pasajes_y_vuelos.extract import (  # noqa: E402
    BOLIVIA_TZ,
    DEFAULT_MAX_ATTEMPTS as MAX_FETCH_ATTEMPTS,
    DEFAULT_REQUEST_TIMEOUT as REQUEST_TIMEOUT,
    FIDS_RAW_COLUMNS as COLUMNAS_ORDEN,
    NAABOL_BASE_URL as BASE_URL,
    NAABOL_SESSION_URL as SESSION_URL,
    _build_naabol_session,
    fetch_fids_live,
    get_active_fids_airports,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

REFERENCE_DIR = PROJECT_DIR / "data" / "reference"
AEROPUERTOS = get_active_fids_airports(REFERENCE_DIR)
session = _build_naabol_session(verify_tls=True)


def init_session() -> None:
    try:
        session.get(SESSION_URL, timeout=REQUEST_TIMEOUT)
    except Exception as exc:
        logging.warning("No se pudieron obtener cookies iniciales: %s", exc)


def _get_data(aero: str, tipo: str, now_str: str) -> list[dict]:
    df = fetch_fids_live(
        airports=[aero],
        session=session,
        now=datetime.strptime(now_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=BOLIVIA_TZ),
    )
    if df.empty:
        return []
    sub = df[df["TIPO_OPERACION"] == tipo]
    return sub.to_dict(orient="records")


def get_all_fids_data(now_str: str) -> pd.DataFrame:
    dt = datetime.strptime(now_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=BOLIVIA_TZ)
    return fetch_fids_live(airports=AEROPUERTOS, session=session, now=dt)


def format_columns(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    out = df.copy()
    for col in out.columns:
        out[col] = out[col].astype(str).str.strip().replace(["nan", "None", "<NA>"], "")
    cols = [c for c in COLUMNAS_ORDEN if c in out.columns]
    return out[cols]


def consolidate(df: pd.DataFrame, data_dir: Path) -> pd.DataFrame:
    oldf = pd.DataFrame(columns=COLUMNAS_ORDEN)
    for cand in (
        data_dir / "vuelos_fids_naabol.parquet",
        PROJECT_DIR / "vuelos_fids_naabol.parquet",
        data_dir / "vuelos_fids_naabol.csv",
    ):
        if cand.exists() and oldf.empty:
            try:
                oldf = pd.read_parquet(cand) if cand.suffix == ".parquet" else pd.read_csv(cand, dtype=str)
                break
            except Exception as exc:
                logging.warning("No se pudo leer archivo previo %s: %s", cand, exc)

    oldf = format_columns(oldf)
    df = format_columns(df)
    compare_cols = ["FECHA_HORA_FORMAT", "AEROPUERTO", "TIPO_OPERACION", "NRO_VUELO"]
    joined = pd.concat([oldf, df], axis=0, ignore_index=True).drop_duplicates()
    finaldf = joined.drop_duplicates(subset=compare_cols, keep="last")
    finaldf = finaldf.sort_values(
        ["FECHA_HORA_FORMAT", "AEROPUERTO", "NRO_VUELO"]
    ).reset_index(drop=True)
    return format_columns(finaldf)


def save_dataframe(
    df: pd.DataFrame,
    base_filename: str,
    data_dir: Path,
    execution_id: str,
    output_formats: list[str],
) -> None:
    if df.empty:
        logging.info("No hay datos para guardar en %s", base_filename)
        return
    for fmt in output_formats:
        fmt_clean = fmt.strip().lower()
        filename = (
            f"{base_filename}_{execution_id}.{fmt_clean}"
            if execution_id
            else f"{base_filename}.{fmt_clean}"
        )
        filepath = data_dir / filename
        if fmt_clean == "csv":
            df.to_csv(filepath, index=False, encoding="utf-8", lineterminator="\n")
        elif fmt_clean == "parquet":
            df.to_parquet(filepath, index=False)
        elif fmt_clean in ("xlsx", "excel"):
            df.to_excel(
                filepath,
                index=False,
                columns=[c for c in COLUMNAS_ORDEN if c in df.columns],
            )
        else:
            logging.warning("Formato no soportado: %s", fmt_clean)


def actualizar(
    data_dir: Path | None = None,
    output_formats: list[str] | None = None,
    execution_id: str = "",
) -> pd.DataFrame:
    resolved_dir = data_dir if data_dir is not None else PROJECT_DIR / "data"
    resolved_dir.mkdir(parents=True, exist_ok=True)
    formats = output_formats if output_formats is not None else ["parquet", "csv"]
    now_str = datetime.now(BOLIVIA_TZ).strftime("%Y-%m-%d %H:%M:%S")
    data = get_all_fids_data(now_str)
    tabla = consolidate(data, resolved_dir)
    save_dataframe(
        df=tabla,
        base_filename="vuelos_fids_naabol",
        data_dir=resolved_dir,
        execution_id=execution_id,
        output_formats=formats,
    )
    return tabla


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extrae itinerarios FIDS de NAABOL, consolida y guarda en formatos especificados."
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=PROJECT_DIR / "data",
        help="Directorio donde guardar los datos. Default: data/",
    )
    parser.add_argument(
        "--format",
        type=str,
        default="parquet,csv",
        help="Formatos de salida separados por coma (csv, parquet, xlsx). Default: parquet,csv",
    )
    parser.add_argument(
        "--append-timestamp",
        action="store_true",
        help="Añadir marca de tiempo al nombre del archivo de salida.",
    )
    args = parser.parse_args()

    execution_id = datetime.now().strftime("%Y%m%d_%H%M%S") if args.append_timestamp else ""
    output_formats = [f.strip().lower() for f in args.format.split(",")]
    try:
        actualizar(
            data_dir=args.data_dir,
            output_formats=output_formats,
            execution_id=execution_id,
        )
        logging.info("Extracción de FIDS completada exitosamente.")
    except Exception as exc:
        sys.exit(f"Error al obtener o procesar itinerarios FIDS NAABOL: {exc}")


if __name__ == "__main__":
    main()
