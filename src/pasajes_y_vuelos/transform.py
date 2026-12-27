"""Reconciliation, normalization, 1:0 quarantine, Parquet parity, and SHA-256 reporting."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from pasajes_y_vuelos.extract import (
    FIDS_RAW_COLUMNS,
    PASAJES_RAW_COLUMNS,
    _resolve_reference_dir,
    load_aeropuertos_naabol,
    load_nodos_transporte,
)

INE_CODE_RE = re.compile(r"^0[1-9]$")
SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
ESCALAS_COUNT_RE = re.compile(r"^(\d+)\s+escala", re.IGNORECASE)

FIDS_ARROW_SCHEMA = pa.schema(
    [
        pa.field("fecha_consulta", pa.string(), nullable=False),
        pa.field("AEROPUERTO", pa.string(), nullable=False),
        pa.field("TIPO_OPERACION", pa.string(), nullable=False),
        pa.field("FECHA_HORA_FORMAT", pa.string(), nullable=True),
        pa.field("FECHA", pa.string(), nullable=True),
        pa.field("FECHA_HORA", pa.string(), nullable=True),
        pa.field("NRO_VUELO", pa.string(), nullable=True),
        pa.field("NOMBRE_AEROLINEA", pa.string(), nullable=True),
        pa.field("ID_EMPRESA", pa.string(), nullable=True),
        pa.field("RUTA0", pa.string(), nullable=True),
        pa.field("HORA_ESTIMADA", pa.string(), nullable=True),
        pa.field("HORA_REAL", pa.string(), nullable=True),
        pa.field("NRO_PUERTA", pa.string(), nullable=True),
        pa.field("OBSERVACION", pa.string(), nullable=True),
        pa.field("OBSERVACION_INGLES", pa.string(), nullable=True),
        pa.field("COD_COMENTARIO", pa.string(), nullable=True),
        pa.field("IDDW_ITINERARIO", pa.string(), nullable=True),
        pa.field("ID_ITINERARIO", pa.string(), nullable=True),
        pa.field("CORRELATIVO", pa.string(), nullable=True),
        pa.field("aeropuerto_canonico", pa.string(), nullable=True),
        pa.field("aeropuerto_iata", pa.string(), nullable=True),
        pa.field("codigo_ine_aeropuerto", pa.string(), nullable=True),
        pa.field("ruta_raw", pa.string(), nullable=True),
        pa.field("codigo_ine_origen", pa.string(), nullable=True),
        pa.field("codigo_ine_destino", pa.string(), nullable=True),
        pa.field("estado_normalizado", pa.string(), nullable=False),
        pa.field("aerolinea_normalizada", pa.string(), nullable=True),
        pa.field("es_cuarentena", pa.bool_(), nullable=False),
        pa.field("motivo_cuarentena", pa.string(), nullable=True),
    ]
)

PASAJES_ARROW_SCHEMA = pa.schema(
    [
        pa.field("fecha_consulta", pa.string(), nullable=False),
        pa.field("tipo_transporte", pa.string(), nullable=False),
        pa.field("fecha_salida", pa.string(), nullable=False),
        pa.field("origen_codigo", pa.string(), nullable=False),
        pa.field("origen_nombre", pa.string(), nullable=True),
        pa.field("destino_codigo", pa.string(), nullable=False),
        pa.field("destino_nombre", pa.string(), nullable=True),
        pa.field("empresa_aerolinea", pa.string(), nullable=True),
        pa.field("codigo_empresa", pa.string(), nullable=True),
        pa.field("numero_vuelo_bus", pa.string(), nullable=True),
        pa.field("fecha_hora_salida", pa.string(), nullable=True),
        pa.field("fecha_hora_llegada", pa.string(), nullable=True),
        pa.field("categoria_cabina", pa.string(), nullable=True),
        pa.field("detalles_vehiculo", pa.string(), nullable=True),
        pa.field("escalas_duracion", pa.string(), nullable=True),
        pa.field("es_escala", pa.bool_(), nullable=False),
        pa.field("numero_escalas", pa.int64(), nullable=False),
        pa.field("precio_bob", pa.float64(), nullable=False),
        pa.field("precio_max_bob", pa.float64(), nullable=False),
        pa.field("precio_minimo_bob", pa.float64(), nullable=False),
        pa.field("modo_transporte", pa.string(), nullable=False),
        pa.field("categoria_normalizada", pa.string(), nullable=False),
        pa.field("codigo_ine_origen", pa.string(), nullable=True),
        pa.field("codigo_ine_destino", pa.string(), nullable=True),
        pa.field("corredor", pa.string(), nullable=True),
        pa.field("sin_tarifa_publicada", pa.bool_(), nullable=False),
        pa.field("es_cuarentena", pa.bool_(), nullable=False),
        pa.field("motivo_cuarentena", pa.string(), nullable=True),
    ]
)

FIDS_PROCESSED_COLUMNS: list[str] = list(FIDS_ARROW_SCHEMA.names)
PASAJES_PROCESSED_COLUMNS: list[str] = list(PASAJES_ARROW_SCHEMA.names)

PRIVATE_AIRSTRIPS: frozenset[str] = frozenset({"TOLDOS"})

# Matched BEFORE generic "-" multi-leg check so "PANAMA - TOCUMEN" is never misclassified!
INTERNATIONAL_FIDS_DESTINATIONS: frozenset[str] = frozenset(
    {
        "ASUNCION",
        "BOGOTA",
        "BOGOTA - EL DORADO",
        "BUENOS AIRES",
        "BUENOS AIRES - EZEIZA",
        "CARACAS",
        "CORDOBA",
        "CUIABA",
        "CUSCO",
        "CUZCO",
        "GUAYAQUIL",
        "IQUIQUE",
        "LIMA",
        "MADRID",
        "MENDOZA",
        "MEXICO",
        "MIAMI",
        "MONTEVIDEO",
        "PANAMA",
        "PANAMA - TOCUMEN",
        "PUNTA DEL ESTE",
        "QUITO",
        "RIO DE JANEIRO",
        "SANTIAGO",
        "SANTIAGO - ARTURO MERINO BENITEZ",
        "SANTIAGO DE CHILE",
        "SAO PAULO",
        "SAO PAULO - GUARULHOS",
    }
)

INTERNATIONAL_IATAS: frozenset[str] = frozenset(
    {
        "AEP",
        "ASU",
        "BOG",
        "CGB",
        "COR",
        "CUN",
        "CUZ",
        "EZE",
        "GIG",
        "GRU",
        "IQQ",
        "LIM",
        "MAD",
        "MDZ",
        "MEX",
        "MIA",
        "MVD",
        "PDP",
        "PTY",
        "SCL",
    }
)

ESTADO_MAP: dict[str, str] = {
    "": "SIN_ESTADO",
    "EN HORARIO": "EN_HORARIO",
    "ON TIME": "EN_HORARIO",
    "PRE-EMBARQUE": "PRE_EMBARQUE",
    "PREEMBARQUE": "PRE_EMBARQUE",
    "PREEMBARCANDO": "PRE_EMBARQUE",
    "PRE-BOARDING": "PRE_EMBARQUE",
    "PRE BOARDING": "PRE_EMBARQUE",
    "ABORDANDO": "ABORDANDO",
    "EMBARCANDO": "ABORDANDO",
    "BOARDING": "ABORDANDO",
    "CONFIRMADO": "CONFIRMADO",
    "CONFIRMED": "CONFIRMADO",
    "EN TIERRA": "EN_TIERRA",
    "ATERRIZO": "EN_TIERRA",
    "ARRIBO": "EN_TIERRA",
    "LANDED": "EN_TIERRA",
    "ARRIVED": "EN_TIERRA",
    "BAGGAGE": "EN_TIERRA",
    "APROXIMADO": "APROXIMADO",
    "APROX": "APROXIMADO",
    "ESTIMADO": "APROXIMADO",
    "APPROACHING": "APROXIMADO",
    "DEMORADO": "DEMORADO",
    "RETRASADO": "DEMORADO",
    "DELAYED": "DEMORADO",
    "CANCELADO": "CANCELADO",
    "CANCELLED": "CANCELADO",
    "CANCELED": "CANCELADO",
    "DESPEGADO": "DESPEGADO",
    "PARTIO": "DESPEGADO",
    "DEPARTED": "DESPEGADO",
}

AIRLINE_ALIAS_MAP: dict[str, str] = {
    "TAM EP": "TAM EP",
    "TAMEP": "TAM EP",
    "AEROVIAS DEL CONTINENTE AMERICANO": "AVIANCA",
    "AVIANCA": "AVIANCA",
    "LATAM": "LATAM AIRLINES",
    "LATAM AIRLINES": "LATAM AIRLINES",
    "LATAM AIRLINES GROUP": "LATAM AIRLINES",
    "GOL": "GOL LINHAS AEREAS",
    "GOL LINHAS AEREAS": "GOL LINHAS AEREAS",
    "GOL LINHAS AEREAS S/A": "GOL LINHAS AEREAS",
}


@dataclass(frozen=True)
class ReconciliationResult:
    """Result returned by :func:`reconcile`."""

    processed_dir: Path
    report_path: Path
    report: dict[str, Any]


# ---------------------------------------------------------------------------
# Pure normalization helpers
# ---------------------------------------------------------------------------


def fold_ascii_upper(value: Any) -> str:
    """Trim, collapse whitespace, strip accents, and uppercase a string token."""
    if value is None:
        return ""
    if isinstance(value, float) and math.isnan(value):
        return ""
    if pd.api.types.is_scalar(value) and bool(pd.isna(value)):
        return ""
    text = " ".join(str(value).strip().split())
    if text in ("nan", "None", "<NA>", "NaT"):
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    ascii_only = decomposed.encode("ascii", "ignore").decode("ascii")
    return ascii_only.upper()


def _normalize_hyphen_key(text: Any) -> str:
    """Fold to ASCII uppercase and normalize spacing around hyphens to ``' - '``."""
    return re.sub(r"\s*-\s*", " - ", fold_ascii_upper(text))


def assign_route_corridor(
    orig_corridor: str | None,
    dest_corridor: str | None,
) -> str:
    """Deterministically assign a mutually exclusive symmetric route corridor.

    Precedence: ``FRONTERA > NORTE > SUR > TRONCAL``. Returns ``""`` if either
    endpoint is unmapped/quarantined (never silently falls back to ``FRONTERA``).
    """
    if not orig_corridor or not dest_corridor:
        return ""
    pair = {orig_corridor.strip().upper(), dest_corridor.strip().upper()}
    if "FRONTERA" in pair:
        return "FRONTERA"
    if "NORTE" in pair:
        return "NORTE"
    if "SUR" in pair:
        return "SUR"
    if pair == {"TRONCAL"}:
        return "TRONCAL"
    return ""


def normalize_estado_fids(observacion: str, observacion_ingles: str) -> str:
    """Map NAABOL Spanish/English observation strings to canonical status enum."""
    obs_es = fold_ascii_upper(observacion)
    if obs_es:
        return ESTADO_MAP.get(obs_es, "OTRO")
    obs_en = fold_ascii_upper(observacion_ingles)
    if obs_en:
        return ESTADO_MAP.get(obs_en, "OTRO")
    return "SIN_ESTADO"


def normalize_aerolinea(raw_name: str) -> str:
    """Unify carrier naming variants across NAABOL FIDS and TodoPasaje."""
    folded = fold_ascii_upper(raw_name)
    if not folded:
        return ""
    return AIRLINE_ALIAS_MAP.get(folded, folded)


def normalize_categoria(raw_cat: str) -> tuple[str, bool]:
    """Return ``(categoria_normalizada, was_semicama_normalized)``."""
    folded = fold_ascii_upper(raw_cat)
    if not folded:
        return "SIN_CATEGORIA", False
    if folded in ("ECONOMICA", "ECONOMY"):
        return "ECONOMICA", False
    if folded == "NORMAL":
        return "NORMAL", False
    if folded in ("SEMI CAMA", "SEMI-CAMA"):
        return "SEMICAMA", True
    if folded == "SEMICAMA":
        return "SEMICAMA", False
    if folded == "CAMA":
        return "CAMA", False
    if folded in ("SUITE", "BUS CAMA SUITE"):
        return "SUITE", False
    return "SIN_CATEGORIA", False


def _clean_cell_str(value: Any) -> tuple[str, bool]:
    """Return ``(stripped_string, was_trimmed)`` treating null-like sentinels as ``""``."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "", False
    if pd.api.types.is_scalar(value) and bool(pd.isna(value)):
        return "", False
    raw = str(value)
    normalized = raw.replace("\r\n", "\n").replace("\r", "\n")
    stripped = normalized.strip()
    if stripped in ("nan", "None", "<NA>", "NaT"):
        return "", raw != ""
    return stripped, stripped != raw


