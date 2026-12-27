"""Read-only explorer data synchronization for the Public Editorial Explorer «Movilidad».

Reads curated datasets from ``data/processed/``, official regulatory catalogs from
``data/reference/``, and optional classification labels from ``knowledge/`` in strictly
read-only mode (0 bytes mutated in ``data/`` or ``knowledge/``) and generates:

* 5 compact JSON views in ``output_dir`` (``resumen.json``, ``territorio.json``,
  ``tarifas.json``, ``vuelos.json``, ``search_index.json``).
* 4 clean thematic CSVs in ``output_dir`` (``pasajes.csv``, ``vuelos.csv``,
  ``tarifas_aereas.csv``, ``bandas_terrestres.csv``) encoded as UTF-8 without BOM,
  LF line endings, RFC-4180, with natural Spanish headers and zero internal/audit
  columns.
"""

from __future__ import annotations

import csv
import io
import json
import math
import statistics
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pasajes_y_vuelos.extract import _resolve_reference_dir

# Canonical 9 INE-DPA departments (used as fallback if knowledge/ is absent)
_DEFAULT_DEPARTAMENTOS: list[dict[str, str]] = [
    {"codigo_ine": "01", "departamento": "Chuquisaca", "capital": "Sucre", "sigla": "CHQ"},
    {"codigo_ine": "02", "departamento": "La Paz", "capital": "La Paz", "sigla": "LPZ"},
    {"codigo_ine": "03", "departamento": "Cochabamba", "capital": "Cochabamba", "sigla": "CBB"},
    {"codigo_ine": "04", "departamento": "Oruro", "capital": "Oruro", "sigla": "ORU"},
    {"codigo_ine": "05", "departamento": "Potosí", "capital": "Potosí", "sigla": "PTS"},
    {"codigo_ine": "06", "departamento": "Tarija", "capital": "Tarija", "sigla": "TJA"},
    {"codigo_ine": "07", "departamento": "Santa Cruz", "capital": "Santa Cruz de la Sierra", "sigla": "SCZ"},
    {"codigo_ine": "08", "departamento": "Beni", "capital": "Trinidad", "sigla": "BEN"},
    {"codigo_ine": "09", "departamento": "Pando", "capital": "Cobija", "sigla": "PND"},
]

_DEPT_SIGLA_3: dict[str, str] = {d["codigo_ine"]: d["sigla"] for d in _DEFAULT_DEPARTAMENTOS}

_CORREDOR_LABELS: dict[str, str] = {
    "TRONCAL": "Eje Troncal",
    "SUR": "Sur y Altiplano",
    "NORTE": "Norte y Amazonía",
    "FRONTERA": "Frontera",
}

_CORREDOR_ORDER: tuple[str, ...] = ("TRONCAL", "SUR", "NORTE", "FRONTERA")

_MODO_LABELS: dict[str, str] = {
    "AEREO": "Aéreo",
    "TERRESTRE": "Terrestre",
}

_CATEGORIA_LABELS: dict[str, str] = {
    "ECONOMICA": "Económica",
    "NORMAL": "Normal",
    "SEMICAMA": "Semicama",
    "CAMA": "Cama",
    "SUITE": "Suite",
    "SIN_CATEGORIA": "Sin categoría",
}

_ESTADO_INFO: dict[str, tuple[str, str]] = {
    "EN_HORARIO": ("En horario", "Puntual"),
    "PRE_EMBARQUE": ("Pre-embarque", "Puntual"),
    "ABORDANDO": ("Abordando", "Puntual"),
    "CONFIRMADO": ("Confirmado", "Puntual"),
    "EN_TIERRA": ("En tierra", "Puntual"),
    "DESPEGADO": ("Despegado", "Puntual"),
    "APROXIMADO": ("Aproximado", "Informativo"),
    "DEMORADO": ("Demorado", "Incidencia"),
    "CANCELADO": ("Cancelado", "Incidencia"),
    "OTRO": ("Otro", "Informativo"),
    "SIN_ESTADO": ("Sin reporte", "Ausente"),
}

_ESTADO_DISPLAY_ORDER: tuple[str, ...] = (
    "EN_HORARIO",
    "PRE_EMBARQUE",
    "ABORDANDO",
    "CONFIRMADO",
    "EN_TIERRA",
    "DESPEGADO",
    "APROXIMADO",
    "DEMORADO",
    "CANCELADO",
    "OTRO",
    "SIN_ESTADO",
)

_OPERACION_LABELS: dict[str, str] = {
    "S": "Salida",
    "L": "Llegada",
}

_FUENTES_OFICIALES: list[dict[str, str]] = [
    {"nombre": "NAABOL", "descripcion": "Tableros de vuelos en aeropuertos de Bolivia"},
    {"nombre": "ATT", "descripcion": "Bandas tarifarias del transporte terrestre interdepartamental"},
    {"nombre": "DGAC", "descripcion": "Tarifas máximas de referencia aérea y derecho de uso aeroportuario"},
    {"nombre": "TodoPasaje", "descripcion": "Oferta publicada de pasajes aéreos y terrestres"},
]

_TRAZADO_LABELS: dict[str, str] = {
    "nueva carretera (n)": "Carretera nueva",
    "carretera antigua (a)": "Carretera antigua",
}


@dataclass(frozen=True)
class ExplorerSyncResult:
    """Result returned by :func:`sync_dashboard`."""

    output_dir: Path
    generated_json: list[Path] = field(default_factory=list)
    generated_csv: list[Path] = field(default_factory=list)
    record_counts: dict[str, int] = field(default_factory=dict)


def _norm_key(value: str) -> str:
    """Strip accents, trim whitespace, and uppercase for deterministic lookups."""
    text = unicodedata.normalize("NFKD", (value or "").strip())
    ascii_only = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(ascii_only.upper().split())


def _parse_float(value: str | None) -> float | None:
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    try:
        parsed = float(raw)
    except ValueError:
        return None
    if not math.isfinite(parsed):
        return None
    return parsed


def _parse_int(value: str | None, default: int = 0) -> int:
    num = _parse_float(value)
    if num is None:
        return default
    return int(round(num))


def _parse_bool(value: str | None) -> bool:
    return (value or "").strip().lower() in {"true", "1", "yes", "si", "sí"}


def _median_or_none(values: list[float]) -> float | None:
    if not values:
        return None
    return round(float(statistics.median(values)), 2)


def _mean_or_none(values: list[float]) -> float | None:
    if not values:
        return None
    return round(float(statistics.fmean(values)), 2)


def _min_or_none(values: list[float]) -> float | None:
    if not values:
        return None
    return round(float(min(values)), 2)


def _max_or_none(values: list[float]) -> float | None:
    if not values:
        return None
    return round(float(max(values)), 2)


def _fmt_num_csv(value: float | None) -> str:
    if value is None or not math.isfinite(value):
        return ""
    if float(value).is_integer():
        return str(int(round(value)))
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _read_csv_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            return []
        return [{k: (v if v is not None else "") for k, v in row.items()} for row in reader]


def _write_json(path: Path, payload: Any) -> Path:
    text = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    path.write_bytes(text.encode("utf-8"))
    return path


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> Path:
    buf = io.StringIO()
    writer = csv.DictWriter(
        buf,
        fieldnames=fieldnames,
        lineterminator="\n",
        quoting=csv.QUOTE_MINIMAL,
        extrasaction="ignore",
    )
    writer.writeheader()
    for row in rows:
        sanitized: dict[str, Any] = {}
        for k in fieldnames:
            val = row.get(k)
            if val is None:
                sanitized[k] = ""
            elif isinstance(val, str):
                sanitized[k] = val.replace("\r\n", "\n").replace("\r", "\n")
            else:
                sanitized[k] = val
        writer.writerow(sanitized)
    path.write_bytes(buf.getvalue().encode("utf-8"))
    return path


