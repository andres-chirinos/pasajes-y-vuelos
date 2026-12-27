"""Reference catalog loaders, polite live extractors, and offline git-history fallback."""

from __future__ import annotations

import csv
import io
import json
import logging
import math
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

import pandas as pd
import requests

logger = logging.getLogger(__name__)

BOLIVIA_TZ = timezone(timedelta(hours=-4))
DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REFERENCE_DIR = DEFAULT_REPO_ROOT / "data" / "reference"

NAABOL_SESSION_URL = "https://fids.naabol.gob.bo/"
NAABOL_BASE_URL = "https://fids.naabol.gob.bo/Fids/itin/vuelos"

TODOPASAJE_AUTH_URL = "https://tsag.transclicksolutions.com/uaa/client"
TODOPASAJE_CITIES_URL = "https://tsag.transclicksolutions.com/sl/api/v1/cities"
TODOPASAJE_FLIGHTS_URL = (
    "https://tsag.transclicksolutions.com/amadeus/api/flights/merge"
    "?user_login=%40mobile_todo_pasaje&appType=ANDROID"
)
TODOPASAJE_BUS_URL = "https://tsag.transclicksolutions.com/sl/api/v1/departures"
TODOPASAJE_BUS_WINDOWS_URL = "https://tsag.transclicksolutions.com/sl/api/v1/departures/windows"

DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_REQUEST_DELAY = 0.3
DEFAULT_REQUEST_TIMEOUT = 30
RATE_LIMIT_BACKOFF_SECONDS = 5.0

FIDS_RAW_COLUMNS: list[str] = [
    "fecha_consulta",
    "AEROPUERTO",
    "TIPO_OPERACION",
    "FECHA_HORA_FORMAT",
    "FECHA",
    "FECHA_HORA",
    "NRO_VUELO",
    "NOMBRE_AEROLINEA",
    "ID_EMPRESA",
    "RUTA0",
    "HORA_ESTIMADA",
    "HORA_REAL",
    "NRO_PUERTA",
    "OBSERVACION",
    "OBSERVACION_INGLES",
    "COD_COMENTARIO",
    "IDDW_ITINERARIO",
    "ID_ITINERARIO",
    "CORRELATIVO",
]

PASAJES_RAW_COLUMNS: list[str] = [
    "fecha_consulta",
    "tipo_transporte",
    "fecha_salida",
    "origen_codigo",
    "origen_nombre",
    "destino_codigo",
    "destino_nombre",
    "empresa_aerolinea",
    "codigo_empresa",
    "numero_vuelo_bus",
    "fecha_hora_salida",
    "fecha_hora_llegada",
    "categoria_cabina",
    "detalles_vehiculo",
    "escalas_duracion",
    "es_escala",
    "numero_escalas",
    "precio_bob",
    "precio_max_bob",
    "precio_minimo_bob",
]

ExtractMode = Literal["auto", "live", "fallback"]


@dataclass(frozen=True)
class ExtractionResult:
    """Structured provenance and output summary for an extraction run."""

    dataset: str
    source_mode: str
    source_ref: str
    row_count: int
    output_path: Path
    provenance_path: Path
    extracted_at_utc: str
    sources: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "dataset": self.dataset,
            "source_mode": self.source_mode,
            "source_ref": self.source_ref,
            "row_count": self.row_count,
            "output_path": str(self.output_path),
            "provenance_path": str(self.provenance_path),
            "extracted_at_utc": self.extracted_at_utc,
            "sources": self.sources,
        }


# ---------------------------------------------------------------------------
# Reference catalog loaders
# ---------------------------------------------------------------------------


def _resolve_reference_dir(reference_dir: Path | None = None) -> Path:
    if reference_dir is not None:
        return Path(reference_dir)
    cwd_ref = Path.cwd() / "data" / "reference"
    if cwd_ref.exists():
        return cwd_ref
    return DEFAULT_REFERENCE_DIR


def load_tarifas_aereas(reference_dir: Path | None = None) -> pd.DataFrame:
    """Load official DGAC/NAABOL aerial TMR+DUA reference catalog (44 directed routes)."""
    path = _resolve_reference_dir(reference_dir) / "tarifas_referencia_aereas.csv"
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    for col in ("tmr_bob", "dua_bob", "valor_billete_bob"):
        df[col] = pd.to_numeric(df[col], errors="raise").astype(float)
    return df


def load_bandas_terrestres(reference_dir: Path | None = None) -> pd.DataFrame:
    """Load official ATT-DJ-RAR-TR LP 32 2025 terrestrial fare bands (30 rows, NULL preserved)."""
    path = _resolve_reference_dir(reference_dir) / "bandas_tarifarias_terrestres.csv"
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    numeric_cols = (
        "normal_min_bob",
        "normal_max_bob",
        "semicama_min_bob",
        "semicama_max_bob",
        "cama_min_bob",
        "cama_max_bob",
    )
    for col in numeric_cols:
        series = df[col].replace("", pd.NA)
        df[col] = pd.to_numeric(series, errors="raise").astype("Int64")
    return df


def load_aeropuertos_naabol(reference_dir: Path | None = None) -> pd.DataFrame:
    """Load NAABOL airports catalog preserving 2-digit string INE-DPA codes."""
    path = _resolve_reference_dir(reference_dir) / "aeropuertos_naabol.csv"
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    df["latitud"] = pd.to_numeric(df["latitud"], errors="raise").astype(float)
    df["longitud"] = pd.to_numeric(df["longitud"], errors="raise").astype(float)
    df["activo_fids"] = df["activo_fids"].str.lower() == "true"
    df["en_tmr_dgac"] = df["en_tmr_dgac"].str.lower() == "true"
    return df


