"""Shared strictly opaque-box helpers for the 4-tier E2E test suite.

Top-level imports are strictly Python stdlib so pytest collection succeeds
cleanly in any Python environment (/opt/pipx/bin/pytest or uv run pytest).
Third-party tools (pyyaml, pyarrow, duckdb, odkn, Playwright) are invoked
lazily or via subprocesses in the project environment.
"""

from __future__ import annotations

import contextlib
import csv
import hashlib
import http.server
import io
import json
import os
import re
import shutil
import socketserver
import stat
import subprocess
import tempfile
import threading
import tomllib
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import unquote, urlsplit

REPO_ROOT = Path(__file__).resolve().parents[2]
ODKN_PINNED_SPEC = (
    "git+https://github.com/andres-chirinos/odkn.git"
    "@a63cb2eff6d21aaf8b63097cb68f103c9e1c7167"
    "#subdirectory=usecases/odkn/python"
)

# Canonical Bolivian & regulatory constants
BOLIVIA_BBOX = (-69.64, -22.9, -57.45, -9.67)  # west, south, east, north
INE_DPA_CODES = {"01", "02", "03", "04", "05", "06", "07", "08", "09"}
INE_DPA_NAMES = {
    "01": "Chuquisaca",
    "02": "La Paz",
    "03": "Cochabamba",
    "04": "Oruro",
    "05": "Potosí",
    "06": "Tarija",
    "07": "Santa Cruz",
    "08": "Beni",
    "09": "Pando",
}
NAABOL_14_IATA = {
    "LPB", "VVI", "CBB", "SRE", "TJA", "TDD", "UYU",
    "ORU", "POI", "CIJ", "RIB", "RBQ", "GYA", "BYC",
}
ALL_15_IATA = NAABOL_14_IATA | {"PSZ"}
TMR_13_IATA = ALL_15_IATA - {"POI", "BYC"}
VALID_CORRIDORS = {"TRONCAL", "SUR", "NORTE", "FRONTERA"}

ATT_NULL_CORRIDORS = {
    frozenset({"ORURO", "VILLAZON"}),
    frozenset({"ORURO", "TARIJA"}),
    frozenset({"TARIJA", "VILLAZON"}),
    frozenset({"TARIJA", "SUCRE"}),
}
ATT_DUAL_HIGHWAY_PAIRS = {
    frozenset({"COCHABAMBA", "SANTA CRUZ"}),
    frozenset({"LA PAZ", "SANTA CRUZ"}),
}

LEGACY_19_CITIES = {
    "LA PAZ", "EL ALTO", "SANTA CRUZ", "COCHABAMBA", "SUCRE", "TARIJA",
    "ORURO", "POTOSI", "TRINIDAD", "COBIJA", "UYUNI", "RIBERALTA",
    "GUAYARAMERIN", "RURRENABAQUE", "PUERTO SUAREZ", "YACUIBA",
    "VILLAZON", "CAMARGO", "DESAGUADERO",
}
MINOR_DOMESTIC_TOWNS = {
    "LLALLAGUA": "05",
    "PUERTO QUIJARRO": "07",
    "SAN IGNACIO DE VELASCO": "07",
}

RAW_FIDS_COLUMNS = [
    "fecha_consulta", "AEROPUERTO", "TIPO_OPERACION", "FECHA_HORA_FORMAT",
    "FECHA", "FECHA_HORA", "NRO_VUELO", "NOMBRE_AEROLINEA", "ID_EMPRESA",
    "RUTA0", "HORA_ESTIMADA", "HORA_REAL", "NRO_PUERTA", "OBSERVACION",
    "OBSERVACION_INGLES", "COD_COMENTARIO", "IDDW_ITINERARIO",
    "ID_ITINERARIO", "CORRELATIVO",
]
RECONCILED_FIDS_COLUMNS = [
    "aeropuerto_canonico", "aeropuerto_iata", "codigo_ine_origen",
    "ruta_raw", "codigo_ine_destino", "estado_normalizado",
    "aerolinea_normalizada", "es_cuarentena", "motivo_cuarentena",
]
RAW_PASAJES_COLUMNS = [
    "fecha_consulta", "tipo_transporte", "fecha_salida", "origen_codigo",
    "origen_nombre", "destino_codigo", "destino_nombre", "empresa_aerolinea",
    "codigo_empresa", "numero_vuelo_bus", "fecha_hora_salida",
    "fecha_hora_llegada", "categoria_cabina", "detalles_vehiculo",
    "escalas_duracion", "es_escala", "numero_escalas", "precio_bob",
    "precio_max_bob", "precio_minimo_bob",
]
RECONCILED_PASAJES_COLUMNS = [
    "modo_transporte", "categoria_normalizada", "codigo_ine_origen",
    "codigo_ine_destino", "corredor", "sin_tarifa_publicada",
    "es_cuarentena", "motivo_cuarentena",
]

