"""Tier 1 — Opaque-Box Happy-Path Feature Coverage E2E Suite (F01–F22, 118 tests).

Every implementation feature F01–F22 has 5–6 isolated, deterministic happy-path
E2E tests interacting strictly through public interfaces (CLI, filesystem,
DuckDB, ODKN/OKF validators, Astro static build, headless Chromium Playwright,
GitHub Actions YAML, and README.md).
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import tarfile
import unicodedata
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest

from _e2e_helpers import (
    ACTOR_RE,
    ALL_15_IATA,
    ATT_DUAL_HIGHWAY_PAIRS,
    ATT_NULL_CORRIDORS,
    BOLIVIA_BBOX,
    CONCEPT_ID_RE,
    HEURISTIC_PROXY_RE,
    INE_DPA_CODES,
    INE_DPA_NAMES,
    INTERNAL_AUDIT_COLS,
    LEGACY_19_CITIES,
    MANDATED_PALETTE_HEX,
    MINOR_DOMESTIC_TOWNS,
    NAABOL_14_IATA,
    NAV_LABELS,
    PUBLIC_CSV_FILES,
    PUBLIC_JSON_FILES,
    PUBLIC_ROUTES,
    RAW_FIDS_COLUMNS,
    RAW_PASAJES_COLUMNS,
    RECOMMENDED_ODKN_PREDICATES,
    RECONCILED_FIDS_COLUMNS,
    RECONCILED_PASAJES_COLUMNS,
    REQUIRED_CLASSIFICATIONS,
    REQUIRED_CLI_SUBCOMMANDS,
    REQUIRED_DATASETS,
    REQUIRED_KNOWLEDGE_SUBDIRS,
    RFC3339_RE,
    SHA256_RE,
    SNAKE_CASE_RE,
    SPDX_RE,
    TMR_13_IATA,
    VALID_CORRIDORS,
    assert_utf8_no_bom_lf,
    build_astro_into,
    check_csv_parquet_parity,
    copy_knowledge_to_tmp,
    discover_odkn_concepts,
    extract_computation_sql_blocks,
    filter_duckdb_params,
    find_forbidden_jargon,
    is_single_word,
    load_toml,
    parse_bool_csv,
    parse_frontmatter,
    parse_yaml,
    read_csv_strict,
    run_cli,
    run_cmd,
    run_duckdb_query,
    run_odkn,
    run_okf_validate,
    run_playwright_probe,
    run_project_python,
    serve_static_subpath,
    sha256_file,
    snapshot_tree_hashes,
    write_synthetic_fids_csv,
    write_synthetic_pasajes_csv,
)

pytestmark = pytest.mark.tier1


# ===========================================================================
# F01 — Feature branch, .gitattributes & .gitignore (5 tests)
# ===========================================================================

def test_t1_f01_01_active_feature_branch(repo_root: Path) -> None:
    proc = run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root)
    assert proc.returncode == 0, f"git rev-parse failed: {proc.stderr}"
    branch = proc.stdout.strip()
    assert branch == "feat/odkn-editorial-dashboard", (
        f"Expected active feature branch 'feat/odkn-editorial-dashboard', got {branch!r}"
    )


def test_t1_f01_02_root_gitattributes_enforces_lf(repo_root: Path) -> None:
    text = assert_utf8_no_bom_lf(repo_root / ".gitattributes")
    assert "* text=auto eol=lf" in text, (
        "Root .gitattributes must contain exact rule '* text=auto eol=lf'"
    )


def test_t1_f01_03_gitignore_tracks_curated_data_dirs(repo_root: Path) -> None:
    curated_paths = [
        "data/reference/tarifas_referencia_aereas.csv",
        "data/processed/vuelos_fids.csv",
        "data/processed/vuelos_fids.parquet",
        "data/processed/reconciliation_report.json",
    ]
    proc = run_cmd(["git", "check-ignore", *curated_paths], cwd=repo_root)
    assert proc.returncode == 1 and proc.stdout.strip() == "", (
        f"Curated data paths must NOT be ignored by .gitignore; ignored:\n{proc.stdout}"
    )


def test_t1_f01_04_gitignore_ignores_ephemeral_and_build_artifacts(repo_root: Path) -> None:
    ephemeral_paths = [
        "data/raw/tmp.csv",
        "dashboard/public/data/resumen.json",
        "dashboard/dist/index.html",
        "dashboard/node_modules/pkg",
        ".venv/bin/python",
    ]
    for path in ephemeral_paths:
        proc = run_cmd(["git", "check-ignore", "-q", path], cwd=repo_root)
        assert proc.returncode == 0, f"Expected ephemeral path to be gitignored: {path}"


def test_t1_f01_05_all_tracked_text_files_utf8_no_bom_lf(repo_root: Path) -> None:
    proc = run_cmd(["git", "ls-files"], cwd=repo_root)
    assert proc.returncode == 0, f"git ls-files failed: {proc.stderr}"
    binary_exts = {".parquet", ".woff2", ".woff", ".png", ".jpg", ".jpeg", ".ico", ".gz", ".zip"}
    files = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    assert files, "git ls-files returned empty file list"
    checked = 0
    for rel in files:
        p = repo_root / rel
        if not p.is_file() or p.suffix.lower() in binary_exts:
            continue
        assert_utf8_no_bom_lf(p)
        checked += 1
    assert checked > 0


# ===========================================================================
# F02 — Modular uv Python package (src/pasajes_y_vuelos/) (5 tests)
# ===========================================================================

def test_t1_f02_01_pyproject_and_uv_lock_valid(repo_root: Path) -> None:
    data = load_toml(repo_root / "pyproject.toml")
    project = data.get("project", {})
    assert project.get("name") == "pasajes-y-vuelos"
    req_py = str(project.get("requires-python", ""))
    assert ">=3.11" in req_py or ">=3.12" in req_py, f"Unexpected requires-python: {req_py!r}"
    scripts = project.get("scripts", {})
    entry = scripts.get("pasajes-y-vuelos")
    assert isinstance(entry, str) and entry.startswith("pasajes_y_vuelos."), (
        f"Expected console script 'pasajes-y-vuelos' targeting pasajes_y_vuelos.*, got {scripts!r}"
    )
    uv_lock = repo_root / "uv.lock"
    assert uv_lock.exists() and uv_lock.stat().st_size > 0, "uv.lock must exist and be non-empty"


def test_t1_f02_02_console_entrypoint_and_module_parity(repo_root: Path) -> None:
    p_cli = run_cli("--help", repo_root=repo_root)
    p_mod = run_cli("--help", repo_root=repo_root, via_module=True)
    assert p_cli.returncode == 0, f"CLI --help failed: {p_cli.stderr}"
    assert p_mod.returncode == 0, f"python -m --help failed: {p_mod.stderr}"
    for subcmd in REQUIRED_CLI_SUBCOMMANDS:
        assert subcmd in p_cli.stdout, f"Subcommand {subcmd!r} missing from CLI --help"
        assert subcmd in p_mod.stdout, f"Subcommand {subcmd!r} missing from python -m --help"


def test_t1_f02_03_all_seven_subcommands_advertise_contracted_flags(repo_root: Path) -> None:
    expected_flags = {
        "extract-fids": ["--output-dir", "--live", "--fallback"],
        "extract-pasajes": ["--data-dir", "--days", "--live", "--fallback"],
        "reconcile": ["--raw-dir", "--reference-dir", "--processed-dir"],
        "sync-odkn": ["--data-dir", "--knowledge-dir"],
        "sync-dashboard": ["--data-dir", "--knowledge-dir", "--output-dir"],
        "upload-kaggle": ["--input-dir", "--kaggle-id", "--version-message", "--skip-upload"],
        "pipeline": ["--days", "--skip-kaggle"],
    }
    for subcmd, flags in expected_flags.items():
        proc = run_cli(subcmd, "--help", repo_root=repo_root)
        assert proc.returncode == 0, f"{subcmd} --help failed: {proc.stderr}"
        for flag in flags:
            assert flag in proc.stdout, f"Flag {flag!r} missing from `{subcmd} --help`"


def test_t1_f02_04_modular_src_layout_and_imports(repo_root: Path) -> None:
    code = (
        "import importlib, pathlib; "
        "mods = ['extract', 'transform', 'odkn', 'explorer', 'kaggle', 'cli']; "
        "paths = [str(pathlib.Path(importlib.import_module('pasajes_y_vuelos.' + m).__file__).resolve()) for m in mods]; "
        "print('\\n'.join(paths))"
    )
    proc = run_project_python(code, repo_root=repo_root)
    assert proc.returncode == 0, f"Module import check failed: {proc.stderr}"
    expected_prefix = str((repo_root / "src" / "pasajes_y_vuelos").resolve())
    lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    assert len(lines) == 6
    for ln in lines:
        assert ln.startswith(expected_prefix), f"Module resolved outside src/pasajes_y_vuelos/: {ln}"


def test_t1_f02_05_uv_lock_check_clean(repo_root: Path) -> None:
    proc = run_cmd(["uv", "lock", "--check"], cwd=repo_root)
    assert proc.returncode == 0, f"uv lock --check failed: {proc.stderr}\n{proc.stdout}"


# ===========================================================================
# F03 — Official regulatory reference catalogs (data/reference/) (5 tests)
# ===========================================================================

def test_t1_f03_01_all_four_reference_csvs_valid_headers_and_encoding(repo_root: Path) -> None:
    ref_dir = repo_root / "data" / "reference"
    expected_schemas = {
        "tarifas_referencia_aereas.csv": [
            "origen_iata", "destino_iata", "origen_ciudad", "destino_ciudad",
            "tmr_bob", "dua_bob", "valor_billete_bob", "fuente_normativa",
        ],
        "bandas_tarifarias_terrestres.csv": [
            "origen_ciudad", "destino_ciudad", "detalle_ruta",
            "normal_min_bob", "normal_max_bob",
            "semicama_min_bob", "semicama_max_bob",
            "cama_min_bob", "cama_max_bob", "fuente_normativa",
        ],
        "aeropuertos_naabol.csv": [
            "iata", "nombre_aeropuerto", "nombre_consulta_naabol", "ciudad",
            "codigo_ine_departamento", "departamento", "corredor",
            "latitud", "longitud", "activo_fids", "en_tmr_dgac",
        ],
        "nodos_transporte.csv": [
            "nodo_id", "tipo_nodo", "iata", "nombre_canonico", "ciudad",
            "codigo_ine_departamento", "departamento", "corredor",
            "latitud", "longitud",
        ],
    }
    for fname, expected_cols in expected_schemas.items():
        headers, rows = read_csv_strict(ref_dir / fname)
        assert headers == expected_cols, f"{fname} header mismatch: {headers} != {expected_cols}"
        assert len(rows) > 0, f"{fname} has 0 rows"


def test_t1_f03_02_aerial_tmr_dua_exact_count_algebra_and_symmetry(repo_root: Path) -> None:
    _, rows = read_csv_strict(repo_root / "data" / "reference" / "tarifas_referencia_aereas.csv")
    assert len(rows) == 44, f"Expected 44 aerial TMR+DUA rows, got {len(rows)}"
    by_pair: dict[tuple[str, str], tuple[float, float, float]] = {}
    iatas: set[str] = set()
    for r in rows:
        orig, dest = r["origen_iata"], r["destino_iata"]
        assert orig != dest
        tmr = float(r["tmr_bob"])
        dua = float(r["dua_bob"])
        val = float(r["valor_billete_bob"])
        assert dua == pytest.approx(15.0, abs=1e-6)
        assert tmr > 0
        assert (tmr + dua) == pytest.approx(val, abs=1e-6)
        assert r["fuente_normativa"].strip() != ""
        by_pair[(orig, dest)] = (tmr, dua, val)
        iatas.update([orig, dest])

    assert len(by_pair) == 44, "Duplicate (origen_iata, destino_iata) detected"
    assert iatas == TMR_13_IATA, f"Expected 13 TMR airports {TMR_13_IATA}, got {iatas}"
    for (a, b), vals in by_pair.items():
        assert (b, a) in by_pair, f"Missing symmetric reverse route ({b}, {a})"
        assert by_pair[(b, a)] == vals, f"Asymmetric fares for ({a},{b}) vs ({b},{a})"

    # Official DGAC/NAABOL spot checks
    assert by_pair[("LPB", "CBB")] == (539.0, 15.0, 554.0)
    assert by_pair[("LPB", "VVI")] == (1103.0, 15.0, 1118.0)
    assert by_pair[("CBB", "VVI")] == (698.0, 15.0, 713.0)
    assert by_pair[("LPB", "PSZ")] == (1653.0, 15.0, 1668.0)
    assert by_pair[("CBB", "PSZ")] == (521.0, 15.0, 536.0)
    assert by_pair[("TDD", "GYA")] == (989.0, 15.0, 1004.0)


def test_t1_f03_03_att_terrestrial_bands_exact_count_and_ranges(repo_root: Path) -> None:
    _, rows = read_csv_strict(repo_root / "data" / "reference" / "bandas_tarifarias_terrestres.csv")
    assert len(rows) == 30, f"Expected 30 ATT terrestrial rows, got {len(rows)}"
    pairs: set[frozenset[str]] = set()
    cities: set[str] = set()
    regulated_sc_cama = 0
    for r in rows:
        a, b = r["origen_ciudad"].strip().upper(), r["destino_ciudad"].strip().upper()
        pairs.add(frozenset({a, b}))
        cities.update([a, b])
        n_min, n_max = float(r["normal_min_bob"]), float(r["normal_max_bob"])
        assert 0 < n_min <= n_max
        assert "ATT" in r["fuente_normativa"].upper()
        if r["semicama_min_bob"] != "":
            regulated_sc_cama += 1
            sc_min, sc_max = float(r["semicama_min_bob"]), float(r["semicama_max_bob"])
            c_min, c_max = float(r["cama_min_bob"]), float(r["cama_max_bob"])
            assert 0 < sc_min <= sc_max
            assert 0 < c_min <= c_max
            assert n_max <= c_max
    assert len(pairs) == 28, f"Expected 28 unique undirected ATT pairs, got {len(pairs)}"
    assert len(cities) == 11, f"Expected 11 ATT cities, got {len(cities)}: {cities}"
    assert regulated_sc_cama == 26, f"Expected 26 regulated semicama/cama rows, got {regulated_sc_cama}"


def test_t1_f03_04_naabol_airports_15_rows_and_cross_coverage(repo_root: Path) -> None:
    _, rows = read_csv_strict(repo_root / "data" / "reference" / "aeropuertos_naabol.csv")
    assert len(rows) == 15, f"Expected 15 airports (14 NAABOL + PSZ), got {len(rows)}"
    iatas = {r["iata"] for r in rows}
    assert iatas == ALL_15_IATA
    fids_active = {r["iata"] for r in rows if parse_bool_csv(r["activo_fids"])}
    tmr_active = {r["iata"] for r in rows if parse_bool_csv(r["en_tmr_dgac"])}
    assert fids_active == NAABOL_14_IATA
    assert tmr_active == TMR_13_IATA
    depts = {r["codigo_ine_departamento"] for r in rows}
    assert depts == INE_DPA_CODES, f"Expected all 9 INE-DPA codes, got {depts}"
    west, south, east, north = BOLIVIA_BBOX
    for r in rows:
        lat, lng = float(r["latitud"]), float(r["longitud"])
        assert south <= lat <= north and west <= lng <= east, (
            f"Airport {r['iata']} coords ({lat}, {lng}) outside Bolivia bbox"
        )


def test_t1_f03_05_nodos_transporte_coverage_bounds_and_corridors(repo_root: Path) -> None:
    _, rows = read_csv_strict(repo_root / "data" / "reference" / "nodos_transporte.csv")
    assert len(rows) >= 22, f"Expected >= 22 nodes, got {len(rows)}"
    ids = [r["nodo_id"] for r in rows]
    assert len(ids) == len(set(ids)), "Duplicate nodo_id in nodos_transporte.csv"
    iatas = {r["iata"] for r in rows if r["iata"].strip()}
    assert ALL_15_IATA.issubset(iatas), f"Missing IATA airports in nodos_transporte: {ALL_15_IATA - iatas}"
    cities_upper = {
        r["ciudad"].strip().upper()
        .replace("Í", "I").replace("Á", "A").replace("É", "E")
        .replace("Ó", "O").replace("Ú", "U")
        for r in rows
    }
    names_upper = {
        r["nombre_canonico"].strip().upper()
        .replace("Í", "I").replace("Á", "A").replace("É", "E")
        .replace("Ó", "O").replace("Ú", "U")
        for r in rows
    }
    covered = cities_upper | names_upper
    required_places = LEGACY_19_CITIES | set(MINOR_DOMESTIC_TOWNS.keys())
    missing = required_places - covered
    assert not missing, f"Missing required transport nodes in nodos_transporte.csv: {missing}"
    west, south, east, north = BOLIVIA_BBOX
    for r in rows:
        code = r["codigo_ine_departamento"]
        assert code in INE_DPA_CODES, f"Invalid INE-DPA code {code!r} for node {r['nodo_id']}"
        assert r["corredor"].strip().upper() in VALID_CORRIDORS, (
            f"Corridor {r['corredor']!r} must be a single mutually exclusive corridor"
        )
        lat, lng = float(r["latitud"]), float(r["longitud"])
        assert south <= lat <= north and west <= lng <= east


# ===========================================================================
# F04 — Polite live ETL & Git-history fallback (extract.py) (5 tests)
# ===========================================================================

def test_t1_f04_01_extract_fids_fallback_populates_raw_csv(repo_root: Path, tmp_path: Path) -> None:
    out_dir = tmp_path / "fids_out"
    proc = run_cli(
        "extract-fids", "--fallback", "--output-dir", str(out_dir),
        repo_root=repo_root,
    )
    assert proc.returncode == 0, f"extract-fids --fallback failed: {proc.stderr}\n{proc.stdout}"
    csvs = list(out_dir.rglob("*fids*.csv")) or list(out_dir.rglob("*.csv"))
    assert csvs, f"No CSV written to {out_dir}"
    headers, rows = read_csv_strict(csvs[0])
    for col in RAW_FIDS_COLUMNS:
        assert col in headers, f"Missing raw FIDS column {col!r} in {csvs[0]}"
    assert len(rows) > 0, "Fallback FIDS CSV has 0 rows"


def test_t1_f04_02_extract_pasajes_fallback_populates_raw_csv(repo_root: Path, tmp_path: Path) -> None:
    out_dir = tmp_path / "pasajes_out"
    proc = run_cli(
        "extract-pasajes", "--fallback", "--data-dir", str(out_dir),
        repo_root=repo_root,
    )
    assert proc.returncode == 0, f"extract-pasajes --fallback failed: {proc.stderr}\n{proc.stdout}"
    csvs = list(out_dir.rglob("*pasajes*.csv")) or list(out_dir.rglob("*.csv"))
    assert csvs, f"No CSV written to {out_dir}"
    headers, rows = read_csv_strict(csvs[0])
    for col in RAW_PASAJES_COLUMNS:
        assert col in headers, f"Missing raw Pasajes column {col!r} in {csvs[0]}"
    assert len(rows) > 0
    modes = {r["tipo_transporte"].strip().upper() for r in rows}
    assert "VUELO" in modes and "BUS" in modes, f"Expected both VUELO and BUS rows, got {modes}"


def test_t1_f04_03_live_naabol_fids_mocked_http_politeness(repo_root: Path, tmp_path: Path) -> None:
    out_dir = tmp_path / "live_fids"
    code = f"""