def load_nodos_transporte(reference_dir: Path | None = None) -> pd.DataFrame:
    """Load unified transport nodes catalog preserving 2-digit string INE-DPA codes."""
    path = _resolve_reference_dir(reference_dir) / "nodos_transporte.csv"
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    df["latitud"] = pd.to_numeric(df["latitud"], errors="raise").astype(float)
    df["longitud"] = pd.to_numeric(df["longitud"], errors="raise").astype(float)
    return df


def build_tarifas_referencia_vuelos_dict(
    reference_dir: Path | None = None,
) -> dict[tuple[str, str], dict[str, str | float]]:
    """Return legacy ``TARIFAS_REFERENCIA_VUELOS`` mapping backed by ``data/reference/``."""
    df = load_tarifas_aereas(reference_dir)
    result: dict[tuple[str, str], dict[str, str | float]] = {}
    for row in df.to_dict(orient="records"):
        result[(str(row["origen_iata"]), str(row["destino_iata"]))] = {
            "origen": str(row["origen_ciudad"]),
            "destino": str(row["destino_ciudad"]),
            "tmr": float(row["tmr_bob"]),
            "dua": float(row["dua_bob"]),
            "valor_billete": float(row["valor_billete_bob"]),
        }
    return result


def build_bandas_tarifarias_buses_list(
    reference_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Return legacy ``BANDAS_TARIFARIAS_BUSES`` list (mapping NULL bands to ``(0, 0)`` only here)."""
    df = load_bandas_terrestres(reference_dir)
    result: list[dict[str, Any]] = []
    for row in df.to_dict(orient="records"):

        def _pair(min_col: str, max_col: str) -> tuple[int, int]:
            lo = row[min_col]
            hi = row[max_col]
            if pd.isna(lo) or pd.isna(hi):
                return (0, 0)
            return (int(lo), int(hi))

        result.append(
            {
                "origen": str(row["origen_ciudad"]),
                "destino": str(row["destino_ciudad"]),
                "detalle": str(row["detalle_ruta"]),
                "normal": _pair("normal_min_bob", "normal_max_bob"),
                "semicama": _pair("semicama_min_bob", "semicama_max_bob"),
                "cama": _pair("cama_min_bob", "cama_max_bob"),
            }
        )
    return result


def obtener_rutas_flota(reference_dir: Path | None = None) -> list[tuple[str, str]]:
    """Return all 56 sorted directed uppercase bus routes derived from ATT bands."""
    df = load_bandas_terrestres(reference_dir)
    rutas: set[tuple[str, str]] = set()
    for row in df.to_dict(orient="records"):
        orig = str(row["origen_ciudad"]).strip().upper()
        dest = str(row["destino_ciudad"]).strip().upper()
        rutas.add((orig, dest))
        rutas.add((dest, orig))
    return sorted(rutas)


def get_active_fids_airports(reference_dir: Path | None = None) -> list[str]:
    """Return exact 14 NAABOL FIDS query names in catalog order (preserving upstream typos)."""
    df = load_aeropuertos_naabol(reference_dir)
    active = df[df["activo_fids"] & (df["nombre_consulta_naabol"] != "")]
    return [str(v) for v in active["nombre_consulta_naabol"].tolist()]


# ---------------------------------------------------------------------------
# Serialization helpers (UTF-8 no-BOM, LF, RFC-4180)
# ---------------------------------------------------------------------------


def _ensure_columns(df: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=columns)
    out = df.copy()
    for col in columns:
        if col not in out.columns:
            out[col] = ""
    return out[columns]


def write_raw_csv(df: pd.DataFrame, columns: list[str], output_path: Path) -> None:
    """Write raw extraction DataFrame as UTF-8 without BOM, LF, RFC-4180 CSV."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    ordered = _ensure_columns(df, columns)
    with output_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
        writer.writerow(columns)
        for row in ordered.itertuples(index=False, name=None):
            formatted: list[str] = []
            for val in row:
                if val is None or (pd.api.types.is_scalar(val) and bool(pd.isna(val))):
                    formatted.append("")
                elif isinstance(val, bool) or type(val).__name__ == "bool_":
                    formatted.append("true" if bool(val) else "false")
                else:
                    formatted.append(str(val).replace("\r\n", "\n").replace("\r", "\n"))
            writer.writerow(formatted)


def _write_provenance(result: ExtractionResult) -> None:
    result.provenance_path.parent.mkdir(parents=True, exist_ok=True)
    result.provenance_path.write_text(
        json.dumps(result.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# Live NAABOL FIDS Extractor
# ---------------------------------------------------------------------------


def _build_naabol_session(verify_tls: bool = True) -> requests.Session:
    session = requests.Session()
    session.verify = verify_tls
    session.headers.update(
        {
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:149.0) Gecko/20100101 Firefox/149.0",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
        }
    )
    return session


def fetch_fids_live(
    *,
    airports: Sequence[str] | None = None,
    reference_dir: Path | None = None,
    session: requests.Session | None = None,
    verify_tls: bool = True,
    request_delay: float = DEFAULT_REQUEST_DELAY,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    timeout: int = DEFAULT_REQUEST_TIMEOUT,
    now: datetime | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> pd.DataFrame:
    """Fetch live NAABOL FIDS schedules across all 14 airports x [S, L] without dropping rows."""
    target_airports = (
        list(airports) if airports is not None else get_active_fids_airports(reference_dir)
    )
    now_bot = now if now is not None else datetime.now(BOLIVIA_TZ)
    now_str = now_bot.strftime("%Y-%m-%d %H:%M:%S")

    http = session if session is not None else _build_naabol_session(verify_tls=verify_tls)
    if session is None:
        http.verify = verify_tls

    # Bootstrap NAABOL session cookies (XSRF-TOKEN, laravel_session)
    try:
        logger.info("Obteniendo cookies iniciales de %s...", NAABOL_SESSION_URL)
        http.get(NAABOL_SESSION_URL, timeout=timeout)
    except Exception as exc:
        logger.warning("No se pudieron obtener cookies iniciales de NAABOL: %s", exc)

    all_rows: list[dict[str, Any]] = []
    successful_requests = 0
    total_requests = len(target_airports) * 2
    first_request = True

    for aero in target_airports:
        for tipo in ("S", "L"):
            if not first_request and request_delay > 0:
                sleep_fn(request_delay)
            first_request = False

            last_error: Exception | None = None
            fetched = False
            for attempt in range(1, max_attempts + 1):
                try:
                    res = http.get(
                        NAABOL_BASE_URL,
                        params={"aero": aero, "tipo": tipo},
                        timeout=timeout,
                    )
                    if res.status_code == 429:
                        logger.warning(
                            "Rate limit (429) en NAABOL FIDS '%s' (%s), pausando %.1fs...",
                            aero,
                            tipo,
                            RATE_LIMIT_BACKOFF_SECONDS,
                        )
                        if attempt < max_attempts:
                            sleep_fn(RATE_LIMIT_BACKOFF_SECONDS)
                        continue
                    if res.status_code == 200:
                        items = res.json()
                        successful_requests += 1
                        fetched = True
                        if isinstance(items, list):
                            for item in items:
                                if isinstance(item, dict):
                                    row = {col: item.get(col, "") for col in FIDS_RAW_COLUMNS}
                                    row["fecha_consulta"] = now_str
                                    all_rows.append(row)
                        break
                    last_error = RuntimeError(f"HTTP {res.status_code}")
                except Exception as exc:
                    last_error = exc
                    logger.warning(
                        "Intento %d/%d falló para FIDS '%s' (%s): %s",
                        attempt,
                        max_attempts,
                        aero,
                        tipo,
                        exc,
                    )
                if attempt < max_attempts:
                    sleep_fn(float(min(2 * attempt, 5)))
            if not fetched:
                logger.error(
                    "Error al obtener FIDS para '%s' (%s): %s", aero, tipo, last_error
                )

    if total_requests > 0 and successful_requests == 0:
        raise RuntimeError(
            "La extracción en vivo de NAABOL FIDS falló en todas las solicitudes."
        )

    if not all_rows:
        return pd.DataFrame(columns=FIDS_RAW_COLUMNS)

    # IMPORTANT: Do NOT drop empty RUTA0 rows here; transform.py quarantines them explicitly.
    df = pd.DataFrame(all_rows)
    return _ensure_columns(df, FIDS_RAW_COLUMNS)


# ---------------------------------------------------------------------------
# Live TodoPasaje Extractor
# ---------------------------------------------------------------------------


def _build_todopasaje_session(verify_tls: bool = True) -> requests.Session:
    session = requests.Session()
    session.verify = verify_tls
    return session


def obtener_token_todopasaje(
    *,
    session: requests.Session | None = None,
    verify_tls: bool = True,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    timeout: int = DEFAULT_REQUEST_TIMEOUT,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> str | None:
    """Obtain an OAuth2 bearer token from TodoPasaje ``/uaa/client``."""
    http = session if session is not None else _build_todopasaje_session(verify_tls=verify_tls)
    headers_auth = {
        "User-Agent": "Dart/3.8 (dart:io)",
        "Authorization": "Basic d2lkZ2V0X3RvZG9fcGFzYWplOnRjc193MWRnM3RfdDBkMF9wNHM0ajM=",
        "AuthorizationBasic": "d2lkZ2V0X3RvZG9fcGFzYWplOnRjc193MWRnM3RfdDBkMF9wNHM0ajM=",
        "Content-Type": "application/x-www-form-urlencoded",
    }
    data_auth = (
        "grant_type=client_credentials&client_id=widget_todo_pasaje"
        "&username=widget_todo_pasaje&password=tcs_w1dg3t_t0d0_p4s4j3"
    )
    for attempt in range(1, max_attempts + 1):
        try:
            res = http.post(
                TODOPASAJE_AUTH_URL,
                headers=headers_auth,
                data=data_auth,
                timeout=timeout,
            )
            if res.status_code == 200:
                token = res.json().get("access_token")
                if token:
                    logger.info("Token de acceso TodoPasaje obtenido exitosamente.")
                    return str(token)
            elif res.status_code == 429 and attempt < max_attempts:
                sleep_fn(RATE_LIMIT_BACKOFF_SECONDS)
                continue
        except Exception as exc:
            logger.warning("Intento %d/%d de autenticación falló: %s", attempt, max_attempts, exc)
        if attempt < max_attempts:
            sleep_fn(2.0)
    logger.error("No se pudo obtener el token de autenticación de TodoPasaje.")
    return None


def _safe_float(val: Any, default: float = 0.0) -> float:
    """Convert ``val`` to a finite float, returning ``default`` on None/empty/bool/invalid/non-finite."""
    if val is None or isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        try:
            fval = float(val)
        except OverflowError:
            return default
        return fval if math.isfinite(fval) else default
    if isinstance(val, str):
        stripped = val.strip()
        if not stripped:
            return default
        try:
            fval = float(stripped)
        except (ValueError, OverflowError):
            return default
        return fval if math.isfinite(fval) else default
    try:
        fval = float(val)
    except (TypeError, ValueError, OverflowError):
        return default
    return fval if math.isfinite(fval) else default


def fetch_flights_for_date(
    token: str,
    target_date: str,
    now_str: str,
    rutas_vuelos: Sequence[tuple[str, str]],
    *,
    session: requests.Session,
    request_delay: float = DEFAULT_REQUEST_DELAY,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    timeout: int = DEFAULT_REQUEST_TIMEOUT,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> list[dict[str, Any]]:
    """Fetch aerial flight quotes from TodoPasaje for a single ISO date."""
    headers = {
        "User-Agent": "Dart/3.8 (dart:io)",
        "Authorization": f"Bearer {token}",
        "Access": token,
        "AuthorizationBasic": "bW9iaWxlX3RvZG9fcGFzYWplOnRjc19tMGIxbDNfdDBkMF9wNHM0ajM=",
        "Content-Type": "application/json",
    }
    rows: list[dict[str, Any]] = []
    for orig, dest in rutas_vuelos:
        payload = {
            "adt": 1,
            "chd": 0,
            "inf": 0,
            "hasElderlyPassenger": False,
            "roundTrip": False,
            "cabinId": "Y",
            "origin": orig,
            "destiny": dest,
            "departureDate": target_date,
            "returnDate": target_date,
            "currencyCode": "BOB",
            "marginManagerEnabled": False,
            "agencyId": -1,
            "agencyCode": "",
            "travelInter": False,
        }
        for attempt in range(1, max_attempts + 1):
            try:
                if request_delay > 0:
                    sleep_fn(request_delay)
                res = session.post(
                    TODOPASAJE_FLIGHTS_URL,
                    json=payload,
                    headers=headers,
                    timeout=timeout,
                )
                if res.status_code == 429:
                    logger.warning("Rate limit (429) detectado en vuelos, pausando 5s...")
                    if attempt < max_attempts:
                        sleep_fn(RATE_LIMIT_BACKOFF_SECONDS)
                    continue
                if res.status_code == 200:
                    data = res.json()
                    batch_rows: list[dict[str, Any]] = []
                    raw_groups = data.get("groups") if isinstance(data, dict) else None
                    groups = raw_groups if isinstance(raw_groups, list) else []
                    for group in groups:
                        if not isinstance(group, dict):
                            continue
                        price = _safe_float(group.get("priceTotal"), 0.0)
                        dep_flights = group.get("departureFlights")
                        if not isinstance(dep_flights, list):
                            continue
                        for fl in dep_flights:
                            if not isinstance(fl, dict):
                                continue
                            raw_airline = fl.get("airline")
                            airline_info = raw_airline if isinstance(raw_airline, dict) else {}
                            raw_orig = fl.get("airportOrigin")
                            orig_info = raw_orig if isinstance(raw_orig, dict) else {}
                            raw_dest = fl.get("airportDestiny")
                            dest_info = raw_dest if isinstance(raw_dest, dict) else {}
                            raw_conns = fl.get("connections")
                            connections = (
                                [c for c in raw_conns if isinstance(c, dict)]
                                if isinstance(raw_conns, list)
                                else []
                            )

                            flight_nums: list[str] = []
                            intermediate_stops: list[str] = []
                            for idx, conn in enumerate(connections):
                                fn = conn.get("flightNumber")
                                if fn:
                                    flight_nums.append(str(fn))
                                if idx < len(connections) - 1:
                                    raw_stop_ap = conn.get("destinyAirport")
                                    stop_ap = raw_stop_ap if isinstance(raw_stop_ap, dict) else {}
                                    stop_iata = stop_ap.get("iataCode") or stop_ap.get("city")
                                    if stop_iata:
                                        intermediate_stops.append(str(stop_iata))

                            flight_no_str = (
                                " / ".join(flight_nums)
                                if flight_nums
                                else str(fl.get("flightNumber") or "")
                            )
                            num_stops = max(0, len(connections) - 1)
                            is_stop = num_stops > 0
                            duration_str = str(fl.get("duration") or "")

                            if is_stop:
                                stops_desc = (
                                    f"{num_stops} escala ({', '.join(intermediate_stops)})"
                                    if intermediate_stops
                                    else f"{num_stops} escala"
                                )
                                if duration_str:
                                    stops_desc += f" - {duration_str}"
                            else:
                                stops_desc = (
                                    f"Directo ({duration_str})" if duration_str else "Directo"
                                )

                            batch_rows.append(
                                {
                                    "fecha_consulta": now_str,
                                    "tipo_transporte": "VUELO",
                                    "fecha_salida": target_date,
                                    "origen_codigo": orig_info.get("iataCode") or orig,
                                    "origen_nombre": orig_info.get("city") or orig,
                                    "destino_codigo": dest_info.get("iataCode") or dest,
                                    "destino_nombre": dest_info.get("city") or dest,
                                    "empresa_aerolinea": airline_info.get("name") or "",
                                    "codigo_empresa": airline_info.get("iata") or "",
                                    "numero_vuelo_bus": flight_no_str,
                                    "fecha_hora_salida": fl.get("departureDatetime") or "",
                                    "fecha_hora_llegada": fl.get("arrivalDatetime") or "",
                                    "categoria_cabina": "ECONOMICA",
                                    "detalles_vehiculo": "AVION",
                                    "escalas_duracion": stops_desc,
                                    "es_escala": is_stop,
                                    "numero_escalas": num_stops,
                                    "precio_bob": price,
                                    "precio_max_bob": price,
                                    "precio_minimo_bob": price,
                                }
                            )
                    if not groups and isinstance(data, dict) and isinstance(data.get("data"), list):
                        for offer in data["data"]:
                            if not isinstance(offer, dict):
                                continue
                            raw_segments = offer.get("segments")
                            if not isinstance(raw_segments, list):
                                continue
                            segments = [s for s in raw_segments if isinstance(s, dict)]
                            if not segments:
                                continue

                            price_obj = offer.get("price")
                            if isinstance(price_obj, dict):
                                raw_price = (
                                    price_obj.get("total")
                                    if price_obj.get("total") is not None
                                    else price_obj.get("amount")
                                )
                                if raw_price is None:
                                    raw_price = price_obj.get("grandTotal")
                                price = _safe_float(raw_price, 0.0)
                                price_max = _safe_float(price_obj.get("max"), price)
                                price_min = _safe_float(price_obj.get("min"), price)
                            elif price_obj is not None:
                                price = _safe_float(price_obj, 0.0)
                                price_max = price
                                price_min = price
                            else:
                                price = _safe_float(offer.get("priceTotal"), 0.0)
                                price_max = price
                                price_min = price

                            first_seg = segments[0]
                            last_seg = segments[-1]
                            seg_flight_nums = [
                                str(seg["flightNumber"])
                                for seg in segments
                                if seg.get("flightNumber")
                            ]
                            seg_stops = [
                                str(seg["destination"])
                                for seg in segments[:-1]
                                if seg.get("destination")
                            ]
                            num_stops = max(0, len(segments) - 1)
                            is_stop = num_stops > 0
                            duration_str = str(
                                offer.get("duration") or first_seg.get("duration") or ""
                            )
                            if is_stop:
                                stops_desc = (
                                    f"{num_stops} escala ({', '.join(seg_stops)})"
                                    if seg_stops
                                    else f"{num_stops} escala"
                                )
                                if duration_str:
                                    stops_desc += f" - {duration_str}"
                            else:
                                stops_desc = (
                                    f"Directo ({duration_str})" if duration_str else "Directo"
                                )

                            orig_code = str(first_seg.get("origin") or orig)
                            dest_code = str(last_seg.get("destination") or dest)
                            airline_code = str(
                                first_seg.get("airline") or first_seg.get("carrierCode") or ""
                            )
                            airline_name = str(
                                first_seg.get("airlineName") or airline_code
                            )
                            batch_rows.append(
                                {
                                    "fecha_consulta": now_str,
                                    "tipo_transporte": "VUELO",
                                    "fecha_salida": target_date,
                                    "origen_codigo": orig_code,
                                    "origen_nombre": str(
                                        first_seg.get("originName")
                                        or first_seg.get("originCity")
                                        or orig_code
                                    ),
                                    "destino_codigo": dest_code,
                                    "destino_nombre": str(
                                        last_seg.get("destinationName")
                                        or last_seg.get("destinationCity")
                                        or dest_code
                                    ),
                                    "empresa_aerolinea": airline_name,
                                    "codigo_empresa": airline_code,
                                    "numero_vuelo_bus": " / ".join(seg_flight_nums),
                                    "fecha_hora_salida": str(
                                        first_seg.get("departureDateTime")
                                        or first_seg.get("departureDatetime")
                                        or ""
                                    ),
                                    "fecha_hora_llegada": str(
                                        last_seg.get("arrivalDateTime")
                                        or last_seg.get("arrivalDatetime")
                                        or ""
                                    ),
                                    "categoria_cabina": str(
                                        first_seg.get("cabin")
                                        or offer.get("cabin")
                                        or "ECONOMICA"
                                    ),
                                    "detalles_vehiculo": "AVION",
                                    "escalas_duracion": stops_desc,
                                    "es_escala": is_stop,
                                    "numero_escalas": num_stops,
                                    "precio_bob": price,
                                    "precio_max_bob": price_max,
                                    "precio_minimo_bob": price_min,
                                }
                            )
                    rows.extend(batch_rows)
                    break
                logger.warning(
                    "HTTP %d en intento %d/%d para vuelo %s->%s",
                    res.status_code,
                    attempt,
                    max_attempts,
                    orig,
                    dest,
                )
                if attempt < max_attempts:
                    sleep_fn(1.0)
            except Exception as exc:
                logger.warning(
                    "Intento %d/%d falló para vuelo %s->%s: %s",
                    attempt,
                    max_attempts,
                    orig,
                    dest,
                    exc,
                )
                if attempt < max_attempts:
                    sleep_fn(1.0)
    return rows


def fetch_buses_for_date(
    token: str,
    target_date: str,
    now_str: str,
    rutas_flota: Sequence[tuple[str, str]],
    *,
    session: requests.Session,
    request_delay: float = DEFAULT_REQUEST_DELAY,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    timeout: int = DEFAULT_REQUEST_TIMEOUT,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> list[dict[str, Any]]:
    """Fetch bus departures (online + counter windows) from TodoPasaje for a single ISO date."""
    headers = {
        "User-Agent": "Dart/3.8 (dart:io)",
        "Authorization": f"Bearer {token}",
        "Access": token,
        "AuthorizationBasic": "bW9iaWxlX3RvZG9fcGFzYWplOnRjc19tMGIxbDNfdDBkMF9wNHM0ajM=",
    }
    rows: list[dict[str, Any]] = []
    for orig, dest in rutas_flota:
        for url_endpoint in (TODOPASAJE_BUS_URL, TODOPASAJE_BUS_WINDOWS_URL):
            params = {
                "date": target_date,
                "origin": orig,
                "destination": dest,
                "seats": 1,
                "enterprise": 0,
                "enableDemo": "false",
                "agencyCode": "",
                "user_login": "null@mobile_todo_pasaje",
            }
            for attempt in range(1, max_attempts + 1):
                try:
                    if request_delay > 0:
                        sleep_fn(request_delay)
                    res = session.get(
                        url_endpoint,
                        params=params,
                        headers=headers,
                        timeout=timeout,
                    )
                    if res.status_code == 429:
                        logger.warning("Rate limit (429) detectado en flota, pausando 5s...")
                        if attempt < max_attempts:
                            sleep_fn(RATE_LIMIT_BACKOFF_SECONDS)
                        continue
                    if res.status_code == 200:
                        items = res.json()
                        batch_rows: list[dict[str, Any]] = []
                        if isinstance(items, list):
                            for item in items:
                                if not isinstance(item, dict):
                                    continue
                                price = _safe_float(item.get("price"), 0.0)
                                price_max = _safe_float(item.get("priceMax"), price)
                                price_min = _safe_float(item.get("minimum"), price)
                                hours = 0 if item.get("hours") is None else item.get("hours")
                                mins = 0 if item.get("minutes") is None else item.get("minutes")
                                cod_bus = str(item.get("codBus") or "")
                                dep_code = str(item.get("departureCode") or "")
                                raw_company = item.get("company")
                                codigo_empresa = "" if raw_company is None else str(raw_company)
                                batch_rows.append(
                                    {
                                        "fecha_consulta": now_str,
                                        "tipo_transporte": "BUS",
                                        "fecha_salida": target_date,
                                        "origen_codigo": item.get("origin") or orig,
                                        "origen_nombre": item.get("origin") or orig,
                                        "destino_codigo": item.get("destination") or dest,
                                        "destino_nombre": item.get("destination") or dest,
                                        "empresa_aerolinea": item.get("nameCompany") or "",
                                        "codigo_empresa": codigo_empresa,
                                        "numero_vuelo_bus": cod_bus or dep_code,
                                        "fecha_hora_salida": item.get("departureDate") or "",
                                        "fecha_hora_llegada": item.get("arrivalDate") or "",
                                        "categoria_cabina": item.get("category") or "",
                                        "detalles_vehiculo": item.get("typeBus") or "",
                                        "escalas_duracion": f"Directo ({hours}h {mins}m)",
                                        "es_escala": False,
                                        "numero_escalas": 0,
                                        "precio_bob": price,
                                        "precio_max_bob": price_max,
                                        "precio_minimo_bob": price_min,
                                    }
                                )
                        rows.extend(batch_rows)
                        break
                    logger.warning(
                        "HTTP %d en intento %d/%d para flota %s->%s (%s)",
                        res.status_code,
                        attempt,
                        max_attempts,
                        orig,
                        dest,
                        url_endpoint,
                    )
                    if attempt < max_attempts:
                        sleep_fn(1.0)
                except Exception as exc:
                    logger.warning(
                        "Intento %d/%d falló para flota %s->%s: %s",
                        attempt,
                        max_attempts,
                        orig,
                        dest,
                        exc,
                    )
                    if attempt < max_attempts:
                        sleep_fn(1.0)
    return rows


def fetch_pasajes_live(
    *,
    days: int = 3,
    rutas_vuelos: Sequence[tuple[str, str]] | None = None,
    rutas_flota: Sequence[tuple[str, str]] | None = None,
    reference_dir: Path | None = None,
    session: requests.Session | None = None,
    verify_tls: bool = True,
    request_delay: float = DEFAULT_REQUEST_DELAY,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    timeout: int = DEFAULT_REQUEST_TIMEOUT,
    now: datetime | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> pd.DataFrame:
    """Fetch live TodoPasaje flight and bus schedules across ``days`` starting today (BOT)."""
    if isinstance(days, bool) or not isinstance(days, int) or days < 1:
        raise ValueError(f"days debe ser >= 1, se recibió: {days!r}")
    now_bot = now if now is not None else datetime.now(BOLIVIA_TZ)
    now_str = now_bot.strftime("%Y-%m-%d %H:%M:%S")

    http = session if session is not None else _build_todopasaje_session(verify_tls=verify_tls)
    if session is None:
        http.verify = verify_tls

    token = obtener_token_todopasaje(
        session=http,
        verify_tls=verify_tls,
        max_attempts=max_attempts,
        timeout=timeout,
        sleep_fn=sleep_fn,
    )
    if not token:
        raise RuntimeError("No se pudo autenticar contra TodoPasaje (/uaa/client).")

    if rutas_vuelos is None:
        tarifas_df = load_tarifas_aereas(reference_dir)
        rutas_vuelos = list(
            zip(tarifas_df["origen_iata"].tolist(), tarifas_df["destino_iata"].tolist())
        )
    if rutas_flota is None:
        rutas_flota = obtener_rutas_flota(reference_dir)

    logger.info(
        "Consultando TodoPasaje: %d rutas aéreas y %d rutas terrestres (%d días).",
        len(rutas_vuelos),
        len(rutas_flota),
        days,
    )

    all_rows: list[dict[str, Any]] = []
    for day_offset in range(days):
        target_date = (now_bot + timedelta(days=day_offset)).strftime("%Y-%m-%d")
        f_rows = fetch_flights_for_date(
            token,
            target_date,
            now_str,
            rutas_vuelos,
            session=http,
            request_delay=request_delay,
            max_attempts=max_attempts,
            timeout=timeout,
            sleep_fn=sleep_fn,
        )
        b_rows = fetch_buses_for_date(
            token,
            target_date,
            now_str,
            rutas_flota,
            session=http,
            request_delay=request_delay,
            max_attempts=max_attempts,
            timeout=timeout,
            sleep_fn=sleep_fn,
        )
        logger.info(
            "Fecha %s: %d vuelos, %d pasajes de flota encontrados.",
            target_date,
            len(f_rows),
            len(b_rows),
        )
        all_rows.extend(f_rows)
        all_rows.extend(b_rows)

    if not all_rows:
        return pd.DataFrame(columns=PASAJES_RAW_COLUMNS)

    df = pd.DataFrame(all_rows)
    return _ensure_columns(df, PASAJES_RAW_COLUMNS)


# ---------------------------------------------------------------------------
# Offline Git-History Fallback (Zero Network Calls)
# ---------------------------------------------------------------------------


def _git_object_exists(repo_root: Path, rev_path: str) -> bool:
    """Return True iff ``rev_path`` exists in the local git object database."""
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "cat-file", "-e", rev_path],
        capture_output=True,
        check=False,
    )
    return proc.returncode == 0


def _git_show_bytes(repo_root: Path, rev_path: str) -> bytes:
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "show", rev_path],
        capture_output=True,
        check=True,
    )
    return proc.stdout


def _git_rev_parse_short(repo_root: Path, rev: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--short", rev],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.stdout.strip() if proc.returncode == 0 else rev


def _read_csv_bytes_as_str_df(raw_bytes: bytes, columns: list[str]) -> pd.DataFrame:
    text = raw_bytes.decode("utf-8-sig")
    df = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
    return _ensure_columns(df, columns)


def extract_fids_from_git_history(
    repo_root: Path,
    *,
    data_dir: Path | None = None,
) -> tuple[pd.DataFrame, str, str, dict[str, Any]]:
    """Load NAABOL FIDS rows offline from local git history or existing processed snapshot."""
    git_candidates = [
        ("refs/remotes/origin/gh-pages:data/vuelos_fids_naabol.csv", "csv", "git_gh_pages"),
        ("gh-pages:data/vuelos_fids_naabol.csv", "csv", "git_gh_pages"),
        ("2244a2b:docs/data_dashboard.json", "dashboard_json", "git_commit"),
    ]
    for rev_path, fmt, kind in git_candidates:
        if not _git_object_exists(repo_root, rev_path):
            continue
        raw_bytes = _git_show_bytes(repo_root, rev_path)
        rev, _, rel_path = rev_path.partition(":")
        short_sha = _git_rev_parse_short(repo_root, rev)
        if fmt == "csv":
            df = _read_csv_bytes_as_str_df(raw_bytes, FIDS_RAW_COLUMNS)
        else:
            payload = json.loads(raw_bytes.decode("utf-8-sig"))
            records = payload.get("fids", []) or []
            df = _ensure_columns(pd.DataFrame(records), FIDS_RAW_COLUMNS)
        if not df.empty:
            source_meta = {
                "kind": kind,
                "ref": short_sha,
                "rev_path": rev_path,
                "path": rel_path,
                "rows": int(len(df)),
            }
            return df, "git_fallback", rev_path, source_meta

    local_candidates = []
    if data_dir is not None:
        local_candidates.append(data_dir / "processed" / "vuelos_fids.csv")
    local_candidates.append(repo_root / "data" / "processed" / "vuelos_fids.csv")
    for cand in local_candidates:
        if cand.exists():
            df = pd.read_csv(cand, dtype=str, keep_default_na=False)
            df = _ensure_columns(df, FIDS_RAW_COLUMNS)
            if not df.empty:
                source_meta = {
                    "kind": "local_processed_csv",
                    "path": str(cand),
                    "rows": int(len(df)),
                }
                return df, "local_fallback", str(cand), source_meta

    raise RuntimeError(
        "No se encontró ninguna fuente offline de respaldo para NAABOL FIDS "
        "(ni gh-pages, ni 2244a2b:docs/data_dashboard.json, ni data/processed/vuelos_fids.csv)."
    )


def extract_pasajes_from_git_history(
    repo_root: Path,
    *,
    data_dir: Path | None = None,
) -> tuple[pd.DataFrame, str, str, dict[str, Any]]:
    """Load TodoPasaje rows offline from local git history or existing processed snapshot."""
    git_candidates = [
        ("refs/remotes/origin/gh-pages:data/vuelos_pasajes.csv", "csv", "git_gh_pages"),
        ("gh-pages:data/vuelos_pasajes.csv", "csv", "git_gh_pages"),
        ("753a68b^:vuelos_pasajes.csv", "csv", "git_commit"),
        ("ffab288:docs/data_dashboard.json", "dashboard_json", "git_commit"),
        ("2244a2b:docs/data_dashboard.json", "dashboard_json", "git_commit"),
    ]
    for rev_path, fmt, kind in git_candidates:
        if not _git_object_exists(repo_root, rev_path):
            continue
        raw_bytes = _git_show_bytes(repo_root, rev_path)
        rev, _, rel_path = rev_path.partition(":")
        short_sha = _git_rev_parse_short(repo_root, rev)
        if fmt == "csv":
            df = _read_csv_bytes_as_str_df(raw_bytes, PASAJES_RAW_COLUMNS)
        else:
            payload = json.loads(raw_bytes.decode("utf-8-sig"))
            records = payload.get("pasajes", []) or []
            df = _ensure_columns(pd.DataFrame(records), PASAJES_RAW_COLUMNS)
        if not df.empty:
            source_meta = {
                "kind": kind,
                "ref": short_sha,
                "rev_path": rev_path,
                "path": rel_path,
                "rows": int(len(df)),
            }
            return df, "git_fallback", rev_path, source_meta

    local_candidates = []
    if data_dir is not None:
        local_candidates.append(data_dir / "processed" / "vuelos_pasajes.csv")
    local_candidates.append(repo_root / "data" / "processed" / "vuelos_pasajes.csv")
    for cand in local_candidates:
        if cand.exists():
            df = pd.read_csv(cand, dtype=str, keep_default_na=False)
            df = _ensure_columns(df, PASAJES_RAW_COLUMNS)
            if not df.empty:
                source_meta = {
                    "kind": "local_processed_csv",
                    "path": str(cand),
                    "rows": int(len(df)),
                }
                return df, "local_fallback", str(cand), source_meta

    raise RuntimeError(
        "No se encontró ninguna fuente offline de respaldo para pasajes "
        "(ni gh-pages, ni 753a68b^, ni ffab288, ni 2244a2b, ni data/processed/vuelos_pasajes.csv)."
    )


# ---------------------------------------------------------------------------
# High-Level Orchestrated Extraction Entrypoints
# ---------------------------------------------------------------------------


def extract_fids(
    data_dir: Path = Path("data"),
    *,
    output_dir: Path | None = None,
    mode: ExtractMode = "auto",
    reference_dir: Path | None = None,
    repo_root: Path | None = None,
    verify_tls: bool = True,
    request_delay: float = DEFAULT_REQUEST_DELAY,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    session: requests.Session | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> ExtractionResult:
    """Extract NAABOL FIDS data to ``<output_dir>/vuelos_fids_raw.csv`` with provenance."""
    resolved_output = Path(output_dir) if output_dir is not None else Path(data_dir) / "raw"
    resolved_ref = reference_dir if reference_dir is not None else Path(data_dir) / "reference"
    if not resolved_ref.exists():
        resolved_ref = _resolve_reference_dir(None)
    resolved_root = Path(repo_root) if repo_root is not None else DEFAULT_REPO_ROOT

    df: pd.DataFrame
    source_mode: str
    source_ref: str
    sources: list[dict[str, Any]]

    if mode == "fallback":
        df, source_mode, source_ref, src = extract_fids_from_git_history(
            resolved_root, data_dir=Path(data_dir)
        )
        sources = [src]
    else:
        try:
            df = fetch_fids_live(
                reference_dir=resolved_ref,
                session=session,
                verify_tls=verify_tls,
                request_delay=request_delay,
                max_attempts=max_attempts,
                sleep_fn=sleep_fn,
            )
            if df.empty:
                raise RuntimeError("NAABOL FIDS en vivo devolvió 0 filas.")
            source_mode = "live"
            source_ref = NAABOL_BASE_URL
            sources = [
                {
                    "kind": "live_naabol",
                    "endpoint": NAABOL_BASE_URL,
                    "rows": int(len(df)),
                }
            ]
        except Exception as exc:
            if mode == "live":
                raise
            logger.warning(
                "Extracción en vivo de NAABOL FIDS no disponible (%s); usando respaldo Git.",
                exc,
            )
            df, source_mode, source_ref, src = extract_fids_from_git_history(
                resolved_root, data_dir=Path(data_dir)
            )
            sources = [src]

    output_path = resolved_output / "vuelos_fids_raw.csv"
    provenance_path = resolved_output / "vuelos_fids_raw.provenance.json"
    write_raw_csv(df, FIDS_RAW_COLUMNS, output_path)

    result = ExtractionResult(
        dataset="vuelos_fids",
        source_mode=source_mode,
        source_ref=source_ref,
        row_count=int(len(df)),
        output_path=output_path,
        provenance_path=provenance_path,
        extracted_at_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        sources=sources,
    )
    _write_provenance(result)
    return result


def extract_pasajes(
    data_dir: Path = Path("data"),
    *,
    output_dir: Path | None = None,
    days: int = 3,
    mode: ExtractMode = "auto",
    reference_dir: Path | None = None,
    repo_root: Path | None = None,
    verify_tls: bool = True,
    request_delay: float = DEFAULT_REQUEST_DELAY,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    session: requests.Session | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> ExtractionResult:
    """Extract TodoPasaje flights & buses to ``<output_dir>/vuelos_pasajes_raw.csv`` with provenance."""
    if isinstance(days, bool) or not isinstance(days, int) or days < 1:
        raise ValueError(f"days debe ser >= 1, se recibió: {days!r}")
    resolved_output = Path(output_dir) if output_dir is not None else Path(data_dir) / "raw"
    resolved_ref = reference_dir if reference_dir is not None else Path(data_dir) / "reference"
    if not resolved_ref.exists():
        resolved_ref = _resolve_reference_dir(None)
    resolved_root = Path(repo_root) if repo_root is not None else DEFAULT_REPO_ROOT

    df: pd.DataFrame
    source_mode: str
    source_ref: str
    sources: list[dict[str, Any]]

    if mode == "fallback":
        df, source_mode, source_ref, src = extract_pasajes_from_git_history(
            resolved_root, data_dir=Path(data_dir)
        )
        sources = [src]
    else:
        try:
            df = fetch_pasajes_live(
                days=days,
                reference_dir=resolved_ref,
                session=session,
                verify_tls=verify_tls,
                request_delay=request_delay,
                max_attempts=max_attempts,
                sleep_fn=sleep_fn,
            )
            if df.empty:
                raise RuntimeError("TodoPasaje en vivo devolvió 0 filas.")
            source_mode = "live"
            source_ref = "https://tsag.transclicksolutions.com/"
            sources = [
                {
                    "kind": "live_todopasaje",
                    "endpoint": "https://tsag.transclicksolutions.com/",
                    "days": int(days),
                    "rows": int(len(df)),
                }
            ]
        except Exception as exc:
            if mode == "live":
                raise
            logger.warning(
                "Extracción en vivo de TodoPasaje no disponible (%s); usando respaldo Git.",
                exc,
            )
            df, source_mode, source_ref, src = extract_pasajes_from_git_history(
                resolved_root, data_dir=Path(data_dir)
            )
            sources = [src]

    output_path = resolved_output / "vuelos_pasajes_raw.csv"
    provenance_path = resolved_output / "vuelos_pasajes_raw.provenance.json"
    write_raw_csv(df, PASAJES_RAW_COLUMNS, output_path)

    result = ExtractionResult(
        dataset="vuelos_pasajes",
        source_mode=source_mode,
        source_ref=source_ref,
        row_count=int(len(df)),
        output_path=output_path,
        provenance_path=provenance_path,
        extracted_at_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        sources=sources,
    )
    _write_provenance(result)
    return result