REQUIRED_CLI_SUBCOMMANDS = [
    "extract-fids",
    "extract-pasajes",
    "reconcile",
    "sync-odkn",
    "sync-dashboard",
    "upload-kaggle",
    "pipeline",
]

REQUIRED_DATASETS = [
    "vuelos_fids",
    "vuelos_pasajes",
    "tarifas_referencia_aereas",
    "bandas_tarifarias_terrestres",
]
REQUIRED_CLASSIFICATIONS = [
    "departamentos_ine_dpa",
    "nodos_transporte",
    "modos_transporte",
    "categorias_cabina",
    "corredores_transporte",
    "estados_vuelo_naabol",
]
REQUIRED_KNOWLEDGE_SUBDIRS = [
    "datasets",
    "classifications",
    "crosswalks",
    "variables",
    "rules",
    "computations",
]

PUBLIC_ROUTES = ["/", "/territorio/", "/tarifas/", "/vuelos/", "/datos/"]
NAV_LABELS = ["Resumen", "Territorio", "Tarifas", "Vuelos", "Datos"]
PUBLIC_JSON_FILES = [
    "resumen.json",
    "territorio.json",
    "tarifas.json",
    "vuelos.json",
    "search_index.json",
]
PUBLIC_CSV_FILES = [
    "pasajes.csv",
    "vuelos.csv",
    "tarifas_aereas.csv",
    "bandas_terrestres.csv",
]
INTERNAL_AUDIT_COLS = {
    "es_cuarentena", "motivo_cuarentena", "fue_reparado",
    "codigo_ine_origen", "codigo_ine_destino", "codigo_ine_departamento",
    "row_hash", "source_file", "esquema_taxonomico",
}

MANDATED_PALETTE_HEX: dict[str, tuple[int, int, int]] = {
    "#fafaf8": (250, 250, 248),  # warm paper page background
    "#ffffff": (255, 255, 255),  # flat card / surface background
    "#f4f3ee": (244, 243, 238),  # subtle surface
    "#e4e2dc": (228, 226, 220),  # hairline 1px border
    "#cbc8bf": (203, 200, 191),  # --border-strong
    "#1d4e6e": (29, 78, 110),    # semantic accent (ocean/blue)
    "#b84a39": (184, 74, 57),    # semantic danger/terracotta
    "#c27d2c": (194, 125, 44),   # semantic ochre/warning
    "#5a626a": (90, 98, 106),    # semantic muted slate
}

# Banned technical jargon in visible public UI text (case-insensitive for terms,
# digit/colon-negative-lookaround 1:0 so flight times like 11:05 never false-positive
# while (1:0) / 1:0. are caught, plus case-insensitive snake_case identifiers).
FORBIDDEN_JARGON_TERMS_RE = re.compile(
    r"\b("
    r"ODKN|OKF|ODCS|Plane\s*[012]|Drift|XKOS|Crosswalk|DuckDB|SQL|"
    r"Tier\s*[12]|st/v1|ine-dpa|TLP:CLEAR|TLP|SHA-?256|RFC[\s-]4180|UTF-8|BOM|"
    r"cuarentena|Datalake|DataMesh|parquet|datapackage|tableschema|JSON-LD|"
    r"SKOS|DCAT|OpenAPI|MCP|OBSCD|MEFP|Ministerio\s+de\s+Econom[ií]a|"
    r"Quarto|Leaflet|Chart\.js|sidecar|reconciliation_report|redacted|"
    r"fue_reparado|esquema_taxonomico|codigo_ine|"
    r"pasajeros\s+estimados|consumo\s+econ[oó]mico"
    r")\b|(?<![\d:])1:0(?![\d:])",
    re.IGNORECASE,
)
SNAKE_CASE_RE = re.compile(r"\b[a-z]+_[a-z0-9_]+\b", re.IGNORECASE)
FORBIDDEN_JARGON_RE = re.compile(
    rf"(?:{FORBIDDEN_JARGON_TERMS_RE.pattern})|(?:{SNAKE_CASE_RE.pattern})",
    re.IGNORECASE,
)
HEURISTIC_PROXY_RE = re.compile(
    r"\b(pasajeros_estimados|pasajeros\s+estimados|consumo_economico|"
    r"consumo\s+econ[oó]mico|gasto_estimado|proxy_consumo|mobility_index)\b"
    r"|\*\s*120\b|\*\s*38\b",
    re.IGNORECASE,
)
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
RFC3339_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
)
ACTOR_RE = re.compile(r"^([^\s/:]+/\S+|[A-Za-z][A-Za-z0-9+.-]*:\S+)$")
CONCEPT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9/_-]*$")
SPDX_RE = re.compile(
    r"^[A-Za-z0-9.+-]+( (AND|OR|WITH) [A-Za-z0-9.+-]+)*$"
)
RECOMMENDED_ODKN_PREDICATES = {
    "skos:exactMatch", "skos:closeMatch", "skos:broadMatch",
    "skos:narrowMatch", "skos:relatedMatch", "skos:related",
    "dct:conformsTo", "dct:isPartOf", "dct:hasPart", "dct:references",
    "dct:isReferencedBy", "dct:replaces", "dct:isReplacedBy",
    "dcat:inSeries", "prov:wasDerivedFrom", "prov:used", "owl:sameAs",
}