def _load_departamentos(knowledge_dir: Path) -> list[dict[str, str]]:
    path = knowledge_dir / "classifications" / "data" / "departamentos_ine_dpa.csv"
    rows = _read_csv_rows(path)
    if not rows:
        return [dict(item) for item in _DEFAULT_DEPARTAMENTOS]
    depts_by_code: dict[str, dict[str, str]] = {}
    for row in rows:
        raw_code = (row.get("codigo_ine") or "").strip()
        if not raw_code:
            continue
        code = raw_code.zfill(2)
        if code in depts_by_code:
            continue
        depts_by_code[code] = {
            "codigo_ine": code,
            "departamento": row.get("departamento", "").strip() or code,
            "capital": row.get("capital", "").strip(),
            "sigla": _DEPT_SIGLA_3.get(code, row.get("sigla", "").strip()),
        }
    depts = sorted(depts_by_code.values(), key=lambda item: item["codigo_ine"])
    return depts or [dict(item) for item in _DEFAULT_DEPARTAMENTOS]


def _build_node_lookups(
    nodos_rows: list[dict[str, str]],
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    nodes: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}
    by_iata: dict[str, dict[str, Any]] = {}
    by_city: dict[str, dict[str, Any]] = {}

    for row in nodos_rows:
        nodo_id = row.get("nodo_id", "").strip()
        if not nodo_id:
            continue
        tipo = row.get("tipo_nodo", "").strip().lower() or "terminal"
        iata = row.get("iata", "").strip().upper()
        nombre = row.get("nombre_canonico", "").strip() or row.get("ciudad", "").strip() or nodo_id
        ciudad = row.get("ciudad", "").strip() or nombre
        raw_ine = (row.get("codigo_ine_departamento") or "").strip()
        codigo_ine = raw_ine.zfill(2) if raw_ine else ""
        departamento = row.get("departamento", "").strip()
        corredor_raw = row.get("corredor", "").strip().upper()
        lat = _parse_float(row.get("latitud"))
        lng = _parse_float(row.get("longitud"))

        node = {
            "id": nodo_id,
            "tipo": tipo,
            "tipo_etiqueta": "Aeropuerto" if tipo == "aeropuerto" else "Terminal",
            "iata": iata,
            "nombre": nombre,
            "ciudad": ciudad,
            "codigo_ine": codigo_ine,
            "departamento": departamento,
            "corredor_codigo": corredor_raw,
            "corredor": _CORREDOR_LABELS.get(corredor_raw, "Otro"),
            "latitud": lat,
            "longitud": lng,
        }
        nodes.append(node)
        by_id[nodo_id] = node
        if iata:
            by_iata[iata] = node
        by_city[_norm_key(ciudad)] = node
        by_city[_norm_key(nombre)] = node

    return nodes, by_id, by_iata, by_city