import json, runpy, sys, time
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch
import requests
from requests.adapters import HTTPAdapter

calls = []
def fake_send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
    url = request.url
    qs = parse_qs(urlsplit(url).query)
    calls.append((time.monotonic(), request.method, url, qs))
    r = requests.Response()
    r.status_code = 200
    r.url = url
    r.encoding = "utf-8"
    if "itin/vuelos" in url:
        aero = (qs.get("aero") or [""])[0]
        payload = [{{
            "FECHA_HORA_FORMAT": "10/04/2026 14:30",
            "FECHA": "10/04/2026",
            "FECHA_HORA": "14:30",
            "NRO_VUELO": "OB601",
            "NOMBRE_AEROLINEA": "BOLIVIANA DE AVIACION",
            "ID_EMPRESA": 1,
            "RUTA0": "LA PAZ",
            "HORA_ESTIMADA": "14:30",
            "HORA_REAL": "14:30",
            "NRO_PUERTA": "1",
            "OBSERVACION": "EN HORARIO",
            "OBSERVACION_INGLES": "ON TIME",
            "COD_COMENTARIO": 1,
            "IDDW_ITINERARIO": 1001,
            "ID_ITINERARIO": 2001,
            "CORRELATIVO": 1,
        }}] if aero in ("Viru Viru", "El ALTo") else []
        r._content = json.dumps(payload).encode("utf-8")
        r.headers["Content-Type"] = "application/json"
    else:
        r._content = b"<html>ok</html>"
        r.headers["Content-Type"] = "text/html; charset=utf-8"
    return r

sys.argv = ["pasajes-y-vuelos", "extract-fids", "--live", "--output-dir", {json.dumps(str(out_dir))}]
rc = 0
with patch.object(HTTPAdapter, "send", fake_send):
    try:
        runpy.run_module("pasajes_y_vuelos", run_name="__main__")
    except SystemExit as e:
        rc = 0 if e.code is None else e.code

print(json.dumps({{
    "rc": rc,
    "n_calls": len(calls),
    "has_fids_endpoint": any("fids.naabol.gob.bo" in c[2] for c in calls),
    "span_sec": (calls[-1][0] - calls[0][0]) if len(calls) >= 2 else 0.0,
}}))
"""
    proc = run_project_python(code, repo_root=repo_root, timeout=120)
    assert proc.returncode == 0, f"Mocked live FIDS probe failed: {proc.stderr}\n{proc.stdout}"
    res = json.loads(proc.stdout.strip().splitlines()[-1])
    assert res["rc"] == 0, f"extract-fids exited non-zero: {res}"
    assert res["has_fids_endpoint"], f"Expected NAABOL FIDS endpoint calls: {res}"
    assert res["n_calls"] >= 2
    assert res["span_sec"] >= 0.2, f"Expected polite inter-request delay, got span {res['span_sec']}s"
    csvs = list(out_dir.rglob("*.csv"))
    assert csvs, f"Live mocked extract-fids wrote no CSV in {out_dir}"
    headers, rows = read_csv_strict(csvs[0])
    assert set(RAW_FIDS_COLUMNS).issubset(set(headers))
    assert len(rows) > 0


def test_t1_f04_04_live_todopasaje_mocked_oauth_flights_and_buses(repo_root: Path, tmp_path: Path) -> None:
    out_dir = tmp_path / "live_pasajes"
    code = f"""
import json, runpy, sys
from unittest.mock import patch
import requests
from requests.adapters import HTTPAdapter

seen = {{"oauth": False, "flights": False, "buses": False, "bearer_ok": False}}

def fake_send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
    url = request.url
    auth = request.headers.get("Authorization", "")
    r = requests.Response()
    r.status_code = 200
    r.url = url
    r.encoding = "utf-8"
    r.headers["Content-Type"] = "application/json"
    if "uaa/client" in url:
        seen["oauth"] = True
        payload = {{"access_token": "tok_test_123", "token_type": "bearer"}}
    elif "flights/merge" in url:
        seen["flights"] = True
        if "bearer tok_test_123" in auth.lower():
            seen["bearer_ok"] = True
        payload = {{
            "data": [{{
                "segments": [{{
                    "origin": "LPB",
                    "destination": "VVI",
                    "airline": "OB",
                    "airlineName": "BOLIVIANA DE AVIACION",
                    "flightNumber": "OB701",
                    "departureDateTime": "2026-04-11T08:00:00",
                    "arrivalDateTime": "2026-04-11T09:10:00",
                    "cabin": "ECONOMICA",
                    "duration": "01:10",
                }}],
                "price": {{"total": 950.0, "amount": 950.0}},
            }}]
        }}
    elif "departures" in url:
        seen["buses"] = True
        if "bearer tok_test_123" in auth.lower():
            seen["bearer_ok"] = True
        payload = []
    else:
        payload = {{}}
    r._content = json.dumps(payload).encode("utf-8")
    return r

sys.argv = ["pasajes-y-vuelos", "extract-pasajes", "--live", "--days", "1", "--data-dir", {json.dumps(str(out_dir))}]
rc = 0
with patch.object(HTTPAdapter, "send", fake_send), patch("time.sleep", lambda s: None):
    try:
        runpy.run_module("pasajes_y_vuelos", run_name="__main__")
    except SystemExit as e:
        rc = 0 if e.code is None else e.code

print(json.dumps({{"rc": rc, "seen": seen}}))
"""
    proc = run_project_python(code, repo_root=repo_root, timeout=120)
    assert proc.returncode == 0, f"Mocked TodoPasaje probe failed: {proc.stderr}\n{proc.stdout}"
    res = json.loads(proc.stdout.strip().splitlines()[-1])
    assert res["rc"] == 0, f"extract-pasajes exited non-zero: {res}"
    assert res["seen"]["oauth"], f"OAuth2 endpoint not called: {res}"
    assert res["seen"]["flights"] or res["seen"]["buses"], f"Neither flights nor buses endpoint called: {res}"
    assert res["seen"]["bearer_ok"], f"Bearer token not attached to API calls: {res}"


def test_t1_f04_05_strict_tls_enabled_by_default(repo_root: Path, tmp_path: Path) -> None:
    out_dir = tmp_path / "tls_check"
    code = f"""
import json, runpy, sys
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch
import requests
from requests.adapters import HTTPAdapter

verify_values = []
def fake_send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
    verify_values.append(verify)
    url = request.url
    qs = parse_qs(urlsplit(url).query)
    r = requests.Response()
    r.status_code = 200
    r.url = url
    r.encoding = "utf-8"
    r.headers["Content-Type"] = "application/json"
    if "itin/vuelos" in url and (qs.get("aero") or [""])[0] == "Viru Viru":
        payload = [{{
            "FECHA_HORA_FORMAT": "10/04/2026 14:30", "FECHA": "10/04/2026", "FECHA_HORA": "14:30",
            "NRO_VUELO": "OB601", "NOMBRE_AEROLINEA": "BOA", "ID_EMPRESA": 1, "RUTA0": "LA PAZ",
            "HORA_ESTIMADA": "14:30", "HORA_REAL": "14:30", "NRO_PUERTA": "1",
            "OBSERVACION": "EN HORARIO", "OBSERVACION_INGLES": "ON TIME", "COD_COMENTARIO": 1,
            "IDDW_ITINERARIO": 1001, "ID_ITINERARIO": 2001, "CORRELATIVO": 1,
        }}]
    else:
        payload = []
    r._content = json.dumps(payload).encode("utf-8")
    return r

sys.argv = ["pasajes-y-vuelos", "extract-fids", "--live", "--output-dir", {json.dumps(str(out_dir))}]
rc = 0
with patch.object(HTTPAdapter, "send", fake_send), patch("time.sleep", lambda s: None):
    try:
        runpy.run_module("pasajes_y_vuelos", run_name="__main__")
    except SystemExit as e:
        rc = 0 if e.code is None else e.code