MIME_MAP = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".md": "text/markdown; charset=utf-8",
    ".yaml": "application/yaml; charset=utf-8",
    ".yml": "application/yaml; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}


# ---------------------------------------------------------------------------
# Subprocess & CLI helpers
# ---------------------------------------------------------------------------

def run_cmd(
    cmd: list[str],
    *,
    cwd: Path | str | None = None,
    env: dict[str, str] | None = None,
    timeout: int = 120,
    input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd is not None else None,
        env=merged_env,
        input=input_text,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def run_cli(
    *args: str,
    repo_root: Path = REPO_ROOT,
    cwd: Path | str | None = None,
    env: dict[str, str] | None = None,
    timeout: int = 120,
    via_module: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Invoke the public CLI entrypoint via uv in the project venv."""
    base = ["uv", "run", "--project", str(repo_root), "--no-sync"]
    if via_module:
        cmd = base + ["python", "-m", "pasajes_y_vuelos", *args]
    else:
        cmd = base + ["pasajes-y-vuelos", *args]
    return run_cmd(cmd, cwd=cwd or repo_root, env=env, timeout=timeout)


def run_project_python(
    code: str,
    *,
    repo_root: Path = REPO_ROOT,
    cwd: Path | str | None = None,
    env: dict[str, str] | None = None,
    timeout: int = 120,
    with_deps: list[str] | None = None,
) -> subprocess.CompletedProcess[str]:
    cmd = ["uv", "run"]
    if with_deps:
        for dep in with_deps:
            cmd.extend(["--with", dep])
    else:
        cmd.extend(["--project", str(repo_root), "--no-sync"])
    cmd.extend(["python", "-c", code])
    return run_cmd(cmd, cwd=cwd or repo_root, env=env, timeout=timeout)


def resolve_odkn_cmd(repo_root: Path = REPO_ROOT) -> list[str]:
    """Return runnable odkn CLI command (project .venv first, else pinned uvx)."""
    venv_cmd = ["uv", "run", "--project", str(repo_root), "--no-sync", "odkn"]
    probe = run_cmd(venv_cmd + ["--help"], cwd=repo_root, timeout=30)
    if probe.returncode == 0:
        return venv_cmd
    return ["uvx", "--from", ODKN_PINNED_SPEC, "odkn"]


def run_odkn(
    odkn_cmd: list[str],
    *args: str,
    cwd: Path | str | None = None,
    env: dict[str, str] | None = None,
    timeout: int = 120,
) -> subprocess.CompletedProcess[str]:
    return run_cmd(list(odkn_cmd) + list(args), cwd=cwd or REPO_ROOT, env=env, timeout=timeout)


def run_okf_validate(
    validate_py: Path,
    target_dir: Path,
    *,
    cwd: Path | str | None = None,
    timeout: int = 120,
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any] | None]:
    """Execute upstream OKF v0.3 validate.py --strict --json."""
    proc = run_cmd(
        [
            "uv", "run", "--with", "pyyaml", "python",
            str(validate_py), "--strict", "--json", str(target_dir),
        ],
        cwd=cwd or REPO_ROOT,
        timeout=timeout,
    )
    parsed = None
    if proc.stdout.strip():
        try:
            parsed = json.loads(proc.stdout)
        except json.JSONDecodeError:
            parsed = None
    return proc, parsed


# ---------------------------------------------------------------------------
# Encoding, CSV, Hashing & YAML/Frontmatter helpers
# ---------------------------------------------------------------------------

def assert_utf8_no_bom_lf(path: Path) -> str:
    """Assert file exists, has no UTF-8 BOM, no CR/CRLF, and decodes as UTF-8."""
    assert path.exists(), f"Expected file does not exist: {path}"
    raw = path.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), f"UTF-8 BOM detected in {path}"
    assert b"\r" not in raw, f"CR/CRLF line ending detected in {path}"
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AssertionError(f"Invalid UTF-8 in {path}: {exc}") from exc


def read_csv_strict(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Read an RFC-4180 CSV enforcing UTF-8 no-BOM, LF, and uniform column width."""
    text = assert_utf8_no_bom_lf(path)
    reader = csv.reader(io.StringIO(text, newline=""))
    rows = list(reader)
    assert rows, f"CSV file is empty: {path}"
    headers = rows[0]
    assert headers and all(h != "" for h in headers), f"Invalid empty header in {path}: {headers}"
    dict_rows: list[dict[str, str]] = []
    for idx, row in enumerate(rows[1:], start=2):
        assert len(row) == len(headers), (
            f"Ragged CSV row {idx} in {path}: expected {len(headers)} cols, got {len(row)}"
        )
        dict_rows.append(dict(zip(headers, row)))
    return headers, dict_rows


def parse_bool_csv(val: str) -> bool:
    norm = val.strip().lower()
    if norm in {"true", "1", "si", "sí", "yes"}:
        return True
    if norm in {"false", "0", "no"}:
        return False
    raise AssertionError(f"Unexpected CSV boolean value: {val!r}")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot_tree_hashes(root: Path) -> dict[str, tuple[str, int]]:
    """Return {rel_posix_path: (sha256_hex, size_bytes)} for all files under root."""
    snap: dict[str, tuple[str, int]] = {}
    if not root.exists():
        return snap
    for p in sorted(root.rglob("*")):
        if p.is_file():
            rel = p.relative_to(root).as_posix()
            snap[rel] = (sha256_file(p), p.stat().st_size)
    return snap


def _normalize_yaml_keys(obj: Any) -> Any:
    """Normalize PyYAML YAML 1.1 boolean `True` mapping keys (from bare `on:`) to `'on'`."""
    if isinstance(obj, dict):
        return {
            ("on" if k is True else k): _normalize_yaml_keys(v)
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_normalize_yaml_keys(item) for item in obj]
    return obj


def parse_yaml(text: str) -> Any:
    """Parse YAML using PyYAML in-process or via uv --with pyyaml subprocess."""
    try:
        import yaml  # type: ignore[import-untyped]
        return _normalize_yaml_keys(yaml.safe_load(text))
    except ImportError:
        helper_code = (
            "import sys, json, yaml\n"
            "def norm(o):\n"
            "    if isinstance(o, dict):\n"
            "        return {('on' if k is True else k): norm(v) for k, v in o.items()}\n"
            "    if isinstance(o, list):\n"
            "        return [norm(x) for x in o]\n"
            "    return o\n"
            "print(json.dumps(norm(yaml.safe_load(sys.stdin.read())), default=str))\n"
        )
        proc = run_cmd(
            ["uv", "run", "--with", "pyyaml", "python", "-c", helper_code],
            input_text=text,
            timeout=60,
        )
        assert proc.returncode == 0, f"YAML parse subprocess failed: {proc.stderr}"
        return json.loads(proc.stdout)


def parse_frontmatter(md_path: Path) -> tuple[bool, str, dict[str, Any] | None, str]:
    """Parse YAML frontmatter from a Markdown file.

    Returns (has_frontmatter, raw_fm_text, parsed_dict_or_none, body_text).
    """
    text = assert_utf8_no_bom_lf(md_path)
    if not text.startswith("---\n"):
        return False, "", None, text
    lines = text.splitlines(keepends=True)
    end_idx = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end_idx = i
            break
    if end_idx is None:
        return False, "", None, text
    raw_fm = "".join(lines[1:end_idx])
    body = "".join(lines[end_idx + 1:])
    parsed = parse_yaml(raw_fm)
    assert isinstance(parsed, dict), f"Frontmatter in {md_path} did not parse to mapping"
    return True, raw_fm, parsed, body


def discover_odkn_concepts(knowledge_dir: Path) -> dict[str, list[dict[str, Any]]]:
    """Dynamically discover all ODKN concept .md files grouped by frontmatter type."""
    grouped: dict[str, list[dict[str, Any]]] = {"_all": []}
    for md in sorted(knowledge_dir.rglob("*.md")):
        rel = md.relative_to(knowledge_dir).as_posix()
        if rel == "index.md" or rel == "log.md" or md.name == "index.md":
            continue
        has_fm, raw_fm, data, body = parse_frontmatter(md)
        entry = {
            "rel_path": rel,
            "concept_id": rel[:-3],
            "path": md,
            "has_fm": has_fm,
            "raw_fm": raw_fm,
            "data": data or {},
            "body": body,
        }
        grouped["_all"].append(entry)
        ctype = (data or {}).get("type", "_untyped")
        grouped.setdefault(str(ctype), []).append(entry)
    return grouped


def extract_computation_sql_blocks(md_body: str) -> list[str]:
    """Extract fenced ```sql blocks inside `# Computation` / `## Computation` (fence-aware)."""
    lines = md_body.splitlines()
    in_fence = False
    fence_char = ""
    fence_len = 0
    in_comp = False
    is_sql = False
    buf: list[str] = []
    blocks: list[str] = []

    for line in lines:
        if not in_fence:
            m_open = re.match(r"^\s*(`{3,}|~{3,})\s*([^\s`~]*)", line)
            if m_open:
                in_fence = True
                fence_char = m_open.group(1)[0]
                fence_len = len(m_open.group(1))
                is_sql = in_comp and m_open.group(2).lower() == "sql"
                buf = []
                continue
            if not in_comp:
                if re.match(r"^#{1,2}\s+Computation\b", line):
                    in_comp = True
            else:
                if re.match(r"^#{1,2}\s+\S", line):
                    break
        else:
            if re.match(rf"^\s*{re.escape(fence_char)}{{{fence_len},}}\s*$", line):
                if is_sql:
                    blocks.append("\n".join(buf).strip())
                in_fence = False
                is_sql = False
                buf = []
            elif is_sql:
                buf.append(line)

    return blocks


_ZERO_WIDTH_OR_SPACE_RE = re.compile(r"[\s\u200b-\u200d\ufeff]")


def is_single_word(text: str) -> bool:
    s = text.strip()
    return bool(s) and not bool(_ZERO_WIDTH_OR_SPACE_RE.search(s))


def find_forbidden_jargon(text: str) -> list[str]:
    matches: list[str] = []
    for m in FORBIDDEN_JARGON_TERMS_RE.finditer(text):
        matches.append(m.group(0))
    for m in SNAKE_CASE_RE.finditer(text):
        matches.append(m.group(0))
    return matches


def load_toml(path: Path) -> dict[str, Any]:
    text = assert_utf8_no_bom_lf(path)
    return tomllib.loads(text)


# ---------------------------------------------------------------------------
# Parquet parity & DuckDB execution helpers
# ---------------------------------------------------------------------------

def check_csv_parquet_parity(
    csv_path: Path,
    parquet_path: Path,
    string_cols: list[str],
    *,
    repo_root: Path = REPO_ROOT,
) -> dict[str, Any]:
    """Verify exact CSV <-> Parquet row/column/value parity and string dtypes."""
    assert csv_path.exists(), f"Missing CSV: {csv_path}"
    assert parquet_path.exists(), f"Missing Parquet: {parquet_path}"
    script = """
import csv, json, sys
import pyarrow as pa
import pyarrow.parquet as pq

csv_path, pq_path, str_cols_json = sys.argv[1], sys.argv[2], sys.argv[3]
str_cols = json.loads(str_cols_json)

with open(csv_path, "r", encoding="utf-8", newline="") as f:
    reader = csv.reader(f)
    rows = list(reader)
csv_cols = rows[0]
csv_data = rows[1:]

table = pq.read_table(pq_path)
pq_cols = list(table.column_names)

str_types = {}
for col in str_cols:
    if col in pq_cols:
        t = table.schema.field(col).type
        str_types[col] = {
            "type": str(t),
            "is_string": bool(pa.types.is_string(t) or pa.types.is_large_string(t)),
        }

def norm_val(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        if v != v:
            return ""
        if v.is_integer():
            return str(int(v))
        return f"{v:.6f}".rstrip("0").rstrip(".")
    return str(v)

def norm_csv(v):
    s = v.strip()
    lo = s.lower()
    if lo in {"true", "false"}:
        return lo
    try:
        if s and not (len(s) == 2 and s.startswith("0") and s.isdigit()):
            fv = float(s)
            if fv.is_integer() and "." in s:
                return str(int(fv))
    except ValueError:
        pass
    return v

mismatches = []
if csv_cols == pq_cols and len(csv_data) == table.num_rows:
    py_cols = {c: table.column(c).to_pylist() for c in pq_cols}
    for i, crow in enumerate(csv_data):
        for j, cname in enumerate(csv_cols):
            cv = crow[j]
            pv = py_cols[cname][i]
            if cname in str_cols:
                p_str = "" if pv is None else str(pv)
                if cv != p_str:
                    mismatches.append({"row": i, "col": cname, "csv": cv, "pq": p_str})
            else:
                if norm_csv(cv) != norm_val(pv) and cv != ("" if pv is None else str(pv)):
                    # Check numeric float tolerance
                    ok_num = False
                    try:
                        if cv != "" and pv is not None and abs(float(cv) - float(pv)) < 1e-6:
                            ok_num = True
                    except (TypeError, ValueError):
                        ok_num = False
                    if not ok_num:
                        mismatches.append({"row": i, "col": cname, "csv": cv, "pq": pv})
            if len(mismatches) >= 10:
                break
        if len(mismatches) >= 10:
            break

out = {
    "row_count_csv": len(csv_data),
    "row_count_parquet": table.num_rows,
    "columns_csv": csv_cols,
    "columns_parquet": pq_cols,
    "string_col_types": str_types,
    "mismatches": mismatches,
    "parity_ok": (
        csv_cols == pq_cols
        and len(csv_data) == table.num_rows
        and len(mismatches) == 0
    ),
}
print(json.dumps(out, default=str))
"""
    proc = run_cmd(
        [
            "uv", "run", "--project", str(repo_root), "--no-sync",
            "python", "-c", script,
            str(csv_path), str(parquet_path), json.dumps(string_cols),
        ],
        cwd=repo_root,
        timeout=120,
    )
    assert proc.returncode == 0, (
        f"Parquet parity script failed (rc={proc.returncode}): {proc.stderr}\n{proc.stdout}"
    )
    return json.loads(proc.stdout)


def filter_duckdb_params(
    sql: str,
    params_meta: list[dict[str, Any]] | None,
    *,
    override: dict[str, Any] | None = None,
    all_null_optional: bool = False,
) -> dict[str, Any] | None:
    """Bind only declared frontmatter parameters actually referenced as $name in SQL.

    Uses word-boundary matching so $dept does not falsely match $dept_code.
    Returns None when no declared parameter is referenced in sql.
    """
    if not params_meta:
        return None
    bound: dict[str, Any] = {}
    for p in params_meta:
        name = p.get("name")
        if not isinstance(name, str) or not name:
            continue
        if re.search(rf"\${re.escape(name)}\b", sql):
            if override is not None and name in override:
                bound[name] = override[name]
            elif all_null_optional and not p.get("required"):
                bound[name] = None
            else:
                bound[name] = p.get("default")
    return bound or None


def run_duckdb_query(
    sql: str,
    cwd: Path,
    *,
    repo_root: Path = REPO_ROOT,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute a DuckDB SQL statement with working directory set to cwd."""
    script = """
import json, os, sys
import duckdb

cwd = sys.argv[1]
sql = sys.stdin.read()
params_json = sys.argv[2]
params = json.loads(params_json) if params_json else None

os.chdir(cwd)
con = duckdb.connect(":memory:")
if params:
    rel = con.execute(sql, params)
else:
    rel = con.execute(sql)
desc = rel.description or []
cols = [d[0] for d in desc]
types = [str(d[1]) for d in desc]
rows = [list(r) for r in rel.fetchall()]
print(json.dumps({"columns": cols, "types": types, "rows": rows}, default=str))
"""
    proc = run_cmd(
        [
            "uv", "run", "--project", str(repo_root), "--no-sync",
            "python", "-c", script,
            str(cwd), json.dumps(params) if params is not None else "",
        ],
        cwd=repo_root,
        input_text=sql,
        timeout=120,
    )
    assert proc.returncode == 0, (
        f"DuckDB query failed in {cwd} (rc={proc.returncode}):\n{proc.stderr}\nSQL:\n{sql}"
    )
    return json.loads(proc.stdout)


# ---------------------------------------------------------------------------
# Static HTTP subpath server & Playwright browser probe helpers
# ---------------------------------------------------------------------------

def normalize_base_path(base_path: str) -> str:
    bp = base_path.strip()
    if not bp.startswith("/"):
        bp = "/" + bp
    if not bp.endswith("/"):
        bp = bp + "/"
    return bp


@contextlib.contextmanager
def serve_static_subpath(
    dist_dir: Path,
    base_path: str = "/pasajes-y-vuelos/",
) -> Iterator[tuple[str, str]]:
    """Serve dist_dir strictly mounted under normalized base_path on 127.0.0.1:0.

    Returns (origin_url, base_url), e.g.:
    ("http://127.0.0.1:54321", "http://127.0.0.1:54321/pasajes-y-vuelos/").
    Requests outside base_path return HTTP 404.
    """
    norm_base = normalize_base_path(base_path)
    root_resolved = dist_dir.resolve()

    class SubpathHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            self._handle(head_only=False)

        def do_HEAD(self) -> None:  # noqa: N802
            self._handle(head_only=True)

        def _handle(self, *, head_only: bool) -> None:
            parsed = urlsplit(self.path)
            req_path = unquote(parsed.path)
            if norm_base != "/":
                if req_path == norm_base.rstrip("/"):
                    self.send_response(301)
                    self.send_header("Location", norm_base)
                    self.end_headers()
                    return
                if not req_path.startswith(norm_base):
                    self.send_response(404)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.end_headers()
                    if not head_only:
                        self.wfile.write(b"Not Found (outside BASE_PATH)")
                    return
                rel = req_path[len(norm_base):]
            else:
                rel = req_path[1:] if req_path.startswith("/") else req_path

            if rel.startswith("/") or "\\" in rel:
                self.send_response(403)
                self.end_headers()
                return

            candidate = (root_resolved / rel).resolve()
            if not candidate.is_relative_to(root_resolved):
                self.send_response(403)
                self.end_headers()
                return

            if candidate.is_dir():
                candidate = (candidate / "index.html").resolve()
                if not candidate.is_relative_to(root_resolved):
                    self.send_response(403)
                    self.end_headers()
                    return
            if not candidate.exists() or not candidate.is_file():
                self.send_response(404)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                if not head_only:
                    self.wfile.write(b"Not Found")
                return

            data = candidate.read_bytes()
            ctype = MIME_MAP.get(candidate.suffix.lower(), "application/octet-stream")
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if not head_only:
                self.wfile.write(data)

    class ReusableTCPServer(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    server = ReusableTCPServer(("127.0.0.1", 0), SubpathHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{port}"
    base_url = f"{origin}{norm_base}"
    try:
        yield origin, base_url
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def run_playwright_probe(
    probe_body_js: str,
    url: str,
    *,
    repo_root: Path = REPO_ROOT,
    extra_env: dict[str, str] | None = None,
    timeout: int = 120,
) -> dict[str, Any]:
    """Run a real headless Chromium Playwright probe via Node ESM.

    `probe_body_js` is executed inside `async function run({ browser, chromium, targetUrl }) { ... }`
    and must return a JSON-serializable object. Fails loudly on any browser/runtime error.
    """
    pw_entry = repo_root / "dashboard" / "node_modules" / "playwright" / "index.mjs"
    pw_cjs = repo_root / "dashboard" / "node_modules" / "playwright" / "index.js"
    pw_target = pw_entry if pw_entry.exists() else pw_cjs
    assert pw_target.exists(), (
        f"Playwright Node module not found in {repo_root / 'dashboard' / 'node_modules' / 'playwright'}. "
        "Run `npm ci` in dashboard/ first."
    )

    wrapper = f"""
import fs from "node:fs";
import {{ pathToFileURL }} from "node:url";

const pwMod = await import(pathToFileURL({json.dumps(str(pw_target))}).href);
const chromium = pwMod.chromium || pwMod.default?.chromium;
if (!chromium) throw new Error("Failed to load chromium from Playwright module");

const chromeCandidates = [
  process.env.CHROME_PATH,
  process.env.CHROME_EXECUTABLE,
  "/usr/bin/google-chrome",
].filter(Boolean);
const executablePath = chromeCandidates.find((p) => fs.existsSync(p));
const launchOpts = {{
  headless: true,
  args: ["--no-sandbox", "--disable-dev-shm-usage"],
}};
if (executablePath) {{
  launchOpts.executablePath = executablePath;
}}

const browser = await chromium.launch(launchOpts);
try {{
  const targetUrl = process.env.TARGET_URL;
  async function run({{ browser, chromium, targetUrl }}) {{
{probe_body_js}
  }}
  const result = await run({{ browser, chromium, targetUrl }});
  process.stdout.write(JSON.stringify(result ?? {{}}));
}} finally {{
  await browser.close();
}}
"""
    with tempfile.TemporaryDirectory(prefix="e2e_pw_") as tmpdir:
        script_path = Path(tmpdir) / "probe.mjs"
        script_path.write_text(wrapper, encoding="utf-8")
        env = {
            "TARGET_URL": url,
            "CHROME_PATH": os.environ.get("CHROME_PATH") or "/usr/bin/google-chrome",
        }
        if extra_env:
            env.update(extra_env)
        proc = run_cmd(["node", str(script_path)], cwd=repo_root, env=env, timeout=timeout)
        assert proc.returncode == 0, (
            f"Playwright probe failed (rc={proc.returncode}):\n"
            f"STDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}"
        )
        assert proc.stdout.strip(), "Playwright probe produced empty stdout"
        return json.loads(proc.stdout)


def build_astro_into(
    dashboard_dir: Path,
    out_dir: Path,
    *,
    base_path: str = "/pasajes-y-vuelos/",
    site_url: str = "https://andres-chirinos.github.io",
    timeout: int = 180,
) -> subprocess.CompletedProcess[str]:
    """Build Astro static output into an isolated out_dir without clobbering dashboard/dist/."""
    env = {
        "ASTRO_TELEMETRY_DISABLED": "1",
        "SITE_URL": site_url,
        "BASE_PATH": base_path,
    }
    return run_cmd(
        ["npx", "astro", "build", "--outDir", str(out_dir)],
        cwd=dashboard_dir,
        env=env,
        timeout=timeout,
    )


# ---------------------------------------------------------------------------
# Synthetic fixture factories & safe mutation helpers
# ---------------------------------------------------------------------------

def write_synthetic_fids_csv(
    path: Path,
    rows: list[dict[str, str]],
    *,
    bom: bool = False,
    crlf: bool = False,
) -> Path:
    """Write a 19-column raw NAABOL FIDS CSV fixture."""
    buf = io.StringIO()
    lineterminator = "\r\n" if crlf else "\n"
    writer = csv.DictWriter(
        buf, fieldnames=RAW_FIDS_COLUMNS, lineterminator=lineterminator
    )
    writer.writeheader()
    for idx, row in enumerate(rows, start=1):
        full = {c: "" for c in RAW_FIDS_COLUMNS}
        full.update(
            {
                "fecha_consulta": "2026-04-10T12:00:00-04:00",
                "AEROPUERTO": "Viru Viru",
                "TIPO_OPERACION": "S",
                "FECHA_HORA_FORMAT": "10/04/2026 14:30",
                "FECHA": "10/04/2026",
                "FECHA_HORA": "14:30",
                "NRO_VUELO": f"OB{600 + idx}",
                "NOMBRE_AEROLINEA": "BOLIVIANA DE AVIACION",
                "ID_EMPRESA": "1",
                "RUTA0": "LA PAZ",
                "HORA_ESTIMADA": "14:30",
                "HORA_REAL": "14:32",
                "NRO_PUERTA": "3",
                "OBSERVACION": "EN HORARIO",
                "OBSERVACION_INGLES": "ON TIME",
                "COD_COMENTARIO": "1",
                "IDDW_ITINERARIO": str(1000 + idx),
                "ID_ITINERARIO": str(2000 + idx),
                "CORRELATIVO": str(idx),
            }
        )
        full.update(row)
        writer.writerow(full)
    raw = buf.getvalue().encode("utf-8")
    if bom:
        raw = b"\xef\xbb\xbf" + raw
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return path


def write_synthetic_pasajes_csv(
    path: Path,
    rows: list[dict[str, str]],
    *,
    bom: bool = False,
    crlf: bool = False,
) -> Path:
    """Write a 20-column raw TodoPasaje CSV fixture."""
    buf = io.StringIO()
    lineterminator = "\r\n" if crlf else "\n"
    writer = csv.DictWriter(
        buf, fieldnames=RAW_PASAJES_COLUMNS, lineterminator=lineterminator
    )
    writer.writeheader()
    for idx, row in enumerate(rows, start=1):
        full = {c: "" for c in RAW_PASAJES_COLUMNS}
        full.update(
            {
                "fecha_consulta": "2026-04-10T12:00:00-04:00",
                "tipo_transporte": "VUELO",
                "fecha_salida": "2026-04-11",
                "origen_codigo": "LPB",
                "origen_nombre": "LA PAZ",
                "destino_codigo": "VVI",
                "destino_nombre": "SANTA CRUZ",
                "empresa_aerolinea": "BOLIVIANA DE AVIACION",
                "codigo_empresa": "OB",
                "numero_vuelo_bus": f"OB{700 + idx}",
                "fecha_hora_salida": "2026-04-11T08:00:00",
                "fecha_hora_llegada": "2026-04-11T09:10:00",
                "categoria_cabina": "ECONOMICA",
                "detalles_vehiculo": "Boeing 737",
                "escalas_duracion": "01:10",
                "es_escala": "False",
                "numero_escalas": "0",
                "precio_bob": "950.0",
                "precio_max_bob": "1050.0",
                "precio_minimo_bob": "950.0",
            }
        )
        full.update(row)
        writer.writerow(full)
    raw = buf.getvalue().encode("utf-8")
    if bom:
        raw = b"\xef\xbb\xbf" + raw
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return path


def copy_knowledge_to_tmp(knowledge_dir: Path, tmp_path: Path) -> Path:
    assert knowledge_dir.exists(), f"knowledge/ directory missing: {knowledge_dir}"
    dst = tmp_path / "knowledge"
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(knowledge_dir, dst, symlinks=False)
    return dst


def update_sha256_in_tree(knowledge_copy: Path, old_hex: str, new_hex: str) -> None:
    """Replace old_hex SHA-256 with new_hex across concept .md and datapackage.yaml files."""
    if old_hex == new_hex:
        return
    for ext in ("*.md", "*.yaml", "*.yml", "*.json"):
        for f in knowledge_copy.rglob(ext):
            if f.is_file():
                txt = f.read_text(encoding="utf-8")
                if old_hex in txt:
                    f.write_text(txt.replace(old_hex, new_hex), encoding="utf-8")


def chmod_tree_readonly(root: Path) -> None:
    for p in sorted(root.rglob("*"), reverse=True):
        mode = p.stat().st_mode
        p.chmod(mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    mode = root.stat().st_mode
    root.chmod(mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))


def chmod_tree_writable(root: Path) -> None:
    if not root.exists():
        return
    root.chmod(root.stat().st_mode | stat.S_IWUSR | stat.S_IXUSR)
    for p in sorted(root.rglob("*")):
        if p.is_dir():
            p.chmod(p.stat().st_mode | stat.S_IWUSR | stat.S_IXUSR)
        else:
            p.chmod(p.stat().st_mode | stat.S_IWUSR)