def _parse_bool_optional(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    s = fold_ascii_upper(value)
    if s in ("TRUE", "1", "SI", "YES"):
        return True
    if s in ("FALSE", "0", "NO"):
        return False
    return None


_MAX_INT64 = (1 << 63) - 1


def _parse_int_optional(value: Any) -> int | None:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        if value > _MAX_INT64:
            return None
        return max(0, value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        try:
            ival = int(value)
        except (ValueError, OverflowError):
            return None
        if ival > _MAX_INT64:
            return None
        return max(0, ival)
    s = fold_ascii_upper(value)
    if not s:
        return None
    try:
        ival = int(s)
    except ValueError:
        try:
            fval = float(s)
            if not math.isfinite(fval):
                return None
            ival = int(fval)
        except (ValueError, OverflowError):
            return None
    if ival > _MAX_INT64:
        return None
    return max(0, ival)


def _parse_float_safe(value: Any) -> tuple[float, bool]:
    """Parse finite float >= 0.0; returns ``(value, was_coerced_from_invalid)``."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return 0.0, True
    if pd.api.types.is_scalar(value) and bool(pd.isna(value)):
        return 0.0, True
    if isinstance(value, bool):
        return 0.0, True
    if isinstance(value, (int, float)):
        try:
            val = float(value)
        except OverflowError:
            return 0.0, True
        if not math.isfinite(val) or val < 0.0:
            return 0.0, True
        return (0.0 if val == 0.0 else val), False
    s = str(value).strip()
    if not s or s in ("nan", "None", "<NA>", "NaT"):
        return 0.0, True
    try:
        val = float(s)
        if not math.isfinite(val) or val < 0.0:
            return 0.0, True
        return (0.0 if val == 0.0 else val), False
    except (ValueError, OverflowError):
        return 0.0, True


# ---------------------------------------------------------------------------
# Reference lookup builders
# ---------------------------------------------------------------------------


def _build_airport_lookups(
    reference_dir: Path,
) -> tuple[dict[str, dict[str, str]], dict[str, str]]:
    """Build ``(airport_lookup_by_token, domestic_ruta_to_ine)`` from ``aeropuertos_naabol.csv``."""
    df_airports = load_aeropuertos_naabol(reference_dir)
    airport_lookup: dict[str, dict[str, str]] = {}
    ruta_to_ine: dict[str, str] = {}

    for row in df_airports.to_dict(orient="records"):
        info = {
            "nombre_aeropuerto": str(row["nombre_aeropuerto"]),
            "iata": str(row["iata"]).upper(),
            "codigo_ine": str(row["codigo_ine_departamento"]).zfill(2),
            "corredor": str(row["corredor"]).upper(),
            "ciudad": str(row["ciudad"]),
        }
        tokens = [
            info["iata"],
            info["nombre_aeropuerto"],
            str(row["nombre_consulta_naabol"]),
            info["ciudad"],
        ]
        for tok in tokens:
            key = fold_ascii_upper(tok)
            if key:
                airport_lookup[key] = info
                ruta_to_ine[key] = info["codigo_ine"]

    # Explicit orthographic/NAABOL aliases verified in historical snapshots
    explicit_aliases = {
        "EL ALTO": "LPB",
        "LA PAZ": "LPB",
        "SANTA CRUZ": "VVI",
        "SANTA CRUZ DE LA SIERRA": "VVI",
        "VIRU VIRU": "VVI",
        "COCHABAMBA": "CBB",
        "JORGE WILSTERMANN": "CBB",
        "ALCANTARI": "SRE",
        "SUCRE": "SRE",
        "GUAYAMERIN": "GYA",
        "GUAYARAMERIN": "GYA",
        "PUERTO SUAREZ": "PSZ",
        "POTOSI": "POI",
    }
    for alias, iata in explicit_aliases.items():
        if iata in airport_lookup:
            airport_lookup[alias] = airport_lookup[iata]
            ruta_to_ine[alias] = airport_lookup[iata]["codigo_ine"]

    return airport_lookup, ruta_to_ine


def _build_node_lookups(
    reference_dir: Path,
) -> tuple[dict[str, dict[str, str]], dict[str, dict[str, str]]]:
    """Build ``(iata_lookup, city_lookup)`` from ``nodos_transporte.csv``."""
    df_nodes = load_nodos_transporte(reference_dir)
    iata_lookup: dict[str, dict[str, str]] = {}
    city_lookup: dict[str, dict[str, str]] = {}

    for row in df_nodes.to_dict(orient="records"):
        info = {
            "nodo_id": str(row["nodo_id"]),
            "tipo_nodo": str(row["tipo_nodo"]),
            "iata": str(row["iata"]).upper(),
            "ciudad": str(row["ciudad"]),
            "codigo_ine": str(row["codigo_ine_departamento"]).zfill(2),
            "corredor": str(row["corredor"]).upper(),
        }
        if info["iata"]:
            iata_lookup[info["iata"]] = info
        for tok in (info["ciudad"], str(row["nombre_canonico"]), info["nodo_id"]):
            key = fold_ascii_upper(tok)
            if key:
                city_lookup[key] = info

    # Explicit aliases for bus/flight city names
    if "SANTA CRUZ" in city_lookup:
        city_lookup["SANTA CRUZ DE LA SIERRA"] = city_lookup["SANTA CRUZ"]
    if "GUAYARAMERIN" in city_lookup:
        city_lookup["GUAYAMERIN"] = city_lookup["GUAYARAMERIN"]

    return iata_lookup, city_lookup


# ---------------------------------------------------------------------------
# Dataset Reconcilers (FIDS & Pasajes)
# ---------------------------------------------------------------------------


def reconcile_fids_dataframe(
    raw_df: pd.DataFrame,
    reference_dir: Path,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Reconcile raw NAABOL FIDS rows with zero silent drops and explicit 1:0 quarantine."""
    airport_lookup, ruta_to_ine = _build_airport_lookups(reference_dir)

    raw_rows_before_dedup = int(len(raw_df))
    if raw_df.empty:
        empty_df = pd.DataFrame(columns=FIDS_PROCESSED_COLUMNS)
        stats = {
            "raw_rows_before_dedup": 0,
            "dedup_removed_rows": 0,
            "input_rows": 0,
            "mapped_rows": 0,
            "quarantined_rows": 0,
            "zero_silent_drops_verified": True,
            "quarantine_reasons": {},
            "repairs": {
                "whitespace_trimmed_cells": 0,
                "observacion_ingles_depadded_rows": 0,
                "aeropuerto_aliases_normalized": 0,
                "aerolineas_normalized": 0,
            },
        }
        return empty_df, stats

    # Ensure all 19 raw columns exist
    work = raw_df.copy()
    for col in FIDS_RAW_COLUMNS:
        if col not in work.columns:
            work[col] = ""

    whitespace_trimmed_cells = 0
    obs_en_depadded_rows = 0
    aeropuerto_aliases_normalized = 0
    aerolineas_normalized = 0

    records: list[dict[str, Any]] = []
    for raw_row in work[FIDS_RAW_COLUMNS].to_dict(orient="records"):
        clean_row: dict[str, Any] = {}
        for col in FIDS_RAW_COLUMNS:
            raw_val = raw_row.get(col, "")
            cleaned, was_trimmed = _clean_cell_str(raw_val)
            if was_trimmed:
                whitespace_trimmed_cells += 1
                if col == "OBSERVACION_INGLES":
                    obs_en_depadded_rows += 1
            clean_row[col] = cleaned

        clean_row["TIPO_OPERACION"] = clean_row["TIPO_OPERACION"].upper()

        # Airport lookup
        aero_key = fold_ascii_upper(clean_row["AEROPUERTO"])
        airport_info = airport_lookup.get(aero_key)
        if airport_info is not None:
            aeropuerto_canonico = airport_info["nombre_aeropuerto"]
            aeropuerto_iata = airport_info["iata"]
            codigo_ine_aeropuerto = airport_info["codigo_ine"]
            if clean_row["AEROPUERTO"] != aeropuerto_canonico:
                aeropuerto_aliases_normalized += 1
        else:
            aeropuerto_canonico = ""
            aeropuerto_iata = ""
            codigo_ine_aeropuerto = ""

        # Route classification (explicit 1:0 quarantine, zero silent drops)
        ruta_collapsed = " ".join(clean_row["RUTA0"].split())
        ruta_key = _normalize_hyphen_key(ruta_collapsed)

        ruta_ine = ""
        es_cuarentena = False
        motivo_cuarentena = ""

        tipo_op = clean_row["TIPO_OPERACION"]

        if airport_info is None:
            es_cuarentena = True
            motivo_cuarentena = "aeropuerto_no_catalogado"
        elif ruta_key == "":
            es_cuarentena = True
            motivo_cuarentena = "ruta_vacia"
        elif ruta_key == "000":
            es_cuarentena = True
            motivo_cuarentena = "dummy_operacion"
        elif ruta_key in PRIVATE_AIRSTRIPS:
            es_cuarentena = True
            motivo_cuarentena = "pista_privada_no_catalogada"
        elif ruta_key in INTERNATIONAL_FIDS_DESTINATIONS:
            # MUST run before generic "-" check so "PANAMA  -  TOCUMEN" -> destino_internacional
            es_cuarentena = True
            motivo_cuarentena = "destino_internacional"
        elif "-" in ruta_key:
            es_cuarentena = True
            motivo_cuarentena = "ruta_multitramo"
        elif ruta_key in ruta_to_ine:
            if tipo_op not in ("S", "L"):
                es_cuarentena = True
                motivo_cuarentena = "tipo_operacion_invalido"
            else:
                ruta_ine = ruta_to_ine[ruta_key]
                es_cuarentena = False
                motivo_cuarentena = ""
        else:
            es_cuarentena = True
            motivo_cuarentena = "ruta_no_catalogada"

        if tipo_op == "S":
            codigo_ine_origen = codigo_ine_aeropuerto
            codigo_ine_destino = ruta_ine if not es_cuarentena else ""
        elif tipo_op == "L":
            codigo_ine_origen = ruta_ine if not es_cuarentena else ""
            codigo_ine_destino = codigo_ine_aeropuerto
        else:
            codigo_ine_origen = ""
            codigo_ine_destino = ""

        estado_norm = normalize_estado_fids(
            clean_row["OBSERVACION"], clean_row["OBSERVACION_INGLES"]
        )
        aerolinea_norm = normalize_aerolinea(clean_row["NOMBRE_AEROLINEA"])
        if clean_row["NOMBRE_AEROLINEA"] and aerolinea_norm != clean_row["NOMBRE_AEROLINEA"]:
            aerolineas_normalized += 1

        clean_row.update(
            {
                "aeropuerto_canonico": aeropuerto_canonico,
                "aeropuerto_iata": aeropuerto_iata,
                "codigo_ine_aeropuerto": codigo_ine_aeropuerto,
                "ruta_raw": ruta_collapsed,
                "codigo_ine_origen": codigo_ine_origen,
                "codigo_ine_destino": codigo_ine_destino,
                "estado_normalizado": estado_norm,
                "aerolinea_normalizada": aerolinea_norm,
                "es_cuarentena": es_cuarentena,
                "motivo_cuarentena": motivo_cuarentena,
                "_dedup_airport": aeropuerto_iata or clean_row["AEROPUERTO"],
            }
        )
        records.append(clean_row)

    df_out = pd.DataFrame(records)

    # Sort chronologically by fecha_consulta ascending before keep="last" dedup
    df_out = df_out.sort_values(
        by=["fecha_consulta", "FECHA_HORA_FORMAT", "_dedup_airport", "TIPO_OPERACION", "NRO_VUELO"],
        kind="mergesort",
    )
    df_out = df_out.drop_duplicates(
        subset=["FECHA_HORA_FORMAT", "_dedup_airport", "TIPO_OPERACION", "NRO_VUELO"],
        keep="last",
    )
    df_out = df_out.drop(columns=["_dedup_airport"])

    # Deterministic final sort
    df_out = df_out.sort_values(
        by=["FECHA_HORA_FORMAT", "aeropuerto_iata", "TIPO_OPERACION", "NRO_VUELO", "CORRELATIVO"],
        kind="mergesort",
    ).reset_index(drop=True)
    df_out = df_out[FIDS_PROCESSED_COLUMNS]

    input_rows = int(len(df_out))
    dedup_removed_rows = raw_rows_before_dedup - input_rows
    quarantined_mask = df_out["es_cuarentena"].astype(bool)
    quarantined_rows = int(quarantined_mask.sum())
    mapped_rows = int((~quarantined_mask).sum())

    reason_counts = Counter(
        str(r) for r in df_out.loc[quarantined_mask, "motivo_cuarentena"].tolist() if str(r)
    )
    quarantine_reasons = dict(sorted(reason_counts.items()))

    assert input_rows == mapped_rows + quarantined_rows
    assert sum(quarantine_reasons.values()) == quarantined_rows
    assert raw_rows_before_dedup - dedup_removed_rows == input_rows

    stats = {
        "raw_rows_before_dedup": raw_rows_before_dedup,
        "dedup_removed_rows": dedup_removed_rows,
        "input_rows": input_rows,
        "mapped_rows": mapped_rows,
        "quarantined_rows": quarantined_rows,
        "zero_silent_drops_verified": (input_rows == mapped_rows + quarantined_rows),
        "quarantine_reasons": quarantine_reasons,
        "repairs": {
            "whitespace_trimmed_cells": whitespace_trimmed_cells,
            "observacion_ingles_depadded_rows": obs_en_depadded_rows,
            "aeropuerto_aliases_normalized": aeropuerto_aliases_normalized,
            "aerolineas_normalized": aerolineas_normalized,
        },
    }
    return df_out, stats


def reconcile_pasajes_dataframe(
    raw_df: pd.DataFrame,
    reference_dir: Path,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Reconcile raw TodoPasaje rows with zero silent drops and explicit 1:0 quarantine."""
    iata_lookup, city_lookup = _build_node_lookups(reference_dir)

    raw_rows_before_dedup = int(len(raw_df))
    if raw_df.empty:
        empty_df = pd.DataFrame(columns=PASAJES_PROCESSED_COLUMNS)
        stats = {
            "raw_rows_before_dedup": 0,
            "dedup_removed_rows": 0,
            "input_rows": 0,
            "mapped_rows": 0,
            "quarantined_rows": 0,
            "zero_silent_drops_verified": True,
            "quarantine_reasons": {},
            "repairs": {
                "whitespace_trimmed_cells": 0,
                "categoria_semicama_normalized": 0,
                "es_escala_backfilled_rows": 0,
                "precio_nan_coerced_rows": 0,
                "sin_tarifa_publicada_rows": 0,
                "precio_minimo_mayor_que_precio_flagged": 0,
            },
        }
        return empty_df, stats

    work = raw_df.copy()
    for col in PASAJES_RAW_COLUMNS:
        if col not in work.columns:
            work[col] = ""

    whitespace_trimmed_cells = 0
    categoria_semicama_normalized = 0
    es_escala_backfilled_rows = 0
    precio_nan_coerced_rows = 0

    def _resolve_endpoint(
        tipo_transporte: str, codigo: str, nombre: str
    ) -> tuple[dict[str, str] | None, bool]:
        """Return ``(node_info_or_none, is_known_international)``."""
        code_key = fold_ascii_upper(codigo)
        name_key = fold_ascii_upper(nombre)
        code_hyphen_key = _normalize_hyphen_key(codigo)
        name_hyphen_key = _normalize_hyphen_key(nombre)
        if tipo_transporte == "VUELO":
            if code_key in iata_lookup:
                return iata_lookup[code_key], False
            if code_key in city_lookup:
                return city_lookup[code_key], False
            if name_key in city_lookup:
                return city_lookup[name_key], False
            is_intl = (
                code_key in INTERNATIONAL_IATAS
                or code_hyphen_key in INTERNATIONAL_FIDS_DESTINATIONS
                or name_hyphen_key in INTERNATIONAL_FIDS_DESTINATIONS
            )
            return None, is_intl
        # BUS or other terrestrial
        if code_key in city_lookup:
            return city_lookup[code_key], False
        if name_key in city_lookup:
            return city_lookup[name_key], False
        if code_key in iata_lookup:
            return iata_lookup[code_key], False
        is_intl = (
            code_hyphen_key in INTERNATIONAL_FIDS_DESTINATIONS
            or name_hyphen_key in INTERNATIONAL_FIDS_DESTINATIONS
            or code_key in INTERNATIONAL_IATAS
        )
        return None, is_intl

    records: list[dict[str, Any]] = []
    string_raw_cols = [
        c
        for c in PASAJES_RAW_COLUMNS
        if c not in ("es_escala", "numero_escalas", "precio_bob", "precio_max_bob", "precio_minimo_bob")
    ]

    for raw_row in work[PASAJES_RAW_COLUMNS].to_dict(orient="records"):
        clean_row: dict[str, Any] = {}
        for col in string_raw_cols:
            cleaned, was_trimmed = _clean_cell_str(raw_row.get(col, ""))
            if was_trimmed:
                whitespace_trimmed_cells += 1
            clean_row[col] = cleaned

        tipo_transporte = clean_row["tipo_transporte"].upper()
        clean_row["tipo_transporte"] = tipo_transporte
        clean_row["origen_codigo"] = clean_row["origen_codigo"].upper()
        clean_row["destino_codigo"] = clean_row["destino_codigo"].upper()

        modo_transporte = "AEREO" if tipo_transporte == "VUELO" else "TERRESTRE"

        # Deterministic repair of legacy empty es_escala / numero_escalas
        es_escala_val = _parse_bool_optional(raw_row.get("es_escala"))
        num_escalas_val = _parse_int_optional(raw_row.get("numero_escalas"))
        if es_escala_val is None or num_escalas_val is None:
            es_escala_backfilled_rows += 1
            if tipo_transporte == "BUS":
                es_escala_val = False if es_escala_val is None else es_escala_val
                num_escalas_val = 0 if num_escalas_val is None else num_escalas_val
            else:
                dur_text = clean_row["escalas_duracion"].strip()
                match = ESCALAS_COUNT_RE.match(dur_text)
                if match:
                    parsed_n = _parse_int_optional(match.group(1))
                    inferred_n = parsed_n if parsed_n is not None else 0
                elif dur_text.lower().startswith("directo") or dur_text in ("0", ""):
                    inferred_n = 0
                else:
                    inferred_n = 0
                if num_escalas_val is None:
                    num_escalas_val = 0 if es_escala_val is False else inferred_n
                if es_escala_val is None:
                    es_escala_val = num_escalas_val > 0

        precio_bob, p1_coerced = _parse_float_safe(raw_row.get("precio_bob"))
        precio_max_bob, p2_coerced = _parse_float_safe(raw_row.get("precio_max_bob"))
        precio_minimo_bob, p3_coerced = _parse_float_safe(raw_row.get("precio_minimo_bob"))
        if p1_coerced or p2_coerced or p3_coerced:
            precio_nan_coerced_rows += 1

        cat_norm, was_semicama = normalize_categoria(clean_row["categoria_cabina"])
        if was_semicama:
            categoria_semicama_normalized += 1

        # Geography mapping & 1:0 quarantine
        orig_empty = not clean_row["origen_codigo"]
        dest_empty = not clean_row["destino_codigo"]
        orig_node, orig_intl = (
            (None, False)
            if orig_empty
            else _resolve_endpoint(
                tipo_transporte, clean_row["origen_codigo"], clean_row["origen_nombre"]
            )
        )
        dest_node, dest_intl = (
            (None, False)
            if dest_empty
            else _resolve_endpoint(
                tipo_transporte, clean_row["destino_codigo"], clean_row["destino_nombre"]
            )
        )

        codigo_ine_origen = orig_node["codigo_ine"] if orig_node is not None else ""
        codigo_ine_destino = dest_node["codigo_ine"] if dest_node is not None else ""

        if orig_empty or dest_empty:
            es_cuarentena = True
            motivo_cuarentena = "origen_o_destino_vacio"
            corredor = ""
        elif orig_node is not None and dest_node is not None:
            es_cuarentena = False
            motivo_cuarentena = ""
            corredor = assign_route_corridor(orig_node["corredor"], dest_node["corredor"])
        else:
            es_cuarentena = True
            corredor = ""
            if orig_intl or dest_intl:
                motivo_cuarentena = "ruta_internacional"
            else:
                motivo_cuarentena = "ciudad_no_catalogada"

        sin_tarifa_publicada = precio_bob <= 0.0

        clean_row.update(
            {
                "es_escala": bool(es_escala_val),
                "numero_escalas": int(num_escalas_val),
                "precio_bob": float(precio_bob),
                "precio_max_bob": float(precio_max_bob),
                "precio_minimo_bob": float(precio_minimo_bob),
                "modo_transporte": modo_transporte,
                "categoria_normalizada": cat_norm,
                "codigo_ine_origen": codigo_ine_origen,
                "codigo_ine_destino": codigo_ine_destino,
                "corredor": corredor,
                "sin_tarifa_publicada": sin_tarifa_publicada,
                "es_cuarentena": es_cuarentena,
                "motivo_cuarentena": motivo_cuarentena,
            }
        )
        records.append(clean_row)

    df_out = pd.DataFrame(records)

    # Sort chronologically by fecha_consulta ascending before keep="last" dedup
    dedup_key = [
        "tipo_transporte",
        "fecha_salida",
        "origen_codigo",
        "destino_codigo",
        "empresa_aerolinea",
        "numero_vuelo_bus",
        "fecha_hora_salida",
        "es_escala",
        "categoria_normalizada",
    ]
    df_out = df_out.sort_values(
        by=["fecha_consulta", *dedup_key],
        kind="mergesort",
    )
    df_out = df_out.drop_duplicates(subset=dedup_key, keep="last")

    # Deterministic final sort
    df_out = df_out.sort_values(
        by=[
            "fecha_salida",
            "tipo_transporte",
            "origen_codigo",
            "destino_codigo",
            "fecha_hora_salida",
            "empresa_aerolinea",
            "numero_vuelo_bus",
            "categoria_normalizada",
        ],
        kind="mergesort",
    ).reset_index(drop=True)
    df_out = df_out[PASAJES_PROCESSED_COLUMNS]

    input_rows = int(len(df_out))
    dedup_removed_rows = raw_rows_before_dedup - input_rows
    quarantined_mask = df_out["es_cuarentena"].astype(bool)
    quarantined_rows = int(quarantined_mask.sum())
    mapped_rows = int((~quarantined_mask).sum())
    sin_tarifa_rows = int(df_out["sin_tarifa_publicada"].astype(bool).sum())
    precio_min_gt_precio = int((df_out["precio_minimo_bob"] > df_out["precio_bob"]).sum())

    reason_counts = Counter(
        str(r) for r in df_out.loc[quarantined_mask, "motivo_cuarentena"].tolist() if str(r)
    )
    quarantine_reasons = dict(sorted(reason_counts.items()))

    assert input_rows == mapped_rows + quarantined_rows
    assert sum(quarantine_reasons.values()) == quarantined_rows
    assert raw_rows_before_dedup - dedup_removed_rows == input_rows

    stats = {
        "raw_rows_before_dedup": raw_rows_before_dedup,
        "dedup_removed_rows": dedup_removed_rows,
        "input_rows": input_rows,
        "mapped_rows": mapped_rows,
        "quarantined_rows": quarantined_rows,
        "zero_silent_drops_verified": (input_rows == mapped_rows + quarantined_rows),
        "quarantine_reasons": quarantine_reasons,
        "repairs": {
            "whitespace_trimmed_cells": whitespace_trimmed_cells,
            "categoria_semicama_normalized": categoria_semicama_normalized,
            "es_escala_backfilled_rows": es_escala_backfilled_rows,
            "precio_nan_coerced_rows": precio_nan_coerced_rows,
            "sin_tarifa_publicada_rows": sin_tarifa_rows,
            "precio_minimo_mayor_que_precio_flagged": precio_min_gt_precio,
        },
    }
    return df_out, stats


# ---------------------------------------------------------------------------
# Explicit Schema CSV + Parquet Writers & Genuine Disk-Read Parity Verification
# ---------------------------------------------------------------------------


def sha256_file(path: Path) -> str:
    """Compute lowercase 64-hex SHA-256 digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_curated_csv_and_parquet(
    df: pd.DataFrame,
    schema: pa.Schema,
    csv_path: Path,
    parquet_path: Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Write UTF-8 no-BOM LF CSV and explicit-schema Parquet mirror from ``df``."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    parquet_path.parent.mkdir(parents=True, exist_ok=True)

    col_names = list(schema.names)
    pydict: dict[str, list[Any]] = {name: [] for name in col_names}
    csv_rows: list[list[str]] = []

    for row in df[col_names].to_dict(orient="records"):
        csv_row: list[str] = []
        for field in schema:
            name = field.name
            val = row[name]
            if pa.types.is_boolean(field.type):
                bval = bool(val)
                pydict[name].append(bval)
                csv_row.append("true" if bval else "false")
            elif pa.types.is_integer(field.type):
                ival = int(val)
                pydict[name].append(ival)
                csv_row.append(str(ival))
            elif pa.types.is_floating(field.type):
                fval = float(val)
                pydict[name].append(fval)
                csv_row.append(repr(fval))
            else:
                sval = "" if val is None else str(val)
                if field.nullable and sval == "":
                    pydict[name].append(None)
                else:
                    pydict[name].append(sval)
                csv_row.append(sval)
        csv_rows.append(csv_row)

    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
        writer.writerow(col_names)
        writer.writerows(csv_rows)

    arrow_table = pa.Table.from_pydict(pydict, schema=schema)
    pq.write_table(arrow_table, parquet_path, compression="snappy")

    csv_bytes = csv_path.read_bytes()
    if csv_bytes.startswith(b"\xef\xbb\xbf"):
        raise AssertionError(f"BOM detected in {csv_path}")
    if b"\r" in csv_bytes:
        raise AssertionError(f"CR/CRLF detected in {csv_path}")

    csv_meta = {
        "sha256": sha256_file(csv_path),
        "byte_size": int(csv_path.stat().st_size),
        "row_count": int(len(df)),
        "encoding": "utf-8-nobom-lf",
    }
    parquet_meta = {
        "sha256": sha256_file(parquet_path),
        "byte_size": int(parquet_path.stat().st_size),
        "row_count": int(arrow_table.num_rows),
    }
    return csv_meta, parquet_meta


def verify_csv_parquet_parity(
    csv_path: Path,
    parquet_path: Path,
    schema: pa.Schema,
) -> dict[str, bool]:
    """Re-read CSV and Parquet from disk and verify schema, types, INE codes, and cell values."""
    raw_bytes = csv_path.read_bytes()
    if raw_bytes.startswith(b"\xef\xbb\xbf") or b"\r" in raw_bytes:
        return {
            "passed": False,
            "row_count_equal": False,
            "columns_equal": False,
            "ine_codes_string_typed": False,
            "cell_values_equal": False,
        }

    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh)
        csv_headers = next(reader, [])
        csv_data = list(reader)

    table = pq.read_table(parquet_path)
    expected_cols = list(schema.names)

    columns_equal = csv_headers == table.column_names == expected_cols
    row_count_equal = len(csv_data) == table.num_rows

    # Verify all codigo_ine_* columns are Arrow string and match ^0[1-9]$ when non-null
    ine_codes_string_typed = True
    for field in table.schema:
        if field.name.startswith("codigo_ine_"):
            if not (pa.types.is_string(field.type) or pa.types.is_large_string(field.type)):
                ine_codes_string_typed = False
                break
            for val in table[field.name].to_pylist():
                if val is not None and val != "" and not INE_CODE_RE.match(val):
                    ine_codes_string_typed = False
                    break
            if not ine_codes_string_typed:
                break

    arrow_types_equal = True
    if columns_equal:
        for expected_field, actual_field in zip(schema, table.schema, strict=True):
            expected_type = expected_field.type
            actual_type = actual_field.type
            if pa.types.is_boolean(expected_type):
                type_ok = pa.types.is_boolean(actual_type)
            elif pa.types.is_integer(expected_type):
                type_ok = pa.types.is_integer(actual_type)
            elif pa.types.is_floating(expected_type):
                type_ok = pa.types.is_floating(actual_type)
            else:
                type_ok = pa.types.is_string(actual_type) or pa.types.is_large_string(actual_type)
            if not type_ok:
                arrow_types_equal = False
                break

    cell_values_equal = columns_equal and row_count_equal and arrow_types_equal
    if cell_values_equal:
        pq_columns = {name: table[name].to_pylist() for name in expected_cols}
        for row_idx, csv_row in enumerate(csv_data):
            if len(csv_row) != len(expected_cols):
                cell_values_equal = False
                break
            for col_idx, field in enumerate(schema):
                csv_val = csv_row[col_idx]
                pq_val = pq_columns[field.name][row_idx]
                if pa.types.is_boolean(field.type):
                    if (
                        csv_val not in ("true", "false")
                        or not isinstance(pq_val, bool)
                        or (csv_val == "true") != pq_val
                    ):
                        cell_values_equal = False
                        break
                elif pa.types.is_integer(field.type):
                    if not isinstance(pq_val, int) or isinstance(pq_val, bool):
                        cell_values_equal = False
                        break
                    try:
                        if int(csv_val) != pq_val:
                            cell_values_equal = False
                            break
                    except (TypeError, ValueError, OverflowError):
                        cell_values_equal = False
                        break
                elif pa.types.is_floating(field.type):
                    if not isinstance(pq_val, (int, float)) or isinstance(pq_val, bool):
                        cell_values_equal = False
                        break
                    try:
                        csv_f = float(csv_val)
                        pq_f = float(pq_val)
                        if (
                            not math.isfinite(csv_f)
                            or not math.isfinite(pq_f)
                            or not math.isclose(csv_f, pq_f, rel_tol=0.0, abs_tol=1e-9)
                        ):
                            cell_values_equal = False
                            break
                    except (TypeError, ValueError, OverflowError):
                        cell_values_equal = False
                        break
                else:
                    if pq_val is None:
                        if csv_val != "":
                            cell_values_equal = False
                            break
                    elif not isinstance(pq_val, str) or csv_val != pq_val:
                        cell_values_equal = False
                        break
            if not cell_values_equal:
                break

    passed = bool(
        row_count_equal and columns_equal and ine_codes_string_typed and cell_values_equal
    )
    return {
        "passed": passed,
        "row_count_equal": row_count_equal,
        "columns_equal": columns_equal,
        "ine_codes_string_typed": ine_codes_string_typed,
        "cell_values_equal": cell_values_equal,
    }


# ---------------------------------------------------------------------------
# Full Reconciliation Pipeline
# ---------------------------------------------------------------------------


def _load_raw_dataset_and_provenance(
    raw_dir: Path,
    raw_candidates: list[str],
    provenance_filename: str,
    raw_columns: list[str],
    *,
    merge_existing_path: Path | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    frames: list[pd.DataFrame] = []
    sources: list[dict[str, Any]] = []
    source_mode = "unknown"

    if merge_existing_path is not None and merge_existing_path.exists():
        existing_df = pd.read_csv(
            merge_existing_path, dtype=str, keep_default_na=False, encoding="utf-8-sig"
        )
        for col in raw_columns:
            if col not in existing_df.columns:
                existing_df[col] = ""
        existing_df = existing_df[raw_columns]
        if not existing_df.empty:
            frames.append(existing_df)
            sources.append(
                {
                    "kind": "existing_processed_csv",
                    "path": str(merge_existing_path),
                    "rows": int(len(existing_df)),
                }
            )

    raw_file: Path | None = None
    for name in raw_candidates:
        cand = raw_dir / name
        if cand.exists():
            raw_file = cand
            break

    prov_path = raw_dir / provenance_filename
    prov_meta: dict[str, Any] = {}
    if prov_path.exists():
        parsed_prov = json.loads(prov_path.read_text(encoding="utf-8"))
        if not isinstance(parsed_prov, dict):
            raise ValueError(
                f"Provenance JSON inválido (se esperaba un objeto) en {prov_path}"
            )
        prov_meta = parsed_prov

    if raw_file is not None:
        raw_df = pd.read_csv(raw_file, dtype=str, keep_default_na=False, encoding="utf-8-sig")
        for col in raw_columns:
            if col not in raw_df.columns:
                raw_df[col] = ""
        raw_df = raw_df[raw_columns]
        frames.append(raw_df)
        prov_sources = prov_meta.get("sources")
        if isinstance(prov_sources, list) and prov_sources:
            sources.extend(prov_sources)
            source_mode = str(prov_meta.get("source_mode", "raw_csv"))
        else:
            sources.append(
                {
                    "kind": "raw_csv",
                    "path": str(raw_file),
                    "rows": int(len(raw_df)),
                }
            )
            source_mode = "raw_csv"

    if merge_existing_path is not None and len(frames) > 1:
        source_mode = f"{source_mode}_merged_existing"

    if not frames:
        combined = pd.DataFrame(columns=raw_columns)
    elif len(frames) == 1:
        combined = frames[0].reset_index(drop=True)
    else:
        combined = pd.concat(frames, axis=0, ignore_index=True)

    return combined, {
        "source_mode": source_mode,
        "sources": sources,
    }


def reconcile(
    raw_dir: Path = Path("data/raw"),
    reference_dir: Path | None = None,
    processed_dir: Path = Path("data/processed"),
    *,
    merge_existing: bool = False,
) -> ReconciliationResult:
    """Reconcile raw FIDS and TodoPasaje CSVs into curated CSV+Parquet mirrors and report."""
    raw_dir = Path(raw_dir)
    if not raw_dir.exists() or not raw_dir.is_dir():
        raise FileNotFoundError(
            f"El directorio de entrada raw no existe o no es un directorio: {raw_dir}"
        )
    reference_dir = _resolve_reference_dir(reference_dir)
    processed_dir = Path(processed_dir)
    processed_dir.mkdir(parents=True, exist_ok=True)

    fids_raw, fids_prov = _load_raw_dataset_and_provenance(
        raw_dir,
        ["vuelos_fids_raw.csv", "vuelos_fids_naabol.csv", "vuelos_fids.csv"],
        "vuelos_fids_raw.provenance.json",
        FIDS_RAW_COLUMNS,
        merge_existing_path=(processed_dir / "vuelos_fids.csv" if merge_existing else None),
    )
    pasajes_raw, pasajes_prov = _load_raw_dataset_and_provenance(
        raw_dir,
        ["vuelos_pasajes_raw.csv", "vuelos_pasajes.csv"],
        "vuelos_pasajes_raw.provenance.json",
        PASAJES_RAW_COLUMNS,
        merge_existing_path=(processed_dir / "vuelos_pasajes.csv" if merge_existing else None),
    )

    fids_df, fids_stats = reconcile_fids_dataframe(fids_raw, reference_dir)
    pasajes_df, pasajes_stats = reconcile_pasajes_dataframe(pasajes_raw, reference_dir)

    fids_csv = processed_dir / "vuelos_fids.csv"
    fids_parquet = processed_dir / "vuelos_fids.parquet"
    pasajes_csv = processed_dir / "vuelos_pasajes.csv"
    pasajes_parquet = processed_dir / "vuelos_pasajes.parquet"

    fids_csv_meta, fids_pq_meta = write_curated_csv_and_parquet(
        fids_df, FIDS_ARROW_SCHEMA, fids_csv, fids_parquet
    )
    pasajes_csv_meta, pasajes_pq_meta = write_curated_csv_and_parquet(
        pasajes_df, PASAJES_ARROW_SCHEMA, pasajes_csv, pasajes_parquet
    )

    fids_parity = verify_csv_parquet_parity(fids_csv, fids_parquet, FIDS_ARROW_SCHEMA)
    pasajes_parity = verify_csv_parquet_parity(pasajes_csv, pasajes_parquet, PASAJES_ARROW_SCHEMA)

    total_input = fids_stats["input_rows"] + pasajes_stats["input_rows"]
    total_mapped = fids_stats["mapped_rows"] + pasajes_stats["mapped_rows"]
    total_quarantined = fids_stats["quarantined_rows"] + pasajes_stats["quarantined_rows"]

    report: dict[str, Any] = {
        "schema_version": "1.0",
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "provenance": {
            "fids": {
                "source_mode": fids_prov["source_mode"],
                "sources": fids_prov["sources"],
                "raw_rows_before_dedup": fids_stats["raw_rows_before_dedup"],
                "dedup_removed_rows": fids_stats["dedup_removed_rows"],
            },
            "pasajes": {
                "source_mode": pasajes_prov["source_mode"],
                "sources": pasajes_prov["sources"],
                "raw_rows_before_dedup": pasajes_stats["raw_rows_before_dedup"],
                "dedup_removed_rows": pasajes_stats["dedup_removed_rows"],
            },
        },
        "datasets": {
            "vuelos_fids": {
                "input_rows": fids_stats["input_rows"],
                "mapped_rows": fids_stats["mapped_rows"],
                "quarantined_rows": fids_stats["quarantined_rows"],
                "zero_silent_drops_verified": fids_stats["zero_silent_drops_verified"],
                "quarantine_reasons": fids_stats["quarantine_reasons"],
                "repairs": fids_stats["repairs"],
            },
            "vuelos_pasajes": {
                "input_rows": pasajes_stats["input_rows"],
                "mapped_rows": pasajes_stats["mapped_rows"],
                "quarantined_rows": pasajes_stats["quarantined_rows"],
                "zero_silent_drops_verified": pasajes_stats["zero_silent_drops_verified"],
                "quarantine_reasons": pasajes_stats["quarantine_reasons"],
                "repairs": pasajes_stats["repairs"],
            },
        },
        "totals": {
            "input_rows": total_input,
            "mapped_rows": total_mapped,
            "quarantined_rows": total_quarantined,
            "zero_silent_drops_verified": (total_input == total_mapped + total_quarantined),
        },
        "files": {
            "vuelos_fids.csv": fids_csv_meta,
            "vuelos_fids.parquet": fids_pq_meta,
            "vuelos_pasajes.csv": pasajes_csv_meta,
            "vuelos_pasajes.parquet": pasajes_pq_meta,
        },
        "parquet_parity": {
            "vuelos_fids": fids_parity,
            "vuelos_pasajes": pasajes_parity,
        },
    }

    # Hard invariants enforced before returning
    for ds_name, ds_metrics in report["datasets"].items():
        if ds_metrics["input_rows"] != ds_metrics["mapped_rows"] + ds_metrics["quarantined_rows"]:
            raise AssertionError(f"Zero-silent-drops invariant violated in {ds_name}")
        if sum(ds_metrics["quarantine_reasons"].values()) != ds_metrics["quarantined_rows"]:
            raise AssertionError(f"Quarantine reason sum mismatch in {ds_name}")

    if not report["totals"]["zero_silent_drops_verified"]:
        raise AssertionError("Totals zero-silent-drops invariant violated")

    for ds_name, parity in report["parquet_parity"].items():
        if not parity["passed"]:
            raise AssertionError(f"CSV/Parquet parity check failed for {ds_name}: {parity}")

    for filename, fmeta in report["files"].items():
        if not SHA256_HEX_RE.match(fmeta["sha256"]):
            raise AssertionError(f"Invalid SHA-256 digest for {filename}: {fmeta['sha256']}")

    report_path = processed_dir / "reconciliation_report.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    return ReconciliationResult(
        processed_dir=processed_dir,
        report_path=report_path,
        report=report,
    )