print(json.dumps({{"rc": rc, "verify_values": verify_values}}))
"""
    proc = run_project_python(code, repo_root=repo_root, timeout=120)
    assert proc.returncode == 0, f"TLS check probe failed: {proc.stderr}\n{proc.stdout}"
    res = json.loads(proc.stdout.strip().splitlines()[-1])
    vals = res["verify_values"]
    assert len(vals) > 0, "Expected at least one HTTP call during live FIDS probe"
    assert all(v is not False for v in vals), f"Strict TLS disabled by default! verify values: {vals}"


# ===========================================================================
# F05 — Curated snapshot, Parquet parity & reconciliation (5 tests)
# ===========================================================================

def test_t1_f05_01_curated_processed_artifacts_exist_and_under_50mib(repo_root: Path) -> None:
    proc_dir = repo_root / "data" / "processed"
    required = [
        "vuelos_fids.csv",
        "vuelos_fids.parquet",
        "vuelos_pasajes.csv",
        "vuelos_pasajes.parquet",
        "reconciliation_report.json",
    ]
    total_bytes = 0
    for name in required:
        p = proc_dir / name
        assert p.exists() and p.stat().st_size > 0, f"Missing or empty processed artifact: {p}"
        total_bytes += p.stat().st_size
    assert total_bytes < 50 * 1024 * 1024, f"data/processed/ exceeds 50 MiB: {total_bytes}"


def test_t1_f05_02_processed_csvs_schema_encoding_and_ine_codes(repo_root: Path) -> None:
    proc_dir = repo_root / "data" / "processed"
    f_hdr, f_rows = read_csv_strict(proc_dir / "vuelos_fids.csv")
    for col in RAW_FIDS_COLUMNS + RECONCILED_FIDS_COLUMNS:
        assert col in f_hdr, f"Missing column {col!r} in data/processed/vuelos_fids.csv"
    assert len(f_rows) > 0
    for r in f_rows:
        if r["codigo_ine_origen"]:
            assert r["codigo_ine_origen"] in INE_DPA_CODES
        if not parse_bool_csv(r["es_cuarentena"]):
            assert r["codigo_ine_destino"] in INE_DPA_CODES

    p_hdr, p_rows = read_csv_strict(proc_dir / "vuelos_pasajes.csv")
    for col in RAW_PASAJES_COLUMNS + RECONCILED_PASAJES_COLUMNS:
        assert col in p_hdr, f"Missing column {col!r} in data/processed/vuelos_pasajes.csv"
    assert len(p_rows) > 0
    for r in p_rows:
        if not parse_bool_csv(r["es_cuarentena"]):
            assert r["codigo_ine_origen"] in INE_DPA_CODES
            assert r["codigo_ine_destino"] in INE_DPA_CODES


def test_t1_f05_03_csv_parquet_exact_parity_and_string_dtypes(repo_root: Path) -> None:
    proc_dir = repo_root / "data" / "processed"
    f_res = check_csv_parquet_parity(
        proc_dir / "vuelos_fids.csv",
        proc_dir / "vuelos_fids.parquet",
        ["codigo_ine_origen", "codigo_ine_destino"],
        repo_root=repo_root,
    )
    assert f_res["parity_ok"], f"FIDS CSV/Parquet parity failed: {f_res}"
    for col in ("codigo_ine_origen", "codigo_ine_destino"):
        assert f_res["string_col_types"][col]["is_string"], (
            f"FIDS Parquet {col} must be string dtype, got {f_res['string_col_types'][col]}"
        )

    p_res = check_csv_parquet_parity(
        proc_dir / "vuelos_pasajes.csv",
        proc_dir / "vuelos_pasajes.parquet",
        ["codigo_ine_origen", "codigo_ine_destino"],
        repo_root=repo_root,
    )
    assert p_res["parity_ok"], f"Pasajes CSV/Parquet parity failed: {p_res}"
    for col in ("codigo_ine_origen", "codigo_ine_destino"):
        assert p_res["string_col_types"][col]["is_string"], (
            f"Pasajes Parquet {col} must be string dtype, got {p_res['string_col_types'][col]}"
        )


def test_t1_f05_04_reconciliation_report_math_and_sha256_integrity(repo_root: Path) -> None:
    proc_dir = repo_root / "data" / "processed"
    text = assert_utf8_no_bom_lf(proc_dir / "reconciliation_report.json")
    report = json.loads(text)
    report_str = json.dumps(report)

    # Verify every processed artifact's real SHA-256 appears in the report
    for fname in ("vuelos_fids.csv", "vuelos_fids.parquet", "vuelos_pasajes.csv", "vuelos_pasajes.parquet"):
        digest = sha256_file(proc_dir / fname)
        assert SHA256_RE.match(digest)
        assert digest in report_str, f"SHA-256 {digest} for {fname} missing from reconciliation_report.json"

    # Extract per-dataset blocks (supporting either top-level keys or nested datasets dict)
    datasets_block = report.get("datasets", report)
    for ds_key in ("vuelos_fids", "vuelos_pasajes"):
        assert ds_key in datasets_block, f"Missing {ds_key!r} section in reconciliation_report.json"
        ds = datasets_block[ds_key]
        inp = ds.get("input_rows") if "input_rows" in ds else ds.get("total_rows")
        mapped = ds.get("mapped_rows")
        quar = ds.get("quarantined_rows")
        assert isinstance(inp, int) and isinstance(mapped, int) and isinstance(quar, int)
        assert inp > 0 and inp == mapped + quar, (
            f"Zero-silent-drop violation for {ds_key}: input={inp} != mapped={mapped} + quarantined={quar}"
        )
        parity_val = ds.get("parquet_parity") if "parquet_parity" in ds else ds.get("csv_parquet_parity")
        if parity_val is not None:
            assert parity_val is True, f"Expected parity true for {ds_key}, got {parity_val}"
        reasons = ds.get("quarantine_reasons") or ds.get("quarantine_breakdown") or {}
        if isinstance(reasons, dict) and quar > 0:
            assert sum(int(v) for v in reasons.values()) == quar, (
                f"Quarantine reason counts do not sum to {quar}: {reasons}"
            )


def test_t1_f05_05_isolated_reconcile_cli_clean_domestic_fixture(repo_root: Path, tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    out_dir = tmp_path / "processed"
    write_synthetic_fids_csv(
        raw_dir / "vuelos_fids.csv",
        [
            {"AEROPUERTO": "Viru Viru", "RUTA0": "LA PAZ", "NRO_VUELO": "OB601"},
            {"AEROPUERTO": "Jorge Wilstermann", "RUTA0": "SANTA CRUZ", "NRO_VUELO": "OB602"},
        ],
    )
    write_synthetic_pasajes_csv(
        raw_dir / "vuelos_pasajes.csv",
        [
            {"tipo_transporte": "VUELO", "origen_codigo": "LPB", "origen_nombre": "LA PAZ", "destino_codigo": "VVI", "destino_nombre": "SANTA CRUZ", "precio_bob": "950.0"},
            {"tipo_transporte": "BUS", "origen_codigo": "LPZ", "origen_nombre": "LA PAZ", "destino_codigo": "CBB", "destino_nombre": "COCHABAMBA", "categoria_cabina": "NORMAL", "precio_bob": "85.0"},
        ],
    )
    before_repo = snapshot_tree_hashes(repo_root / "data" / "processed")
    proc = run_cli(
        "reconcile",
        "--raw-dir", str(raw_dir),
        "--reference-dir", str(repo_root / "data" / "reference"),
        "--processed-dir", str(out_dir),
        repo_root=repo_root,
    )
    assert proc.returncode == 0, f"reconcile failed: {proc.stderr}\n{proc.stdout}"
    assert snapshot_tree_hashes(repo_root / "data" / "processed") == before_repo
    _, f_rows = read_csv_strict(out_dir / "vuelos_fids.csv")
    _, p_rows = read_csv_strict(out_dir / "vuelos_pasajes.csv")
    assert len(f_rows) == 2 and all(not parse_bool_csv(r["es_cuarentena"]) for r in f_rows)
    assert len(p_rows) == 2 and all(not parse_bool_csv(r["es_cuarentena"]) for r in p_rows)
    assert (out_dir / "reconciliation_report.json").exists()
    assert check_csv_parquet_parity(
        out_dir / "vuelos_fids.csv", out_dir / "vuelos_fids.parquet",
        ["codigo_ine_origen", "codigo_ine_destino"], repo_root=repo_root,
    )["parity_ok"]


# ===========================================================================
# F06 — Kaggle uploader, scripts/ wrappers & legacy cleanup (5 tests)
# ===========================================================================

def test_t1_f06_01_root_datapackage_removed_and_dataset_metadata_preserved(repo_root: Path) -> None:
    assert not (repo_root / "datapackage.json").exists(), (
        "Obsolete root datapackage.json must be deleted"
    )
    meta_text = assert_utf8_no_bom_lf(repo_root / "dataset-metadata.json")
    meta = json.loads(meta_text)
    assert meta.get("id") == "sociest/transporte"
    assert meta.get("title")


def test_t1_f06_02_upload_kaggle_skip_upload_no_secret_leak(repo_root: Path) -> None:
    secret = "KGAT_dummy_secret_value_987654"
    proc = run_cli(
        "upload-kaggle",
        "--input-dir", str(repo_root / "data" / "processed"),
        "--skip-upload",
        repo_root=repo_root,
        env={"KAGGLE_API_TOKEN": secret},
    )
    assert proc.returncode == 0, f"upload-kaggle --skip-upload failed: {proc.stderr}\n{proc.stdout}"
    combined = proc.stdout + proc.stderr
    assert secret not in combined, "KAGGLE_API_TOKEN secret leaked to stdout/stderr!"


def test_t1_f06_03_all_five_scripts_wrappers_respond_to_help(repo_root: Path) -> None:
    scripts = [
        "fetch_fids_naabol.py",
        "fetch_pasajes.py",
        "upload_kaggle.py",
        "build_dashboard_dataset.py",
        "condense_data.py",
    ]
    for name in scripts:
        p = repo_root / "scripts" / name
        assert p.exists(), f"Missing backward-compatible script wrapper: {p}"
        proc = run_cmd(
            ["uv", "run", "--project", str(repo_root), "--no-sync", "python", str(p), "--help"],
            cwd=repo_root,
        )
        assert proc.returncode == 0, f"scripts/{name} --help failed: {proc.stderr}"


def test_t1_f06_04_fetch_pasajes_preserves_regulatory_constant_reexports(repo_root: Path) -> None:
    code = (
        "import sys, json; sys.path.insert(0, 'scripts'); "
        "from fetch_pasajes import TARIFAS_REFERENCIA_VUELOS, BANDAS_TARIFARIAS_BUSES; "
        "print(json.dumps({'air': len(TARIFAS_REFERENCIA_VUELOS), 'bus': len(BANDAS_TARIFARIAS_BUSES)}))"
    )
    proc = run_project_python(code, repo_root=repo_root)
    assert proc.returncode == 0, f"scripts/fetch_pasajes.py re-export check failed: {proc.stderr}"
    counts = json.loads(proc.stdout.strip().splitlines()[-1])
    assert counts["air"] == 44, f"Expected 44 TARIFAS_REFERENCIA_VUELOS, got {counts['air']}"
    assert counts["bus"] == 30, f"Expected 30 BANDAS_TARIFARIAS_BUSES, got {counts['bus']}"


def test_t1_f06_05_scripts_upload_kaggle_wrapper_skip_upload(repo_root: Path) -> None:
    proc = run_cmd(
        [
            "uv", "run", "--project", str(repo_root), "--no-sync",
            "python", str(repo_root / "scripts" / "upload_kaggle.py"),
            "--input-dir", str(repo_root / "data" / "processed"),
            "--skip-upload",
        ],
        cwd=repo_root,
        env={"KAGGLE_API_TOKEN": "KGAT_wrapper_test_token"},
    )
    assert proc.returncode == 0, f"scripts/upload_kaggle.py --skip-upload failed: {proc.stderr}"


# ===========================================================================
# F07 — ODKN root manifest & navigation (knowledge/) (6 tests)
# ===========================================================================

def test_t1_f07_01_gitattributes_lf_no_bom_and_no_symlinks_in_knowledge(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    assert kdir.exists(), "knowledge/ directory missing"
    ga = assert_utf8_no_bom_lf(kdir / ".gitattributes")
    assert "eol=lf" in ga
    count = 0
    for p in kdir.rglob("*"):
        assert not p.is_symlink(), f"Symlink forbidden inside knowledge/: {p}"
        if p.is_file():
            assert_utf8_no_bom_lf(p)
            count += 1
    assert count > 0


def test_t1_f07_02_root_index_frontmatter_contract(repo_root: Path) -> None:
    idx = repo_root / "knowledge" / "index.md"
    has_fm, raw_fm, data, _ = parse_frontmatter(idx)
    assert has_fm and data is not None, "knowledge/index.md must have YAML frontmatter"
    assert re.search(r"""^okf_version:\s*["']0\.3["']\s*$""", raw_fm, re.MULTILINE), (
        "okf_version must be quoted string \"0.3\" (or '0.3') in raw frontmatter"
    )
    assert data.get("okf_version") == "0.3"
    assert isinstance(data.get("title"), str) and data["title"].strip()
    assert isinstance(data.get("description"), str) and data["description"].strip()
    assert SPDX_RE.match(str(data.get("license", ""))), f"Invalid SPDX license: {data.get('license')!r}"
    assert data.get("status") == "draft"
    assert "verified" not in data, "Agent-authored knowledge/index.md must NOT contain verified[]"
    gen = data.get("generated", {})
    assert ACTOR_RE.match(str(gen.get("by", ""))), f"Invalid generated.by: {gen}"
    assert RFC3339_RE.match(str(gen.get("at", ""))), f"Invalid RFC3339 generated.at: {gen}"

    xodkn = data.get("x-odkn", {})
    assert xodkn.get("base_uri") == "https://andres-chirinos.github.io/pasajes-y-vuelos/knowledge/"
    assert xodkn.get("tlp_ceiling") == "TLP:CLEAR"
    tmap = xodkn.get("type_map", {})
    assert tmap.get("Classification") == "data"
    assert tmap.get("Crosswalk") == "data"
    prefixes = xodkn.get("prefixes", {})
    for req_p in ("dct", "dcat", "skos", "prov", "ine-dpa"):
        assert req_p in prefixes, f"Missing required prefix {req_p!r} in root x-odkn.prefixes"
    assert prefixes["ine-dpa"] == "https://datos.bo/bundles/ine-dpa/"
    forbidden_root_keys = {
        "class", "metadata", "contracts", "lineage", "relations",
        "drift", "labels", "in_series", "distributions", "coverage",
    }
    assert not (forbidden_root_keys & set(xodkn.keys())), (
        f"Forbidden concept keys in root x-odkn: {forbidden_root_keys & set(xodkn.keys())}"
    )


def test_t1_f07_03_log_md_no_frontmatter_and_descending_dates(repo_root: Path) -> None:
    log_path = repo_root / "knowledge" / "log.md"
    has_fm, _, _, text = parse_frontmatter(log_path)
    assert not has_fm, "knowledge/log.md must NOT have YAML frontmatter (E006)"
    headings = re.findall(r"(?m)^##\s+(.+)$", text)
    assert len(headings) >= 1, "knowledge/log.md must have at least one ## YYYY-MM-DD heading"
    dates: list[str] = []
    for h in headings:
        m = re.match(r"^(\d{4}-\d{2}-\d{2})\b", h.strip())
        assert m, f"Invalid log.md heading (must start with YYYY-MM-DD): {h!r}"
        dates.append(m.group(1))
    assert dates == sorted(dates, reverse=True), f"log.md dates not descending: {dates}"


