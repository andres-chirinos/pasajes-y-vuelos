#!/usr/bin/env python3
"""Backward-compatible CLI wrapper around ``pasajes_y_vuelos.extract`` (TodoPasaje)."""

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
    DEFAULT_REQUEST_DELAY as REQUEST_DELAY,
    DEFAULT_REQUEST_TIMEOUT as REQUEST_TIMEOUT,
    PASAJES_RAW_COLUMNS as COLUMNAS_ORDEN,
    TODOPASAJE_AUTH_URL as AUTH_URL,
    TODOPASAJE_BUS_URL as BUS_URL,
    TODOPASAJE_BUS_WINDOWS_URL as BUS_WINDOWS_URL,
    TODOPASAJE_CITIES_URL as CITIES_URL,
    TODOPASAJE_FLIGHTS_URL as FLIGHTS_URL,
    _build_todopasaje_session,
    build_bandas_tarifarias_buses_list,
    build_tarifas_referencia_vuelos_dict,
    fetch_buses_for_date,
    fetch_flights_for_date,
    fetch_pasajes_live,
    obtener_rutas_flota,
    obtener_token_todopasaje,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

REFERENCE_DIR = PROJECT_DIR / "data" / "reference"
TARIFAS_REFERENCIA_VUELOS = build_tarifas_referencia_vuelos_dict(REFERENCE_DIR)
BANDAS_TARIFARIAS_BUSES = build_bandas_tarifarias_buses_list(REFERENCE_DIR)
RUTAS_VUELOS = list(TARIFAS_REFERENCIA_VUELOS.keys())
RUTAS_FLOTA = obtener_rutas_flota(REFERENCE_DIR)

session = _build_todopasaje_session(verify_tls=True)


def obtener_token() -> str | None:
    return obtener_token_todopasaje(session=session)


def get_flights_data(token: str, target_date: str, now_str: str, rutas_vuelos):
    return fetch_flights_for_date(token, target_date, now_str, rutas_vuelos, session=session)


def get_bus_data(token: str, target_date: str, now_str: str, rutas_flota):
    return fetch_buses_for_date(token, target_date, now_str, rutas_flota, session=session)


def get_all_pasajes_data(now: datetime, days_ahead: int = 3) -> pd.DataFrame:
    return fetch_pasajes_live(
        days=days_ahead,
        rutas_vuelos=RUTAS_VUELOS,
        rutas_flota=RUTAS_FLOTA,
        reference_dir=REFERENCE_DIR,
        session=session,
        now=now,
    )


def format_columns(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    out = df.copy()
    for col in out.columns:
        if col in ("precio_bob", "precio_max_bob", "precio_minimo_bob"):
            out[col] = pd.to_numeric(out[col], errors="coerce").fillna(0.0)
        else:
            out[col] = out[col].astype(str).str.strip().replace(["nan", "None", "<NA>"], "")
    cols = [c for c in COLUMNAS_ORDEN if c in out.columns]
    return out[cols]


def consolidate(df: pd.DataFrame, data_dir: Path) -> pd.DataFrame:
    oldf = pd.DataFrame(columns=COLUMNAS_ORDEN)
    for cand in (
        data_dir / "vuelos_pasajes.parquet",
        PROJECT_DIR / "vuelos_pasajes.parquet",
        data_dir / "vuelos_pasajes.csv",
    ):
        if cand.exists() and oldf.empty:
            try:
                oldf = pd.read_parquet(cand) if cand.suffix == ".parquet" else pd.read_csv(cand, dtype=str)
                break
            except Exception as exc:
                logging.warning("No se pudo leer archivo previo %s: %s", cand, exc)

    oldf = format_columns(oldf)
    df = format_columns(df)
    compare_cols = [
        "tipo_transporte",
        "fecha_salida",
        "origen_codigo",
        "destino_codigo",
        "empresa_aerolinea",
        "numero_vuelo_bus",
        "fecha_hora_salida",
        "es_escala",
    ]
    joined = pd.concat([oldf, df], axis=0, ignore_index=True).drop_duplicates()
    finaldf = joined.drop_duplicates(subset=compare_cols, keep="last")
    finaldf = finaldf.sort_values(
        ["fecha_salida", "tipo_transporte", "origen_codigo", "fecha_hora_salida"]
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
    days_ahead: int = 3,
    execution_id: str = "",
) -> pd.DataFrame:
    resolved_dir = data_dir if data_dir is not None else PROJECT_DIR / "data"
    resolved_dir.mkdir(parents=True, exist_ok=True)
    formats = output_formats if output_formats is not None else ["parquet", "csv"]
    now = datetime.now(BOLIVIA_TZ)
    data = get_all_pasajes_data(now, days_ahead=days_ahead)
    tabla = consolidate(data, resolved_dir)
    save_dataframe(
        df=tabla,
        base_filename="vuelos_pasajes",
        data_dir=resolved_dir,
        execution_id=execution_id,
        output_formats=formats,
    )
    return tabla


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extrae pasajes aéreos y terrestres, consolida y guarda en formatos especificados."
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
        "--days",
        type=int,
        default=3,
        help="Número de días a consultar. Default: 3",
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
            days_ahead=args.days,
            execution_id=execution_id,
        )
        logging.info("Extracción de pasajes completada exitosamente.")
    except Exception as exc:
        sys.exit(f"Error al obtener o procesar pasajes y vuelos: {exc}")


if __name__ == "__main__":
    main()