def _resolve_pasaje_node(
    modo: str,
    codigo: str,
    nombre: str,
    by_iata: dict[str, dict[str, Any]],
    by_city: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    code_up = (codigo or "").strip().upper()
    if modo == "AEREO" and code_up in by_iata:
        return by_iata[code_up]
    for candidate in (codigo, nombre):
        norm = _norm_key(candidate)
        if norm in by_city:
            return by_city[norm]
    if code_up in by_iata:
        return by_iata[code_up]
    return None


def _friendly_city(
    raw_city: str,
    by_city: dict[str, dict[str, Any]],
) -> str:
    norm = _norm_key(raw_city)
    if norm in by_city:
        return str(by_city[norm]["nombre"])
    text = (raw_city or "").strip()
    if not text or text == "000":
        return ""
    # Preserve clean title case for uncatalogued international/extra destinations
    words = text.split()
    out: list[str] = []
    lower_words = {"de", "del", "la", "las", "los", "y", "el", "en"}
    for idx, word in enumerate(words):
        w_low = word.lower()
        if idx > 0 and w_low in lower_words:
            out.append(w_low)
        else:
            out.append(word[:1].upper() + word[1:].lower())
    return " ".join(out)


def _friendly_route_fids(raw_route: str, by_city: dict[str, dict[str, Any]]) -> str:
    cleaned = (raw_route or "").strip()
    if not cleaned or cleaned == "000":
        return "No especificada"
    # Handle multi-leg routes cleanly (e.g. "COCHABAMBA - SANTA CRUZ" or "MIAMI / LIMA")
    for sep in (" - ", " / ", "/"):
        if sep in cleaned:
            parts = [_friendly_city(part, by_city) or part.strip().title() for part in cleaned.split(sep) if part.strip()]
            return " — ".join(parts) if parts else "No especificada"
    return _friendly_city(cleaned, by_city) or "No especificada"


def _collapse_att_bands(
    bandas_rows: list[dict[str, str]],
) -> dict[tuple[str, str], dict[str, Any]]:
    """Collapse dual-highway ATT bands (30 rows -> 28 unique undirected pairs) via MIN/MAX envelope."""
    grouped: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for row in bandas_rows:
        c1 = _norm_key(row.get("origen_ciudad", ""))
        c2 = _norm_key(row.get("destino_ciudad", ""))
        if not c1 or not c2:
            continue
        pair = (c1, c2) if c1 <= c2 else (c2, c1)
        grouped[pair].append(row)

    envelopes: dict[tuple[str, str], dict[str, Any]] = {}
    for pair, items in grouped.items():
        env: dict[str, Any] = {"variantes_carretera": len(items)}
        for cat in ("normal", "semicama", "cama"):
            mins = [v for v in (_parse_float(r.get(f"{cat}_min_bob")) for r in items) if v is not None and v > 0]
            maxs = [v for v in (_parse_float(r.get(f"{cat}_max_bob")) for r in items) if v is not None and v > 0]
            mn = min(mins) if mins else None
            mx = max(maxs) if maxs else None
            if mn is not None and mx is not None and mn > 0 and mx > 0:
                env[f"{cat}_min_bob"] = mn
                env[f"{cat}_max_bob"] = mx
            else:
                env[f"{cat}_min_bob"] = None
                env[f"{cat}_max_bob"] = None
        envelopes[pair] = env
    return envelopes


def _extract_update_date(
    report: dict[str, Any] | None,
    pasajes_rows: list[dict[str, str]],
    fids_rows: list[dict[str, str]],
) -> str:
    if (
        isinstance(report, dict)
        and isinstance(report.get("generated_at_utc"), str)
        and len(report["generated_at_utc"]) >= 10
    ):
        return report["generated_at_utc"][:10]
    dates: list[str] = []
    for row in pasajes_rows:
        d = (row.get("fecha_consulta") or "").strip()[:10]
        if len(d) == 10:
            dates.append(d)
    for row in fids_rows:
        d = (row.get("fecha_consulta") or "").strip()[:10]
        if len(d) == 10:
            dates.append(d)
    return max(dates) if dates else ""


def sync_dashboard(
    data_dir: Path = Path("data"),
    knowledge_dir: Path = Path("knowledge"),
    output_dir: Path = Path("dashboard/public/data"),
) -> ExplorerSyncResult:
    """Read-only sync from ``data/`` and ``knowledge/`` into gitignored ``dashboard/public/data/``."""
    data_dir = Path(data_dir)
    knowledge_dir = Path(knowledge_dir)
    output_dir = Path(output_dir)

    processed_dir = data_dir / "processed"
    pasajes_csv = processed_dir / "vuelos_pasajes.csv"
    fids_csv = processed_dir / "vuelos_fids.csv"
    if not data_dir.exists() or not data_dir.is_dir():
        raise FileNotFoundError(f"El directorio de datos no existe: {data_dir}")
    if not processed_dir.exists() or not processed_dir.is_dir():
        raise FileNotFoundError(f"El directorio procesado no existe: {processed_dir}")
    missing_csvs = [p for p in (pasajes_csv, fids_csv) if not p.is_file()]
    if missing_csvs:
        missing_str = ", ".join(str(p) for p in missing_csvs)
        raise FileNotFoundError(f"Faltan archivos procesados requeridos: {missing_str}")

    reference_dir = (data_dir / "reference") if (data_dir / "reference").exists() else _resolve_reference_dir(None)

    pasajes_rows = _read_csv_rows(pasajes_csv)
    fids_rows = _read_csv_rows(fids_csv)
    tarifas_aereas_rows = _read_csv_rows(reference_dir / "tarifas_referencia_aereas.csv")
    bandas_terrestres_rows = _read_csv_rows(reference_dir / "bandas_tarifarias_terrestres.csv")
    aeropuertos_rows = _read_csv_rows(reference_dir / "aeropuertos_naabol.csv")
    nodos_rows = _read_csv_rows(reference_dir / "nodos_transporte.csv")

    report_path = processed_dir / "reconciliation_report.json"
    report: dict[str, Any] | None = None
    if report_path.exists():
        try:
            parsed_report = json.loads(report_path.read_text(encoding="utf-8"))
            report = parsed_report if isinstance(parsed_report, dict) else None
        except (OSError, json.JSONDecodeError):
            report = None

    departamentos = _load_departamentos(knowledge_dir)
    dept_by_code = {d["codigo_ine"]: d for d in departamentos}
    nodes, nodes_by_id, nodes_by_iata, nodes_by_city = _build_node_lookups(nodos_rows)

    aeropuertos_by_iata = {
        row.get("iata", "").strip().upper(): row
        for row in aeropuertos_rows
        if row.get("iata", "").strip()
    }

    # Aerial TMR+DUA lookup by directed (origen_iata, destino_iata)
    tmr_lookup: dict[tuple[str, str], dict[str, Any]] = {}
    for row in tarifas_aereas_rows:
        oi = row.get("origen_iata", "").strip().upper()
        di = row.get("destino_iata", "").strip().upper()
        if oi and di:
            tmr_lookup[(oi, di)] = {
                "origen_ciudad": row.get("origen_ciudad", "").strip(),
                "destino_ciudad": row.get("destino_ciudad", "").strip(),
                "tmr_bob": _parse_float(row.get("tmr_bob")),
                "dua_bob": _parse_float(row.get("dua_bob")),
                "valor_billete_bob": _parse_float(row.get("valor_billete_bob")),
                "fuente_normativa": row.get("fuente_normativa", "").strip(),
            }

    # Terrestrial ATT bands collapsed 1:1 by undirected pair
    att_envelopes = _collapse_att_bands(bandas_terrestres_rows)

    # -----------------------------------------------------------------------
    # 1. Pre-process pasajes rows and accumulate aggregations
    # -----------------------------------------------------------------------
    air_prices_all: list[float] = []
    air_prices_direct: list[float] = []
    air_prices_escala: list[float] = []
    bus_prices_all: list[float] = []

    air_count = 0
    bus_count = 0
    priced_count = 0
    unpriced_count = 0
    salida_dates: list[str] = []

    operators_all: set[str] = set()
    operators_air: set[str] = set()
    operators_bus: set[str] = set()

    # Corridor accumulators
    corridor_stats: dict[str, dict[str, Any]] = {
        code: {"aereo": 0, "terrestre": 0, "total": 0, "prices": []}
        for code in _CORREDOR_ORDER
    }

    # Department accumulators (all 9 departments guaranteed)
    dept_stats: dict[str, dict[str, Any]] = {
        d["codigo_ine"]: {
            "frecuencias_total": 0,
            "frecuencias_aereo": 0,
            "frecuencias_terrestre": 0,
            "frecuencias_destino": 0,
            "prices_aereo": [],
            "prices_terrestre": [],
            "operadores": set(),
            "nodos": set(),
            "vuelos_fids_totales": 0,
            "vuelos_fids_con_estado": 0,
        }
        for d in departamentos
    }

    # Node activity accumulators
    node_stats: dict[str, dict[str, int]] = {
        n["id"]: {"salida": 0, "llegada": 0, "aereo": 0, "terrestre": 0}
        for n in nodes
    }

    # Directed connectivity arcs: (origen_id, destino_id, modo_lower)
    arc_buckets: dict[tuple[str, str, str], dict[str, Any]] = {}

    # Top operators: (operador, modo)
    operator_buckets: dict[tuple[str, str], dict[str, Any]] = {}

    # Aerial tariff groups: (origen_iata, destino_iata, es_escala)
    aerial_tariff_buckets: dict[tuple[str, str, bool], dict[str, Any]] = {}

    # Terrestrial tariff groups: (orig_city_norm, dest_city_norm, categoria_norm)
    bus_tariff_buckets: dict[tuple[str, str, str], dict[str, Any]] = {}

    # Clean CSV rows for pasajes.csv
    pasajes_csv_rows: list[dict[str, Any]] = []

    for row in pasajes_rows:
        modo_raw = (row.get("modo_transporte") or "").strip().upper()
        if modo_raw not in ("AEREO", "TERRESTRE"):
            tipo_raw = (row.get("tipo_transporte") or "").strip().upper()
            modo_raw = "AEREO" if tipo_raw == "VUELO" else "TERRESTRE"
        modo_lower = "aereo" if modo_raw == "AEREO" else "terrestre"
        modo_label = _MODO_LABELS[modo_raw]

        fecha_salida = (row.get("fecha_salida") or "").strip()
        if fecha_salida:
            salida_dates.append(fecha_salida)

        orig_code = (row.get("origen_codigo") or "").strip()
        orig_name_raw = (row.get("origen_nombre") or "").strip()
        dest_code = (row.get("destino_codigo") or "").strip()
        dest_name_raw = (row.get("destino_nombre") or "").strip()

        orig_node = _resolve_pasaje_node(modo_raw, orig_code, orig_name_raw, nodes_by_iata, nodes_by_city)
        dest_node = _resolve_pasaje_node(modo_raw, dest_code, dest_name_raw, nodes_by_iata, nodes_by_city)

        orig_display = str(orig_node["nombre"]) if orig_node else _friendly_city(orig_name_raw or orig_code, nodes_by_city)
        dest_display = str(dest_node["nombre"]) if dest_node else _friendly_city(dest_name_raw or dest_code, nodes_by_city)

        ine_orig = (row.get("codigo_ine_origen") or "").strip()
        if not ine_orig and orig_node:
            ine_orig = str(orig_node["codigo_ine"])
        ine_orig = ine_orig.zfill(2) if ine_orig else ""

        ine_dest = (row.get("codigo_ine_destino") or "").strip()
        if not ine_dest and dest_node:
            ine_dest = str(dest_node["codigo_ine"])
        ine_dest = ine_dest.zfill(2) if ine_dest else ""

        corredor_code = (row.get("corredor") or "").strip().upper()
        if corredor_code in _CORREDOR_LABELS:
            corredor_label = _CORREDOR_LABELS[corredor_code]
        else:
            corredor_code = ""
            corredor_label = "No clasificado"

        operador = (row.get("empresa_aerolinea") or "").strip() or "No especificado"
        servicio = (row.get("numero_vuelo_bus") or "").strip()
        cat_raw = (row.get("categoria_normalizada") or "").strip().upper()
        if cat_raw not in _CATEGORIA_LABELS:
            cat_raw = "ECONOMICA" if modo_raw == "AEREO" else "SIN_CATEGORIA"
        cat_label = _CATEGORIA_LABELS[cat_raw]

        es_escala = _parse_bool(row.get("es_escala"))
        num_escalas = _parse_int(row.get("numero_escalas"), 1 if es_escala else 0)
        duracion = (row.get("escalas_duracion") or "").strip()
        salida_dt = (row.get("fecha_hora_salida") or "").strip()
        llegada_dt = (row.get("fecha_hora_llegada") or "").strip()

        precio = _parse_float(row.get("precio_bob"))
        precio_pos = precio if (precio is not None and precio > 0.0) else None
        precio_min = _parse_float(row.get("precio_minimo_bob"))
        precio_min_pos = precio_min if (precio_min is not None and precio_min > 0.0) else None
        precio_max = _parse_float(row.get("precio_max_bob"))
        precio_max_pos = precio_max if (precio_max is not None and precio_max > 0.0) else None

        if modo_raw == "AEREO":
            air_count += 1
            operators_air.add(operador)
            if precio_pos is not None:
                air_prices_all.append(precio_pos)
                if es_escala:
                    air_prices_escala.append(precio_pos)
                else:
                    air_prices_direct.append(precio_pos)
        else:
            bus_count += 1
            operators_bus.add(operador)
            if precio_pos is not None:
                bus_prices_all.append(precio_pos)

        operators_all.add(operador)
        if precio_pos is not None:
            priced_count += 1
        else:
            unpriced_count += 1

        # Corridors (only classified domestic corridors count toward the 4 domestic buckets)
        if corredor_code in corridor_stats:
            c_stat = corridor_stats[corredor_code]
            c_stat["total"] += 1
            c_stat[modo_lower] += 1
            if precio_pos is not None:
                c_stat["prices"].append(precio_pos)

        # Departments
        if ine_orig in dept_stats:
            ds = dept_stats[ine_orig]
            ds["frecuencias_total"] += 1
            if modo_raw == "AEREO":
                ds["frecuencias_aereo"] += 1
                if precio_pos is not None:
                    ds["prices_aereo"].append(precio_pos)
            else:
                ds["frecuencias_terrestre"] += 1
                if precio_pos is not None:
                    ds["prices_terrestre"].append(precio_pos)
            ds["operadores"].add(operador)
            if orig_node:
                ds["nodos"].add(orig_node["id"])
        if ine_dest in dept_stats:
            dept_stats[ine_dest]["frecuencias_destino"] += 1
            if dest_node:
                dept_stats[ine_dest]["nodos"].add(dest_node["id"])

        # Nodes & Arcs
        if orig_node and dest_node:
            ns_o = node_stats[orig_node["id"]]
            ns_o["salida"] += 1
            ns_o[modo_lower] += 1
            ns_d = node_stats[dest_node["id"]]
            ns_d["llegada"] += 1
            ns_d[modo_lower] += 1

            if orig_node["id"] != dest_node["id"]:
                arc_key = (str(orig_node["id"]), str(dest_node["id"]), modo_lower)
                if arc_key not in arc_buckets:
                    arc_buckets[arc_key] = {
                        "origen_id": orig_node["id"],
                        "destino_id": dest_node["id"],
                        "origen_nombre": orig_node["nombre"],
                        "destino_nombre": dest_node["nombre"],
                        "modo": modo_lower,
                        "modo_etiqueta": modo_label,
                        "corredor": corredor_label,
                        "frecuencias": 0,
                        "prices": [],
                        "operadores": set(),
                        "origen_lat": orig_node["latitud"],
                        "origen_lng": orig_node["longitud"],
                        "destino_lat": dest_node["latitud"],
                        "destino_lng": dest_node["longitud"],
                    }
                ab = arc_buckets[arc_key]
                ab["frecuencias"] += 1
                if precio_pos is not None:
                    ab["prices"].append(precio_pos)
                ab["operadores"].add(operador)

        # Operator buckets
        op_key = (operador, modo_label)
        if op_key not in operator_buckets:
            operator_buckets[op_key] = {
                "operador": operador,
                "modo": modo_label,
                "frecuencias": 0,
                "rutas": set(),
                "prices": [],
            }
        ob = operator_buckets[op_key]
        ob["frecuencias"] += 1
        ob["rutas"].add(f"{orig_display} — {dest_display}")
        if precio_pos is not None:
            ob["prices"].append(precio_pos)

        # Tariff compliance buckets
        if modo_raw == "AEREO":
            oi = (orig_node["iata"] if orig_node and orig_node["iata"] else orig_code).upper()
            di = (dest_node["iata"] if dest_node and dest_node["iata"] else dest_code).upper()
            ak = (oi, di, es_escala)
            if ak not in aerial_tariff_buckets:
                aerial_tariff_buckets[ak] = {
                    "origen_iata": oi,
                    "destino_iata": di,
                    "origen": orig_display,
                    "destino": dest_display,
                    "es_escala": es_escala,
                    "frecuencias": 0,
                    "prices": [],
                }
            atb = aerial_tariff_buckets[ak]
            atb["frecuencias"] += 1
            if precio_pos is not None:
                atb["prices"].append(precio_pos)
        else:
            c1_norm = _norm_key((orig_node["ciudad"] if orig_node else "") or orig_code or orig_display)
            c2_norm = _norm_key((dest_node["ciudad"] if dest_node else "") or dest_code or dest_display)
            bk = (c1_norm, c2_norm, cat_raw)
            if bk not in bus_tariff_buckets:
                bus_tariff_buckets[bk] = {
                    "c1_norm": c1_norm,
                    "c2_norm": c2_norm,
                    "origen": orig_display,
                    "destino": dest_display,
                    "categoria_code": cat_raw,
                    "categoria": cat_label,
                    "frecuencias": 0,
                    "sin_tarifa": 0,
                    "prices": [],
                }
            btb = bus_tariff_buckets[bk]
            btb["frecuencias"] += 1
            if precio_pos is not None:
                btb["prices"].append(precio_pos)
            else:
                btb["sin_tarifa"] += 1

        # Clean pasajes.csv row
        pasajes_csv_rows.append(
            {
                "Modo": modo_label,
                "Fecha de salida": fecha_salida,
                "Origen": orig_display,
                "Departamento de origen": dept_by_code.get(ine_orig, {}).get("departamento", ""),
                "Destino": dest_display,
                "Departamento de destino": dept_by_code.get(ine_dest, {}).get("departamento", ""),
                "Corredor": corredor_label,
                "Operador": operador,
                "Servicio": servicio,
                "Categoría": cat_label,
                "Salida": salida_dt,
                "Llegada": llegada_dt,
                "Escalas": num_escalas,
                "Duración y escalas": duracion,
                "Tarifa (BOB)": _fmt_num_csv(precio_pos),
                "Tarifa mínima (BOB)": _fmt_num_csv(precio_min_pos),
                "Tarifa máxima (BOB)": _fmt_num_csv(precio_max_pos),
            }
        )

    # -----------------------------------------------------------------------
    # 2. Pre-process NAABOL FIDS rows
    # -----------------------------------------------------------------------
    fids_total = len(fids_rows)
    fids_salidas = 0
    fids_llegadas = 0
    fids_estado_counts: dict[str, int] = defaultdict(int)
    fids_airport_buckets: dict[str, dict[str, Any]] = {}
    fids_airline_buckets: dict[str, dict[str, Any]] = {}
    fids_schedule_rows: list[dict[str, Any]] = []
    vuelos_csv_rows: list[dict[str, Any]] = []

    for row in fids_rows:
        iata = (row.get("aeropuerto_iata") or "").strip().upper()
        ap_meta = aeropuertos_by_iata.get(iata, {})
        ap_name = (
            (row.get("aeropuerto_canonico") or "").strip()
            or ap_meta.get("nombre_aeropuerto", "").strip()
            or (row.get("AEROPUERTO") or "").strip()
            or "No especificado"
        )
        ine_ap = (row.get("codigo_ine_aeropuerto") or ap_meta.get("codigo_ine_departamento") or "").strip()
        ine_ap = ine_ap.zfill(2) if ine_ap else ""
        dept_ap = dept_by_code.get(ine_ap, {}).get("departamento", ap_meta.get("departamento", "").strip())
        ciudad_ap = ap_meta.get("ciudad", "").strip() or (nodes_by_iata.get(iata, {}).get("nombre", "") if iata else "")

        op_code = (row.get("TIPO_OPERACION") or "").strip().upper()
        op_label = _OPERACION_LABELS.get(op_code, "Salida")
        if op_code == "L":
            fids_llegadas += 1
        else:
            fids_salidas += 1

        estado_code = (row.get("estado_normalizado") or "").strip().upper()
        if estado_code not in _ESTADO_INFO:
            estado_code = "SIN_ESTADO"
        estado_label, estado_grupo = _ESTADO_INFO[estado_code]
        tiene_estado = estado_code != "SIN_ESTADO"
        es_puntual = estado_grupo == "Puntual"
        es_demorado = estado_code == "DEMORADO"
        es_cancelado = estado_code == "CANCELADO"

        fids_estado_counts[estado_code] += 1

        if ine_ap in dept_stats:
            dept_stats[ine_ap]["vuelos_fids_totales"] += 1
            if tiene_estado:
                dept_stats[ine_ap]["vuelos_fids_con_estado"] += 1

        # Airport bucket
        ap_key = iata or ap_name
        if ap_key not in fids_airport_buckets:
            fids_airport_buckets[ap_key] = {
                "iata": iata,
                "aeropuerto": ap_name,
                "ciudad": ciudad_ap,
                "departamento": dept_ap,
                "operaciones_totales": 0,
                "salidas": 0,
                "llegadas": 0,
                "operaciones_con_estado": 0,
                "puntuales": 0,
                "demorados": 0,
                "cancelados": 0,
            }
        apb = fids_airport_buckets[ap_key]
        apb["operaciones_totales"] += 1
        if op_code == "L":
            apb["llegadas"] += 1
        else:
            apb["salidas"] += 1
        if tiene_estado:
            apb["operaciones_con_estado"] += 1
        if es_puntual:
            apb["puntuales"] += 1
        if es_demorado:
            apb["demorados"] += 1
        if es_cancelado:
            apb["cancelados"] += 1

        # Airline bucket
        aerolinea = (row.get("aerolinea_normalizada") or row.get("NOMBRE_AEROLINEA") or "").strip() or "No especificada"
        if aerolinea not in fids_airline_buckets:
            fids_airline_buckets[aerolinea] = {
                "aerolinea": aerolinea,
                "operaciones_totales": 0,
                "operaciones_con_estado": 0,
                "puntuales": 0,
                "demorados": 0,
                "cancelados": 0,
            }
        alb = fids_airline_buckets[aerolinea]
        alb["operaciones_totales"] += 1
        if tiene_estado:
            alb["operaciones_con_estado"] += 1
        if es_puntual:
            alb["puntuales"] += 1
        if es_demorado:
            alb["demorados"] += 1
        if es_cancelado:
            alb["cancelados"] += 1

        ruta_raw = (row.get("ruta_raw") if "ruta_raw" in row else row.get("RUTA0")) or ""
        ruta_display = _friendly_route_fids(ruta_raw, nodes_by_city)
        tiene_ruta_real = ruta_display != "No especificada"
        ruta_csv = "" if not tiene_ruta_real else ruta_display

        fecha_hora = (row.get("FECHA_HORA_FORMAT") or row.get("FECHA_HORA") or "").strip()
        nro_vuelo = (row.get("NRO_VUELO") or "").strip()
        hora_est = (row.get("HORA_ESTIMADA") or "").strip()
        hora_real = (row.get("HORA_REAL") or "").strip()
        puerta = (row.get("NRO_PUERTA") or "").strip()

        fids_schedule_rows.append(
            {
                "aeropuerto": ap_name,
                "iata": iata,
                "ciudad": ciudad_ap,
                "departamento": dept_ap,
                "operacion": op_label,
                "fecha_hora": fecha_hora,
                "vuelo": nro_vuelo,
                "aerolinea": aerolinea,
                "ruta": ruta_display,
                "hora_estimada": hora_est,
                "hora_real": hora_real,
                "puerta": puerta,
                "estado": estado_label,
                "grupo_estado": estado_grupo,
                "tiene_estado": tiene_estado,
                "_sort_key": (1 if tiene_estado else 0, 1 if tiene_ruta_real else 0, fecha_hora),
            }
        )

        vuelos_csv_rows.append(
            {
                "Aeropuerto": ap_name,
                "Código IATA": iata,
                "Departamento": dept_ap,
                "Operación": op_label,
                "Fecha y hora programada": fecha_hora,
                "Vuelo": nro_vuelo,
                "Aerolínea": aerolinea,
                "Ruta": ruta_csv,
                "Hora estimada": hora_est,
                "Hora real": hora_real,
                "Puerta": puerta,
                "Estado": estado_label,
            }
        )

    fids_con_estado = sum(cnt for code, cnt in fids_estado_counts.items() if code != "SIN_ESTADO")
    fids_sin_estado = fids_estado_counts.get("SIN_ESTADO", 0)
    fids_puntuales = sum(
        cnt for code, cnt in fids_estado_counts.items() if _ESTADO_INFO.get(code, ("", ""))[1] == "Puntual"
    )
    fids_demorados = fids_estado_counts.get("DEMORADO", 0)
    fids_cancelados = fids_estado_counts.get("CANCELADO", 0)
    fids_puntualidad_pct = (
        round((fids_puntuales / fids_con_estado) * 100.0, 1) if fids_con_estado > 0 else None
    )

    # Sort schedule rows: reported statuses first, then real routes, then newest schedule time
    fids_schedule_rows.sort(key=lambda r: r["_sort_key"], reverse=True)
    for item in fids_schedule_rows:
        item.pop("_sort_key", None)

    # -----------------------------------------------------------------------
    # 3. Assemble JSON payloads
    # -----------------------------------------------------------------------

    # 3a. territorio.json
    territorio_departamentos: list[dict[str, Any]] = []
    for d in departamentos:
        code = d["codigo_ine"]
        ds = dept_stats[code]
        territorio_departamentos.append(
            {
                "codigo_ine": code,
                "departamento": d["departamento"],
                "sigla": d["sigla"],
                "capital": d["capital"],
                "frecuencias_total": ds["frecuencias_total"],
                "frecuencias_aereo": ds["frecuencias_aereo"],
                "frecuencias_terrestre": ds["frecuencias_terrestre"],
                "frecuencias_destino": ds["frecuencias_destino"],
                "tarifa_mediana_aerea_bob": _median_or_none(ds["prices_aereo"]),
                "tarifa_mediana_terrestre_bob": _median_or_none(ds["prices_terrestre"]),
                "operadores": len(ds["operadores"]),
                "nodos_activos": len(ds["nodos"]),
                "vuelos_fids_totales": ds["vuelos_fids_totales"],
                "vuelos_fids_con_estado": ds["vuelos_fids_con_estado"],
            }
        )

    territorio_nodos: list[dict[str, Any]] = []
    for n in nodes:
        ns = node_stats[n["id"]]
        territorio_nodos.append(
            {
                "id": n["id"],
                "nombre": n["nombre"],
                "ciudad": n["ciudad"],
                "tipo": n["tipo"],
                "tipo_etiqueta": n["tipo_etiqueta"],
                "iata": n["iata"],
                "codigo_ine": n["codigo_ine"],
                "departamento": n["departamento"],
                "corredor": n["corredor"],
                "latitud": n["latitud"],
                "longitud": n["longitud"],
                "frecuencias_salida": ns["salida"],
                "frecuencias_llegada": ns["llegada"],
                "frecuencias_aereo": ns["aereo"],
                "frecuencias_terrestre": ns["terrestre"],
            }
        )

    territorio_arcos: list[dict[str, Any]] = []
    for ab in sorted(
        arc_buckets.values(),
        key=lambda x: (-x["frecuencias"], x["origen_nombre"], x["destino_nombre"], x["modo"]),
    ):
        territorio_arcos.append(
            {
                "origen_id": ab["origen_id"],
                "destino_id": ab["destino_id"],
                "origen_nombre": ab["origen_nombre"],
                "destino_nombre": ab["destino_nombre"],
                "modo": ab["modo"],
                "modo_etiqueta": ab["modo_etiqueta"],
                "corredor": ab["corredor"],
                "frecuencias": ab["frecuencias"],
                "frecuencias_con_tarifa": len(ab["prices"]),
                "tarifa_mediana_bob": _median_or_none(ab["prices"]),
                "operadores": len(ab["operadores"]),
                "origen_lat": ab["origen_lat"],
                "origen_lng": ab["origen_lng"],
                "destino_lat": ab["destino_lat"],
                "destino_lng": ab["destino_lng"],
            }
        )

    territorio_json = {
        "departamentos": territorio_departamentos,
        "nodos": territorio_nodos,
        "arcos": territorio_arcos,
    }

    # 3b. resumen.json
    total_pasajes = air_count + bus_count
    air_routes_count = sum(1 for a in territorio_arcos if a["modo"] == "aereo")
    bus_routes_count = sum(1 for a in territorio_arcos if a["modo"] == "terrestre")
    active_depts = sum(
        1 for d in territorio_departamentos if d["frecuencias_total"] > 0 or d["frecuencias_destino"] > 0
    )

    modos_summary = [
        {
            "modo": "aereo",
            "etiqueta": "Aéreo",
            "frecuencias": air_count,
            "participacion_pct": round((air_count / total_pasajes) * 100.0, 2) if total_pasajes else 0.0,
            "tarifa_mediana_bob": _median_or_none(air_prices_all),
            "operadores": len(operators_air),
        },
        {
            "modo": "terrestre",
            "etiqueta": "Terrestre",
            "frecuencias": bus_count,
            "participacion_pct": round((bus_count / total_pasajes) * 100.0, 2) if total_pasajes else 0.0,
            "tarifa_mediana_bob": _median_or_none(bus_prices_all),
            "operadores": len(operators_bus),
        },
    ]

    corredores_summary = []
    for code in _CORREDOR_ORDER:
        cs = corridor_stats[code]
        corredores_summary.append(
            {
                "corredor": _CORREDOR_LABELS[code],
                "frecuencias": cs["total"],
                "aereo": cs["aereo"],
                "terrestre": cs["terrestre"],
                "participacion_pct": round((cs["total"] / total_pasajes) * 100.0, 2) if total_pasajes else 0.0,
                "tarifa_mediana_bob": _median_or_none(cs["prices"]),
            }
        )

    top_rutas = [
        {
            "ruta": f"{a['origen_nombre']} — {a['destino_nombre']}",
            "origen": a["origen_nombre"],
            "destino": a["destino_nombre"],
            "modo": a["modo_etiqueta"],
            "corredor": a["corredor"],
            "frecuencias": a["frecuencias"],
            "tarifa_mediana_bob": a["tarifa_mediana_bob"],
            "operadores": a["operadores"],
        }
        for a in territorio_arcos[:20]
    ]

    top_operadores = [
        {
            "operador": ob["operador"],
            "modo": ob["modo"],
            "frecuencias": ob["frecuencias"],
            "rutas": len(ob["rutas"]),
            "tarifa_mediana_bob": _median_or_none(ob["prices"]),
        }
        for ob in sorted(
            operator_buckets.values(),
            key=lambda x: (-x["frecuencias"], x["operador"], x["modo"]),
        )
    ]

    resumen_json = {
        "actualizacion": _extract_update_date(report, pasajes_rows, fids_rows),
        "periodo_salidas": {
            "inicio": min(salida_dates) if salida_dates else "",
            "fin": max(salida_dates) if salida_dates else "",
        },
        "fuentes": _FUENTES_OFICIALES,
        "kpis": {
            "frecuencias_totales": total_pasajes,
            "frecuencias_aereas": air_count,
            "frecuencias_terrestres": bus_count,
            "rutas_activas": len(territorio_arcos),
            "rutas_aereas": air_routes_count,
            "rutas_terrestres": bus_routes_count,
            "tarifa_mediana_aerea_bob": _median_or_none(air_prices_all),
            "tarifa_mediana_aerea_directa_bob": _median_or_none(air_prices_direct),
            "tarifa_mediana_terrestre_bob": _median_or_none(bus_prices_all),
            "frecuencias_con_tarifa": priced_count,
            "frecuencias_sin_tarifa": unpriced_count,
            "frecuencias_terrestres_con_tarifa": len(bus_prices_all),
            "frecuencias_terrestres_sin_tarifa": bus_count - len(bus_prices_all),
            "puntualidad_pct": fids_puntualidad_pct,
            "operaciones_fids_totales": fids_total,
            "operaciones_fids_con_estado": fids_con_estado,
            "operadores_activos": len(operators_all),
            "operadores_aereos": len(operators_air),
            "operadores_terrestres": len(operators_bus),
            "departamentos_activos": active_depts,
            "departamentos_totales": len(departamentos),
        },
        "modos": modos_summary,
        "corredores": corredores_summary,
        "top_rutas": top_rutas,
        "top_operadores": top_operadores,
    }

    # 3c. tarifas.json
    tarifas_aereo_list: list[dict[str, Any]] = []
    directo_ofertas = 0
    directo_sobre_techo = 0
    escala_ofertas = 0
    escala_sobre_techo = 0
    aereo_sin_ref = 0

    for atb in sorted(
        aerial_tariff_buckets.values(),
        key=lambda x: (x["es_escala"], -x["frecuencias"], x["origen"], x["destino"]),
    ):
        prices = atb["prices"]
        med = _median_or_none(prices)
        avg = _mean_or_none(prices)
        pmin = _min_or_none(prices)
        pmax = _max_or_none(prices)
        ref = tmr_lookup.get((atb["origen_iata"], atb["destino_iata"]))
        tmr = ref["tmr_bob"] if ref else None
        dua = ref["dua_bob"] if ref else None
        tmr_dua = ref["valor_billete_bob"] if ref else None

        sobre = 0
        brecha_pct: float | None = None
        if tmr_dua is not None and tmr_dua > 0:
            sobre = sum(1 for p in prices if p > tmr_dua)
            if med is None:
                estado_a = "Sin tarifa publicada"
            else:
                brecha_pct = round(((med - tmr_dua) / tmr_dua) * 100.0, 2)
                estado_a = "Sobre techo" if med > tmr_dua else "En techo"
        else:
            aereo_sin_ref += atb["frecuencias"]
            estado_a = "Sin tarifa publicada" if med is None else "Sin referencia"

        if atb["es_escala"]:
            escala_ofertas += atb["frecuencias"]
            escala_sobre_techo += sobre
        else:
            directo_ofertas += atb["frecuencias"]
            directo_sobre_techo += sobre

        tarifas_aereo_list.append(
            {
                "origen_iata": atb["origen_iata"],
                "destino_iata": atb["destino_iata"],
                "origen": atb["origen"],
                "destino": atb["destino"],
                "ruta": f"{atb['origen']} — {atb['destino']}",
                "es_escala": atb["es_escala"],
                "tipo_servicio": "Con escala" if atb["es_escala"] else "Directo",
                "frecuencias": atb["frecuencias"],
                "tarifa_mediana_bob": med,
                "tarifa_promedio_bob": avg,
                "tarifa_min_bob": pmin,
                "tarifa_max_bob": pmax,
                "tmr_bob": tmr,
                "dua_bob": dua,
                "tmr_dua_bob": tmr_dua,
                "brecha_mediana_pct": brecha_pct,
                "n_ofertas_sobre_techo": sobre,
                "estado": estado_a,
            }
        )

    tarifas_terrestre_list: list[dict[str, Any]] = []
    tot_bus_con_tarifa = 0
    tot_bus_sin_tarifa = 0
    tot_bajo_piso = 0
    tot_en_banda = 0
    tot_sobre_techo = 0
    tot_no_reguladas = 0

    for btb in sorted(
        bus_tariff_buckets.values(),
        key=lambda x: (-x["frecuencias"], x["origen"], x["destino"], x["categoria"]),
    ):
        c1, c2 = btb["c1_norm"], btb["c2_norm"]
        pair = (c1, c2) if c1 <= c2 else (c2, c1)
        env = att_envelopes.get(pair)
        cat_code = btb["categoria_code"]

        banda_min: float | None = None
        banda_max: float | None = None
        variantes = env["variantes_carretera"] if env else 0
        if env and cat_code in ("NORMAL", "SEMICAMA", "CAMA"):
            cat_lower = cat_code.lower()
            banda_min = env.get(f"{cat_lower}_min_bob")
            banda_max = env.get(f"{cat_lower}_max_bob")

        prices = btb["prices"]
        con_tarifa = len(prices)
        sin_tarifa = btb["sin_tarifa"]
        med = _median_or_none(prices)
        avg = _mean_or_none(prices)
        pmin = _min_or_none(prices)
        pmax = _max_or_none(prices)

        bajo = 0
        en_banda = 0
        sobre = 0
        no_reg = 0
        brecha_techo_pct: float | None = None

        if banda_min is not None and banda_max is not None and banda_max > 0:
            for p in prices:
                if p < banda_min:
                    bajo += 1
                elif p > banda_max:
                    sobre += 1
                else:
                    en_banda += 1
            if med is not None:
                brecha_techo_pct = round(((med - banda_max) / banda_max) * 100.0, 2)
        else:
            no_reg = con_tarifa

        if con_tarifa == 0:
            estado_b = "Sin tarifa publicada"
        elif banda_max is None or banda_min is None or banda_max <= 0:
            estado_b = "No regulada"
        elif med is not None and med > banda_max:
            estado_b = "Sobre techo"
        elif med is not None and med < banda_min:
            estado_b = "Bajo piso"
        else:
            estado_b = "En banda"

        tot_bus_con_tarifa += con_tarifa
        tot_bus_sin_tarifa += sin_tarifa
        tot_bajo_piso += bajo
        tot_en_banda += en_banda
        tot_sobre_techo += sobre
        tot_no_reguladas += no_reg

        tarifas_terrestre_list.append(
            {
                "origen": btb["origen"],
                "destino": btb["destino"],
                "ruta": f"{btb['origen']} — {btb['destino']}",
                "categoria": btb["categoria"],
                "frecuencias": btb["frecuencias"],
                "con_tarifa": con_tarifa,
                "sin_tarifa": sin_tarifa,
                "tarifa_mediana_bob": med,
                "tarifa_promedio_bob": avg,
                "tarifa_min_bob": pmin,
                "tarifa_max_bob": pmax,
                "banda_min_bob": banda_min,
                "banda_max_bob": banda_max,
                "brecha_techo_pct": brecha_techo_pct,
                "ofertas_bajo_piso": bajo,
                "ofertas_en_banda": en_banda,
                "n_ofertas_sobre_techo": sobre,
                "n_ofertas_no_reguladas": no_reg,
                "variantes_carretera": variantes,
                "estado": estado_b,
            }
        )

    tarifas_json = {
        "resumen": {
            "aereo": {
                "total_ofertas": air_count,
                "directo_ofertas": directo_ofertas,
                "n_directo_sobre_techo": directo_sobre_techo,
                "directo_mediana_bob": _median_or_none(air_prices_direct),
                "escala_ofertas": escala_ofertas,
                "n_escala_sobre_techo": escala_sobre_techo,
                "escala_mediana_bob": _median_or_none(air_prices_escala),
                "grupos_directo": sum(1 for r in tarifas_aereo_list if not r["es_escala"]),
                "grupos_escala": sum(1 for r in tarifas_aereo_list if r["es_escala"]),
                "sin_referencia": aereo_sin_ref,
            },
            "terrestre": {
                "total_ofertas": bus_count,
                "con_tarifa": tot_bus_con_tarifa,
                "sin_tarifa": tot_bus_sin_tarifa,
                "bajo_piso": tot_bajo_piso,
                "en_banda": tot_en_banda,
                "n_sobre_techo": tot_sobre_techo,
                "n_no_reguladas": tot_no_reguladas,
                "mediana_bob": _median_or_none(bus_prices_all),
                "grupos": len(tarifas_terrestre_list),
            },
        },
        "aereo": tarifas_aereo_list,
        "terrestre": tarifas_terrestre_list,
    }

    # 3d. vuelos.json
    estados_list: list[dict[str, Any]] = []
    for code in _ESTADO_DISPLAY_ORDER:
        cnt = fids_estado_counts.get(code, 0)
        if cnt <= 0:
            continue
        label, grupo = _ESTADO_INFO[code]
        pct_inf = round((cnt / fids_con_estado) * 100.0, 1) if (code != "SIN_ESTADO" and fids_con_estado > 0) else None
        pct_tot = round((cnt / fids_total) * 100.0, 1) if fids_total > 0 else 0.0
        estados_list.append(
            {
                "estado": label,
                "grupo": grupo,
                "cantidad": cnt,
                "porcentaje_total": pct_tot,
                "porcentaje_informados": pct_inf,
            }
        )

    aeropuertos_list: list[dict[str, Any]] = []
    for apb in sorted(
        fids_airport_buckets.values(),
        key=lambda x: (-x["operaciones_con_estado"], -x["operaciones_totales"], x["aeropuerto"]),
    ):
        con_est = apb["operaciones_con_estado"]
        aeropuertos_list.append(
            {
                **apb,
                "puntualidad_pct": round((apb["puntuales"] / con_est) * 100.0, 1) if con_est > 0 else None,
            }
        )

    aerolineas_list: list[dict[str, Any]] = []
    for alb in sorted(
        fids_airline_buckets.values(),
        key=lambda x: (-x["operaciones_con_estado"], -x["operaciones_totales"], x["aerolinea"]),
    ):
        con_est = alb["operaciones_con_estado"]
        aerolineas_list.append(
            {
                **alb,
                "puntualidad_pct": round((alb["puntuales"] / con_est) * 100.0, 1) if con_est > 0 else None,
            }
        )

    vuelos_json = {
        "resumen": {
            "total_registros": fids_total,
            "salidas": fids_salidas,
            "llegadas": fids_llegadas,
            "con_estado": fids_con_estado,
            "sin_estado": fids_sin_estado,
            "puntuales": fids_puntuales,
            "demorados": fids_demorados,
            "cancelados": fids_cancelados,
            "puntualidad_pct": fids_puntualidad_pct,
            "aeropuertos_con_operaciones": len(aeropuertos_list),
            "aerolineas_activas": len(aerolineas_list),
        },
        "estados": estados_list,
        "aeropuertos": aeropuertos_list,
        "aerolineas": aerolineas_list,
        "vuelos": fids_schedule_rows,
    }

    # 3e. search_index.json (clean Spanish, zero snake_case, zero technical jargon)
    search_index: list[dict[str, str]] = []
    for d in territorio_departamentos:
        search_index.append(
            {
                "tipo": "Departamento",
                "titulo": d["departamento"],
                "subtitulo": (
                    f"{d['frecuencias_total']} frecuencias de salida "
                    f"({d['frecuencias_aereo']} aéreas, {d['frecuencias_terrestre']} terrestres)"
                ),
                "url": "territorio/",
                "meta": d["sigla"],
            }
        )
    for n in territorio_nodos:
        total_node = n["frecuencias_salida"] + n["frecuencias_llegada"]
        iata_suffix = f" ({n['iata']})" if n["iata"] else ""
        search_index.append(
            {
                "tipo": n["tipo_etiqueta"],
                "titulo": f"{n['nombre']}{iata_suffix}",
                "subtitulo": f"{n['departamento']} · {n['corredor']} · {total_node} frecuencias",
                "url": "territorio/",
                "meta": n["departamento"],
            }
        )
    for a in territorio_arcos:
        tarifa_txt = (
            f"Mediana {a['tarifa_mediana_bob']:.0f} BOB"
            if a["tarifa_mediana_bob"] is not None
            else "Sin tarifa publicada"
        )
        search_index.append(
            {
                "tipo": f"Ruta {a['modo_etiqueta'].lower()}",
                "titulo": f"{a['origen_nombre']} — {a['destino_nombre']}",
                "subtitulo": f"{a['frecuencias']} frecuencias · {tarifa_txt} · {a['corredor']}",
                "url": "tarifas/",
                "meta": a["modo_etiqueta"],
            }
        )
    for op in top_operadores:
        search_index.append(
            {
                "tipo": "Operador",
                "titulo": op["operador"],
                "subtitulo": f"{op['modo']} · {op['frecuencias']} frecuencias en {op['rutas']} rutas",
                "url": "",
                "meta": op["modo"],
            }
        )
    for ap in aeropuertos_list:
        search_index.append(
            {
                "tipo": "Tablero",
                "titulo": f"{ap['aeropuerto']} ({ap['iata']})" if ap["iata"] else ap["aeropuerto"],
                "subtitulo": (
                    f"{ap['operaciones_totales']} operaciones registradas "
                    f"({ap['operaciones_con_estado']} con estado informado)"
                ),
                "url": "vuelos/",
                "meta": ap["departamento"],
            }
        )

    # -----------------------------------------------------------------------
    # 4. Prepare clean reference CSV exports (tarifas_aereas.csv, bandas_terrestres.csv)
    # -----------------------------------------------------------------------
    tarifas_aereas_csv_rows = [
        {
            "Origen IATA": row.get("origen_iata", "").strip().upper(),
            "Destino IATA": row.get("destino_iata", "").strip().upper(),
            "Ciudad de origen": row.get("origen_ciudad", "").strip(),
            "Ciudad de destino": row.get("destino_ciudad", "").strip(),
            "Tarifa máxima de referencia (BOB)": _fmt_num_csv(_parse_float(row.get("tmr_bob"))),
            "Derecho de uso de aeropuerto (BOB)": _fmt_num_csv(_parse_float(row.get("dua_bob"))),
            "Valor total de referencia (BOB)": _fmt_num_csv(_parse_float(row.get("valor_billete_bob"))),
            "Normativa": row.get("fuente_normativa", "").strip(),
        }
        for row in tarifas_aereas_rows
    ]

    def _pos_float(raw: Any) -> float | None:
        val = _parse_float(raw)
        return val if (val is not None and val > 0) else None

    bandas_terrestres_csv_rows = []
    for row in bandas_terrestres_rows:
        trazado_raw = (row.get("detalle_ruta") or "").strip().lower()
        trazado = _TRAZADO_LABELS.get(trazado_raw, (row.get("detalle_ruta") or "").strip())
        bandas_terrestres_csv_rows.append(
            {
                "Ciudad de origen": _friendly_city(row.get("origen_ciudad", ""), nodes_by_city),
                "Ciudad de destino": _friendly_city(row.get("destino_ciudad", ""), nodes_by_city),
                "Trazado": trazado,
                "Normal mínimo (BOB)": _fmt_num_csv(_pos_float(row.get("normal_min_bob"))),
                "Normal máximo (BOB)": _fmt_num_csv(_pos_float(row.get("normal_max_bob"))),
                "Semicama mínimo (BOB)": _fmt_num_csv(_pos_float(row.get("semicama_min_bob"))),
                "Semicama máximo (BOB)": _fmt_num_csv(_pos_float(row.get("semicama_max_bob"))),
                "Cama mínimo (BOB)": _fmt_num_csv(_pos_float(row.get("cama_min_bob"))),
                "Cama máximo (BOB)": _fmt_num_csv(_pos_float(row.get("cama_max_bob"))),
                "Normativa": row.get("fuente_normativa", "").strip(),
            }
        )

    # -----------------------------------------------------------------------
    # 5. Write all outputs to output_dir ONLY
    # -----------------------------------------------------------------------
    output_dir.mkdir(parents=True, exist_ok=True)

    generated_json = [
        _write_json(output_dir / "resumen.json", resumen_json),
        _write_json(output_dir / "territorio.json", territorio_json),
        _write_json(output_dir / "tarifas.json", tarifas_json),
        _write_json(output_dir / "vuelos.json", vuelos_json),
        _write_json(output_dir / "search_index.json", search_index),
    ]

    generated_csv = [
        _write_csv(
            output_dir / "pasajes.csv",
            [
                "Modo",
                "Fecha de salida",
                "Origen",
                "Departamento de origen",
                "Destino",
                "Departamento de destino",
                "Corredor",
                "Operador",
                "Servicio",
                "Categoría",
                "Salida",
                "Llegada",
                "Escalas",
                "Duración y escalas",
                "Tarifa (BOB)",
                "Tarifa mínima (BOB)",
                "Tarifa máxima (BOB)",
            ],
            pasajes_csv_rows,
        ),
        _write_csv(
            output_dir / "vuelos.csv",
            [
                "Aeropuerto",
                "Código IATA",
                "Departamento",
                "Operación",
                "Fecha y hora programada",
                "Vuelo",
                "Aerolínea",
                "Ruta",
                "Hora estimada",
                "Hora real",
                "Puerta",
                "Estado",
            ],
            vuelos_csv_rows,
        ),
        _write_csv(
            output_dir / "tarifas_aereas.csv",
            [
                "Origen IATA",
                "Destino IATA",
                "Ciudad de origen",
                "Ciudad de destino",
                "Tarifa máxima de referencia (BOB)",
                "Derecho de uso de aeropuerto (BOB)",
                "Valor total de referencia (BOB)",
                "Normativa",
            ],
            tarifas_aereas_csv_rows,
        ),
        _write_csv(
            output_dir / "bandas_terrestres.csv",
            [
                "Ciudad de origen",
                "Ciudad de destino",
                "Trazado",
                "Normal mínimo (BOB)",
                "Normal máximo (BOB)",
                "Semicama mínimo (BOB)",
                "Semicama máximo (BOB)",
                "Cama mínimo (BOB)",
                "Cama máximo (BOB)",
                "Normativa",
            ],
            bandas_terrestres_csv_rows,
        ),
    ]

    record_counts = {
        "pasajes": len(pasajes_csv_rows),
        "vuelos": len(vuelos_csv_rows),
        "tarifas_aereas": len(tarifas_aereas_csv_rows),
        "bandas_terrestres": len(bandas_terrestres_csv_rows),
        "departamentos": len(territorio_departamentos),
        "nodos": len(territorio_nodos),
        "arcos": len(territorio_arcos),
        "search_index": len(search_index),
    }

    return ExplorerSyncResult(
        output_dir=output_dir,
        generated_json=generated_json,
        generated_csv=generated_csv,
        record_counts=record_counts,
    )