def test_t1_f07_04_subdir_indexes_no_frontmatter_and_zero_readme_in_knowledge(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    for sub in REQUIRED_KNOWLEDGE_SUBDIRS:
        sub_idx = kdir / sub / "index.md"
        has_fm, _, _, _ = parse_frontmatter(sub_idx)
        assert not has_fm, f"{sub_idx} must NOT have YAML frontmatter (E004)"
    readmes = [p for p in kdir.rglob("*") if p.is_file() and p.name.lower() == "readme.md"]
    assert readmes == [], f"README.md forbidden inside knowledge/ (W120): {readmes}"


def test_t1_f07_05_zero_verified_and_universal_agent_provenance(repo_root: Path) -> None:
    concepts = discover_odkn_concepts(repo_root / "knowledge")["_all"]
    assert len(concepts) >= 10, f"Expected >= 10 ODKN concepts, found {len(concepts)}"
    for c in concepts:
        d = c["data"]
        assert c["has_fm"], f"Concept missing frontmatter: {c['rel_path']}"
        assert CONCEPT_ID_RE.match(c["concept_id"]), f"Invalid concept_id: {c['concept_id']}"
        assert "verified" not in d, f"verified[] forbidden on agent concept: {c['rel_path']}"
        assert d.get("status") == "draft", f"Expected status='draft' on {c['rel_path']}"
        assert not d.get("hidden"), f"hidden: true forbidden on {c['rel_path']}"
        tags = d.get("tags") or []
        tlp_tags = [t for t in tags if isinstance(t, str) and t.startswith("TLP:")]
        assert tlp_tags == ["TLP:CLEAR"], f"Expected single TLP:CLEAR tag on {c['rel_path']}, got {tlp_tags}"
        gen = d.get("generated") or {}
        assert ACTOR_RE.match(str(gen.get("by", ""))), f"Invalid generated.by in {c['rel_path']}"
        assert RFC3339_RE.match(str(gen.get("at", ""))), f"Invalid generated.at in {c['rel_path']}"
        xodkn = d.get("x-odkn") or {}
        assert "drift" not in xodkn, f"Inline x-odkn.drift forbidden on {c['rel_path']}"


def test_t1_f07_06_named_footnotes_and_path_conventions(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    concepts = discover_odkn_concepts(kdir)["_all"]
    for c in concepts:
        body = c["body"]
        d = c["data"]
        source_ids = {s.get("id") for s in (d.get("sources") or []) if isinstance(s, dict)}
        for fn in re.findall(r"\[\^([^\]]+)\]", body):
            assert not fn.isdigit(), f"Numeric footnote [^{fn}] forbidden in {c['rel_path']}"
            assert fn in source_ids, f"Unmatched footnote [^{fn}] in {c['rel_path']} (sources: {source_ids})"
        for src in (d.get("sources") or []):
            if isinstance(src, dict) and src.get("resource"):
                res_path = str(src["resource"])
                if not res_path.startswith(("http://", "https://")):
                    assert res_path.startswith("/") and ".." not in res_path, (
                        f"Local source resource must start with /: {res_path} in {c['rel_path']}"
                    )
                    target = kdir / res_path.lstrip("/").split("#", 1)[0]
                    assert target.exists(), f"Dangling source resource {res_path} in {c['rel_path']}"


# ===========================================================================
# F08 — Plane 0 Contract-First DRY contracts (5 tests)
# ===========================================================================

def test_t1_f08_01_datapackage_and_tableschema_across_data_dirs(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    for sub in ("datasets", "classifications", "crosswalks"):
        dp_path = kdir / sub / "datapackage.yaml"
        dp = parse_yaml(assert_utf8_no_bom_lf(dp_path))
        assert isinstance(dp, dict) and isinstance(dp.get("resources"), list) and dp["resources"], (
            f"Invalid datapackage.yaml in knowledge/{sub}/"
        )
    grouped = discover_odkn_concepts(kdir)
    for ctype in ("Dataset", "Classification", "Crosswalk"):
        for c in grouped.get(ctype, []):
            xodkn = c["data"].get("x-odkn", {})
            contracts = xodkn.get("contracts") or []
            metadata = xodkn.get("metadata") or []
            assert contracts, f"{c['rel_path']} missing x-odkn.contracts[]"
            for item in contracts:
                std = str(item.get("standard", ""))
                assert not std.startswith("datapackage/"), (
                    f"datapackage/* forbidden in contracts[] (W003) on {c['rel_path']}"
                )
            assert any(str(m.get("standard", "")).startswith("datapackage/") for m in metadata), (
                f"{c['rel_path']} should reference datapackage.yaml in x-odkn.metadata[]"
            )


def test_t1_f08_02_plane0_sha256_matches_actual_disk_bytes(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    concepts = discover_odkn_concepts(kdir)["_all"]
    checked = 0
    for c in concepts:
        xodkn = c["data"].get("x-odkn") or {}
        for section in ("metadata", "contracts", "distributions"):
            for item in (xodkn.get(section) or []):
                p_str = item.get("path")
                if not p_str:
                    continue
                assert str(p_str).startswith("/"), f"Path must start with / in {c['rel_path']}: {p_str}"
                target = kdir / str(p_str).lstrip("/")
                assert target.exists(), f"Missing Plane 0 file {p_str} referenced by {c['rel_path']}"
                declared = str(item.get("sha256", ""))
                assert SHA256_RE.match(declared), f"Invalid sha256 {declared!r} in {c['rel_path']}"
                actual = sha256_file(target)
                assert declared == actual, (
                    f"SHA-256 mismatch for {p_str} in {c['rel_path']}: declared={declared} != actual={actual}"
                )
                checked += 1
    assert checked >= 15, f"Expected >= 15 verified Plane 0 SHA-256 digests, checked {checked}"


def test_t1_f08_03_csv_encoding_and_schema_column_parity(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    concepts = discover_odkn_concepts(kdir)["_all"]
    checked = 0
    for c in concepts:
        xodkn = c["data"].get("x-odkn") or {}
        dists = [d for d in (xodkn.get("distributions") or []) if d.get("media_type") == "text/csv" and d.get("path")]
        contracts = [ct for ct in (xodkn.get("contracts") or []) if str(ct.get("path", "")).endswith(".schema.json")]
        if not dists or not contracts:
            continue
        csv_path = kdir / str(dists[0]["path"]).lstrip("/")
        schema_path = kdir / str(contracts[0]["path"]).lstrip("/")
        headers, rows = read_csv_strict(csv_path)
        assert len(rows) >= 1, f"Empty distribution CSV: {csv_path}"
        schema = json.loads(assert_utf8_no_bom_lf(schema_path))
        schema_fields = [f["name"] for f in schema.get("fields", [])]
        assert headers == schema_fields, (
            f"CSV header vs Table Schema mismatch for {c['rel_path']}: {headers} != {schema_fields}"
        )
        checked += 1
    assert checked >= 10, f"Expected >= 10 CSV/TableSchema pairs, checked {checked}"


def test_t1_f08_04_zero_duplicated_column_tables_in_markdown(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    grouped = discover_odkn_concepts(kdir)
    for ctype in ("Dataset", "Classification", "Crosswalk", "Variable"):
        for c in grouped.get(ctype, []):
            body = c["body"]
            # Check for Markdown tables duplicating Column | Type specifications
            dup_tbl = re.search(
                r"(?im)^\|\s*(?:columna|column|campo|field)\s*\|\s*(?:tipo|type)\b",
                body,
            )
            assert not dup_tbl, (
                f"Contract-First DRY violation: duplicated column/type table in {c['rel_path']}"
            )


def test_t1_f08_05_datapackage_resource_paths_and_schemas_resolve(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    for sub in ("datasets", "classifications", "crosswalks"):
        sub_dir = kdir / sub
        dp = parse_yaml(assert_utf8_no_bom_lf(sub_dir / "datapackage.yaml"))
        for res in dp.get("resources", []):
            rpath = sub_dir / res["path"]
            assert rpath.exists(), f"Missing datapackage resource {res['path']} in knowledge/{sub}/"
            if isinstance(res.get("schema"), str):
                spath = sub_dir / res["schema"]
                assert spath.exists(), f"Missing datapackage schema {res['schema']} in knowledge/{sub}/"
            if "bytes" in res:
                assert int(res["bytes"]) == rpath.stat().st_size
            if "hash" in res:
                h = str(res["hash"]).removeprefix("sha256:")
                assert h == sha256_file(rpath)


# ===========================================================================
# F09 — Plane 1 datasets/ & classifications/ (5 tests)
# ===========================================================================

def test_t1_f09_01_four_required_datasets_with_bolivia_coverage(repo_root: Path) -> None:
    ds_dir = repo_root / "knowledge" / "datasets"
    for name in REQUIRED_DATASETS:
        has_fm, _, d, _ = parse_frontmatter(ds_dir / f"{name}.md")
        assert has_fm and d is not None
        assert d.get("type") == "Dataset"
        cov = (d.get("x-odkn") or {}).get("coverage") or {}
        bbox = cov.get("spatial_bbox")
        assert isinstance(bbox, list) and len(bbox) == 4, (
            f"{name}.md spatial_bbox must be 4-element list, got {bbox!r}"
        )
        nums = [float(x) for x in bbox]
        assert nums[0] < nums[2] and nums[1] < nums[3], (
            f"{name}.md spatial_bbox invalid ordering (west<east, south<north): {nums}"
        )
        assert all(abs(a - e) <= 0.25 for a, e in zip(nums, BOLIVIA_BBOX)), (
            f"{name}.md spatial_bbox out of Bolivia tolerance (±0.25° around {list(BOLIVIA_BBOX)}), got {nums}"
        )
        temporal = cov.get("temporal") or {}
        assert temporal.get("start"), f"{name}.md missing temporal.start"
        if temporal.get("end"):
            assert str(temporal["start"]) <= str(temporal["end"])


def test_t1_f09_02_regulatory_datasets_exact_cardinalities_and_invariants(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    _, _, d_air, _ = parse_frontmatter(kdir / "datasets" / "tarifas_referencia_aereas.md")
    air_dist = (d_air["x-odkn"]["distributions"][0]["path"]).lstrip("/")
    _, air_rows = read_csv_strict(kdir / air_dist)
    assert len(air_rows) == 44
    for r in air_rows:
        assert float(r["dua_bob"]) == pytest.approx(15.0, abs=1e-6)
        assert float(r["tmr_bob"]) + float(r["dua_bob"]) == pytest.approx(
            float(r["valor_billete_bob"]), abs=1e-6
        )

    _, _, d_bus, _ = parse_frontmatter(kdir / "datasets" / "bandas_tarifarias_terrestres.md")
    bus_dist = (d_bus["x-odkn"]["distributions"][0]["path"]).lstrip("/")
    _, bus_rows = read_csv_strict(kdir / bus_dist)
    assert len(bus_rows) == 30
    null_seen = set()
    for r in bus_rows:
        pair = frozenset({r["origen_ciudad"].strip().upper(), r["destino_ciudad"].strip().upper()})
        if pair in ATT_NULL_CORRIDORS:
            assert r["semicama_min_bob"] == "" and r["cama_min_bob"] == ""
            null_seen.add(pair)
    assert null_seen == ATT_NULL_CORRIDORS


def test_t1_f09_03_six_required_classifications_present_and_typed(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    for name in REQUIRED_CLASSIFICATIONS:
        has_fm, _, d, _ = parse_frontmatter(kdir / "classifications" / f"{name}.md")
        assert has_fm and d is not None
        assert d.get("type") == "Classification"
        dists = (d.get("x-odkn") or {}).get("distributions") or []
        assert dists, f"Classification {name} missing Plane 0 distribution"
        _, rows = read_csv_strict(kdir / str(dists[0]["path"]).lstrip("/"))
        assert len(rows) >= 2, f"Classification {name} CSV has < 2 rows"


def test_t1_f09_04_departamentos_ine_dpa_exact_nine_codes_and_interlink(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    _, _, d, _ = parse_frontmatter(kdir / "classifications" / "departamentos_ine_dpa.md")
    rels = (d.get("x-odkn") or {}).get("relations") or []
    assert any("ine-dpa:" in str(r.get("ref", "")) for r in rels), (
        "departamentos_ine_dpa.md must interlink to ine-dpa:* in x-odkn.relations[]"
    )
    csv_path = kdir / str(d["x-odkn"]["distributions"][0]["path"]).lstrip("/")
    headers, rows = read_csv_strict(csv_path)
    assert len(rows) == 9, f"Expected exactly 9 INE-DPA departments, got {len(rows)}"
    code_col = "code" if "code" in headers else headers[0]
    codes = {r[code_col] for r in rows}
    assert codes == INE_DPA_CODES, f"Expected exact 2-digit codes {INE_DPA_CODES}, got {codes}"


def test_t1_f09_05_domain_classifications_cover_observed_real_world_values(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"

    def load_cls_text(cls_name: str) -> str:
        _, _, d, _ = parse_frontmatter(kdir / "classifications" / f"{cls_name}.md")
        csv_path = kdir / str(d["x-odkn"]["distributions"][0]["path"]).lstrip("/")
        return assert_utf8_no_bom_lf(csv_path).upper()

    nodos_txt = load_cls_text("nodos_transporte")
    for iata in ALL_15_IATA:
        assert iata in nodos_txt, f"Missing airport {iata} in nodos_transporte classification"
    for town in ("VILLAZON", "LLALLAGUA", "PUERTO QUIJARRO", "SAN IGNACIO DE VELASCO"):
        assert town in nodos_txt, f"Missing town {town} in nodos_transporte classification"

    cat_txt = load_cls_text("categorias_cabina")
    for cat in ("ECONOMICA", "NORMAL", "SEMICAMA", "CAMA", "SUITE"):
        assert cat in cat_txt, f"Missing category {cat} in categorias_cabina"

    corr_txt = load_cls_text("corredores_transporte")
    for corr in VALID_CORRIDORS:
        assert corr in corr_txt, f"Missing corridor {corr} in corredores_transporte"

    est_txt = load_cls_text("estados_vuelo_naabol")
    for status in ("EN HORARIO", "EN TIERRA", "ABORDANDO", "DEMORADO"):
        assert status in est_txt, f"Missing status {status} in estados_vuelo_naabol"


# ===========================================================================
# F10 — Plane 1 XKOS crosswalks/ to datos-bo/ine-dpa (5 tests)
# ===========================================================================

def _load_all_crosswalk_rows(kdir: Path) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    grouped = discover_odkn_concepts(kdir)
    cw_concepts = grouped.get("Crosswalk", [])
    all_rows: list[dict[str, str]] = []
    for c in cw_concepts:
        dists = (c["data"].get("x-odkn") or {}).get("distributions") or []
        for dist in dists:
            if dist.get("path"):
                _, rows = read_csv_strict(kdir / str(dist["path"]).lstrip("/"))
                all_rows.extend(rows)
    return cw_concepts, all_rows


def test_t1_f10_01_crosswalk_concepts_lineage_and_ine_dpa_relations(repo_root: Path) -> None:
    cw_concepts, _ = _load_all_crosswalk_rows(repo_root / "knowledge")
    assert len(cw_concepts) >= 1, "Expected >= 1 type: Crosswalk concept in knowledge/crosswalks/"
    found_ine_dpa_lineage = False
    found_ine_dpa_rel = False
    for c in cw_concepts:
        xodkn = c["data"].get("x-odkn") or {}
        for lin in (xodkn.get("lineage") or []):
            if lin.get("relation") == "prov:used" and "ine-dpa:" in str(lin.get("ref", "")):
                found_ine_dpa_lineage = True
        for rel in (xodkn.get("relations") or []):
            if "ine-dpa:" in str(rel.get("ref", "")):
                found_ine_dpa_rel = True
    assert found_ine_dpa_lineage, "Crosswalk lineage must reference ine-dpa:departamentos via prov:used"
    assert found_ine_dpa_rel, "Crosswalk relations must reference ine-dpa:departamentos"


def test_t1_f10_02_crosswalk_csv_schema_and_valid_cardinalities(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    cw_concepts, all_rows = _load_all_crosswalk_rows(kdir)
    assert cw_concepts and all_rows
    req_cols = {"source_code", "target_code", "valid_from", "valid_to", "cardinality", "rule_ref"}
    valid_cards = {"1:1", "1:N", "N:1", "M:N", "1:0", "0:1"}
    for c in cw_concepts:
        for dist in (c["data"]["x-odkn"].get("distributions") or []):
            headers, rows = read_csv_strict(kdir / str(dist["path"]).lstrip("/"))
            assert req_cols.issubset(set(headers)), f"Crosswalk {dist['path']} missing cols: {req_cols - set(headers)}"
            for r in rows:
                card = r["cardinality"]
                assert card in valid_cards, f"Invalid XKOS cardinality {card!r}"
                if card != "0:1":
                    assert r["source_code"] != ""
                if card == "1:0":
                    assert r["target_code"] == ""
                else:
                    assert r["target_code"] != ""


def test_t1_f10_03_naabol_typos_and_aliases_normalized_to_ine_dpa(repo_root: Path) -> None:
    _, all_rows = _load_all_crosswalk_rows(repo_root / "knowledge")
    mapping = {r["source_code"]: r["target_code"] for r in all_rows if r["cardinality"] in {"1:1", "N:1"}}
    assert mapping.get("El ALTo") == "02", f"Missing NAABOL typo 'El ALTo' -> '02' in crosswalks"
    assert mapping.get("Guayamerin") == "08", f"Missing NAABOL typo 'Guayamerin' -> '08' in crosswalks"
    assert mapping.get("Potosi") == "05", f"Missing NAABOL typo 'Potosi' -> '05' in crosswalks"


def test_t1_f10_04_explicit_1_to_0_quarantine_with_valid_rule_ref(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    _, all_rows = _load_all_crosswalk_rows(kdir)
    q_rows = [r for r in all_rows if r["cardinality"] == "1:0"]
    assert len(q_rows) >= 3, f"Expected explicit 1:0 quarantine rows in crosswalks, got {len(q_rows)}"
    for r in q_rows:
        assert r["target_code"] == "", f"1:0 row must have empty target_code: {r}"
        ref = r["rule_ref"]
        assert re.match(r"^/rules/[a-z0-9][a-z0-9_-]*\.md$", ref), f"Invalid rule_ref: {ref!r}"
        assert (kdir / ref.lstrip("/")).exists(), f"Missing rule_ref target: {ref}"


def test_t1_f10_05_odkn_check_crosswalk_strict_zero_findings(
    repo_root: Path, odkn_cmd: list[str]
) -> None:
    proc = run_odkn(odkn_cmd, "check-crosswalk", "--strict", "--json", "knowledge", cwd=repo_root)
    assert proc.returncode == 0, f"odkn check-crosswalk failed:\n{proc.stdout}\n{proc.stderr}"
    findings = json.loads(proc.stdout)
    assert findings == [], f"Expected 0 crosswalk findings, got: {findings}"


# ===========================================================================
# F11 — Plane 1 variables/ (schema-index) & rules/ (5 tests)
# ===========================================================================

def test_t1_f11_01_variable_concepts_bound_to_plane0_fragments(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    grouped = discover_odkn_concepts(kdir)
    variables = grouped.get("Variable", [])
    assert len(variables) >= 5, f"Expected >= 5 Variable concepts, found {len(variables)}"
    dp = parse_yaml(assert_utf8_no_bom_lf(kdir / "datasets" / "datapackage.yaml"))
    res_fields: dict[str, set[str]] = {}
    for res in dp.get("resources", []):
        if isinstance(res.get("schema"), str):
            s = json.loads(assert_utf8_no_bom_lf(kdir / "datasets" / res["schema"]))
            res_fields[res["name"]] = {f["name"] for f in s.get("fields", [])}
        elif isinstance(res.get("schema"), dict):
            res_fields[res["name"]] = {f["name"] for f in res["schema"].get("fields", [])}
    for v in variables:
        res_uri = str(v["data"].get("resource", ""))
        assert res_uri.startswith("/datasets/") and "#" in res_uri, (
            f"Variable {v['rel_path']} missing Plane 0 fragment resource: {res_uri!r}"
        )
        file_part, frag = res_uri.split("#", 1)
        assert (kdir / file_part.lstrip("/")).exists()
        if file_part.endswith("datapackage.yaml") and "/" in frag:
            rname, fname = frag.split("/", 1)
            assert rname in res_fields and fname in res_fields[rname], (
                f"Variable {v['rel_path']} binds nonexistent {rname}/{fname}"
            )


def test_t1_f11_02_variable_generic_category_and_fidelity_relations(repo_root: Path) -> None:
    grouped = discover_odkn_concepts(repo_root / "knowledge")
    variables = grouped.get("Variable", [])
    assert variables
    for v in variables:
        xodkn = v["data"].get("x-odkn") or {}
        assert "contracts" not in xodkn, f"Variable {v['rel_path']} must not have contracts (W001)"
        assert "lineage" not in xodkn, f"Variable {v['rel_path']} must not have lineage (W002)"
        for rel in (xodkn.get("relations") or []):
            pred = rel.get("predicate")
            assert pred in RECOMMENDED_ODKN_PREDICATES, (
                f"Unrecommended predicate {pred!r} in {v['rel_path']}"
            )


def test_t1_f11_03_variables_schema_index_in_sync(repo_root: Path, odkn_cmd: list[str]) -> None:
    proc = run_odkn(odkn_cmd, "schema-index", "--check", "knowledge", cwd=repo_root)
    assert proc.returncode == 0, f"odkn schema-index --check failed:\n{proc.stdout}\n{proc.stderr}"
    idx_text = assert_utf8_no_bom_lf(repo_root / "knowledge" / "variables" / "index.md")
    assert "## Schema Index" in idx_text
    assert "| Resource |" in idx_text or "| Recurso |" in idx_text


def test_t1_f11_04_rule_concepts_cover_quarantine_normalization_and_tariffs(repo_root: Path) -> None:
    grouped = discover_odkn_concepts(repo_root / "knowledge")
    rules = grouped.get("Rule", [])
    assert len(rules) >= 2, f"Expected >= 2 Rule concepts, found {len(rules)}"
    combined = ""
    for r in rules:
        xodkn = r["data"].get("x-odkn") or {}
        assert "contracts" not in xodkn, f"Rule {r['rel_path']} must not have contracts (W001)"
        assert "lineage" not in xodkn, f"Rule {r['rel_path']} must not have lineage (W002)"
        combined += "\n" + r["body"].lower() + "\n" + str(r["data"].get("title", "")).lower()
    assert "1:0" in combined or "cuarentena" in combined
    assert "tmr" in combined or "att" in combined or "tarif" in combined


def test_t1_f11_05_every_crosswalk_rule_ref_resolves_to_rule_concept(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    _, all_rows = _load_all_crosswalk_rows(kdir)
    refs = {r["rule_ref"] for r in all_rows if r["rule_ref"].strip()}
    assert refs, "Expected at least one rule_ref in crosswalk CSVs"
    for ref in refs:
        assert ref.startswith("/rules/") and ref.endswith(".md")
        target = kdir / ref.lstrip("/")
        has_fm, _, d, _ = parse_frontmatter(target)
        assert has_fm and d is not None and d.get("type") == "Rule", (
            f"rule_ref {ref} does not resolve to type: Rule"
        )


# ===========================================================================
# F12 — Plane 1 DuckDB computations/ (5 tests)
# ===========================================================================

def _discover_computations(kdir: Path) -> list[dict[str, Any]]:
    grouped = discover_odkn_concepts(kdir)
    return grouped.get("Attested Computation", [])


def test_t1_f12_01_computation_frontmatter_and_single_sql_block(repo_root: Path) -> None:
    comps = _discover_computations(repo_root / "knowledge")
    assert len(comps) >= 3, f"Expected >= 3 Attested Computation concepts, found {len(comps)}"
    valid_param_types = {"string", "integer", "number", "boolean", "date", "timestamp"}
    for c in comps:
        d = c["data"]
        assert d.get("runtime") == "duckdb", f"{c['rel_path']} runtime must be 'duckdb'"
        for p in (d.get("parameters") or []):
            assert p.get("name") and p.get("type") in valid_param_types, (
                f"Invalid parameter {p} in {c['rel_path']}"
            )
        xodkn = d.get("x-odkn") or {}
        assert "contracts" not in xodkn, f"Computation {c['rel_path']} must not have contracts"
        assert xodkn.get("lineage"), f"Computation {c['rel_path']} must declare prov:used lineage"
        blocks = extract_computation_sql_blocks(c["body"])
        assert len(blocks) == 1, (
            f"Computation {c['rel_path']} must have exactly 1 ```sql block under # Computation, got {len(blocks)}"
        )


def test_t1_f12_02_all_duckdb_computations_execute_cleanly(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    comps = _discover_computations(kdir)
    assert comps
    for c in comps:
        sql = extract_computation_sql_blocks(c["body"])[0]
        # Bind only declared frontmatter parameters actually referenced in SQL
        params = filter_duckdb_params(sql, c["data"].get("parameters"))
        res = run_duckdb_query(sql, cwd=kdir, repo_root=repo_root, params=params)
        assert len(res["columns"]) >= 1, f"{c['rel_path']} returned 0 columns"
        assert len(res["rows"]) >= 1, f"{c['rel_path']} returned 0 rows"


def test_t1_f12_03_duckdb_preserves_leading_zero_ine_dpa_codes(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    comps = _discover_computations(kdir)
    checked_ine = False
    for c in comps:
        sql = extract_computation_sql_blocks(c["body"])[0]
        if "read_csv" in sql.lower():
            assert "all_varchar" in sql.lower() or "varchar" in sql.lower(), (
                f"{c['rel_path']} read_csv must protect leading zeros via all_varchar=true"
            )
        params = filter_duckdb_params(sql, c["data"].get("parameters"))
        res = run_duckdb_query(sql, cwd=kdir, repo_root=repo_root, params=params)
        for idx, col in enumerate(res["columns"]):
            col_lo = col.lower()
            if (
                any(k in col_lo for k in ("ine", "departamento_codigo", "codigo_dep", "dept_code", "dep_code"))
                or col_lo == "target_code"
            ) and "nombre" not in col_lo:
                checked_ine = True
                for row in res["rows"]:
                    val = row[idx]
                    if val is not None and str(val).strip() not in (
                        "", "1:0", "SIN_MAPEAR", "NO_MAPEADO", "CUARENTENA", "INTERNACIONAL"
                    ):
                        s = str(val)
                        assert s in INE_DPA_CODES, (
                            f"Leading-zero lost in {c['rel_path']} column {col}: got {val!r}"
                        )
    assert checked_ine, "Expected at least one computation returning INE-DPA department codes"


def test_t1_f12_04_duckdb_left_join_preserves_1_to_0_rows(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    comps = _discover_computations(kdir)
    cw_joined = 0
    for c in comps:
        sql = extract_computation_sql_blocks(c["body"])[0]
        if "crosswalks/" in sql.lower():
            cw_joined += 1
            assert "left join" in sql.lower() or "left outer join" in sql.lower(), (
                f"Crosswalk join in {c['rel_path']} must use LEFT JOIN to preserve 1:0 rows"
            )
            assert not re.search(r"inner\s+join\s+[^\n]*crosswalks/", sql, re.IGNORECASE), (
                f"INNER JOIN on crosswalk forbidden in {c['rel_path']}"
            )
    assert cw_joined >= 1, "Expected >= 1 computation joining crosswalks/ via LEFT JOIN"


def test_t1_f12_05_observed_metrics_only_zero_heuristic_proxies(repo_root: Path) -> None:
    comps = _discover_computations(repo_root / "knowledge")
    assert comps
    combined_sql = ""
    for c in comps:
        sql = extract_computation_sql_blocks(c["body"])[0]
        combined_sql += "\n" + sql
        bad_sql = HEURISTIC_PROXY_RE.findall(sql)
        bad_body = HEURISTIC_PROXY_RE.findall(c["body"])
        assert not bad_sql and not bad_body, (
            f"Heuristic proxy detected in {c['rel_path']}: sql={bad_sql}, body={bad_body}"
        )
    low = combined_sql.lower()
    assert "tmr" in low or "valor_billete" in low or "tarifa" in low
    assert "banda" in low or "att" in low or "normal_max" in low


# ===========================================================================
# F13 — Plane 2 sidecars, sync-odkn & 5 strict validation gates (6 tests)
# ===========================================================================

def test_t1_f13_01_plane2_access_descriptors_valid_and_complete(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    access_dir = kdir / ".odkn" / "access"
    files = list(access_dir.rglob("*.access.json"))
    assert len(files) >= 10, f"Expected >= 10 .access.json sidecars, found {len(files)}"
    covered_ids: set[str] = set()
    for f in files:
        doc = json.loads(assert_utf8_no_bom_lf(f))
        assert doc.get("schema_version") == "0.4"
        cid = doc.get("concept_id")
        assert cid and (kdir / f"{cid}.md").exists(), f"Orphan access sidecar: {f}"
        covered_ids.add(cid)
        resources = doc.get("resources") or []
        assert resources
        for r in resources:
            if r.get("access_kind") == "tabular-descriptor":
                for key in ("distribution_ref", "contract_ref"):
                    if key in r and r[key] is not None:
                        assert not str(r[key]).startswith("/"), (
                            f"Leading slash forbidden in {key} of {f}: {r[key]!r}"
                        )
                mbh = r.get("max_bytes_hint")
                assert isinstance(mbh, int) and mbh >= 1, (
                    f"max_bytes_hint must be int >= 1 in {f}, got {mbh!r}"
                )
    grouped = discover_odkn_concepts(kdir)
    for ctype in ("Dataset", "Classification", "Crosswalk"):
        for c in grouped.get(ctype, []):
            assert c["concept_id"] in covered_ids, (
                f"Missing .access.json sidecar for {ctype} {c['concept_id']}"
            )


def test_t1_f13_02_plane2_policy_hints_valid_and_tlp_consistent(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    policy_dir = kdir / ".odkn" / "policy"
    files = list(policy_dir.rglob("*.policy.json"))
    assert len(files) >= 10, f"Expected >= 10 .policy.json sidecars, found {len(files)}"
    for f in files:
        doc = json.loads(assert_utf8_no_bom_lf(f))
        assert doc.get("schema_version") == "0.3"
        cid = doc.get("concept_id")
        assert cid and (kdir / f"{cid}.md").exists(), f"Orphan policy sidecar: {f}"
        assert doc.get("authoritative") is False, f"authoritative must be false in {f}"
        assert doc.get("access_tier_hint") == "L0", f"access_tier_hint must be L0 in {f}"
        cg = doc.get("client_guardrails") or {}
        assert cg.get("allow_external_llm_context") is True
        assert cg.get("has_personal_data") is False


def test_t1_f13_03_plane2_drift_sidecars_match_actual_csvs(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    drift_dir = kdir / ".odkn" / "drift"
    run_doc = json.loads(assert_utf8_no_bom_lf(drift_dir / "_run.json"))
    assert RFC3339_RE.match(str(run_doc.get("run_at", "")))
    assert re.match(r"^[a-fA-F0-9]{40,64}$", str(run_doc.get("git_main_sha", "")))
    assert int(run_doc.get("concepts_checked", 0)) >= 1
    assert int(run_doc.get("drifted_count", -1)) == 0
    assert int(run_doc.get("error_count", -1)) == 0
    concept_drifts = [p for p in drift_dir.rglob("*.json") if p.name != "_run.json"]
    assert len(concept_drifts) >= 1
    for f in concept_drifts:
        doc = json.loads(assert_utf8_no_bom_lf(f))
        assert doc.get("status") == "ok", f"Drift status not ok in {f}: {doc}"
        assert doc.get("evidence_class") == "observed_attestation"


def test_t1_f13_04_bundle_size_and_file_count_within_odkn_caps(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    files = [p for p in kdir.rglob("*") if p.is_file()]
    total_size = sum(p.stat().st_size for p in files)
    assert len(files) < 2000, f"knowledge/ exceeds 2,000 file cap: {len(files)}"
    assert total_size < 50 * 1024 * 1024, f"knowledge/ exceeds 50 MiB cap: {total_size}"
    for p in files:
        if p.suffix in {".md", ".json", ".yaml", ".yml"}:
            assert p.stat().st_size <= 4 * 1024 * 1024, f"Control-plane file > 4 MiB: {p}"
        if "crosswalks" in p.parts and p.suffix == ".csv":
            assert p.stat().st_size <= 10 * 1024 * 1024
            _, rows = read_csv_strict(p)
            assert len(rows) <= 200_000


def test_t1_f13_05_all_five_strict_validation_gates_pass(
    repo_root: Path, odkn_cmd: list[str], okf_validate_script: Path, tmp_path: Path
) -> None:
    # Gate 1: OKF v0.3 validate.py --strict --json
    g1_proc, g1_json = run_okf_validate(okf_validate_script, repo_root / "knowledge", cwd=repo_root)
    assert g1_proc.returncode == 0, f"Gate 1 OKF validate.py failed:\n{g1_proc.stdout}\n{g1_proc.stderr}"
    if g1_json is not None:
        assert g1_json.get("errors", 0) == 0 and g1_json.get("warnings", 0) == 0, f"Gate 1 issues: {g1_json}"

    # Gate 2: odkn validate --check-crosswalk --strict --json
    g2 = run_odkn(odkn_cmd, "validate", "--check-crosswalk", "--strict", "--json", "knowledge", cwd=repo_root)
    assert g2.returncode == 0 and json.loads(g2.stdout) == [], f"Gate 2 failed:\n{g2.stdout}\n{g2.stderr}"

    # Gate 2b: odkn check-crosswalk --strict --json
    g2b = run_odkn(odkn_cmd, "check-crosswalk", "--strict", "--json", "knowledge", cwd=repo_root)
    assert g2b.returncode == 0 and json.loads(g2b.stdout) == [], f"Gate 2b failed:\n{g2b.stdout}\n{g2b.stderr}"

    # Gate 3: odkn schema-index --check
    g3 = run_odkn(odkn_cmd, "schema-index", "--check", "knowledge", cwd=repo_root)
    assert g3.returncode == 0, f"Gate 3 schema-index --check failed:\n{g3.stdout}\n{g3.stderr}"

    # Gate 5: odkn pack + odkn verify --all --min-trust discovery --json
    archive = tmp_path / "pasajes-y-vuelos-knowledge.tar.gz"
    g5_pack = run_odkn(odkn_cmd, "pack", "knowledge", "-o", str(archive), cwd=repo_root)
    assert g5_pack.returncode == 0 and archive.exists(), f"Gate 5 pack failed:\n{g5_pack.stderr}"
    with tarfile.open(archive, "r:gz") as tf:
        names = tf.getnames()
        assert not any("/.git/" in n or n == ".git" or n.startswith(".git/") for n in names)
        assert any(".odkn/" in n for n in names)
    g5_verify = run_odkn(
        odkn_cmd, "verify", "--all", "--min-trust", "discovery", "--json", str(archive), cwd=repo_root
    )
    assert g5_verify.returncode == 0, f"Gate 5 verify failed:\n{g5_verify.stdout}\n{g5_verify.stderr}"
    v_json = json.loads(g5_verify.stdout)
    plans = v_json if isinstance(v_json, list) else v_json.get("concepts", v_json.get("results", [v_json]))
    assert plans and all(p.get("ok") is True for p in plans if isinstance(p, dict) and "ok" in p)


def test_t1_f13_06_sync_odkn_cli_idempotent_on_isolated_copy(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tmp_data = tmp_path / "data"
    shutil.copytree(repo_root / "data", tmp_data)
    tmp_k = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    proc = run_cli(
        "sync-odkn",
        "--data-dir", str(tmp_data),
        "--knowledge-dir", str(tmp_k),
        "--no-profile",
        repo_root=repo_root,
    )
    assert proc.returncode == 0, f"sync-odkn failed: {proc.stderr}\n{proc.stdout}"
    val = run_odkn(odkn_cmd, "validate", "--check-crosswalk", "--strict", "--json", str(tmp_k), cwd=repo_root)
    assert val.returncode == 0 and json.loads(val.stdout) == [], f"Post-sync validation failed: {val.stdout}"


# ===========================================================================
# F14 — Read-only explorer data sync (explorer.py / sync-dashboard) (6 tests)
# ===========================================================================

def test_t1_f14_01_sync_dashboard_creates_all_jsons_and_clean_csvs(repo_root: Path, tmp_path: Path) -> None:
    out = tmp_path / "public_data"
    proc = run_cli(
        "sync-dashboard",
        "--data-dir", str(repo_root / "data"),
        "--knowledge-dir", str(repo_root / "knowledge"),
        "--output-dir", str(out),
        repo_root=repo_root,
    )
    assert proc.returncode == 0, f"sync-dashboard failed: {proc.stderr}\n{proc.stdout}"
    for fname in PUBLIC_JSON_FILES + PUBLIC_CSV_FILES:
        p = out / fname
        assert p.exists() and p.stat().st_size > 0, f"Missing expected sync-dashboard output: {fname}"


def test_t1_f14_02_sync_dashboard_strict_source_immutability(repo_root: Path, tmp_path: Path) -> None:
    data_before = snapshot_tree_hashes(repo_root / "data")
    know_before = snapshot_tree_hashes(repo_root / "knowledge")
    proc = run_cli(
        "sync-dashboard",
        "--data-dir", str(repo_root / "data"),
        "--knowledge-dir", str(repo_root / "knowledge"),
        "--output-dir", str(tmp_path / "pub"),
        repo_root=repo_root,
    )
    assert proc.returncode == 0, f"sync-dashboard failed: {proc.stderr}"
    assert snapshot_tree_hashes(repo_root / "data") == data_before, "sync-dashboard mutated data/!"
    assert snapshot_tree_hashes(repo_root / "knowledge") == know_before, "sync-dashboard mutated knowledge/!"


def test_t1_f14_03_synced_json_observed_metrics_fidelity(repo_root: Path, tmp_path: Path) -> None:
    out = tmp_path / "pub"
    proc = run_cli(
        "sync-dashboard",
        "--data-dir", str(repo_root / "data"),
        "--knowledge-dir", str(repo_root / "knowledge"),
        "--output-dir", str(out),
        repo_root=repo_root,
    )
    assert proc.returncode == 0
    resumen = json.loads(assert_utf8_no_bom_lf(out / "resumen.json"))
    territorio = json.loads(assert_utf8_no_bom_lf(out / "territorio.json"))
    tarifas = json.loads(assert_utf8_no_bom_lf(out / "tarifas.json"))
    vuelos = json.loads(assert_utf8_no_bom_lf(out / "vuelos.json"))
    search = json.loads(assert_utf8_no_bom_lf(out / "search_index.json"))

    assert isinstance(resumen, dict) and resumen
    assert isinstance(tarifas, dict) and tarifas
    assert isinstance(vuelos, dict) and vuelos
    assert isinstance(search, (list, dict)) and len(search) > 0

    # Territorio must carry all 9 INE-DPA string codes "01".."09"
    depts = territorio.get("departamentos") or territorio.get("departments") or []
    codes = {str(d.get("codigo_ine", d.get("codigo", ""))) for d in depts}
    assert codes == INE_DPA_CODES, f"Expected all 9 INE-DPA codes in territorio.json, got {codes}"


def test_t1_f14_04_clean_thematic_csv_spanish_headers_no_audit_cols(repo_root: Path, tmp_path: Path) -> None:
    out = tmp_path / "pub"
    proc = run_cli(
        "sync-dashboard",
        "--data-dir", str(repo_root / "data"),
        "--knowledge-dir", str(repo_root / "knowledge"),
        "--output-dir", str(out),
        repo_root=repo_root,
    )
    assert proc.returncode == 0
    for fname in PUBLIC_CSV_FILES:
        headers, rows = read_csv_strict(out / fname)
        assert len(rows) > 0, f"Public CSV {fname} is empty"
        for h in headers:
            assert h.lower() not in INTERNAL_AUDIT_COLS, f"Internal audit column {h!r} leaked in {fname}"
            assert not SNAKE_CASE_RE.search(h), (
                f"snake_case header {h!r} leaked in public CSV {fname}"
            )


def test_t1_f14_05_technical_classifications_and_crosswalks_excluded(repo_root: Path, tmp_path: Path) -> None:
    out = tmp_path / "pub"
    proc = run_cli(
        "sync-dashboard",
        "--data-dir", str(repo_root / "data"),
        "--knowledge-dir", str(repo_root / "knowledge"),
        "--output-dir", str(out),
        repo_root=repo_root,
    )
    assert proc.returncode == 0
    emitted = {p.name.lower() for p in out.rglob("*") if p.is_file()}
    forbidden_patterns = ("crosswalk", "xkos", "departamentos_ine_dpa", "datapackage", ".odkn", "schema.json")
    for name in emitted:
        assert not any(pat in name for pat in forbidden_patterns), (
            f"Technical ODKN artifact leaked into dashboard/public/data/: {name}"
        )


def test_t1_f14_06_zero_heuristic_proxy_leakage_in_synced_jsons(repo_root: Path, tmp_path: Path) -> None:
    out = tmp_path / "pub"
    proc = run_cli(
        "sync-dashboard",
        "--data-dir", str(repo_root / "data"),
        "--knowledge-dir", str(repo_root / "knowledge"),
        "--output-dir", str(out),
        repo_root=repo_root,
    )
    assert proc.returncode == 0
    for fname in PUBLIC_JSON_FILES:
        txt = assert_utf8_no_bom_lf(out / fname)
        hits = HEURISTIC_PROXY_RE.findall(txt)
        assert not hits, f"Heuristic proxy leaked into {fname}: {hits}"


# ===========================================================================
# F15 — Legacy Quarto/docs/ removal & Astro 5 scaffold (6 tests)
# ===========================================================================

def test_t1_f15_01_legacy_quarto_and_docs_completely_removed(repo_root: Path) -> None:
    for legacy in ("docs", "_quarto.yml", "index.qmd", "dashboard.qmd"):
        assert not (repo_root / legacy).exists(), f"Legacy file/directory must be deleted: {legacy}"


def test_t1_f15_02_astro5_scaffold_and_lockfile_valid(repo_root: Path) -> None:
    dash = repo_root / "dashboard"
    assert (dash / "astro.config.mjs").exists()
    assert (dash / "package-lock.json").exists()
    assert (dash / "tsconfig.json").exists()
    assert (dash / "public" / ".nojekyll").exists()
    pkg = json.loads(assert_utf8_no_bom_lf(dash / "package.json"))
    assert pkg.get("type") == "module"
    deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
    for req_dep in (
        "astro", "@observablehq/plot", "d3-geo", "d3-scale",
        "@fontsource/source-serif-4", "@fontsource/inter", "playwright",
    ):
        assert req_dep in deps, f"Missing dependency {req_dep!r} in dashboard/package.json"
    assert str(deps["astro"]).lstrip("^~").startswith("5."), f"Expected Astro 5.x, got {deps['astro']}"
    for script_name in ("build", "verify"):
        assert script_name in pkg.get("scripts", {}), f"Missing npm script {script_name!r}"


def test_t1_f15_03_gitignore_covers_generated_explorer_artifacts(repo_root: Path) -> None:
    for ignored in (
        "dashboard/public/data/resumen.json",
        "dashboard/dist/index.html",
        "dashboard/node_modules/astro",
        "dashboard/.astro/types.d.ts",
    ):
        assert run_cmd(["git", "check-ignore", "-q", ignored], cwd=repo_root).returncode == 0
    for tracked in (
        "dashboard/package-lock.json",
        "dashboard/src/data/geo/bolivia_departments.json",
    ):
        assert run_cmd(["git", "check-ignore", "-q", tracked], cwd=repo_root).returncode == 1


def test_t1_f15_04_static_build_at_root_base_path(
    repo_root: Path, synced_dashboard_data: Path, tmp_path: Path
) -> None:
    assert synced_dashboard_data.exists()
    out_dir = tmp_path / "dist_root"
    proc = build_astro_into(repo_root / "dashboard", out_dir, base_path="/")
    assert proc.returncode == 0, f"Root Astro build failed:\n{proc.stderr}\n{proc.stdout}"
    assert (out_dir / ".nojekyll").exists()
    assets = list((out_dir / "_assets").glob("*")) if (out_dir / "_assets").exists() else []
    exts = {p.suffix.lower() for p in assets}
    assert {".css", ".js", ".woff2"}.issubset(exts), f"Expected .css/.js/.woff2 in _assets, got {exts}"
    for route in PUBLIC_ROUTES:
        rel = "index.html" if route == "/" else f"{route.strip('/')}/index.html"
        assert (out_dir / rel).exists(), f"Missing built HTML for route {route}: {rel}"


def test_t1_f15_05_static_build_at_subpath_serves_http_200(
    served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    for route in PUBLIC_ROUTES:
        url = base_url + route.lstrip("/")
        with urlopen(url, timeout=15) as resp:
            assert resp.status == 200, f"Expected HTTP 200 on {url}, got {resp.status}"
            html = resp.read().decode("utf-8")
            assert "/pasajes-y-vuelos/" in html, f"Subpath prefix missing in HTML for {url}"


def test_t1_f15_06_inline_data_uri_favicon_and_self_hosted_woff2(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    const woff2Urls = [];
    const favicon404s = [];
    page.on("response", (res) => {
      if (res.url().endsWith(".woff2") && res.status() === 200) woff2Urls.push(res.url());
      if (res.url().includes("favicon") && res.status() >= 400) favicon404s.push(res.url());
    });
    await page.goto(targetUrl, { waitUntil: "networkidle" });
    await page.evaluate(() => document.fonts.ready);
    const faviconHref = await page.evaluate(() => {
      const link = document.querySelector('link[rel*="icon"]');
      return link ? link.getAttribute("href") : null;
    });
    let faviconLocalStatus = null;
    if (faviconHref && !faviconHref.startsWith("data:")) {
      const resolvedFav = new URL(faviconHref, page.url()).href;
      if (resolvedFav.startsWith("http://127.0.0.1:")) {
        const favRes = await page.request.get(resolvedFav);
        faviconLocalStatus = { url: resolvedFav, status: favRes.status(), bytes: (await favRes.body()).length };
      } else {
        faviconLocalStatus = { url: resolvedFav, status: -1, bytes: 0 };
      }
    }
    const loadedFamilies = await page.evaluate(() =>
      Array.from(document.fonts).filter(f => f.status === "loaded").map(f => f.family)
    );
    await context.close();
    return { faviconHref, faviconLocalStatus, woff2Urls, favicon404s, loadedFamilies };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["favicon404s"] == [], f"Favicon 404 detected: {res['favicon404s']}"
    href = res["faviconHref"]
    assert href, "Missing <link rel='icon'> favicon"
    if href.startswith("data:"):
        assert href.startswith("data:image/"), f"Expected data:image/* favicon, got {href!r}"
    else:
        loc = res["faviconLocalStatus"]
        assert loc and loc["url"].startswith("http://127.0.0.1:") and loc["status"] == 200 and loc["bytes"] > 0, (
            f"Expected local self-hosted HTTP 200 favicon, got href={href!r}, check={loc}"
        )
    assert len(res["woff2Urls"]) >= 1, "No self-hosted .woff2 fonts loaded"
    assert all(u.startswith("http://127.0.0.1:") for u in res["woff2Urls"])


# ===========================================================================
# F16 — portales.mp.gob.bo design system & «Movilidad» brand (6 tests)
# ===========================================================================

def test_t1_f16_01_exact_root_design_tokens(
    repo_root: Path, built_dashboard_subpath: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl, { waitUntil: "networkidle" });
    const info = await page.evaluate(() => {
      const rootCs = getComputedStyle(document.documentElement);
      const bodyBg = getComputedStyle(document.body).backgroundColor;
      const borderStrong = rootCs.getPropertyValue("--border-strong").trim().toLowerCase();
      const surfaceWhite = Array.from(
        document.querySelectorAll("header, main .card, main section, main article, main table, main [class*='card'], main [class*='kpi'], main [class*='panel']")
      ).some(el => getComputedStyle(el).backgroundColor === "rgb(255, 255, 255)");
      const has4pxRadius = Array.from(
        document.querySelectorAll(".card, button, input, select, main [class*='card'], main [class*='kpi']")
      ).some(el => getComputedStyle(el).borderTopLeftRadius === "4px");
      const customPropVals = [];
      for (const sheet of Array.from(document.styleSheets)) {
        try {
          for (const rule of Array.from(sheet.cssRules || [])) {
            if (rule.style) {
              for (const prop of Array.from(rule.style)) {
                if (prop.startsWith("--")) {
                  customPropVals.push(rootCs.getPropertyValue(prop).trim().toLowerCase());
                }
              }
            }
          }
        } catch (_) {}
      }
      return { borderStrong, bodyBg, surfaceWhite, has4pxRadius, customPropVals };
    });
    await context.close();
    return info;
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["borderStrong"] in {"#cbc8bf", "rgb(203, 200, 191)"}, (
        f"Mandated --border-strong must equal #cbc8bf, got {res['borderStrong']!r}"
    )
    assert res["bodyBg"] == "rgb(250, 250, 248)", (
        f"Expected warm paper body background #fafaf8 (rgb(250, 250, 248)), got {res['bodyBg']!r}"
    )
    assert res["surfaceWhite"] is True, "Expected flat #ffffff (rgb(255, 255, 255)) card/surface background"

    css_blob = "\n".join(
        p.read_text(encoding="utf-8", errors="ignore")
        for p in built_dashboard_subpath.rglob("*.css")
    ).lower()
    combined_css = css_blob + "\n" + "\n".join(res["customPropVals"])
    for hex_col, (r, g, b) in MANDATED_PALETTE_HEX.items():
        rgb_pat = rf"rgb\(\s*{r}\s*,\s*{g}\s*,\s*{b}\s*\)"
        hex_pats = [re.escape(hex_col)]
        if hex_col == "#ffffff":
            hex_pats.append(r"#fff(?![0-9a-f])")
        found = any(re.search(p, combined_css) for p in hex_pats) or bool(re.search(rgb_pat, combined_css))
        assert found, f"Mandated palette color {hex_col} (rgb({r}, {g}, {b})) missing from built CSS / :root tokens"
    assert res["has4pxRadius"] or bool(re.search(r"border-radius\s*:\s*4px\b|:\s*4px\b", css_blob)), (
        "Expected 4px editorial border-radius in rendered controls or CSS"
    )


def test_t1_f16_02_zero_drop_shadows_globally(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = f"""
    const context = await browser.newContext({{ viewport: {{ width: 1440, height: 900 }} }});
    const page = await context.newPage();
    const routes = {json.dumps(PUBLIC_ROUTES)};
    const violations = [];
    for (const r of routes) {{
      await page.goto(targetUrl + r.replace(/^\\//, ""), {{ waitUntil: "networkidle" }});
      const bad = await page.evaluate(() => {{
        const sels = "header, .card, .kpi-strip, button, table, dialog, footer, main section, article";
        return Array.from(document.querySelectorAll(sels))
          .map(el => ({{ tag: el.tagName, cls: el.className, shadow: getComputedStyle(el).boxShadow }}))
          .filter(x => x.shadow && x.shadow !== "none");
      }});
      if (bad.length) violations.push({{ route: r, bad }});
    }}
    await context.close();
    return {{ violations }};
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["violations"] == [], f"Drop shadows detected (must be none): {res['violations']}"


def test_t1_f16_03_editorial_typography_and_tabular_nums(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl, { waitUntil: "networkidle" });
    const info = await page.evaluate(() => {
      const rootCs = getComputedStyle(document.documentElement);
      const bodyCs = getComputedStyle(document.body);
      const h1 = document.querySelector("main h1");
      const h1Cs = h1 ? getComputedStyle(h1) : null;
      return {
        rootTabular: rootCs.fontVariantNumeric,
        bodyTabular: bodyCs.fontVariantNumeric,
        bodyFont: bodyCs.fontFamily,
        h1Font: h1Cs ? h1Cs.fontFamily : "",
      };
    });
    await context.close();
    return info;
    """
    info = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert "tabular-nums" in (info["rootTabular"] + " " + info["bodyTabular"])
    assert "source serif" in info["h1Font"].lower(), f"Expected Source Serif 4 on h1, got {info['h1Font']}"
    assert "inter" in info["bodyFont"].lower(), f"Expected Inter on body, got {info['bodyFont']}"


def test_t1_f16_04_neutral_brand_movilidad_and_zero_mefp_affiliation(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = f"""
    const context = await browser.newContext({{ viewport: {{ width: 1440, height: 900 }} }});
    const page = await context.newPage();
    const routes = {json.dumps(PUBLIC_ROUTES)};
    const out = [];
    for (const r of routes) {{
      await page.goto(targetUrl + r.replace(/^\\//, ""), {{ waitUntil: "networkidle" }});
      out.push(await page.evaluate(() => ({{
        title: document.title,
        brand: (
          (
            document.querySelector("header .brand, header a[class*='brand'], header [class*='brand']") ||
            document.querySelector("header a:not(nav a)") ||
            document.querySelector("header a")
          )?.textContent || ""
        ).trim(),
        text: document.body.innerText,
      }})));
    }}
    await context.close();
    return {{ pages: out }};
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    for pg in res["pages"]:
        assert pg["brand"] == "Movilidad", f"Expected single-word brand 'Movilidad', got {pg['brand']!r}"
        assert "Movilidad" in pg["title"], f"Expected 'Movilidad' in <title>, got {pg['title']!r}"
        low = pg["text"].lower()
        assert "mefp" not in low and "ministerio de econom" not in low and "datalake" not in low


def test_t1_f16_05_one_line_official_source_attribution_footer(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl, { waitUntil: "networkidle" });
    const info = await page.evaluate(() => {
      const f = document.querySelector("footer");
      if (!f) return null;
      const links = Array.from(f.querySelectorAll("a")).map(a => a.href);
      return { text: f.innerText, height: f.getBoundingClientRect().height, links };
    });
    await context.close();
    return { footer: info };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    footer = res["footer"]
    assert footer is not None, "Missing <footer>"
    for src in ("NAABOL", "ATT", "DGAC", "TodoPasaje"):
        assert src in footer["text"], f"Official source {src!r} missing from footer: {footer['text']}"
    assert any("github.com" in lnk for lnk in footer["links"]), f"Open repo link missing from footer: {footer['links']}"
    assert footer["height"] <= 140, f"Footer too tall for compact 1-line editorial style: {footer['height']}px"


def test_t1_f16_06_hairline_borders_and_4px_radius_consistency(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl, { waitUntil: "networkidle" });
    const bad = await page.evaluate(() => {
      const els = document.querySelectorAll(".card, button, input, select");
      const issues = [];
      for (const el of els) {
        const cs = getComputedStyle(el);
        const r = parseFloat(cs.borderTopLeftRadius) || 0;
        if (r > 8) issues.push({ tag: el.tagName, cls: el.className, radius: cs.borderTopLeftRadius });
      }
      return issues;
    });
    await context.close();
    return { bad };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["bad"] == [], f"Oversized border-radius breaking 4px hairline aesthetic: {res['bad']}"


# ===========================================================================
# F17 — 5 single-word Spanish pages, zero jargon & observed metrics (6 tests)
# ===========================================================================

def test_t1_f17_01_exact_five_nav_routes_order_and_aria_current(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = f"""
    const context = await browser.newContext({{ viewport: {{ width: 1440, height: 900 }} }});
    const page = await context.newPage();
    const routes = {json.dumps(PUBLIC_ROUTES)};
    const out = [];
    for (const r of routes) {{
      const resp = await page.goto(targetUrl + r.replace(/^\\//, ""), {{ waitUntil: "networkidle" }});
      out.push(await page.evaluate((status) => ({{
        status,
        labels: Array.from(document.querySelectorAll("header nav a")).map(a => a.textContent.trim()),
        current: Array.from(document.querySelectorAll('header nav a[aria-current="page"]')).map(a => a.textContent.trim()),
      }}), resp.status()));
    }}
    await context.close();
    return {{ pages: out }};
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    for expected_label, pg in zip(NAV_LABELS, res["pages"]):
        assert pg["status"] == 200
        assert pg["labels"] == NAV_LABELS, f"Nav labels mismatch: {pg['labels']} != {NAV_LABELS}"
        assert pg["current"] == [expected_label], f"Expected aria-current=['{expected_label}'], got {pg['current']}"


def test_t1_f17_02_strict_single_word_rule_across_headings_and_tabs(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = f"""
    const context = await browser.newContext({{ viewport: {{ width: 1440, height: 900 }} }});
    const page = await context.newPage();
    const routes = {json.dumps(PUBLIC_ROUTES)};
    const out = [];
    for (const r of routes) {{
      await page.goto(targetUrl + r.replace(/^\\//, ""), {{ waitUntil: "networkidle" }});
      const data = await page.evaluate(() => {{
        const sels = 'header nav a, h1, h2, h3, [role="tab"], .tab-btn';
        const items = Array.from(document.querySelectorAll(sels))
          .filter(el => el.offsetParent !== null || el.tagName === "H1")
          .map(el => ({{ tag: el.tagName, text: (el.textContent || "").trim() }}));
        const mainH1s = document.querySelectorAll("main h1").length;
        return {{ items, mainH1s }};
      }});
      out.push({{ route: r, ...data }});
    }}
    await context.close();
    return {{ pages: out }};
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    for pg in res["pages"]:
        assert pg["mainH1s"] == 1, f"Route {pg['route']} must have exactly 1 main h1, got {pg['mainH1s']}"
        for item in pg["items"]:
            assert is_single_word(item["text"]), (
                f"Single-word violation on {pg['route']} <{item['tag']}>: {item['text']!r}"
            )


def test_t1_f17_03_zero_banned_jargon_and_zero_snake_case_all_routes(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = f"""
    const context = await browser.newContext({{ viewport: {{ width: 1440, height: 900 }} }});
    const page = await context.newPage();
    const routes = {json.dumps(PUBLIC_ROUTES)};
    const texts = {{}};
    for (const r of routes) {{
      await page.goto(targetUrl + r.replace(/^\\//, ""), {{ waitUntil: "networkidle" }});
      texts[r] = await page.evaluate(() => document.body.innerText);
    }}
    await context.close();
    return {{ texts }};
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    for route, text in res["texts"].items():
        assert len(text.strip()) > 100, f"Route {route} rendered unexpectedly little text"
        hits = find_forbidden_jargon(text)
        assert hits == [], f"Forbidden technical jargon/snake_case on {route}: {hits}"


def test_t1_f17_04_observed_metrics_rendered_zero_heuristic_proxies(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = r"""
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    const checks = {};
    for (const r of ["/", "/tarifas/", "/vuelos/"]) {
      await page.goto(targetUrl + r.replace(/^\//, ""), { waitUntil: "networkidle" });
      checks[r] = await page.evaluate(() => ({
        text: document.body.innerText,
        hasTable: document.querySelectorAll("table tbody tr").length,
        hasNumbers: /\d/.test(document.body.innerText),
      }));
    }
    await context.close();
    return checks;
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    for r, info in res.items():
        assert info["hasNumbers"], f"Route {r} rendered no observed numbers"
        assert not HEURISTIC_PROXY_RE.findall(info["text"]), f"Heuristic proxy leaked on {r}"
    assert res["/tarifas/"]["hasTable"] >= 1
    assert res["/vuelos/"]["hasTable"] >= 1


def test_t1_f17_05_datos_clean_thematic_catalog_and_csv_downloads(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl + "datos/", { waitUntil: "networkidle" });
    const info = await page.evaluate(() => ({
      tabs: Array.from(document.querySelectorAll('[role="tab"], .tab-btn')).map(el => el.textContent.trim()),
      ths: Array.from(document.querySelectorAll("table th")).map(el => el.textContent.trim()),
      csvLinks: Array.from(document.querySelectorAll('a[href$=".csv"], a[download]')).map(a => a.href),
    }));
    const downloads = [];
    for (const url of info.csvLinks) {
      const r = await page.request.get(url);
      downloads.push({ url, status: r.status(), contentType: r.headers()["content-type"] || "", bytes: (await r.body()).length });
    }
    await context.close();
    return { ...info, downloads };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert len(res["tabs"]) >= 2, f"Expected thematic dataset tabs on /datos/, got {res['tabs']}"
    for th in res["ths"]:
        assert find_forbidden_jargon(th) == [], f"Technical column header in /datos/: {th!r}"
    assert len(res["downloads"]) >= 1, "Expected >= 1 CSV download link on /datos/"
    for dl in res["downloads"]:
        assert dl["status"] == 200 and dl["bytes"] > 0, f"Broken CSV download: {dl}"


def test_t1_f17_06_no_technical_non_domain_pages_generated(
    built_dashboard_subpath: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    for forbidden_route in ("conocimiento", "odkn", "esquema", "crosswalks"):
        assert not (built_dashboard_subpath / forbidden_route).exists()
        url = f"{base_url}{forbidden_route}/"
        try:
            with urlopen(url, timeout=10) as resp:
                status = resp.status
        except HTTPError as exc:
            status = exc.code
        assert status == 404, f"Expected 404 for non-domain route {url}, got {status}"


# ===========================================================================
# F18 — Offline-first Bolivia SVG map + arcs & Observable Plot charts (6 tests)
# ===========================================================================

def test_t1_f18_01_local_bolivia_geojson_nine_departments_integrity(repo_root: Path) -> None:
    geo_path = repo_root / "dashboard" / "src" / "data" / "geo" / "bolivia_departments.json"
    geo = json.loads(assert_utf8_no_bom_lf(geo_path))
    assert geo.get("type") == "FeatureCollection"
    feats = geo.get("features") or []
    assert len(feats) == 9, f"Expected exactly 9 Bolivian department features, got {len(feats)}"
    west, south, east, north = BOLIVIA_BBOX
    for feat in feats:
        geom = feat.get("geometry") or {}
        assert geom.get("type") in {"Polygon", "MultiPolygon"}
        coords_raw = json.dumps(geom.get("coordinates", []))
        nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", coords_raw)]
        assert len(nums) >= 6
        lons = nums[0::2]
        lats = nums[1::2]
        assert min(lons) >= west - 1.0 and max(lons) <= east + 1.0
        assert min(lats) >= south - 1.0 and max(lats) <= north + 1.0


def test_t1_f18_02_choropleth_renders_nine_non_inverted_departments(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl + "territorio/", { waitUntil: "networkidle" });
    const info = await page.evaluate(() => {
      const deptSels = [
        "svg .map-dept",
        "svg path[data-dept]",
        "svg path[data-code]",
        "svg path[data-ine]",
        "svg path[data-codigo]",
        "svg path[data-departamento]",
        'svg path[class*="dept"]',
        'svg [aria-label="geo"] path',
        "svg g[data-departamento] path",
      ];
      let depts = [];
      for (const sel of deptSels) {
        const found = Array.from(document.querySelectorAll(sel));
        if (found.length > 0) { depts = found; break; }
      }
      const svg = depts[0]?.closest("svg");
      const svgBox = svg ? svg.getBoundingClientRect() : null;
      const boxes = depts.map(el => {
        const b = el.getBoundingClientRect();
        return { w: b.width, h: b.height, d: (el.getAttribute("d") || "").slice(0, 40) };
      });
      return { count: depts.length, svgBox, boxes };
    });
    await context.close();
    return info;
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["count"] == 9, f"Expected 9 rendered department paths on /territorio/, got {res['count']}"
    assert res["svgBox"] and res["svgBox"]["width"] > 100
    svg_area = res["svgBox"]["width"] * res["svgBox"]["height"]
    for b in res["boxes"]:
        assert b["w"] > 5 and b["h"] > 5, f"Degenerate department path bbox: {b}"
        assert (b["w"] * b["h"]) < svg_area * 0.90, (
            f"Department polygon covers >90% of SVG (likely inverted winding order): {b}"
        )


def test_t1_f18_03_connectivity_arcs_solid_air_vs_dashed_bus(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl + "territorio/", { waitUntil: "networkidle" });
    const info = await page.evaluate(() => {
      const arcSels = [
        "svg .map-arc",
        "svg path[data-mode]",
        "svg path[data-modo]",
        'svg path[class*="arc"]',
        'svg [aria-label="link"] path',
        'svg [aria-label="line"] path',
        "svg line[data-mode]",
        "svg line[data-modo]",
      ];
      let arcs = [];
      for (const sel of arcSels) {
        const found = Array.from(document.querySelectorAll(sel));
        if (found.length > 0) { arcs = found; break; }
      }
      return arcs.map(el => {
        const cs = getComputedStyle(el);
        return {
          mode: el.dataset.mode || el.dataset.modo || el.className.baseVal || "",
          dash: el.getAttribute("stroke-dasharray") || cs.strokeDasharray || "none",
          stroke: el.getAttribute("stroke") || cs.stroke || "",
        };
      });
    });
    await context.close();
    return { arcs: info };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    arcs = res["arcs"]
    assert len(arcs) >= 2, f"Expected connectivity arcs on /territorio/, got {len(arcs)}"
    solid = [a for a in arcs if a["dash"] in ("none", "", "0px")]
    dashed = [a for a in arcs if a["dash"] not in ("none", "", "0px")]
    assert solid and dashed, (
        f"WCAG 1.4.1 requires both solid (air) and dashed (bus) arcs; got solid={len(solid)}, dashed={len(dashed)}"
    )


def test_t1_f18_04_interactive_todos_aereo_terrestre_map_filter(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    const errors = [];
    page.on("pageerror", e => errors.push(String(e)));
    await page.goto(targetUrl + "territorio/", { waitUntil: "networkidle" });
    const countVisibleArcs = () => page.evaluate(() => {
      const arcSels = [
        "svg .map-arc",
        "svg path[data-mode]",
        "svg path[data-modo]",
        'svg path[class*="arc"]',
        'svg [aria-label="link"] path',
        'svg [aria-label="line"] path',
        "svg line[data-mode]",
        "svg line[data-modo]",
      ];
      let arcs = [];
      for (const sel of arcSels) {
        const found = Array.from(document.querySelectorAll(sel));
        if (found.length > 0) { arcs = found; break; }
      }
      return arcs.filter(el => {
        const cs = getComputedStyle(el);
        return cs.display !== "none" && cs.visibility !== "hidden" && parseFloat(cs.opacity || "1") > 0;
      }).length;
    });
    const allCount = await countVisibleArcs();
    await page.getByRole("tab", { name: /^Aéreo$/i }).or(page.getByRole("button", { name: /^Aéreo$/i })).first().click();
    const airCount = await countVisibleArcs();
    await page.getByRole("tab", { name: /^Terrestre$/i }).or(page.getByRole("button", { name: /^Terrestre$/i })).first().click();
    const busCount = await countVisibleArcs();
    await page.getByRole("tab", { name: /^Todos$/i }).or(page.getByRole("button", { name: /^Todos$/i })).first().click();
    const restoredCount = await countVisibleArcs();
    await context.close();
    return { allCount, airCount, busCount, restoredCount, errors };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["errors"] == [], f"Page errors during map mode switch: {res['errors']}"
    assert res["allCount"] > 0 and res["airCount"] > 0 and res["busCount"] > 0
    assert res["airCount"] < res["allCount"] and res["busCount"] < res["allCount"]
    assert res["restoredCount"] == res["allCount"]


def test_t1_f18_05_observable_plot_charts_zero_warnings(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = r"""
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    const out = {};
    for (const r of ["/", "/tarifas/", "/vuelos/"]) {
      await page.goto(targetUrl + r.replace(/^\//, ""), { waitUntil: "networkidle" });
      out[r] = await page.evaluate(() => {
        const svgs = Array.from(document.querySelectorAll("main svg"));
        const warnings = svgs.filter(s =>
          (s.getAttribute("aria-label") || "").toLowerCase() === "warning" ||
          Array.from(s.querySelectorAll("title")).some(t => /^warning/i.test(t.textContent.trim()))
        ).length;
        const sized = svgs.filter(s => {
          const b = s.getBoundingClientRect();
          return b.width > 80 && b.height > 40;
        }).length;
        return { total: svgs.length, sized, warnings };
      });
    }
    await context.close();
    return out;
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    for r, info in res.items():
        assert info["sized"] >= 1, f"Expected >= 1 rendered Observable Plot SVG on {r}, got {info}"
        assert info["warnings"] == 0, f"Observable Plot warnings detected on {r}: {info}"


def test_t1_f18_06_strict_zero_external_network_requests(
    repo_root: Path, built_dashboard_subpath: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = f"""
    const context = await browser.newContext({{ viewport: {{ width: 1440, height: 900 }} }});
    const page = await context.newPage();
    const external = [];
    page.on("request", (req) => {{
      const u = req.url();
      if (!u.startsWith("http://127.0.0.1:") && !u.startsWith("data:") && !u.startsWith("blob:")) {{
        external.push(u);
      }}
    }});
    for (const r of {json.dumps(PUBLIC_ROUTES)}) {{
      await page.goto(targetUrl + r.replace(/^\\//, ""), {{ waitUntil: "networkidle" }});
    }}
    await context.close();
    return {{ external }};
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["external"] == [], f"External network requests detected: {res['external']}"
    banned_cdns = ("fonts.googleapis.com", "fonts.gstatic.com", "unpkg.com", "cdn.jsdelivr.net", "tile.openstreetmap.org")
    for f in built_dashboard_subpath.rglob("*"):
        if f.is_file() and f.suffix in {".html", ".css", ".js", ".mjs"}:
            txt = f.read_text(encoding="utf-8", errors="ignore").lower()
            for cdn in banned_cdns:
                assert cdn not in txt, f"Banned CDN reference {cdn!r} found in {f}"


# ===========================================================================
# F19 — modern-web-guidance UI & Playwright E2E (verify.mjs) (6 tests)
# ===========================================================================

def test_t1_f19_01_native_global_buscar_dialog_open_search_close(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl, { waitUntil: "networkidle" });
    await page.getByRole("button", { name: /Buscar/i })
      .or(page.locator("#open-search-btn"))
      .or(page.locator("header button"))
      .first().click();
    const openState = await page.evaluate(() => {
      const d = document.querySelector("dialog[open]");
      if (!d) return null;
      return {
        open: d.open,
        closedBy: d.getAttribute("closedby"),
        role: d.getAttribute("role"),
        ariaModal: d.getAttribute("aria-modal"),
      };
    });
    const input = page.locator("dialog[open] input[type='search'], dialog[open] input").first();
    await input.fill("Santa Cruz");
    await page.waitForTimeout(200);
    const resultCount = await page.locator("dialog[open] a, dialog[open] li").count();
    await page.keyboard.press("Escape");
    const closedAfterEsc = await page.evaluate(() => !document.querySelector("dialog[open]"));
    await context.close();
    return { openState, resultCount, closedAfterEsc };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["openState"] is not None and res["openState"]["open"] is True
    assert res["openState"]["closedBy"] == "any"
    assert res["openState"]["role"] is None, "Native <dialog> must not have redundant role='dialog'"
    assert res["openState"]["ariaModal"] is None, "Native <dialog> must not have redundant aria-modal='true'"
    assert res["resultCount"] >= 1, "Search for 'Santa Cruz' returned 0 results"
    assert res["closedAfterEsc"] is True


def test_t1_f19_02_dialog_scroll_containment_no_root_scroll_lock(
    repo_root: Path, built_dashboard_subpath: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl, { waitUntil: "networkidle" });
    await page.getByRole("button", { name: /Buscar/i })
      .or(page.locator("#open-search-btn"))
      .or(page.locator("header button"))
      .first().click();
    const state = await page.evaluate(() => ({
      htmlOverflow: getComputedStyle(document.documentElement).overflow,
      bodyOverflow: getComputedStyle(document.body).overflow,
      bodyPosition: getComputedStyle(document.body).position,
    }));
    await context.close();
    return state;
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["htmlOverflow"] != "hidden" and res["bodyOverflow"] != "hidden"
    assert res["bodyPosition"] != "fixed"
    css_blob = "\n".join(
        p.read_text(encoding="utf-8", errors="ignore")
        for p in built_dashboard_subpath.rglob("*.css")
    )
    assert "overscroll-behavior" in css_blob and "::backdrop" in css_blob


def test_t1_f19_03_accessible_responsive_sortable_table_mechanics(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl + "tarifas/", { waitUntil: "networkidle" });
    const meta = await page.evaluate(() => {
      const wrap =
        document.querySelector('[role="region"][tabindex="0"]:has(table)') ||
        Array.from(document.querySelectorAll('[tabindex="0"]')).find(el => el.querySelector("table") !== null) ||
        document.querySelector(".table-wrapper");
      const firstRows = Array.from(document.querySelectorAll("table tbody tr")).slice(0, 5);
      window.__e2eRowRefs = firstRows;
      const firstSortBtn = document.querySelector('table th button[command="--sort"], table th button');
      const initialSort = firstSortBtn?.closest("th")?.getAttribute("aria-sort") || null;
      return {
        hasWrap: Boolean(wrap),
        tabindex: wrap?.getAttribute("tabindex"),
        role: wrap?.getAttribute("role"),
        ariaLabel: wrap?.getAttribute("aria-labelledby") || wrap?.getAttribute("aria-label") || "",
        hasCaption: Boolean(document.querySelector("table caption")),
        initialSort,
      };
    });
    const sortBtn = page.locator('table th button[command="--sort"], table th button').first();
    await sortBtn.click();
    const afterFirst = await page.evaluate(() => {
      const sortedThs = Array.from(
        document.querySelectorAll('table th[aria-sort="ascending"], table th[aria-sort="descending"]')
      ).map(th => th.getAttribute("aria-sort"));
      const curRows = Array.from(document.querySelectorAll("table tbody tr"));
      const preserved = (window.__e2eRowRefs || []).every(r => curRows.includes(r));
      const statusText = Array.from(document.querySelectorAll('[role="status"]')).map(el => el.textContent.trim()).join(" ");
      return { sortedThs, preserved, statusText };
    });
    await sortBtn.click();
    const afterSecond = await page.evaluate(() =>
      Array.from(
        document.querySelectorAll('table th[aria-sort="ascending"], table th[aria-sort="descending"]')
      ).map(th => th.getAttribute("aria-sort"))
    );
    await context.close();
    return { meta, afterFirst, afterSecond };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["meta"]["hasWrap"] and res["meta"]["tabindex"] == "0"
    assert res["meta"]["role"] == "region" and res["meta"]["ariaLabel"].strip() != ""
    assert res["meta"]["hasCaption"] is True
    assert len(res["afterFirst"]["sortedThs"]) == 1, f"Expected single active sorted th: {res['afterFirst']}"
    first_dir = res["afterFirst"]["sortedThs"][0]
    assert first_dir in {"ascending", "descending"}
    init_dir = res["meta"]["initialSort"]
    if init_dir in {"ascending", "descending"}:
        assert first_dir != init_dir, f"Click 1 did not flip initial {init_dir} sort"
    else:
        assert first_dir == "ascending", f"Click 1 on unsorted column should yield ascending, got {first_dir!r}"
    assert res["afterFirst"]["preserved"] is True, "Table sorting recreated <tr> nodes instead of moveBefore/in-place"
    assert res["afterFirst"]["statusText"] != "", "Missing role='status' sort announcement"
    expected_second = "descending" if first_dir == "ascending" else "ascending"
    assert res["afterSecond"] == [expected_second], (
        f"Click 2 should flip {first_dir} -> {expected_second}, got {res['afterSecond']}"
    )


def test_t1_f19_04_datos_tabs_and_row_detail_dialog(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl + "datos/", { waitUntil: "networkidle" });
    const tabs = page.locator('[role="tab"]');
    const tabCount = await tabs.count();
    if (tabCount >= 2) {
      await tabs.nth(1).click();
    }
    const secondSelected = tabCount >= 2 ? await tabs.nth(1).getAttribute("aria-selected") : "true";
    const rowTrigger = page.locator("table tbody tr button, table tbody tr").first();
    await rowTrigger.click();
    await page.waitForTimeout(150);
    const dialogText = await page.evaluate(() => {
      const d = document.querySelector("dialog[open]");
      return d ? d.innerText : null;
    });
    await context.close();
    return { tabCount, secondSelected, dialogText };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["tabCount"] >= 2
    assert res["secondSelected"] == "true"
    assert res["dialogText"] and len(res["dialogText"].strip()) > 10
    assert find_forbidden_jargon(res["dialogText"]) == []


def test_t1_f19_05_viewport_parity_and_zero_overflow_desktop_and_mobile(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = f"""
    const viewports = [{{ width: 1440, height: 900 }}, {{ width: 390, height: 844 }}];
    const routes = {json.dumps(PUBLIC_ROUTES)};
    const issues = [];
    for (const vp of viewports) {{
      const context = await browser.newContext({{ viewport: vp }});
      const page = await context.newPage();
      const errs = [];
      page.on("console", m => {{ if (m.type() === "error") errs.push(m.text()); }});
      page.on("pageerror", e => errs.push(String(e)));
      for (const r of routes) {{
        const resp = await page.goto(targetUrl + r.replace(/^\\//, ""), {{ waitUntil: "networkidle" }});
        const ov = await page.evaluate(() => ({{
          sw: document.documentElement.scrollWidth,
          cw: document.documentElement.clientWidth,
        }}));
        if (resp.status() !== 200 || ov.sw > ov.cw + 1 || errs.length) {{
          issues.push({{ vp, route: r, status: resp.status(), ...ov, errs: [...errs] }});
          errs.length = 0;
        }}
      }}
      await context.close();
    }}
    return {{ issues }};
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["issues"] == [], f"Viewport parity/overflow/console errors: {res['issues']}"


def test_t1_f19_06_builtin_verify_mjs_passes(
    repo_root: Path, built_dashboard_subpath: Path, tmp_path: Path
) -> None:
    dash = repo_root / "dashboard"
    verify_script = dash / "tests" / "verify.mjs"
    assert verify_script.exists(), f"Missing Playwright verification script: {verify_script}"
    assert (dash / "node_modules").exists(), f"Missing {dash / 'node_modules'}; run `npm ci` in dashboard/"

    tmp_dash = tmp_path / "dashboard_isolated"
    tmp_dash.mkdir()
    shutil.copy2(dash / "package.json", tmp_dash / "package.json")
    if (dash / "astro.config.mjs").exists():
        shutil.copy2(dash / "astro.config.mjs", tmp_dash / "astro.config.mjs")
    shutil.copytree(dash / "tests", tmp_dash / "tests")
    os.symlink(dash / "node_modules", tmp_dash / "node_modules")
    shutil.copytree(built_dashboard_subpath, tmp_dash / "dist")

    chrome = os.environ.get("CHROME_PATH") or os.environ.get("CHROME_EXECUTABLE") or "/usr/bin/google-chrome"
    proc = run_cmd(
        ["npm", "run", "verify"],
        cwd=tmp_dash,
        env={
            "BASE_PATH": "/pasajes-y-vuelos/",
            "CHROME_PATH": chrome,
            "CHROME_EXECUTABLE": chrome,
        },
        timeout=180,
    )
    assert proc.returncode == 0, f"Isolated npm run verify failed:\n{proc.stderr}\n{proc.stdout}"


# ===========================================================================
# F20 — Split .github/workflows/pipeline.yml (5 tests)
# ===========================================================================

def test_t1_f20_01_pipeline_yml_valid_yaml_and_triggers(repo_root: Path) -> None:
    wf_path = repo_root / ".github" / "workflows" / "pipeline.yml"
    wf = parse_yaml(assert_utf8_no_bom_lf(wf_path))
    on_block = wf.get("on") or wf.get(True)
    assert isinstance(on_block, dict), f"Missing `on:` triggers in pipeline.yml: {wf}"
    assert "schedule" in on_block and "workflow_dispatch" in on_block
    crons = [s.get("cron", "") for s in on_block["schedule"] if isinstance(s, dict)]
    assert any("12" in c for c in crons), f"Expected 12-hour cron in pipeline.yml, got {crons}"


def test_t1_f20_02_pipeline_yml_uses_uv_and_odkn_validation(repo_root: Path) -> None:
    text = assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "pipeline.yml")
    assert "astral-sh/setup-uv" in text
    assert "uv sync --frozen" in text
    assert "pasajes-y-vuelos" in text or "pasajes_y_vuelos" in text
    assert "odkn" in text


def test_t1_f20_03_pipeline_yml_safe_conditional_kaggle_upload(repo_root: Path) -> None:
    text = assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "pipeline.yml")
    assert "KAGGLE_API_TOKEN" in text
    assert "secrets.KAGGLE_API_TOKEN" in text
    assert "upload-kaggle" in text or "sociest/transporte" in text or "pipeline" in text


def test_t1_f20_04_pipeline_yml_conditional_commit_on_changes(repo_root: Path) -> None:
    text = assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "pipeline.yml")
    assert "git commit" in text and "git push" in text
    assert ("git diff --quiet" in text) or ("git status --porcelain" in text)


def test_t1_f20_05_pipeline_yml_separated_from_quarto_and_pages(repo_root: Path) -> None:
    text = assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "pipeline.yml")
    low = text.lower()
    for forbidden in ("quarto", "index.qmd", "dashboard.qmd", "deploy-pages", "gh-pages"):
        assert forbidden not in low, f"pipeline.yml must not reference {forbidden!r}"
    wf = parse_yaml(text)
    perms = wf.get("permissions") or {}
    assert perms.get("pages") != "write" and perms.get("id-token") != "write"


# ===========================================================================
# F21 — Split .github/workflows/deploy-pages.yml (5 tests)
# ===========================================================================

def test_t1_f21_01_deploy_pages_yml_triggers_permissions_concurrency(repo_root: Path) -> None:
    wf = parse_yaml(assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "deploy-pages.yml"))
    on_block = wf.get("on") or wf.get(True)
    assert "push" in on_block and "workflow_dispatch" in on_block and "pull_request" in on_block
    perms = wf.get("permissions") or {}
    assert perms.get("contents") == "read"
    assert perms.get("pages") == "write"
    assert perms.get("id-token") == "write"
    conc = wf.get("concurrency") or {}
    assert conc.get("group") == "pages"
    assert conc.get("cancel-in-progress") is False


def test_t1_f21_02_deploy_pages_yml_uv_node22_and_sync_dashboard(repo_root: Path) -> None:
    text = assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "deploy-pages.yml")
    assert "astral-sh/setup-uv" in text
    assert "uv sync --frozen --no-dev" in text
    assert "actions/setup-node@v4" in text
    assert "22" in text
    assert "sync-dashboard" in text


def test_t1_f21_03_deploy_pages_yml_astro_env_and_playwright_verify(repo_root: Path) -> None:
    text = assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "deploy-pages.yml")
    assert "SITE_URL" in text and "BASE_PATH" in text
    assert "npm ci" in text and "npm run build" in text and "npm run verify" in text
    assert "playwright" in text.lower()


def test_t1_f21_04_deploy_pages_yml_copublishes_knowledge_and_nojekyll(repo_root: Path) -> None:
    text = assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "deploy-pages.yml")
    assert "dashboard/dist/knowledge" in text
    assert ".nojekyll" in text


def test_t1_f21_05_deploy_pages_yml_exact_pages_actions_and_pr_gating(repo_root: Path) -> None:
    text = assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "deploy-pages.yml")
    assert "actions/configure-pages@v5" in text
    assert "actions/upload-pages-artifact@v3" in text
    assert "actions/deploy-pages@v4" in text
    assert "dashboard/dist" in text
    assert "pull_request" in text


# ===========================================================================
# F22 — Repo-root README.md & datos-bo/bundles.yaml entry (5 tests)
# ===========================================================================

def test_t1_f22_01_root_readme_exists_and_knowledge_readme_absent(repo_root: Path) -> None:
    assert_utf8_no_bom_lf(repo_root / "README.md")
    assert not (repo_root / "knowledge" / "README.md").exists()


def test_t1_f22_02_readme_documents_four_layer_architecture_and_uv_cli(repo_root: Path) -> None:
    text = assert_utf8_no_bom_lf(repo_root / "README.md")
    for token in ("src/pasajes_y_vuelos", "data/", "knowledge/", "dashboard/", "uv sync", "pasajes-y-vuelos"):
        assert token in text, f"README.md missing expected architecture/CLI documentation: {token!r}"


def test_t1_f22_03_readme_documents_odkn_gates_and_astro_playwright(repo_root: Path) -> None:
    text = assert_utf8_no_bom_lf(repo_root / "README.md")
    for token in ("validate.py", "odkn validate", "schema-index", "odkn profile", "odkn pack", "npm run build", "npm run verify"):
        assert token in text, f"README.md missing validation/build documentation: {token!r}"


def test_t1_f22_04_readme_bundles_yaml_snippet_parseable_and_compliant(repo_root: Path) -> None:
    text = assert_utf8_no_bom_lf(repo_root / "README.md")
    yaml_blocks = re.findall(r"```ya?ml\s*\n(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    matching = [b for b in yaml_blocks if "pasajes-y-vuelos" in b and "subpath" in b]
    assert matching, "README.md must contain a fenced YAML block for datos-bo/bundles.yaml"
    parsed = parse_yaml(matching[0])
    entry = parsed[0] if isinstance(parsed, list) else (parsed.get("bundles", [parsed])[0] if isinstance(parsed, dict) and "bundles" in parsed else parsed)
    assert entry.get("id") == "pasajes-y-vuelos"
    assert entry.get("repo") == "https://github.com/andres-chirinos/pasajes-y-vuelos.git"
    assert entry.get("subpath") == "knowledge"
    assert entry.get("status") == "active"
    assert entry.get("max_size_mb") == 50
    raw_attrs = json.dumps(entry.get("attributions", []), ensure_ascii=False)
    attrs_folded = "".join(
        ch for ch in unicodedata.normalize("NFKD", raw_attrs)
        if not unicodedata.combining(ch)
    ).lower()
    assert "naabol" in attrs_folded and "andres chirinos" in attrs_folded, (
        f"Expected NAABOL and Andrés/Andres Chirinos in attributions, got {entry.get('attributions')!r}"
    )
    assert "https://andres-chirinos.github.io/pasajes-y-vuelos/knowledge/" in text


def test_t1_f22_05_readme_documents_github_pages_workflow_build_type(repo_root: Path) -> None:
    text = assert_utf8_no_bom_lf(repo_root / "README.md").lower()
    assert "github actions" in text or "workflow" in text
    assert "pages" in text
