"""Tier 2 — Opaque-Box Boundary, Negative & Fault-Injection E2E Suite (F01–F22, 121 tests).

Exercises boundary values, invalid CLI inputs, dirty/malformed CSVs, surgical
ODKN/OKF fault injection (in isolated tmp_path copies), read-only filesystem
permissions (chmod a-w), Astro BASE_PATH/SITE_URL corner cases, Chromium 135+
Invoker single-click no-double-sort, drag-safe <dialog>, Forced Colors Mode,
air-gapped external request blocking, and CI/README guardrails.
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import shutil
import tarfile
import unicodedata
from pathlib import Path
from typing import Any

import pytest

from _e2e_helpers import (
    ATT_DUAL_HIGHWAY_PAIRS,
    ATT_NULL_CORRIDORS,
    INE_DPA_CODES,
    PUBLIC_ROUTES,
    assert_utf8_no_bom_lf,
    build_astro_into,
    check_csv_parquet_parity,
    chmod_tree_readonly,
    chmod_tree_writable,
    copy_knowledge_to_tmp,
    discover_odkn_concepts,
    extract_computation_sql_blocks,
    filter_duckdb_params,
    find_forbidden_jargon,
    is_single_word,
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
    sha256_file,
    update_sha256_in_tree,
    write_synthetic_fids_csv,
    write_synthetic_pasajes_csv,
)

pytestmark = pytest.mark.tier2


# ===========================================================================
# F01 — Feature branch, .gitattributes & .gitignore boundaries (5 tests)
# ===========================================================================

def test_t2_f01_01_teamwork_coordination_files_never_tracked(repo_root: Path) -> None:
    proc = run_cmd(
        ["git", "ls-files", ".agents", "PROJECT.md", "TEST_INFRA.md", "TEST_READY.md"],
        cwd=repo_root,
    )
    assert proc.returncode == 0
    assert proc.stdout.strip() == "", f"Teamwork artifacts must NEVER be git-tracked: {proc.stdout}"


def test_t2_f01_02_reconcile_strips_bom_and_crlf_from_dirty_csv(repo_root: Path, tmp_path: Path) -> None:
    raw_dir = tmp_path / "dirty_raw"
    out_dir = tmp_path / "clean_out"
    write_synthetic_fids_csv(raw_dir / "vuelos_fids.csv", [{"RUTA0": "LA PAZ"}], bom=True, crlf=True)
    write_synthetic_pasajes_csv(raw_dir / "vuelos_pasajes.csv", [{}], bom=True, crlf=True)
    proc = run_cli(
        "reconcile",
        "--raw-dir", str(raw_dir),
        "--reference-dir", str(repo_root / "data" / "reference"),
        "--processed-dir", str(out_dir),
        repo_root=repo_root,
    )
    assert proc.returncode == 0, f"reconcile failed on BOM+CRLF input: {proc.stderr}"
    assert_utf8_no_bom_lf(out_dir / "vuelos_fids.csv")
    assert_utf8_no_bom_lf(out_dir / "vuelos_pasajes.csv")


def test_t2_f01_03_nested_raw_csv_and_parquet_still_gitignored(repo_root: Path) -> None:
    for p in ("data/raw/2026/fids.csv", "data/raw/dump.parquet"):
        proc = run_cmd(["git", "check-ignore", "-q", p], cwd=repo_root)
        assert proc.returncode == 0, f"Nested raw file {p} must remain gitignored"


def test_t2_f01_04_astro_cache_dir_gitignored(repo_root: Path) -> None:
    proc = run_cmd(["git", "check-ignore", "-q", "dashboard/.astro/types.d.ts"], cwd=repo_root)
    assert proc.returncode == 0, "dashboard/.astro/ must be gitignored"


def test_t2_f01_05_no_legacy_quarto_or_docs_tracked_in_git_index(repo_root: Path) -> None:
    legacy_paths = ["docs", "_quarto.yml", "index.qmd", "dashboard.qmd", "datapackage.json"]
    existing_on_disk = [p for p in legacy_paths if (repo_root / p).exists()]
    assert existing_on_disk == [], f"Legacy files still exist on disk: {existing_on_disk}"
    proc = run_cmd(["git", "ls-files", "--", *legacy_paths], cwd=repo_root)
    assert proc.returncode == 0
    del_proc = run_cmd(["git", "ls-files", "--deleted", "--", *legacy_paths], cwd=repo_root)
    assert del_proc.returncode == 0
    live_tracked = sorted(set(proc.stdout.splitlines()) - set(del_proc.stdout.splitlines()))
    assert live_tracked == [], f"Legacy files still live in git index: {live_tracked}"


# ===========================================================================
# F02 — Modular uv Python package CLI boundaries (5 tests)
# ===========================================================================

def test_t2_f02_01_unknown_cli_subcommand_exits_nonzero_cleanly(repo_root: Path) -> None:
    proc = run_cli("nonexistent-subcommand-xyz", repo_root=repo_root)
    assert proc.returncode != 0
    assert "Traceback" not in proc.stderr


def test_t2_f02_02_invalid_days_argument_rejected(repo_root: Path, tmp_path: Path) -> None:
    p_str = run_cli("extract-pasajes", "--days", "abc", "--data-dir", str(tmp_path), repo_root=repo_root)
    assert p_str.returncode != 0
    p_zero = run_cli("extract-pasajes", "--days", "0", "--fallback", "--data-dir", str(tmp_path), repo_root=repo_root)
    assert p_zero.returncode != 0


def test_t2_f02_03_mutually_exclusive_live_and_fallback_rejected(repo_root: Path, tmp_path: Path) -> None:
    proc = run_cli(
        "extract-fids", "--live", "--fallback", "--output-dir", str(tmp_path),
        repo_root=repo_root,
    )
    assert proc.returncode != 0


def test_t2_f02_04_reconcile_missing_raw_dir_fails_without_partial_report(
    repo_root: Path, tmp_path: Path
) -> None:
    out_dir = tmp_path / "out"
    proc = run_cli(
        "reconcile",
        "--raw-dir", str(tmp_path / "does_not_exist_dir"),
        "--reference-dir", str(repo_root / "data" / "reference"),
        "--processed-dir", str(out_dir),
        repo_root=repo_root,
    )
    assert proc.returncode != 0
    assert not (out_dir / "reconciliation_report.json").exists()


def test_t2_f02_05_cli_runs_from_external_cwd(repo_root: Path, tmp_path: Path) -> None:
    proc = run_cli("--help", repo_root=repo_root, cwd=tmp_path)
    assert proc.returncode == 0 and "reconcile" in proc.stdout


# ===========================================================================
# F03 — Regulatory reference catalog boundaries (5 tests)
# ===========================================================================

def test_t2_f03_01_att_zero_zero_corridors_must_be_empty_never_zero(repo_root: Path) -> None:
    _, rows = read_csv_strict(repo_root / "data" / "reference" / "bandas_tarifarias_terrestres.csv")
    band_cols = [
        "normal_min_bob", "normal_max_bob",
        "semicama_min_bob", "semicama_max_bob",
        "cama_min_bob", "cama_max_bob",
    ]
    seen_null = set()
    for r in rows:
        for col in band_cols:
            assert r[col].strip() not in {"0", "0.0", "0.00"}, (
                f"Zero ceiling forbidden in ATT bands ({col}): {r}"
            )
        pair = frozenset({r["origen_ciudad"].strip().upper(), r["destino_ciudad"].strip().upper()})
        if pair in ATT_NULL_CORRIDORS:
            seen_null.add(pair)
            assert r["semicama_min_bob"] == "" and r["semicama_max_bob"] == ""
            assert r["cama_min_bob"] == "" and r["cama_max_bob"] == ""
    assert seen_null == ATT_NULL_CORRIDORS


def test_t2_f03_02_att_dual_highway_variants_disambiguated_by_detalle_ruta(repo_root: Path) -> None:
    _, rows = read_csv_strict(repo_root / "data" / "reference" / "bandas_tarifarias_terrestres.csv")
    by_pair: dict[frozenset[str], list[dict[str, str]]] = {}
    keys: set[tuple[str, str, str]] = set()
    for r in rows:
        a, b = r["origen_ciudad"].strip().upper(), r["destino_ciudad"].strip().upper()
        det = r["detalle_ruta"].strip().lower()
        key = (a, b, det)
        assert key not in keys, f"Duplicate ATT route key: {key}"
        keys.add(key)
        by_pair.setdefault(frozenset({a, b}), []).append(r)

    for dual_pair in ATT_DUAL_HIGHWAY_PAIRS:
        entries = by_pair.get(dual_pair, [])
        assert len(entries) == 2, f"Expected 2 dual-highway variants for {dual_pair}, got {len(entries)}"
        details = {e["detalle_ruta"].strip().lower() for e in entries}
        assert len(details) == 2 and all(details), f"Dual highway variants must have distinct detalle_ruta: {details}"
        assert any("nueva" in d for d in details) and any("antigua" in d for d in details)


def test_t2_f03_03_airport_asymmetry_boundary_psz_poi_byc(repo_root: Path) -> None:
    _, rows = read_csv_strict(repo_root / "data" / "reference" / "aeropuertos_naabol.csv")
    by_iata = {r["iata"]: r for r in rows}
    assert not parse_bool_csv(by_iata["PSZ"]["activo_fids"])
    assert parse_bool_csv(by_iata["PSZ"]["en_tmr_dgac"])
    assert by_iata["PSZ"]["nombre_consulta_naabol"].strip() == ""
    for code, expected_q in (("POI", "Potosi"), ("BYC", "Yacuiba")):
        assert parse_bool_csv(by_iata[code]["activo_fids"])
        assert not parse_bool_csv(by_iata[code]["en_tmr_dgac"])
        assert by_iata[code]["nombre_consulta_naabol"] == expected_q


def test_t2_f03_04_naabol_upstream_typos_preserved_in_query_column(repo_root: Path) -> None:
    _, rows = read_csv_strict(repo_root / "data" / "reference" / "aeropuertos_naabol.csv")
    by_iata = {r["iata"]: r for r in rows}
    assert by_iata["LPB"]["nombre_consulta_naabol"] == "El ALTo"
    assert by_iata["GYA"]["nombre_consulta_naabol"] == "Guayamerin"
    assert by_iata["POI"]["nombre_consulta_naabol"] == "Potosi"
    assert "ALTo" not in by_iata["LPB"]["ciudad"]


def test_t2_f03_05_leading_zero_ine_dpa_and_mutually_exclusive_corridors(repo_root: Path) -> None:
    for fname in ("aeropuertos_naabol.csv", "nodos_transporte.csv"):
        _, rows = read_csv_strict(repo_root / "data" / "reference" / fname)
        for r in rows:
            code = r["codigo_ine_departamento"]
            assert len(code) == 2 and code.startswith("0") and code in INE_DPA_CODES, (
                f"Corrupted INE-DPA code {code!r} in {fname}"
            )
            corr = r["corredor"].strip()
            assert "|" not in corr and "," not in corr and "/" not in corr, (
                f"Multi-corridor string forbidden in {fname}: {corr!r}"
            )


# ===========================================================================
# F04 — Polite live ETL & fallback boundaries (5 tests)
# ===========================================================================

def test_t2_f04_01_empty_ruta0_not_silently_dropped_by_fids_extractor(
    repo_root: Path, tmp_path: Path
) -> None:
    out_dir = tmp_path / "empty_ruta0"
    code = f"""
import json, runpy, sys
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch
import requests
from requests.adapters import HTTPAdapter

def fake_send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
    url = request.url
    qs = parse_qs(urlsplit(url).query)
    aero = (qs.get("aero") or [""])[0]
    tipo = (qs.get("tipo") or [""])[0]
    r = requests.Response()
    r.status_code = 200
    r.url = url
    r.encoding = "utf-8"
    r.headers["Content-Type"] = "application/json"
    if "itin/vuelos" in url and aero == "Viru Viru" and tipo == "S":
        payload = [
            {{"FECHA_HORA_FORMAT": "10/04/2026 14:30", "FECHA": "10/04/2026", "FECHA_HORA": "14:30",
              "NRO_VUELO": "OB100", "NOMBRE_AEROLINEA": "BOA", "ID_EMPRESA": 1, "RUTA0": "",
              "HORA_ESTIMADA": "14:30", "HORA_REAL": "", "NRO_PUERTA": "", "OBSERVACION": "EN HORARIO",
              "OBSERVACION_INGLES": "ON TIME", "COD_COMENTARIO": 1, "IDDW_ITINERARIO": 1, "ID_ITINERARIO": 1, "CORRELATIVO": 1}},
            {{"FECHA_HORA_FORMAT": "10/04/2026 15:00", "FECHA": "10/04/2026", "FECHA_HORA": "15:00",
              "NRO_VUELO": "OB101", "NOMBRE_AEROLINEA": "BOA", "ID_EMPRESA": 1, "RUTA0": "LA PAZ",
              "HORA_ESTIMADA": "15:00", "HORA_REAL": "", "NRO_PUERTA": "", "OBSERVACION": "EN HORARIO",
              "OBSERVACION_INGLES": "ON TIME", "COD_COMENTARIO": 1, "IDDW_ITINERARIO": 2, "ID_ITINERARIO": 2, "CORRELATIVO": 2}},
        ]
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
print(json.dumps({{"rc": rc}}))
"""
    proc = run_project_python(code, repo_root=repo_root, timeout=120)
    assert proc.returncode == 0, f"Probe failed: {proc.stderr}\n{proc.stdout}"
    res = json.loads(proc.stdout.strip().splitlines()[-1])
    assert res["rc"] == 0, f"extract-fids exited non-zero: {res}"
    csvs = list(out_dir.rglob("*.csv"))
    assert csvs
    _, rows = read_csv_strict(csvs[0])
    assert len(rows) == 2, f"Empty RUTA0 row was silently dropped! Got {len(rows)} rows: {rows}"
    assert any(r["RUTA0"] == "" for r in rows)


def test_t2_f04_02_http_429_retry_and_recovery(repo_root: Path, tmp_path: Path) -> None:
    out_dir = tmp_path / "retry_429"
    code = f"""
import http.server, json, runpy, sys, threading
from urllib.parse import urlsplit
from unittest.mock import patch
from requests.adapters import HTTPAdapter

counts = {{"calls": 0, "429s": 0}}
lock = threading.Lock()

class MockFidsHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        return
    def do_GET(self):
        with lock:
            counts["calls"] += 1
            if "itin/vuelos" in self.path and counts["429s"] == 0:
                counts["429s"] += 1
                send_429 = True
            else:
                send_429 = False
        if send_429:
            body = b"rate limited"
            self.send_response(429)
            self.send_header("Retry-After", "0")
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if "itin/vuelos" in self.path:
            payload = [{{
                "FECHA_HORA_FORMAT": "10/04/2026 14:30", "FECHA": "10/04/2026", "FECHA_HORA": "14:30",
                "NRO_VUELO": "OB429", "NOMBRE_AEROLINEA": "BOA", "ID_EMPRESA": 1, "RUTA0": "LA PAZ",
                "HORA_ESTIMADA": "14:30", "HORA_REAL": "", "NRO_PUERTA": "", "OBSERVACION": "EN HORARIO",
                "OBSERVACION_INGLES": "ON TIME", "COD_COMENTARIO": 1, "IDDW_ITINERARIO": 429,
                "ID_ITINERARIO": 429, "CORRELATIVO": 1,
            }}]
        else:
            payload = []
        body = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), MockFidsHandler)
port = server.server_address[1]
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()

orig_send = HTTPAdapter.send
def rewritten_send(self, request, **kwargs):
    parts = urlsplit(request.url)
    request.url = f"http://127.0.0.1:{{port}}{{parts.path}}" + (f"?{{parts.query}}" if parts.query else "")
    kwargs["proxies"] = {{}}
    return orig_send(self, request, **kwargs)

sys.argv = ["pasajes-y-vuelos", "extract-fids", "--live", "--output-dir", {json.dumps(str(out_dir))}]
rc = 0
try:
    with patch.object(HTTPAdapter, "send", rewritten_send), patch("time.sleep", lambda s: None):
        try:
            runpy.run_module("pasajes_y_vuelos", run_name="__main__")
        except SystemExit as e:
            rc = 0 if e.code is None else e.code
finally:
    server.shutdown()
    server.server_close()

print(json.dumps({{"rc": rc, **counts}}))
"""
    proc = run_project_python(code, repo_root=repo_root, timeout=120)
    assert proc.returncode == 0, f"429 retry probe failed: {proc.stderr}\n{proc.stdout}"
    res = json.loads(proc.stdout.strip().splitlines()[-1])
    assert res["429s"] == 1 and res["calls"] >= 2, f"Expected 429 followed by retry, got {res}"
    assert res["rc"] == 0, f"extract-fids failed to recover from HTTP 429: {res}"
    csvs = list(out_dir.rglob("*.csv"))
    assert csvs, f"No CSV written after 429 recovery in {out_dir}"
    _, rows = read_csv_strict(csvs[0])
    assert len(rows) >= 1


def test_t2_f04_03_persistent_network_error_bounded_failure(repo_root: Path, tmp_path: Path) -> None:
    out_dir = tmp_path / "net_fail"
    code = f"""
import json, runpy, sys
from unittest.mock import patch
import requests
from requests.adapters import HTTPAdapter

calls = {{"n": 0}}
def boom(self, request, **kwargs):
    calls["n"] += 1
    raise requests.ConnectionError("Simulated network outage")

sys.argv = ["pasajes-y-vuelos", "extract-fids", "--live", "--output-dir", {json.dumps(str(out_dir))}]
rc = 0
raised = False
exc_info = None
with patch.object(HTTPAdapter, "send", boom), patch("time.sleep", lambda s: None):
    try:
        runpy.run_module("pasajes_y_vuelos", run_name="__main__")
    except SystemExit as e:
        rc = 0 if e.code is None else e.code
    except Exception as e:
        rc = 1
        raised = True
        exc_info = f"{{type(e).__name__}}: {{e}}"

print(json.dumps({{"rc": rc, "raised": raised, "exc_info": exc_info, "calls": calls["n"]}}))
"""
    proc = run_project_python(code, repo_root=repo_root, timeout=60)
    assert proc.returncode == 0, f"Network outage wrapper crashed unexpectedly: {proc.stderr}"
    res = json.loads(proc.stdout.strip().splitlines()[-1])
    assert res["calls"] >= 1, f"Extractor never attempted any HTTP call: {res}"
    assert res["calls"] <= 200, f"Unbounded retry loop under persistent outage ({res['calls']} calls): {res}"
    assert res["raised"] is False, (
        f"Extractor crashed with unhandled exception instead of bounded CLI error exit: {res}"
    )
    assert res["rc"] != 0, (
        f"Extractor exited with rc=0 (silent success) despite 100% network outage: {res}"
    )
    for csv_path in out_dir.rglob("*.csv"):
        assert_utf8_no_bom_lf(csv_path)
        _, rows = read_csv_strict(csv_path)
        assert len(rows) == 0, (
            f"Unexpected data rows written during total network outage in {csv_path}: {len(rows)}"
        )


def test_t2_f04_04_malformed_html_error_response_handled_gracefully(repo_root: Path, tmp_path: Path) -> None:
    out_dir = tmp_path / "malformed"
    code = f"""
import json, runpy, sys
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch
import requests
from requests.adapters import HTTPAdapter

def fake_send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
    url = request.url
    qs = parse_qs(urlsplit(url).query)
    aero = (qs.get("aero") or [""])[0]
    tipo = (qs.get("tipo") or [""])[0]
    r = requests.Response()
    r.status_code = 200
    r.url = url
    r.encoding = "utf-8"
    if "itin/vuelos" in url and aero == "Viru Viru" and tipo == "S":
        r._content = b"<html>502 Bad Gateway</html>"
        r.headers["Content-Type"] = "text/html"
    elif "itin/vuelos" in url and aero == "Sucre" and tipo == "S":
        payload = [{{"FECHA_HORA_FORMAT": "10/04/2026 14:30", "FECHA": "10/04/2026", "FECHA_HORA": "14:30",
          "NRO_VUELO": "OB200", "NOMBRE_AEROLINEA": "BOA", "ID_EMPRESA": 1, "RUTA0": "LA PAZ",
          "HORA_ESTIMADA": "14:30", "HORA_REAL": "", "NRO_PUERTA": "", "OBSERVACION": "EN HORARIO",
          "OBSERVACION_INGLES": "ON TIME", "COD_COMENTARIO": 1, "IDDW_ITINERARIO": 200, "ID_ITINERARIO": 200, "CORRELATIVO": 1}}]
        r._content = json.dumps(payload).encode("utf-8")
        r.headers["Content-Type"] = "application/json"
    else:
        r._content = b"[]"
        r.headers["Content-Type"] = "application/json"
    return r

sys.argv = ["pasajes-y-vuelos", "extract-fids", "--live", "--output-dir", {json.dumps(str(out_dir))}]
rc = 0
with patch.object(HTTPAdapter, "send", fake_send), patch("time.sleep", lambda s: None):
    try:
        runpy.run_module("pasajes_y_vuelos", run_name="__main__")
    except SystemExit as e:
        rc = 0 if e.code is None else e.code
print(json.dumps({{"rc": rc}}))
"""
    proc = run_project_python(code, repo_root=repo_root, timeout=120)
    assert proc.returncode == 0, f"Malformed HTML response crashed extractor: {proc.stderr}\n{proc.stdout}"
    res = json.loads(proc.stdout.strip().splitlines()[-1])
    assert res["rc"] == 0, f"extract-fids exited non-zero on partial malformed HTML: {res}"
    csvs = list(out_dir.rglob("*.csv"))
    assert csvs
    _, rows = read_csv_strict(csvs[0])
    assert len(rows) >= 1


def test_t2_f04_05_fallback_works_with_unreachable_proxy(repo_root: Path, tmp_path: Path) -> None:
    out_dir = tmp_path / "offline_fb"
    proc = run_cli(
        "extract-fids", "--fallback", "--output-dir", str(out_dir),
        repo_root=repo_root,
        env={"HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9"},
    )
    assert proc.returncode == 0, f"Offline fallback failed under dead proxy: {proc.stderr}"
    assert list(out_dir.rglob("*.csv"))


# ===========================================================================
# F05 — Reconciliation & parity boundaries (5 tests)
# ===========================================================================

def test_t2_f05_01_naabol_typos_whitespace_and_airline_normalization(
    repo_root: Path, tmp_path: Path
) -> None:
    raw = tmp_path / "raw"
    out = tmp_path / "proc"
    write_synthetic_fids_csv(
        raw / "vuelos_fids.csv",
        [
            {"AEROPUERTO": "El ALTo", "RUTA0": "SANTA CRUZ", "NOMBRE_AEROLINEA": "TAM EP", "OBSERVACION_INGLES": "PRE BOARDING                                      "},
            {"AEROPUERTO": "Guayamerin", "RUTA0": "TRINIDAD", "NOMBRE_AEROLINEA": "TAMep", "OBSERVACION_INGLES": "ON TIME    "},
            {"AEROPUERTO": "Potosi", "RUTA0": "LA PAZ", "NOMBRE_AEROLINEA": "BOLIVIANA DE AVIACION"},
        ],
    )
    write_synthetic_pasajes_csv(raw / "vuelos_pasajes.csv", [{}])
    proc = run_cli(
        "reconcile", "--raw-dir", str(raw),
        "--reference-dir", str(repo_root / "data" / "reference"),
        "--processed-dir", str(out),
        repo_root=repo_root,
    )
    assert proc.returncode == 0, f"reconcile failed: {proc.stderr}"
    _, rows = read_csv_strict(out / "vuelos_fids.csv")
    assert len(rows) == 3
    by_orig = {r["AEROPUERTO"]: r for r in rows}
    assert by_orig["El ALTo"]["aeropuerto_iata"] == "LPB" and by_orig["El ALTo"]["codigo_ine_origen"] == "02"
    assert by_orig["Guayamerin"]["aeropuerto_iata"] == "GYA" and by_orig["Guayamerin"]["codigo_ine_origen"] == "08"
    assert by_orig["Potosi"]["aeropuerto_iata"] == "POI" and by_orig["Potosi"]["codigo_ine_origen"] == "05"
    assert by_orig["El ALTo"]["OBSERVACION_INGLES"] == "PRE BOARDING"
    assert by_orig["El ALTo"]["aerolinea_normalizada"] == by_orig["Guayamerin"]["aerolinea_normalizada"]


def test_t2_f05_02_explicit_1_to_0_quarantine_for_all_fids_anomaly_classes(
    repo_root: Path, tmp_path: Path
) -> None:
    raw = tmp_path / "raw"
    out = tmp_path / "proc"
    anomalies = [
        "", "000", "TOLDOS", "MIAMI", "SAO PAULO",
        "PANAMA  -  TOCUMEN", "SANTA CRUZ - LIMA - MADRID",
        "COCHABAMBA - SUCRE - TARIJA",
    ]
    write_synthetic_fids_csv(
        raw / "vuelos_fids.csv",
        [{"RUTA0": r, "NRO_VUELO": f"OB{i}"} for i, r in enumerate(anomalies, start=1)],
    )
    write_synthetic_pasajes_csv(raw / "vuelos_pasajes.csv", [{}])
    proc = run_cli(
        "reconcile", "--raw-dir", str(raw),
        "--reference-dir", str(repo_root / "data" / "reference"),
        "--processed-dir", str(out),
        repo_root=repo_root,
    )
    assert proc.returncode == 0, f"reconcile failed: {proc.stderr}"
    _, rows = read_csv_strict(out / "vuelos_fids.csv")
    assert len(rows) == len(anomalies), f"Silent drop detected: expected {len(anomalies)}, got {len(rows)}"
    for r in rows:
        assert parse_bool_csv(r["es_cuarentena"]) is True, f"Row should be quarantined: {r}"
        assert r["motivo_cuarentena"].strip() != "", f"Missing motivo_cuarentena: {r}"
        assert r["codigo_ine_destino"] == "", f"Quarantined row must have empty codigo_ine_destino: {r}"


def test_t2_f05_03_international_pasajes_quarantined_and_minor_domestic_towns_mapped(
    repo_root: Path, tmp_path: Path
) -> None:
    raw = tmp_path / "raw"
    out = tmp_path / "proc"
    write_synthetic_fids_csv(raw / "vuelos_fids.csv", [{}])
    write_synthetic_pasajes_csv(
        raw / "vuelos_pasajes.csv",
        [
            {"tipo_transporte": "VUELO", "origen_codigo": "VVI", "origen_nombre": "SANTA CRUZ", "destino_codigo": "EZE", "destino_nombre": "BUENOS AIRES"},
            {"tipo_transporte": "VUELO", "origen_codigo": "VVI", "origen_nombre": "SANTA CRUZ", "destino_codigo": "CGB", "destino_nombre": "CUIABA"},
            {"tipo_transporte": "BUS", "origen_codigo": "ORU", "origen_nombre": "ORURO", "destino_codigo": "LLA", "destino_nombre": "LLALLAGUA", "precio_bob": "35.0"},
            {"tipo_transporte": "BUS", "origen_codigo": "VVI", "origen_nombre": "SANTA CRUZ", "destino_codigo": "PQU", "destino_nombre": "PUERTO QUIJARRO", "precio_bob": "120.0"},
            {"tipo_transporte": "BUS", "origen_codigo": "VVI", "origen_nombre": "SANTA CRUZ", "destino_codigo": "SIV", "destino_nombre": "SAN IGNACIO DE VELASCO", "precio_bob": "90.0"},
        ],
    )
    proc = run_cli(
        "reconcile", "--raw-dir", str(raw),
        "--reference-dir", str(repo_root / "data" / "reference"),
        "--processed-dir", str(out),
        repo_root=repo_root,
    )
    assert proc.returncode == 0, f"reconcile failed: {proc.stderr}"
    _, rows = read_csv_strict(out / "vuelos_pasajes.csv")
    assert len(rows) == 5
    by_dest = {r["destino_nombre"]: r for r in rows}
    assert parse_bool_csv(by_dest["BUENOS AIRES"]["es_cuarentena"]) is True
    assert parse_bool_csv(by_dest["CUIABA"]["es_cuarentena"]) is True
    assert parse_bool_csv(by_dest["LLALLAGUA"]["es_cuarentena"]) is False and by_dest["LLALLAGUA"]["codigo_ine_destino"] == "05"
    assert parse_bool_csv(by_dest["PUERTO QUIJARRO"]["es_cuarentena"]) is False and by_dest["PUERTO QUIJARRO"]["codigo_ine_destino"] == "07"
    assert parse_bool_csv(by_dest["SAN IGNACIO DE VELASCO"]["es_cuarentena"]) is False and by_dest["SAN IGNACIO DE VELASCO"]["codigo_ine_destino"] == "07"


def test_t2_f05_04_zero_price_bus_flag_and_semicama_normalization(
    repo_root: Path, tmp_path: Path
) -> None:
    raw = tmp_path / "raw"
    out = tmp_path / "proc"
    write_synthetic_fids_csv(raw / "vuelos_fids.csv", [{}])
    write_synthetic_pasajes_csv(
        raw / "vuelos_pasajes.csv",
        [
            {"tipo_transporte": "BUS", "origen_nombre": "LA PAZ", "destino_nombre": "SANTA CRUZ", "categoria_cabina": "SEMI CAMA", "precio_bob": "0.0", "es_escala": ""},
            {"tipo_transporte": "BUS", "origen_nombre": "LA PAZ", "destino_nombre": "SANTA CRUZ", "categoria_cabina": "SUITE", "precio_bob": "260.0", "es_escala": ""},
        ],
    )
    proc = run_cli(
        "reconcile", "--raw-dir", str(raw),
        "--reference-dir", str(repo_root / "data" / "reference"),
        "--processed-dir", str(out),
        repo_root=repo_root,
    )
    assert proc.returncode == 0, f"reconcile failed: {proc.stderr}"
    _, rows = read_csv_strict(out / "vuelos_pasajes.csv")
    assert len(rows) == 2
    zero_row = [r for r in rows if float(r["precio_bob"]) == 0.0][0]
    paid_row = [r for r in rows if float(r["precio_bob"]) > 0.0][0]
    assert parse_bool_csv(zero_row["sin_tarifa_publicada"]) is True
    assert zero_row["categoria_normalizada"].upper() == "SEMICAMA"
    assert parse_bool_csv(paid_row["sin_tarifa_publicada"]) is False
    assert paid_row["categoria_normalizada"].upper() == "SUITE"


def test_t2_f05_05_leading_zero_roundtrip_parquet_and_duckdb(repo_root: Path) -> None:
    proc_dir = repo_root / "data" / "processed"
    parity = check_csv_parquet_parity(
        proc_dir / "vuelos_pasajes.csv",
        proc_dir / "vuelos_pasajes.parquet",
        ["codigo_ine_origen", "codigo_ine_destino"],
        repo_root=repo_root,
    )
    assert parity["parity_ok"]
    sql = (
        "SELECT DISTINCT codigo_ine_origen FROM read_csv('vuelos_pasajes.csv', all_varchar=true) "
        "WHERE codigo_ine_origen IS NOT NULL AND codigo_ine_origen != ''"
    )
    dq = run_duckdb_query(sql, cwd=proc_dir, repo_root=repo_root)
    codes = {r[0] for r in dq["rows"]}
    assert codes and codes.issubset(INE_DPA_CODES)


# ===========================================================================
# F06 — Kaggle uploader & wrappers boundaries (5 tests)
# ===========================================================================

def test_t2_f06_01_missing_kaggle_credentials_safe_handling(repo_root: Path, tmp_path: Path) -> None:
    clean_home = tmp_path / "home"
    clean_home.mkdir()
    env = {
        "HOME": str(clean_home),
        "KAGGLE_API_TOKEN": "",
        "KAGGLE_USERNAME": "",
        "KAGGLE_KEY": "",
    }
    proc = run_cli(
        "upload-kaggle",
        "--input-dir", str(repo_root / "data" / "processed"),
        repo_root=repo_root,
        env=env,
    )
    assert "Traceback" not in proc.stderr
    assert not (clean_home / ".kaggle" / "kaggle.json").exists()


def test_t2_f06_02_missing_input_dir_rejected_before_upload(repo_root: Path, tmp_path: Path) -> None:
    proc = run_cli(
        "upload-kaggle",
        "--input-dir", str(tmp_path / "no_such_dir"),
        "--skip-upload",
        repo_root=repo_root,
        env={"KAGGLE_API_TOKEN": "KGAT_dummy"},
    )
    assert proc.returncode != 0


def test_t2_f06_03_legacy_username_key_fallback_skip_upload(repo_root: Path, tmp_path: Path) -> None:
    secret_key = "legacy_secret_9999"
    proc = run_cli(
        "upload-kaggle",
        "--input-dir", str(repo_root / "data" / "processed"),
        "--skip-upload",
        repo_root=repo_root,
        env={
            "HOME": str(tmp_path),
            "KAGGLE_API_TOKEN": "",
            "KAGGLE_USERNAME": "testuser",
            "KAGGLE_KEY": secret_key,
        },
    )
    assert proc.returncode == 0, f"Legacy auth skip-upload failed: {proc.stderr}"
    assert secret_key not in (proc.stdout + proc.stderr)


def test_t2_f06_04_kgat_in_kaggle_key_recognized_as_modern_token(repo_root: Path, tmp_path: Path) -> None:
    proc = run_cli(
        "upload-kaggle",
        "--input-dir", str(repo_root / "data" / "processed"),
        "--skip-upload",
        repo_root=repo_root,
        env={
            "HOME": str(tmp_path),
            "KAGGLE_API_TOKEN": "",
            "KAGGLE_USERNAME": "",
            "KAGGLE_KEY": "KGAT_modern_in_legacy_var",
        },
    )
    assert proc.returncode == 0, f"KGAT in KAGGLE_KEY failed: {proc.stderr}"


def test_t2_f06_05_explicit_kaggle_id_works_without_repo_metadata(repo_root: Path, tmp_path: Path) -> None:
    proc = run_cli(
        "upload-kaggle",
        "--input-dir", str(repo_root / "data" / "processed"),
        "--kaggle-id", "sociest/transporte",
        "--skip-upload",
        repo_root=repo_root,
        cwd=tmp_path,
        env={"KAGGLE_API_TOKEN": "KGAT_dummy_id_check"},
    )
    assert proc.returncode == 0, f"Explicit --kaggle-id failed: {proc.stderr}"


# ===========================================================================
# F07 — ODKN root manifest & navigation boundaries (7 tests)
# ===========================================================================

def test_t2_f07_01_neg_readme_inside_knowledge_triggers_w120(
    repo_root: Path, okf_validate_script: Path, tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    (tk / "README.md").write_text("# Forbidden README\n", encoding="utf-8")
    proc, _ = run_okf_validate(okf_validate_script, tk, cwd=repo_root)
    assert proc.returncode != 0
    assert "W120" in (proc.stdout + proc.stderr)


def test_t2_f07_02_neg_unquoted_okf_version_and_status_active_fail(
    repo_root: Path, okf_validate_script: Path, tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    idx = tk / "index.md"
    orig = idx.read_text(encoding="utf-8")
    mutated = re.sub(r"""(?m)^okf_version:\s*["']0\.3["']\s*$""", "okf_version: 0.3", orig, count=1)
    assert mutated != orig, "Fault injection no-op: okf_version not mutated in index.md"
    mutated2 = re.sub(r"""(?m)^status:\s*["']?draft["']?\s*$""", "status: active", mutated, count=1)
    assert mutated2 != mutated, "Fault injection no-op: status: draft not mutated in index.md"
    idx.write_text(mutated2, encoding="utf-8")
    proc, _ = run_okf_validate(okf_validate_script, tk, cwd=repo_root)
    assert proc.returncode != 0
    combined = proc.stdout + proc.stderr
    assert "W117" in combined or "W105" in combined


def test_t2_f07_03_neg_frontmatter_on_subdir_index_and_log_triggers_e004_e006(
    repo_root: Path, okf_validate_script: Path, tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    for rel in ("datasets/index.md", "log.md"):
        p = tk / rel
        p.write_text("---\ntitle: Bad\n---\n\n" + p.read_text(encoding="utf-8"), encoding="utf-8")
    proc, _ = run_okf_validate(okf_validate_script, tk, cwd=repo_root)
    assert proc.returncode != 0
    combined = proc.stdout + proc.stderr
    assert "E004" in combined and "E006" in combined


def test_t2_f07_04_neg_non_descending_log_dates_trigger_w118(
    repo_root: Path, okf_validate_script: Path, tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    log_p = tk / "log.md"
    log_p.write_text("# Log\n\n## 2024-01-01\nOld entry.\n\n## 2026-12-27\nNewer entry.\n", encoding="utf-8")
    proc, _ = run_okf_validate(okf_validate_script, tk, cwd=repo_root)
    assert proc.returncode != 0
    assert "W118" in (proc.stdout + proc.stderr)


def test_t2_f07_05_neg_tlp_red_in_root_triggers_odkn_e011(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    idx = tk / "index.md"
    orig = idx.read_text(encoding="utf-8")
    mutated = orig.replace("TLP:CLEAR", "TLP:RED", 1)
    assert mutated != orig, "Fault injection no-op: TLP:CLEAR not found in index.md"
    idx.write_text(mutated, encoding="utf-8")
    proc = run_odkn(odkn_cmd, "validate", "--strict", "--json", str(tk), cwd=repo_root)
    assert proc.returncode != 0
    assert "ODKN-E011" in (proc.stdout + proc.stderr) or "ODKN-E002" in (proc.stdout + proc.stderr)


def test_t2_f07_06_neg_date_only_generated_at_triggers_w122(
    repo_root: Path, okf_validate_script: Path, tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    concept_md = tk / "datasets" / "vuelos_fids.md"
    orig = concept_md.read_text(encoding="utf-8")
    mutated = re.sub(
        r"""(?m)^(\s*at:\s*)['"]?\d{4}-\d{2}-\d{2}T[^'"\n]+['"]?\s*$""",
        r'\1"2026-12-27"',
        orig,
        count=1,
    )
    assert mutated != orig, f"Fault injection no-op: generated.at not mutated in {concept_md}"
    concept_md.write_text(mutated, encoding="utf-8")
    proc, _ = run_okf_validate(okf_validate_script, tk, cwd=repo_root)
    assert proc.returncode != 0
    assert "W122" in (proc.stdout + proc.stderr)


def test_t2_f07_07_neg_zero_verified_trust_boundary_rejected_above_discovery(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)

    # Under discovery trust, unsigned status: draft bundle passes with trust_tier == "unverified" (zero forged verified[])
    disc = run_odkn(odkn_cmd, "verify", "--all", "--min-trust", "discovery", "--json", str(tk), cwd=repo_root)
    assert disc.returncode == 0, f"odkn verify --min-trust discovery failed:\n{disc.stdout}\n{disc.stderr}"
    disc_plans = json.loads(disc.stdout)
    assert isinstance(disc_plans, list) and len(disc_plans) >= 10
    for plan in disc_plans:
        assert plan.get("ok") is True, f"Discovery verify failed for {plan.get('concept_id')}: {plan}"
        rep = plan.get("concept_report") or {}
        assert rep.get("trust_tier") == "unverified", (
            f"Agent-authored draft concept must be unverified (zero verified[]): {plan.get('concept_id')} -> {rep}"
        )
        assert rep.get("crypto_verified") is False

    # Under stricter production and regulated trust profiles, unsigned unverified bundle MUST be rejected fail-closed
    for strict_profile in ("production", "regulated"):
        strict_proc = run_odkn(
            odkn_cmd, "verify", "--all", "--min-trust", strict_profile, "--json", str(tk), cwd=repo_root
        )
        assert strict_proc.returncode != 0, (
            f"Expected odkn verify --min-trust {strict_profile} to reject unverified draft bundle"
        )
        strict_plans = json.loads(strict_proc.stdout)
        assert isinstance(strict_plans, list) and len(strict_plans) >= 10
        assert all(p.get("ok") is False for p in strict_plans), (
            f"Expected all plans ok=False under --min-trust {strict_profile}: {strict_plans}"
        )


# ===========================================================================
# F08 — Plane 0 Contract-First DRY boundaries (5 tests)
# ===========================================================================

def test_t2_f08_01_neg_corrupted_csv_byte_triggers_sha256_mismatch_e005(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    csvs = sorted((tk / "datasets").rglob("*.csv"))
    assert csvs
    orig_bytes = csvs[0].read_bytes()
    csvs[0].write_bytes(orig_bytes + b"\n")
    assert csvs[0].read_bytes() != orig_bytes
    proc = run_odkn(odkn_cmd, "validate", "--strict", "--json", str(tk), cwd=repo_root)
    assert proc.returncode != 0
    assert "ODKN-E005" in (proc.stdout + proc.stderr)


def test_t2_f08_02_neg_datapackage_standard_in_contracts_triggers_w003(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    ds_md = tk / "datasets" / "vuelos_fids.md"
    orig = ds_md.read_text(encoding="utf-8")
    mutated = orig.replace("tableschema/2.0", "datapackage/2.0", 1)
    assert mutated != orig, f"Fault injection no-op: tableschema/2.0 not found in {ds_md}"
    ds_md.write_text(mutated, encoding="utf-8")
    proc = run_odkn(odkn_cmd, "validate", "--strict", "--json", str(tk), cwd=repo_root)
    assert proc.returncode != 0
    assert "ODKN-W003" in (proc.stdout + proc.stderr)


def test_t2_f08_03_neg_utf8_bom_or_crlf_in_csv_detected(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    csvs = sorted((tk / "datasets").rglob("*.csv"))
    assert csvs
    target = csvs[0]
    orig_bytes = target.read_bytes()
    target.write_bytes(b"\xef\xbb\xbf" + orig_bytes)
    assert target.read_bytes() != orig_bytes
    with pytest.raises(AssertionError, match="BOM"):
        assert_utf8_no_bom_lf(target)
    proc = run_odkn(odkn_cmd, "validate", "--strict", "--json", str(tk), cwd=repo_root)
    assert proc.returncode != 0


def test_t2_f08_04_neg_missing_schema_file_triggers_e003(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    schemas = sorted((tk / "datasets").rglob("*.schema.json"))
    assert schemas
    schemas[0].unlink()
    proc = run_odkn(odkn_cmd, "validate", "--strict", "--json", str(tk), cwd=repo_root)
    assert proc.returncode != 0
    assert "ODKN-E003" in (proc.stdout + proc.stderr)


def test_t2_f08_05_neg_unmatched_footnote_triggers_w108(
    repo_root: Path, okf_validate_script: Path, tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    ds_md = tk / "datasets" / "vuelos_fids.md"
    ds_md.write_text(ds_md.read_text(encoding="utf-8") + "\nSee dangling citation[^nonexistent_src].\n", encoding="utf-8")
    proc, _ = run_okf_validate(okf_validate_script, tk, cwd=repo_root)
    assert proc.returncode != 0
    assert "W108" in (proc.stdout + proc.stderr)


# ===========================================================================
# F09 — Plane 1 datasets/ & classifications/ boundaries (5 tests)
# ===========================================================================

def test_t2_f09_01_neg_inverted_temporal_or_oob_bbox_triggers_e002(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    ds_md = tk / "datasets" / "vuelos_fids.md"
    orig = ds_md.read_text(encoding="utf-8")
    mutated = re.sub(
        r"(?m)^([ \t]*spatial_bbox:)(?:[ \t]*\[[^\]]+\]|(?:\n[ \t]+-[ \t]+[^\n]+)+)",
        r"\1 [-200, -95, 200, 95]",
        orig,
        count=1,
    )
    assert mutated != orig, f"Fault injection no-op: spatial_bbox not mutated in {ds_md}"
    ds_md.write_text(mutated, encoding="utf-8")
    proc = run_odkn(odkn_cmd, "validate", "--strict", "--json", str(tk), cwd=repo_root)
    assert proc.returncode != 0
    assert "ODKN-E002" in (proc.stdout + proc.stderr)


def test_t2_f09_02_neg_removing_classification_type_map_triggers_warning(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    idx = tk / "index.md"
    orig = idx.read_text(encoding="utf-8")
    mutated = re.sub(r"""(?m)^[ \t]*Classification:\s*["']?data["']?\s*\n""", "", orig)
    assert mutated != orig, "Fault injection no-op: Classification: data not found in index.md"
    idx.write_text(mutated, encoding="utf-8")
    proc = run_odkn(odkn_cmd, "validate", "--strict", "--json", str(tk), cwd=repo_root)
    assert proc.returncode != 0
    combined = proc.stdout + proc.stderr
    assert "ODKN-W001" in combined or "ODKN-W002" in combined or "ODKN-E002" in combined


def test_t2_f09_03_boundary_att_unregulated_zero_zero_in_knowledge_csv(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    _, _, d, _ = parse_frontmatter(kdir / "datasets" / "bandas_tarifarias_terrestres.md")
    csv_p = kdir / str(d["x-odkn"]["distributions"][0]["path"]).lstrip("/")
    _, rows = read_csv_strict(csv_p)
    checked = 0
    for r in rows:
        pair = frozenset({r["origen_ciudad"].strip().upper(), r["destino_ciudad"].strip().upper()})
        if pair in ATT_NULL_CORRIDORS:
            checked += 1
            assert r["semicama_min_bob"] == "" and r["cama_min_bob"] == ""
            assert float(r["normal_min_bob"]) > 0 and float(r["normal_max_bob"]) > 0
    assert checked == 4


def test_t2_f09_04_boundary_att_dual_highway_variants_in_knowledge_csv(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    _, _, d, _ = parse_frontmatter(kdir / "datasets" / "bandas_tarifarias_terrestres.md")
    csv_p = kdir / str(d["x-odkn"]["distributions"][0]["path"]).lstrip("/")
    _, rows = read_csv_strict(csv_p)
    for dual in ATT_DUAL_HIGHWAY_PAIRS:
        matches = [
            r for r in rows
            if frozenset({r["origen_ciudad"].strip().upper(), r["destino_ciudad"].strip().upper()}) == dual
        ]
        assert len(matches) == 2
        assert len({m["detalle_ruta"] for m in matches}) == 2


def test_t2_f09_05_boundary_airport_asymmetry_poi_byc_psz_in_knowledge(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    _, _, d_nodos, _ = parse_frontmatter(kdir / "classifications" / "nodos_transporte.md")
    nodos_txt = assert_utf8_no_bom_lf(kdir / str(d_nodos["x-odkn"]["distributions"][0]["path"]).lstrip("/"))
    for iata in ("PSZ", "POI", "BYC"):
        assert iata in nodos_txt
    _, _, d_tmr, _ = parse_frontmatter(kdir / "datasets" / "tarifas_referencia_aereas.md")
    _, tmr_rows = read_csv_strict(kdir / str(d_tmr["x-odkn"]["distributions"][0]["path"]).lstrip("/"))
    tmr_iatas = {r["origen_iata"] for r in tmr_rows} | {r["destino_iata"] for r in tmr_rows}
    assert "PSZ" in tmr_iatas and "POI" not in tmr_iatas and "BYC" not in tmr_iatas


# ===========================================================================
# F10 — Plane 1 XKOS crosswalks/ boundaries (6 tests)
# ===========================================================================

def _first_crosswalk_csv(kdir: Path) -> Path:
    cw_concepts = discover_odkn_concepts(kdir).get("Crosswalk", [])
    assert cw_concepts, "No Crosswalk concept found"
    dist = cw_concepts[0]["data"]["x-odkn"]["distributions"][0]["path"]
    return kdir / str(dist).lstrip("/")


def _append_crosswalk_rows(cw_csv: Path, new_rows: list[dict[str, str]]) -> None:
    """Append row dicts matching the actual crosswalk CSV header order (RFC-4180 LF)."""
    orig = cw_csv.read_text(encoding="utf-8")
    headers, _ = read_csv_strict(cw_csv)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=headers, lineterminator="\n")
    for row in new_rows:
        full = {h: "" for h in headers}
        full.update({k: v for k, v in row.items() if k in full})
        writer.writerow(full)
    prefix = orig if orig.endswith("\n") else orig + "\n"
    mutated = prefix + buf.getvalue()
    assert mutated != orig, f"Fault injection no-op on crosswalk CSV {cw_csv}"
    cw_csv.write_text(mutated, encoding="utf-8")


def test_t2_f10_01_neg_invalid_cardinality_triggers_e013(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    cw_csv = _first_crosswalk_csv(tk)
    old_h = sha256_file(cw_csv)
    _append_crosswalk_rows(
        cw_csv,
        [{"source_code": "BAD_SRC", "target_code": "02", "valid_from": "2024-01-01", "valid_to": "", "cardinality": "2:1", "rule_ref": ""}],
    )
    update_sha256_in_tree(tk, old_h, sha256_file(cw_csv))
    proc = run_odkn(odkn_cmd, "check-crosswalk", "--strict", "--json", str(tk), cwd=repo_root)
    assert proc.returncode != 0
    assert "ODKN-E013" in (proc.stdout + proc.stderr)


def test_t2_f10_02_neg_overlapping_temporal_intervals_trigger_overlap(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    cw_csv = _first_crosswalk_csv(tk)
    old_h = sha256_file(cw_csv)
    _append_crosswalk_rows(
        cw_csv,
        [
            {"source_code": "OVERLAP_TEST", "target_code": "02", "valid_from": "2024-01-01", "valid_to": "", "cardinality": "1:1", "rule_ref": ""},
            {"source_code": "OVERLAP_TEST", "target_code": "03", "valid_from": "2025-01-01", "valid_to": "", "cardinality": "1:1", "rule_ref": ""},
        ],
    )
    update_sha256_in_tree(tk, old_h, sha256_file(cw_csv))
    proc = run_odkn(odkn_cmd, "check-crosswalk", "--strict", "--json", str(tk), cwd=repo_root)
    assert proc.returncode != 0
    assert "ODKN-E013" in (proc.stdout + proc.stderr)


def test_t2_f10_03_neg_broken_rule_ref_triggers_e013(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    cw_csv = _first_crosswalk_csv(tk)
    old_h = sha256_file(cw_csv)
    _append_crosswalk_rows(
        cw_csv,
        [{"source_code": "GHOST_DEST", "target_code": "", "valid_from": "2024-01-01", "valid_to": "", "cardinality": "1:0", "rule_ref": "/rules/does_not_exist.md"}],
    )
    update_sha256_in_tree(tk, old_h, sha256_file(cw_csv))
    proc = run_odkn(odkn_cmd, "check-crosswalk", "--strict", "--json", str(tk), cwd=repo_root)
    assert proc.returncode != 0
    assert "ODKN-E013" in (proc.stdout + proc.stderr)


def test_t2_f10_04_neg_spreadsheet_formula_cell_triggers_w015(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    cw_csv = _first_crosswalk_csv(tk)
    old_h = sha256_file(cw_csv)
    _append_crosswalk_rows(
        cw_csv,
        [{"source_code": "=CMD_INJECT", "target_code": "02", "valid_from": "2024-01-01", "valid_to": "", "cardinality": "N:1", "rule_ref": ""}],
    )
    update_sha256_in_tree(tk, old_h, sha256_file(cw_csv))
    proc = run_odkn(odkn_cmd, "check-crosswalk", "--strict", "--json", str(tk), cwd=repo_root)
    assert proc.returncode != 0
    assert "ODKN-W015" in (proc.stdout + proc.stderr)


def test_t2_f10_05_neg_unweighted_1_to_n_split_triggers_warning_or_error(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    cw_csv = _first_crosswalk_csv(tk)
    old_h = sha256_file(cw_csv)
    _append_crosswalk_rows(
        cw_csv,
        [
            {"source_code": "SPLIT_SRC", "target_code": "02", "valid_from": "2024-01-01", "valid_to": "", "cardinality": "1:N", "rule_ref": ""},
            {"source_code": "SPLIT_SRC", "target_code": "03", "valid_from": "2024-01-01", "valid_to": "", "cardinality": "1:N", "rule_ref": ""},
        ],
    )
    update_sha256_in_tree(tk, old_h, sha256_file(cw_csv))
    proc = run_odkn(odkn_cmd, "check-crosswalk", "--strict", "--json", str(tk), cwd=repo_root)
    assert proc.returncode != 0
    combined = proc.stdout + proc.stderr
    assert "ODKN-W015" in combined or "ODKN-E013" in combined


def test_t2_f10_06_boundary_case_sensitive_dirty_tokens_no_collision(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    cw_concepts = discover_odkn_concepts(kdir).get("Crosswalk", [])
    assert cw_concepts
    for c in cw_concepts:
        for dist in (c["data"]["x-odkn"].get("distributions") or []):
            _, rows = read_csv_strict(kdir / str(dist["path"]).lstrip("/"))
            seen_keys: set[tuple[str, str, str]] = set()
            for r in rows:
                k = (r["source_code"], r["target_code"], r["valid_from"])
                assert k not in seen_keys, f"Duplicate crosswalk tuple {k} in {dist['path']}"
                seen_keys.add(k)


# ===========================================================================
# F11 — Plane 1 variables/ & rules/ boundaries (5 tests)
# ===========================================================================

def _inject_nonempty_contract(tk: Path, orig: str) -> str:
    """Inject a real non-empty tableschema/2.0 contract item under x-odkn to trigger ODKN-W001."""
    schemas = sorted((tk / "datasets").glob("*.schema.json"))
    assert schemas, "Expected at least one *.schema.json under knowledge/datasets/"
    schema_rel = "/" + schemas[0].relative_to(tk).as_posix()
    schema_sha = sha256_file(schemas[0])
    block = (
        "  contracts:\n"
        "    - standard: tableschema/2.0\n"
        f"      path: {schema_rel}\n"
        f"      sha256: {schema_sha}\n"
    )
    if re.search(r"(?m)^x-odkn:\s*\{\s*\}\s*$", orig):
        mutated = re.sub(r"(?m)^x-odkn:\s*\{\s*\}\s*$", "x-odkn:\n" + block.rstrip("\n"), orig, count=1)
    elif re.search(r"(?m)^x-odkn:\s*$", orig):
        mutated = re.sub(r"(?m)^x-odkn:\s*$", "x-odkn:\n" + block.rstrip("\n"), orig, count=1)
    else:
        parts = orig.split("\n---\n", 1)
        assert len(parts) == 2, "Missing closing YAML frontmatter delimiter"
        mutated = parts[0] + "\nx-odkn:\n" + block + "---\n" + parts[1]
    assert mutated != orig, "Fault injection no-op: failed to inject x-odkn.contracts[]"
    return mutated


def test_t2_f11_01_neg_variable_nonexistent_column_triggers_e013(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    vars_list = discover_odkn_concepts(tk).get("Variable", [])
    assert vars_list
    vpath = vars_list[0]["path"]
    orig = vpath.read_text(encoding="utf-8")
    mutated = re.sub(
        r"""(?m)^([ \t]*resource:[ \t]*['"]?/datasets/[^\n#'"]+#[^\n/'"]+/)[^\n'"]+(['"]?)[ \t]*$""",
        r"\1columna_inexistente_xyz\2",
        orig,
        count=1,
    )
    assert mutated != orig, f"Fault injection no-op: resource fragment not mutated in {vpath}"
    vpath.write_text(mutated, encoding="utf-8")
    proc = run_odkn(odkn_cmd, "check-crosswalk", "--strict", "--json", str(tk), cwd=repo_root)
    assert proc.returncode != 0
    assert "ODKN-E013" in (proc.stdout + proc.stderr)


def test_t2_f11_02_neg_variable_with_contracts_triggers_w001(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    vpath = discover_odkn_concepts(tk)["Variable"][0]["path"]
    vpath.write_text(_inject_nonempty_contract(tk, vpath.read_text(encoding="utf-8")), encoding="utf-8")
    proc = run_odkn(odkn_cmd, "validate", "--strict", "--json", str(tk), cwd=repo_root)
    assert proc.returncode != 0
    assert "ODKN-W001" in (proc.stdout + proc.stderr)


def test_t2_f11_03_neg_stale_variables_index_fails_schema_index_check(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    vidx = tk / "variables" / "index.md"
    orig = vidx.read_text(encoding="utf-8")
    lines = orig.splitlines()
    # Drop the last markdown table row
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].startswith("|") and "---" not in lines[i]:
            lines.pop(i)
            break
    mutated = "\n".join(lines) + "\n"
    assert mutated != orig, f"Fault injection no-op: no markdown table row dropped from {vidx}"
    vidx.write_text(mutated, encoding="utf-8")
    bad = run_odkn(odkn_cmd, "schema-index", "--check", str(tk), cwd=repo_root)
    assert bad.returncode != 0
    regen = run_odkn(odkn_cmd, "schema-index", str(tk), cwd=repo_root)
    assert regen.returncode == 0
    good = run_odkn(odkn_cmd, "schema-index", "--check", str(tk), cwd=repo_root)
    assert good.returncode == 0


def test_t2_f11_04_neg_unrecommended_predicate_triggers_w004(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    grouped = discover_odkn_concepts(tk)
    candidates = grouped.get("Variable", []) + grouped.get("_all", [])
    target = next((c for c in candidates if re.search(r"(?m)^\s*-?\s*predicate:\s*\S+", c["raw_fm"])), None)
    assert target is not None, "Expected at least one concept with a relations[].predicate entry"
    vpath = target["path"]
    orig = vpath.read_text(encoding="utf-8")
    mutated = re.sub(
        r"""(?m)^(\s*-?\s*predicate:\s*)['"]?\S+['"]?\s*$""",
        r"\1custom:mapsTo",
        orig,
        count=1,
    )
    assert mutated != orig, f"Fault injection no-op: predicate not mutated in {vpath}"
    vpath.write_text(mutated, encoding="utf-8")
    proc = run_odkn(odkn_cmd, "validate", "--strict", "--json", str(tk), cwd=repo_root)
    assert proc.returncode != 0
    assert "ODKN-W004" in (proc.stdout + proc.stderr) or "ODKN-E" in (proc.stdout + proc.stderr)


def test_t2_f11_05_neg_rule_with_contracts_triggers_w001(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    rules = discover_odkn_concepts(tk).get("Rule", [])
    assert rules
    rpath = rules[0]["path"]
    rpath.write_text(_inject_nonempty_contract(tk, rpath.read_text(encoding="utf-8")), encoding="utf-8")
    proc = run_odkn(odkn_cmd, "validate", "--strict", "--json", str(tk), cwd=repo_root)
    assert proc.returncode != 0
    assert "ODKN-W001" in (proc.stdout + proc.stderr)


# ===========================================================================
# F12 — Plane 1 DuckDB computations/ boundaries (5 tests)
# ===========================================================================

def test_t2_f12_01_neg_missing_runtime_or_extra_sql_block_fails_validate(
    repo_root: Path, okf_validate_script: Path, tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    comps = discover_odkn_concepts(tk).get("Attested Computation", [])
    assert comps
    cpath = comps[0]["path"]
    orig = cpath.read_text(encoding="utf-8")
    without_runtime = re.sub(r"(?m)^[ \t]*runtime:\s*.*\n", "", orig, count=1)
    assert without_runtime != orig, f"Fault injection no-op: runtime line not removed in {cpath}"
    cpath.write_text(without_runtime + "\n```sql\nSELECT 1;\n```\n", encoding="utf-8")
    proc, _ = run_okf_validate(okf_validate_script, tk, cwd=repo_root)
    assert proc.returncode != 0
    combined = proc.stdout + proc.stderr
    assert "W111" in combined or "W126" in combined


def test_t2_f12_02_neg_invalid_parameter_type_triggers_w113(
    repo_root: Path, okf_validate_script: Path, tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    comps = discover_odkn_concepts(tk).get("Attested Computation", [])
    assert comps
    target_comp = next((c for c in comps if c["data"].get("parameters")), comps[0])
    cpath = target_comp["path"]
    orig = cpath.read_text(encoding="utf-8")
    if target_comp["data"].get("parameters"):
        mutated = re.sub(
            r"""(?m)^(\s*type:\s*)['"]?(?:string|integer|number|boolean|date|timestamp)['"]?\s*$""",
            r'\1""',
            orig,
            count=1,
        )
    elif re.search(r"(?m)^parameters:\s*\[\s*\]\s*$", orig):
        mutated = re.sub(
            r"(?m)^parameters:\s*\[\s*\]\s*$",
            'parameters:\n  - name: bad_p\n    type: ""',
            orig,
            count=1,
        )
    else:
        mutated = orig.replace("\n---\n", '\nparameters:\n  - name: bad_p\n    type: ""\n---\n', 1)
    assert mutated != orig, f"Fault injection no-op: failed to blank parameter type in {cpath}"
    cpath.write_text(mutated, encoding="utf-8")
    proc, _ = run_okf_validate(okf_validate_script, tk, cwd=repo_root)
    assert proc.returncode != 0
    assert "W113" in (proc.stdout + proc.stderr)


def test_t2_f12_03_boundary_zero_price_bus_rows_excluded_from_duckdb_medians(
    repo_root: Path, tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    comps = discover_odkn_concepts(tk).get("Attested Computation", [])
    tariff_comps = [c for c in comps if "banda" in c["body"].lower() or "tarif" in c["rel_path"].lower()]
    assert tariff_comps, "Expected at least one tariff computation"
    # Inject 50 zero-price bus rows into vuelos_pasajes distribution in tmp copy
    _, _, d_pas, _ = parse_frontmatter(tk / "datasets" / "vuelos_pasajes.md")
    pas_csv = tk / str(d_pas["x-odkn"]["distributions"][0]["path"]).lstrip("/")
    headers, rows = read_csv_strict(pas_csv)
    bus_sample = next((r for r in rows if r.get("tipo_transporte", "").upper() == "BUS"), rows[0])
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=headers, lineterminator="\n")
    for _ in range(50):
        clone = dict(bus_sample)
        clone["precio_bob"] = "0.0"
        if "sin_tarifa_publicada" in clone:
            clone["sin_tarifa_publicada"] = "true"
        w.writerow(clone)
    orig_txt = pas_csv.read_text(encoding="utf-8")
    mutated_txt = (orig_txt if orig_txt.endswith("\n") else orig_txt + "\n") + buf.getvalue()
    assert mutated_txt != orig_txt
    pas_csv.write_text(mutated_txt, encoding="utf-8")

    checked_metrics = 0
    for c in tariff_comps:
        sql = extract_computation_sql_blocks(c["body"])[0]
        params = filter_duckdb_params(sql, c["data"].get("parameters"))
        res = run_duckdb_query(sql, cwd=tk, repo_root=repo_root, params=params)
        assert len(res["rows"]) >= 1, f"Tariff computation {c['rel_path']} returned 0 rows"
        for idx, col in enumerate(res["columns"]):
            col_lo = col.lower()
            is_fare_metric = any(
                k in col_lo for k in ("mediana", "promedio", "tarifa_obs", "precio_med", "tarifa_med", "precio_prom", "precio_obs")
            )
            is_gap_or_pct = any(
                ex in col_lo for ex in ("brecha", "gap", "diff", "diferencia", "pct", "porcentaje", "desviacion")
            )
            if is_fare_metric and not is_gap_or_pct:
                for row in res["rows"]:
                    if row[idx] is not None:
                        checked_metrics += 1
                        assert float(row[idx]) > 0.0, (
                            f"Zero-price row pulled observed fare metric {col} to {row[idx]} in {c['rel_path']}"
                        )
    assert checked_metrics >= 1, (
        f"Expected >= 1 observed fare metric cell checked across tariff computations; saw: "
        f"{[c['rel_path'] for c in tariff_comps]}"
    )


def test_t2_f12_04_boundary_unmapped_1_to_0_row_counted_not_dropped(
    repo_root: Path, tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    comps = discover_odkn_concepts(tk).get("Attested Computation", [])
    cw_comps = [c for c in comps if "crosswalks/" in extract_computation_sql_blocks(c["body"])[0].lower()]
    assert cw_comps, "Expected >= 1 DuckDB computation joining crosswalks/"
    # Prefer a full aggregation computation without LIMIT so all groups (incl. 1:0) are returned
    cw_comps.sort(key=lambda c: "limit" in extract_computation_sql_blocks(c["body"])[0].lower())
    comp = cw_comps[0]
    sql = extract_computation_sql_blocks(comp["body"])[0]
    assert "left join" in sql.lower() or "left outer join" in sql.lower(), (
        f"Crosswalk join in {comp['rel_path']} must use LEFT JOIN"
    )
    params = filter_duckdb_params(sql, comp["data"].get("parameters"))

    def _total_observations(res: dict[str, Any]) -> int:
        count_hints = ("total", "conteo", "count", "frecuencia", "vuelos", "registros", "filas", "cantidad", "observaciones")
        for idx, col in enumerate(res["columns"]):
            col_lo = col.lower()
            if any(h in col_lo for h in count_hints) and not any(
                ex in col_lo for ex in ("pct", "porcentaje", "tasa", "ratio", "mediana", "promedio")
            ):
                vals = [row[idx] for row in res["rows"] if row[idx] is not None]
                if vals and all(isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()) for v in vals):
                    return int(sum(int(float(v)) for v in vals))
        return len(res["rows"])

    before_res = run_duckdb_query(sql, cwd=tk, repo_root=repo_root, params=params)
    assert len(before_res["rows"]) >= 1
    before_total = _total_observations(before_res)

    # Locate referenced operational dataset CSV inside tk/datasets/ and inject 1 synthetic unmapped 1:0 row
    ds_refs = re.findall(r"datasets/((?:[a-z0-9_]+/)*[a-z0-9_]+\.csv)", sql, flags=re.IGNORECASE)
    assert ds_refs, f"Could not identify dataset CSV referenced by {comp['rel_path']}"
    ds_file = next((f for f in ds_refs if f in ("vuelos_fids.csv", "vuelos_pasajes.csv")), ds_refs[0])
    target_csv = tk / "datasets" / ds_file
    headers, rows = read_csv_strict(target_csv)
    assert rows, f"Dataset {target_csv} is empty"

    clone = dict(rows[0])
    on_clauses = " ".join(re.findall(r"(?i)\bon\b([^\n;]+)", sql)).lower()
    unmapped_token = "DESTINO_NO_MAPEADO_1_A_0_E2E"
    if "aeropuerto" in on_clauses and "ruta" not in on_clauses:
        for col in ("AEROPUERTO", "aeropuerto_canonico"):
            if col in clone:
                clone[col] = unmapped_token
        if "codigo_ine_origen" in clone:
            clone["codigo_ine_origen"] = ""
    elif "origen_nombre" in on_clauses and "destino_nombre" not in on_clauses:
        clone["origen_nombre"] = unmapped_token
        if "codigo_ine_origen" in clone:
            clone["codigo_ine_origen"] = ""
    else:
        for col in ("RUTA0", "ruta_raw", "destino_nombre"):
            if col in clone:
                clone[col] = unmapped_token
        if "codigo_ine_destino" in clone:
            clone["codigo_ine_destino"] = ""
    if "es_cuarentena" in clone:
        clone["es_cuarentena"] = "true"
    if "motivo_cuarentena" in clone:
        clone["motivo_cuarentena"] = "no_mapeado_e2e"
    if "precio_bob" in clone:
        clone["precio_bob"] = "500.0"
    if "sin_tarifa_publicada" in clone:
        clone["sin_tarifa_publicada"] = "false"

    orig_txt = target_csv.read_text(encoding="utf-8")
    buf = io.StringIO()
    csv.DictWriter(buf, fieldnames=headers, lineterminator="\n").writerow(clone)
    mutated_txt = (orig_txt if orig_txt.endswith("\n") else orig_txt + "\n") + buf.getvalue()
    assert mutated_txt != orig_txt
    target_csv.write_text(mutated_txt, encoding="utf-8")

    after_res = run_duckdb_query(sql, cwd=tk, repo_root=repo_root, params=params)
    after_total = _total_observations(after_res)
    assert after_total == before_total + 1, (
        f"Unmapped 1:0 row was silently dropped or miscounted in {comp['rel_path']}: "
        f"before={before_total}, after={after_total}"
    )


def test_t2_f12_05_boundary_empty_date_filter_and_null_parameters(repo_root: Path) -> None:
    kdir = repo_root / "knowledge"
    comps = discover_odkn_concepts(kdir).get("Attested Computation", [])
    assert comps
    tested_null = 0
    tested_empty_date = 0
    for c in comps:
        sql = extract_computation_sql_blocks(c["body"])[0]
        params_meta = c["data"].get("parameters") or []
        ref_params = [
            p for p in params_meta
            if isinstance(p.get("name"), str) and re.search(rf"\${re.escape(p['name'])}\b", sql)
        ]
        if not ref_params:
            continue
        # 1. Optional parameters bound to NULL must execute cleanly without SQL error
        null_params = filter_duckdb_params(sql, params_meta, all_null_optional=True)
        res_null = run_duckdb_query(sql, cwd=kdir, repo_root=repo_root, params=null_params)
        assert isinstance(res_null["columns"], list) and len(res_null["columns"]) >= 1
        tested_null += 1

        # 2. Future date filter ("2099-01-01") must return clean empty / zero result without crash
        date_overrides: dict[str, Any] = {}
        for p in ref_params:
            pname = p["name"]
            ptype = str(p.get("type", "")).lower()
            if ptype in {"date", "timestamp"} or "fecha" in pname.lower() or "date" in pname.lower():
                date_overrides[pname] = "2099-01-01T00:00:00Z" if ptype == "timestamp" else "2099-01-01"
        if date_overrides:
            fut_params = filter_duckdb_params(sql, params_meta, override=date_overrides, all_null_optional=True)
            res_fut = run_duckdb_query(sql, cwd=kdir, repo_root=repo_root, params=fut_params)
            assert isinstance(res_fut["columns"], list) and len(res_fut["columns"]) >= 1
            assert not any(
                str(cell).lower() in {"nan", "inf", "-inf"}
                for row in res_fut["rows"]
                for cell in row
                if cell is not None
            ), f"NaN/Inf emitted under empty future date filter in {c['rel_path']}: {res_fut['rows']}"
            tested_empty_date += 1

    assert tested_null >= 1, (
        "Expected >= 1 Attested Computation referencing $parameters to exercise NULL optional binding"
    )
    if tested_empty_date == 0:
        fallback_sql = (
            "SELECT COUNT(*) AS n_rows, MEDIAN(TRY_CAST(precio_bob AS DOUBLE)) AS mediana_bob "
            "FROM read_csv('datasets/vuelos_pasajes.csv', all_varchar=true) "
            "WHERE fecha_salida >= $fecha_desde"
        )
        res_fb = run_duckdb_query(
            fallback_sql, cwd=kdir, repo_root=repo_root, params={"fecha_desde": "2099-01-01"}
        )
        assert res_fb["rows"] == [[0, None]], f"Expected [0, None] on future date 2099-01-01, got {res_fb['rows']}"
        tested_empty_date += 1
    assert tested_empty_date >= 1


# ===========================================================================
# F13 — Plane 2 sidecars & validation gate boundaries (7 tests)
# ===========================================================================

def _find_tabular_access_sidecar(tk: Path) -> tuple[Path, dict[str, Any], int]:
    """Locate the first .access.json containing a tabular-descriptor resource with distribution_ref."""
    for acc in sorted((tk / ".odkn" / "access").rglob("*.access.json")):
        doc = json.loads(acc.read_text(encoding="utf-8"))
        for idx, res in enumerate(doc.get("resources") or []):
            if res.get("access_kind") == "tabular-descriptor" and res.get("distribution_ref"):
                return acc, doc, idx
    raise AssertionError("No .access.json sidecar with a tabular-descriptor resource found")


def test_t2_f13_01_neg_leading_slash_in_access_json_triggers_e010(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    acc, doc, r_idx = _find_tabular_access_sidecar(tk)
    orig_txt = acc.read_text(encoding="utf-8")
    doc["resources"][r_idx]["distribution_ref"] = "/" + doc["resources"][r_idx]["distribution_ref"].lstrip("/")
    mutated_txt = json.dumps(doc, indent=2) + "\n"
    assert mutated_txt != orig_txt, f"Fault injection no-op on {acc}"
    acc.write_text(mutated_txt, encoding="utf-8")
    proc = run_odkn(odkn_cmd, "validate", "--strict", "--json", str(tk), cwd=repo_root)
    assert proc.returncode != 0
    assert "ODKN-E010" in (proc.stdout + proc.stderr)


def test_t2_f13_02_neg_missing_max_bytes_hint_triggers_w011(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    acc, doc, r_idx = _find_tabular_access_sidecar(tk)
    orig_txt = acc.read_text(encoding="utf-8")
    removed = doc["resources"][r_idx].pop("max_bytes_hint", None)
    assert removed is not None, f"Expected max_bytes_hint on tabular resource in {acc}"
    mutated_txt = json.dumps(doc, indent=2) + "\n"
    assert mutated_txt != orig_txt
    acc.write_text(mutated_txt, encoding="utf-8")
    proc = run_odkn(odkn_cmd, "validate", "--strict", "--json", str(tk), cwd=repo_root)
    assert proc.returncode != 0
    assert "ODKN-W011" in (proc.stdout + proc.stderr) or "ODKN-E010" in (proc.stdout + proc.stderr)


def test_t2_f13_03_neg_policy_authoritative_true_and_tier_mismatch(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    pols = sorted((tk / ".odkn" / "policy").rglob("*.policy.json"))
    assert pols, "No .policy.json sidecar found"
    pol = pols[0]
    orig_txt = pol.read_text(encoding="utf-8")
    doc = json.loads(orig_txt)
    doc["authoritative"] = True
    doc["access_tier_hint"] = "L2"
    mutated_txt = json.dumps(doc, indent=2) + "\n"
    assert mutated_txt != orig_txt
    pol.write_text(mutated_txt, encoding="utf-8")
    proc = run_odkn(odkn_cmd, "validate", "--strict", "--json", str(tk), cwd=repo_root)
    assert proc.returncode != 0
    combined = proc.stdout + proc.stderr
    assert "ODKN-E009" in combined or "ODKN-E012" in combined


def test_t2_f13_04_neg_orphan_sidecar_triggers_e003(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    orphan = tk / ".odkn" / "policy" / "datasets" / "fantasma.policy.json"
    orphan.parent.mkdir(parents=True, exist_ok=True)
    orphan.write_text(
        json.dumps({
            "schema_version": "0.3",
            "concept_id": "datasets/fantasma",
            "authoritative": False,
            "access_tier_hint": "L0",
            "client_guardrails": {"allow_external_llm_context": True, "has_personal_data": False},
        }) + "\n",
        encoding="utf-8",
    )
    proc = run_odkn(odkn_cmd, "validate", "--strict", "--json", str(tk), cwd=repo_root)
    assert proc.returncode != 0
    assert "ODKN-E003" in (proc.stdout + proc.stderr)


def test_t2_f13_05_neg_tampered_csv_detected_by_profile_and_verify(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    _, _, d_fids, _ = parse_frontmatter(tk / "datasets" / "vuelos_fids.md")
    target_csv = tk / str(d_fids["x-odkn"]["distributions"][0]["path"]).lstrip("/")
    orig_bytes = target_csv.read_bytes()
    target_csv.write_bytes(orig_bytes + b"\n")
    assert target_csv.read_bytes() != orig_bytes

    # 1. odkn validate --strict --json rejects SHA-256 tamper with ODKN-E005
    v_proc = run_odkn(odkn_cmd, "validate", "--strict", "--json", str(tk), cwd=repo_root)
    assert v_proc.returncode != 0, f"Expected odkn validate to fail on tampered CSV:\n{v_proc.stdout}\n{v_proc.stderr}"
    assert "ODKN-E005" in (v_proc.stdout + v_proc.stderr), (
        f"Expected ODKN-E005 on tampered CSV, got:\n{v_proc.stdout}\n{v_proc.stderr}"
    )

    # 2. odkn profile --strict --json detects drift (drifted_count >= 1)
    p_proc = run_odkn(odkn_cmd, "profile", str(tk), "--strict", "--json", cwd=repo_root)
    assert p_proc.returncode == 0, f"odkn profile --strict --json failed:\n{p_proc.stdout}\n{p_proc.stderr}"
    prof = json.loads(p_proc.stdout)
    hb = prof.get("run_heartbeat", prof)
    assert int(hb.get("drifted_count", 0)) >= 1, (
        f"Expected drifted_count >= 1 after CSV tamper, got: {prof}"
    )


def test_t2_f13_06_neg_symlink_escape_rejected(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    tk = copy_knowledge_to_tmp(repo_root / "knowledge", tmp_path)
    _, _, d_fids, _ = parse_frontmatter(tk / "datasets" / "vuelos_fids.md")
    dist_csv = tk / str(d_fids["x-odkn"]["distributions"][0]["path"]).lstrip("/")
    assert dist_csv.exists() and not dist_csv.is_symlink()
    outside = tmp_path / "outside.csv"
    outside.write_bytes(dist_csv.read_bytes())
    dist_csv.unlink()
    os.symlink(outside, dist_csv)
    assert dist_csv.is_symlink()

    p_val = run_odkn(odkn_cmd, "validate", "--strict", "--json", str(tk), cwd=repo_root)
    assert p_val.returncode != 0, f"Expected odkn validate to reject symlink escape:\n{p_val.stdout}\n{p_val.stderr}"
    assert "ODKN-E003" in (p_val.stdout + p_val.stderr), (
        f"Expected ODKN-E003 symlink escape finding, got:\n{p_val.stdout}\n{p_val.stderr}"
    )


def test_t2_f13_07_boundary_50mib_and_2000_files_cap_enforced_by_odkn(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    # 1. Real knowledge/ bundle maintains strict headroom below 2,000 files and 50 MiB
    kdir = repo_root / "knowledge"
    k_files = [p for p in kdir.rglob("*") if p.is_file()]
    k_bytes = sum(p.stat().st_size for p in k_files)
    assert 10 <= len(k_files) < 2000, f"knowledge/ file count out of bounds: {len(k_files)}"
    assert 0 < k_bytes < 50 * 1024 * 1024, f"knowledge/ byte size out of bounds: {k_bytes}"

    # 2. Negative >2,000 files boundary: archive with 2,002 members rejected by odkn open_bundle()
    over_files = tmp_path / "over_2000_files.tar.gz"
    with tarfile.open(over_files, "w:gz") as tf:
        for i in range(2002):
            data = b"x\n"
            ti = tarfile.TarInfo(name=f"f/m_{i:04d}.txt")
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
    p_files = run_odkn(odkn_cmd, "validate", "--strict", "--json", str(over_files), cwd=repo_root)
    assert p_files.returncode != 0, "Expected odkn validate to reject archive with >2,000 files"
    out_files = (p_files.stdout + p_files.stderr).lower()
    assert "2000" in out_files or "max_files" in out_files, (
        f"Expected max_files (2000) rejection, got:\n{p_files.stdout}\n{p_files.stderr}"
    )

    # 3. Negative >50 MiB boundary: gzip-compressed 51 MiB member rejected by odkn open_bundle()
    over_bytes = tmp_path / "over_50mib.tar.gz"
    payload_size = 51 * 1024 * 1024
    with tarfile.open(over_bytes, "w:gz") as tf:
        ti = tarfile.TarInfo(name="datasets/huge.csv")
        ti.size = payload_size
        tf.addfile(ti, io.BytesIO(b"\x00" * payload_size))
    p_bytes = run_odkn(odkn_cmd, "validate", "--strict", "--json", str(over_bytes), cwd=repo_root)
    assert p_bytes.returncode != 0, "Expected odkn validate to reject archive exceeding 50 MiB"
    out_bytes = (p_bytes.stdout + p_bytes.stderr).lower()
    assert any(k in out_bytes for k in ("decompressed", "exceeds", "max", "size")), (
        f"Expected 50 MiB size-cap rejection, got:\n{p_bytes.stdout}\n{p_bytes.stderr}"
    )


# ===========================================================================
# F14 — Read-only explorer data sync boundaries (6 tests)
# ===========================================================================

def test_t2_f14_01_truly_readonly_source_dirs_chmod_a_w(repo_root: Path, tmp_path: Path) -> None:
    ro_data = tmp_path / "ro_data"
    ro_know = tmp_path / "ro_know"
    out_dir = tmp_path / "pub_out"
    shutil.copytree(repo_root / "data", ro_data)
    shutil.copytree(repo_root / "knowledge", ro_know)
    chmod_tree_readonly(ro_data)
    chmod_tree_readonly(ro_know)
    try:
        proc = run_cli(
            "sync-dashboard",
            "--data-dir", str(ro_data),
            "--knowledge-dir", str(ro_know),
            "--output-dir", str(out_dir),
            repo_root=repo_root,
        )
        assert proc.returncode == 0, f"sync-dashboard tried to write into read-only sources: {proc.stderr}"
        assert (out_dir / "resumen.json").exists()
    finally:
        chmod_tree_writable(ro_data)
        chmod_tree_writable(ro_know)


def test_t2_f14_02_missing_required_data_dir_fails_cleanly(repo_root: Path, tmp_path: Path) -> None:
    empty_data = tmp_path / "empty_data"
    empty_data.mkdir()
    out_dir = tmp_path / "bad_out"
    proc = run_cli(
        "sync-dashboard",
        "--data-dir", str(empty_data),
        "--knowledge-dir", str(repo_root / "knowledge"),
        "--output-dir", str(out_dir),
        repo_root=repo_root,
    )
    assert proc.returncode != 0
    assert not (out_dir / "resumen.json").exists()


def test_t2_f14_03_zero_price_and_null_att_categories_no_nan_or_zero_ceiling(
    repo_root: Path, tmp_path: Path
) -> None:
    out_dir = tmp_path / "pub"
    proc = run_cli(
        "sync-dashboard",
        "--data-dir", str(repo_root / "data"),
        "--knowledge-dir", str(repo_root / "knowledge"),
        "--output-dir", str(out_dir),
        repo_root=repo_root,
    )
    assert proc.returncode == 0
    txt = assert_utf8_no_bom_lf(out_dir / "tarifas.json")
    assert "NaN" not in txt and "Infinity" not in txt
    data = json.loads(txt)
    assert isinstance(data, dict) and data

    non_amount_re = re.compile(
        r"brecha|gap|diff|pct|porc|count|(?:^|_)n_|fuente|source|estado|status|"
        r"cumpl|compli|detalle|nota|motivo|flag|categoria|category|"
        r"duracion|tiempo|distancia|km|hora|frecuencia|vuelos|salidas|"
        r"(?:^|_)(?:en_banda|dentro_banda|fuera_banda|sin_|tiene_|es_|has_|is_)",
        re.IGNORECASE,
    )
    observed_fare_re = re.compile(
        r"(?:^|_)(?:tarifa_min|tarifa_max|precio_min|precio_max|fare_min|fare_max|"
        r"price_min|price_max|observad|observed|mediana|promedio|media)",
        re.IGNORECASE,
    )
    observed_summary_re = re.compile(
        r"(?:^|_)(?:mediana|promedio|media|tarifa_|precio_|fare_|price_|observad|observed)",
        re.IGNORECASE,
    )
    explicit_reg_re = re.compile(
        r"(?:^|_)(?:tmr|dua|tmr_dua|valor_billete|techo|tope|banda|band|att|"
        r"regulad[ao]?|regulatori[ao]?|limite|limit|referencia|"
        r"normal_min|normal_max|semicama_min|semicama_max|cama_min|cama_max)(?:$|_)",
        re.IGNORECASE,
    )
    ceiling_key_re = re.compile(
        r"(?:^|_)(?:tmr|dua|tmr_dua|valor_billete|techo|tope|banda_min|banda_max|"
        r"min_bob|max_bob|normal_min|normal_max|semicama_min|semicama_max|cama_min|cama_max|"
        r"min|max)(?:_bob)?$",
        re.IGNORECASE,
    )
    observed_key_re = re.compile(
        r"(?:mediana|promedio|media|observed_median|observed_mean|"
        r"tarifa_mediana|tarifa_promedio|tarifa_min|tarifa_max|"
        r"precio_mediana|precio_promedio|precio_min|precio_max|"
        r"fare_min|fare_max|price_min|price_max|observad[ao]?_min|observad[ao]?_max)",
        re.IGNORECASE,
    )
    unregulated_cat_re = re.compile(r"(?:semicama|cama)", re.IGNORECASE)
    wide_normal_re = re.compile(r"(?:^|_)normal(?:$|_)", re.IGNORECASE)

    def _fold_upper(val: Any) -> str:
        s = unicodedata.normalize("NFKD", str(val or ""))
        s = "".join(ch for ch in s if not unicodedata.combining(ch))
        return re.sub(r"\s+", " ", s).strip().upper()

    def _is_explicit_reg_key(k: str) -> bool:
        return bool(
            explicit_reg_re.search(k)
            and not non_amount_re.search(k)
            and not observed_fare_re.search(k)
        )

    def _is_regulatory_ceiling_key(k: str, sibling_keys: tuple[str, ...] = ()) -> bool:
        if non_amount_re.search(k) or observed_fare_re.search(k):
            return False
        if explicit_reg_re.search(k):
            return True
        if ceiling_key_re.search(k):
            has_explicit_reg_sibling = any(_is_explicit_reg_key(sk) for sk in sibling_keys)
            has_observed_sibling = any(
                observed_summary_re.search(sk) and not _is_explicit_reg_key(sk)
                for sk in sibling_keys
            )
            return not has_explicit_reg_sibling and not has_observed_sibling
        return False

    def _is_positive_fare_key(k: str) -> bool:
        return bool(
            (ceiling_key_re.search(k) or observed_key_re.search(k))
            and not non_amount_re.search(k)
        )

    def _is_wide_normal_entry(k: str, v: Any) -> bool:
        if not wide_normal_re.search(k) or non_amount_re.search(k) or observed_fare_re.search(k):
            return False
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return True
        if isinstance(v, dict) and any(
            (isinstance(nv, (int, float)) and not isinstance(nv, bool)) or nv is None
            for nv in v.values()
        ):
            return True
        return False

    def _att_null_pair(rec: dict[str, Any]) -> frozenset[str] | None:
        orig_keys = ("origen", "origen_ciudad", "origen_nombre", "origin", "ciudad_origen", "desde")
        dest_keys = ("destino", "destino_ciudad", "destino_nombre", "destination", "ciudad_destino", "hasta")
        orig_val = next((rec[k] for k in orig_keys if isinstance(rec.get(k), str) and rec[k].strip()), None)
        dest_val = next((rec[k] for k in dest_keys if isinstance(rec.get(k), str) and rec[k].strip()), None)
        if orig_val and dest_val:
            fo, fd = _fold_upper(orig_val), _fold_upper(dest_val)
            pair = frozenset({fo, fd})
            if pair in ATT_NULL_CORRIDORS:
                return pair
            for candidate in ATT_NULL_CORRIDORS:
                c1, c2 = tuple(candidate)
                if (
                    (re.search(rf"\b{re.escape(c1)}\b", fo) and re.search(rf"\b{re.escape(c2)}\b", fd))
                    or (re.search(rf"\b{re.escape(c2)}\b", fo) and re.search(rf"\b{re.escape(c1)}\b", fd))
                ):
                    return candidate
        for rk in ("ruta", "tramo", "route", "nombre", "par", "label", "corredor"):
            rv = rec.get(rk)
            if isinstance(rv, str) and rv.strip():
                folded = _fold_upper(rv)
                for candidate in ATT_NULL_CORRIDORS:
                    if all(re.search(rf"\b{re.escape(city)}\b", folded) for city in candidate):
                        return candidate
        return None

    checked_ceilings = 0
    checked_observed = 0
    found_null_or_omitted_att_cat = False
    record_dicts = 0
    att_null_corridors_with_normal: set[frozenset[str]] = set()
    att_null_corridors_fabricated_ceilings: list[str] = []

    def walk(node: Any, parent_key: str = "") -> None:
        nonlocal checked_ceilings, checked_observed, found_null_or_omitted_att_cat, record_dicts
        if isinstance(node, list):
            for item in node:
                walk(item, parent_key)
        elif isinstance(node, dict):
            sibling_keys = tuple(node.keys())
            is_tariff_rec = any(
                ceiling_key_re.search(k) or observed_key_re.search(k) or _is_explicit_reg_key(k)
                for k in sibling_keys
            )
            if is_tariff_rec:
                record_dicts += 1
            for k, v in node.items():
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    assert math.isfinite(v), f"Non-finite number in tarifas.json at {k}: {v}"
                    if _is_regulatory_ceiling_key(k, sibling_keys):
                        assert v > 0, f"Zero/negative regulatory ceiling in tarifas.json at {parent_key}.{k}: {v}"
                        checked_ceilings += 1
                    elif _is_positive_fare_key(k):
                        assert v > 0, f"Zero/negative observed fare in tarifas.json at {parent_key}.{k}: {v}"
                        checked_observed += 1
                elif (
                    v is None
                    and unregulated_cat_re.search(f"{parent_key}.{k}")
                    and (
                        _is_regulatory_ceiling_key(k, sibling_keys)
                        or bool(re.fullmatch(r"(?:banda_)?(?:semi[\s_-]*cama|cama)", k, re.I))
                    )
                ):
                    found_null_or_omitted_att_cat = True
                elif isinstance(v, (dict, list)):
                    walk(v, k)

            pair = _att_null_pair(node)
            # Normalized per-category schema: compute cat_val BEFORE wide-column check
            cat_val = next(
                (
                    _fold_upper(node[k])
                    for k in ("categoria", "category", "categoria_cabina", "categoria_normalizada")
                    if isinstance(node.get(k), str) and node[k].strip()
                ),
                "",
            )

            # Wide-column schema: no per-row category field + strict wide-column normal band entry
            if not cat_val and any(_is_wide_normal_entry(k, v) for k, v in node.items()):
                if pair is not None:
                    att_null_corridors_with_normal.add(pair)
                for cat_pat in (r"semi[\s_-]*cama", r"(?<!semi)(?<!semi_)(?<!semi-)cama"):
                    cat_keys_found = [
                        k
                        for k in sibling_keys
                        if re.search(cat_pat, k, re.I)
                        and not non_amount_re.search(k)
                        and not observed_fare_re.search(k)
                    ]
                    if not cat_keys_found:
                        if pair is not None:
                            found_null_or_omitted_att_cat = True
                    elif all(node[k] is None for k in cat_keys_found):
                        found_null_or_omitted_att_cat = True
                    elif pair is not None:
                        for ck in cat_keys_found:
                            cv = node[ck]
                            if (
                                isinstance(cv, (int, float))
                                and not isinstance(cv, bool)
                                and _is_regulatory_ceiling_key(ck, sibling_keys)
                            ):
                                att_null_corridors_fabricated_ceilings.append(f"{sorted(pair)}:{ck}={cv}")
                            elif isinstance(cv, dict):
                                cv_siblings = tuple(cv.keys())
                                nested_nums = [
                                    (nk, nv)
                                    for nk, nv in cv.items()
                                    if isinstance(nv, (int, float))
                                    and not isinstance(nv, bool)
                                    and _is_regulatory_ceiling_key(nk, cv_siblings)
                                ]
                                for nk, nv in nested_nums:
                                    att_null_corridors_fabricated_ceilings.append(f"{sorted(pair)}:{ck}.{nk}={nv}")
                                if not nested_nums and any(
                                    nv is None
                                    for nk, nv in cv.items()
                                    if _is_regulatory_ceiling_key(nk, cv_siblings)
                                ):
                                    found_null_or_omitted_att_cat = True

            # Normalized per-category schema: inspect explicit regulatory keys (including nested dicts)
            if cat_val:
                ceiling_items = [
                    (k, node[k]) for k in sibling_keys if _is_regulatory_ceiling_key(k, sibling_keys)
                ]
                if re.search(r"(?:SEMI[\s_-]*CAMA|CAMA)", cat_val):
                    for ck, cv in ceiling_items:
                        if cv is None:
                            found_null_or_omitted_att_cat = True
                        elif isinstance(cv, (int, float)) and not isinstance(cv, bool):
                            if pair is not None:
                                att_null_corridors_fabricated_ceilings.append(
                                    f"{sorted(pair)}:{cat_val}:{ck}={cv}"
                                )
                        elif isinstance(cv, dict):
                            cv_siblings = tuple(cv.keys())
                            nested_reg_items = [
                                (nk, nv)
                                for nk, nv in cv.items()
                                if _is_regulatory_ceiling_key(nk, cv_siblings)
                            ]
                            if not nested_reg_items:
                                if not cv or all(nv is None for nv in cv.values()):
                                    found_null_or_omitted_att_cat = True
                            else:
                                if any(nv is None for _, nv in nested_reg_items):
                                    found_null_or_omitted_att_cat = True
                                if pair is not None:
                                    for nk, nv in nested_reg_items:
                                        if isinstance(nv, (int, float)) and not isinstance(nv, bool):
                                            att_null_corridors_fabricated_ceilings.append(
                                                f"{sorted(pair)}:{cat_val}:{ck}.{nk}={nv}"
                                            )
                elif re.search(r"\bNORMAL\b", cat_val):
                    if pair is not None:
                        att_null_corridors_with_normal.add(pair)

    walk(data)
    assert not att_null_corridors_fabricated_ceilings, (
        "Unregulated ATT corridors must NOT have fabricated semicama/cama ceilings in tarifas.json: "
        f"{att_null_corridors_fabricated_ceilings}"
    )
    if att_null_corridors_with_normal and not att_null_corridors_fabricated_ceilings:
        found_null_or_omitted_att_cat = True

    assert record_dicts >= 10, f"Expected >= 10 tariff records in tarifas.json, got {record_dicts}"
    assert checked_ceilings >= 10, f"Expected >= 10 positive regulatory ceilings in tarifas.json, got {checked_ceilings}"
    assert checked_observed >= 1, f"Expected >= 1 positive observed fare median/average in tarifas.json, got {checked_observed}"
    assert found_null_or_omitted_att_cat is True, (
        "Expected at least one NULL/omitted unregulated ATT semicama/cama band entry in tarifas.json"
    )


def test_t2_f14_04_quarantined_rows_never_leak_bogus_departments_or_jargon(
    repo_root: Path, tmp_path: Path
) -> None:
    out_dir = tmp_path / "pub"
    proc = run_cli(
        "sync-dashboard",
        "--data-dir", str(repo_root / "data"),
        "--knowledge-dir", str(repo_root / "knowledge"),
        "--output-dir", str(out_dir),
        repo_root=repo_root,
    )
    assert proc.returncode == 0
    terr = json.loads(assert_utf8_no_bom_lf(out_dir / "territorio.json"))
    depts = terr.get("departamentos") or terr.get("departments") or []
    assert len(depts) == 9
    for d in depts:
        code = str(d.get("codigo_ine", d.get("codigo", "")))
        assert code in INE_DPA_CODES, f"Non-INE department leaked into territorio.json: {d}"
    search_txt = assert_utf8_no_bom_lf(out_dir / "search_index.json")
    assert "cuarentena" not in search_txt.lower()


def test_t2_f14_05_leading_zero_preserved_in_territorio_json(repo_root: Path, tmp_path: Path) -> None:
    out_dir = tmp_path / "pub"
    proc = run_cli(
        "sync-dashboard",
        "--data-dir", str(repo_root / "data"),
        "--knowledge-dir", str(repo_root / "knowledge"),
        "--output-dir", str(out_dir),
        repo_root=repo_root,
    )
    assert proc.returncode == 0
    terr = json.loads(assert_utf8_no_bom_lf(out_dir / "territorio.json"))
    depts = terr.get("departamentos") or terr.get("departments") or []
    assert len(depts) == 9, f"Expected 9 departments in territorio.json, got {len(depts)}"
    seen_codes: set[str] = set()
    for d in depts:
        raw_code = d.get("codigo_ine", d.get("codigo"))
        assert isinstance(raw_code, str) and len(raw_code) == 2 and raw_code.startswith("0"), (
            f"codigo_ine must be 2-char string '01'..'09', got {raw_code!r}"
        )
        seen_codes.add(raw_code)
    assert seen_codes == INE_DPA_CODES, f"Expected all 9 INE-DPA codes, got {seen_codes}"


def test_t2_f14_06_idempotent_resync_csv_byte_determinism(repo_root: Path, tmp_path: Path) -> None:
    out1 = tmp_path / "pub1"
    out2 = tmp_path / "pub2"
    for out in (out1, out2):
        proc = run_cli(
            "sync-dashboard",
            "--data-dir", str(repo_root / "data"),
            "--knowledge-dir", str(repo_root / "knowledge"),
            "--output-dir", str(out),
            repo_root=repo_root,
        )
        assert proc.returncode == 0
    for csv_name in ("pasajes.csv", "vuelos.csv", "tarifas_aereas.csv", "bandas_terrestres.csv"):
        assert sha256_file(out1 / csv_name) == sha256_file(out2 / csv_name), (
            f"Non-deterministic sync-dashboard CSV output for {csv_name}"
        )


# ===========================================================================
# F15 — Astro 5 scaffold boundaries (6 tests)
# ===========================================================================

def test_t2_f15_01_base_path_missing_trailing_slash_normalized(
    repo_root: Path, synced_dashboard_data: Path, tmp_path: Path
) -> None:
    assert synced_dashboard_data.exists()
    out_dir = tmp_path / "dist_noslash"
    proc = build_astro_into(
        repo_root / "dashboard", out_dir,
        base_path="/pasajes-y-vuelos",  # intentionally missing trailing slash
    )
    assert proc.returncode == 0, f"Build failed without trailing slash BASE_PATH: {proc.stderr}"
    html = (out_dir / "index.html").read_text(encoding="utf-8")
    assert "/pasajes-y-vuelos/" in html
    assert "/pasajes-y-vuelosdata/" not in html
    assert "//_assets/" not in html


def test_t2_f15_02_trailing_slash_always_no_html_suffix_leaks(built_dashboard_subpath: Path) -> None:
    html = (built_dashboard_subpath / "index.html").read_text(encoding="utf-8")
    for slug in ("territorio", "tarifas", "vuelos", "datos"):
        assert f"{slug}.html" not in html, f"Unexpected .html link suffix for {slug}"
        assert f"/{slug}/" in html


def test_t2_f15_03_custom_domain_site_url_override(
    repo_root: Path, synced_dashboard_data: Path, tmp_path: Path
) -> None:
    assert synced_dashboard_data.exists()
    out_dir = tmp_path / "dist_custom_site"
    proc = build_astro_into(
        repo_root / "dashboard", out_dir,
        base_path="/pasajes-y-vuelos/",
        site_url="https://www.andreschirinos.com",
    )
    assert proc.returncode == 0, f"Custom SITE_URL build failed: {proc.stderr}"
    assert (out_dir / "index.html").exists()


def test_t2_f15_04_astro_config_static_and_assets_contract(repo_root: Path) -> None:
    cfg = assert_utf8_no_bom_lf(repo_root / "dashboard" / "astro.config.mjs")
    assert "SITE_URL" in cfg and "BASE_PATH" in cfg
    assert 'trailingSlash' in cfg and "always" in cfg
    assert "_assets" in cfg


def test_t2_f15_05_zero_legacy_cdn_or_quarto_strings_in_dist(built_dashboard_subpath: Path) -> None:
    banned = ("quarto", "leaflet", "chart.js", "fonts.googleapis.com", "cdn.jsdelivr.net", "unpkg.com")
    for f in built_dashboard_subpath.rglob("*"):
        if f.is_file() and f.suffix in {".html", ".css", ".js", ".mjs"}:
            low = f.read_text(encoding="utf-8", errors="ignore").lower()
            for b in banned:
                assert b not in low, f"Legacy/CDN token {b!r} found in built file {f}"


def test_t2_f15_06_package_lock_reproducible_v3_no_external_file_paths(repo_root: Path) -> None:
    lock = json.loads(assert_utf8_no_bom_lf(repo_root / "dashboard" / "package-lock.json"))
    assert int(lock.get("lockfileVersion", 0)) >= 3
    raw = json.dumps(lock)
    assert '"resolved": "file:' not in raw


# ===========================================================================
# F16 — Design system & brand boundaries (6 tests)
# ===========================================================================

def test_t2_f16_01_forced_colors_mode_preserves_active_indicators(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, forcedColors: "active" });
    const page = await context.newPage();
    await page.goto(targetUrl + "tarifas/", { waitUntil: "networkidle" });
    const state = await page.evaluate(() => {
      const curNav = document.querySelector('header nav a[aria-current="page"]');
      const curTab = document.querySelector('[role="tab"][aria-selected="true"]');
      const hasBorder = (el) => {
        if (!el) return false;
        const cs = getComputedStyle(el);
        return [cs.borderTopWidth, cs.borderBottomWidth, cs.borderLeftWidth, cs.borderRightWidth, cs.outlineWidth]
          .some(v => parseFloat(v) > 0);
      };
      return {
        hasNav: Boolean(curNav),
        navHasBorder: hasBorder(curNav),
        hasTab: Boolean(curTab),
        tabHasBorder: hasBorder(curTab),
      };
    });
    await context.close();
    return state;
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["hasNav"] is True and res["navHasBorder"] is True, (
        f"Active nav link missing or lacks non-color border/outline in Forced Colors Mode: {res}"
    )
    assert res["hasTab"] is True and res["tabHasBorder"] is True, (
        f"Active tab on /tarifas/ missing or lacks non-color border/outline in Forced Colors Mode: {res}"
    )


def test_t2_f16_02_root_font_zoom_200_percent_no_overflow(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl, { waitUntil: "networkidle" });
    await page.evaluate(() => { document.documentElement.style.fontSize = "200%"; });
    await page.waitForTimeout(100);
    const dims = await page.evaluate(() => ({
      sw: document.documentElement.scrollWidth,
      cw: document.documentElement.clientWidth,
    }));
    await context.close();
    return dims;
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["sw"] <= res["cw"] + 2, f"200% font-size zoom caused horizontal overflow: {res}"


def test_t2_f16_03_minimum_pointer_target_size_wcag_258(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl + "tarifas/", { waitUntil: "networkidle" });
    const res = await page.evaluate(() => {
      const els = document.querySelectorAll('header nav a, header button, [role="tab"], table th button');
      const bad = [];
      let checkedCount = 0;
      for (const el of els) {
        if (el.offsetParent === null) continue;
        checkedCount += 1;
        const r = el.getBoundingClientRect();
        if (r.height < 24 || r.width < 24) {
          bad.push({ text: el.textContent.trim(), w: r.width, h: r.height });
        }
      }
      return { checkedCount, tooSmall: bad };
    });
    await context.close();
    return res;
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["checkedCount"] >= 5, f"Expected >= 5 visible interactive targets checked, got {res['checkedCount']}"
    assert res["tooSmall"] == [], f"Interactive targets smaller than 24x24px (WCAG 2.5.8): {res['tooSmall']}"


def test_t2_f16_04_wcag_aa_contrast_floor_for_palette_tokens(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = r"""
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();

    const extractContrastSamples = () => page.evaluate(() => {
      const parseRgba = (str) => {
        if (!str) return null;
        const m = str.match(/rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)(?:\s*[,/]\s*([\d.]+))?\s*\)/i);
        if (!m) return null;
        return [parseFloat(m[1]), parseFloat(m[2]), parseFloat(m[3]), m[4] !== undefined ? parseFloat(m[4]) : 1];
      };
      const composite = (fg, bg) => {
        const a = fg[3];
        return [
          fg[0] * a + bg[0] * (1 - a),
          fg[1] * a + bg[1] * (1 - a),
          fg[2] * a + bg[2] * (1 - a),
          1,
        ];
      };
      const effectiveBg = (el) => {
        const layers = [];
        let cur = el;
        while (cur && cur.nodeType === 1) {
          const rgba = parseRgba(getComputedStyle(cur).backgroundColor);
          if (rgba && rgba[3] > 0.01) {
            layers.push(rgba);
            if (rgba[3] >= 0.99) break;
          }
          cur = cur.parentElement;
        }
        let base = [255, 255, 255, 1];
        for (let i = layers.length - 1; i >= 0; i--) {
          base = composite(layers[i], base);
        }
        return base.slice(0, 3);
      };
      const sampleEl = (name, el) => {
        if (!el) return null;
        const fgRgba = parseRgba(getComputedStyle(el).color);
        if (!fgRgba) return null;
        const bg = effectiveBg(el);
        const fg = fgRgba[3] < 0.99 ? composite(fgRgba, [...bg, 1]).slice(0, 3) : fgRgba.slice(0, 3);
        return { name, fg, bg, text: (el.textContent || "").trim().slice(0, 40) };
      };
      const isVisible = (el) => el && el.offsetParent !== null && (el.textContent || "").trim().length > 0;

      const samples = [];
      const bodySample = sampleEl("body", document.body);
      if (bodySample) samples.push(bodySample);

      const h1Sample = sampleEl("h1", document.querySelector("main h1"));
      if (h1Sample) samples.push(h1Sample);

      const surfaceContainer = Array.from(
        document.querySelectorAll("main .card, main table, main section, main article, main [class*='card'], main [class*='kpi'], main [class*='panel']")
      ).find(el => {
        const bg = parseRgba(getComputedStyle(el).backgroundColor);
        return isVisible(el) && bg && bg[3] > 0.5;
      });
      if (surfaceContainer) {
        const innerTextEl = Array.from(surfaceContainer.querySelectorAll("p, td, span, h2, h3, strong, div")).find(isVisible) || surfaceContainer;
        const s = sampleEl("surface", innerTextEl);
        if (s) samples.push(s);
      }

      const mutedEl = Array.from(
        document.querySelectorAll("footer, main [class*='muted'], main [class*='meta'], main [class*='sub'], main small, main figcaption, table th")
      ).find(isVisible);
      if (mutedEl) {
        const s = sampleEl("muted", mutedEl);
        if (s) samples.push(s);
      }

      const accentEl = Array.from(
        document.querySelectorAll('header nav a[aria-current="page"], [role="tab"][aria-selected="true"], main a, footer a, button')
      ).find(isVisible);
      if (accentEl) {
        const s = sampleEl("accent", accentEl);
        if (s) samples.push(s);
      }

      const dangerEl = Array.from(
        document.querySelectorAll("main [class*='danger'], main [class*='alert'], main [class*='error'], main [class*='over'], main [class*='neg'], main [class*='bad'], main [class*='cancel'], main [class*='brecha'], main span, main td")
      ).find(el => {
        if (!isVisible(el)) return false;
        const fg = parseRgba(getComputedStyle(el).color);
        return fg && fg[0] > 140 && fg[0] > fg[1] * 1.9 && fg[0] > fg[2] * 1.9;
      });
      if (dangerEl) {
        const s = sampleEl("danger_dom", dangerEl);
        if (s) samples.push(s);
      }

      const dangerNameRe = /(?:danger|error|alert|terra|(?:^|[-_])red(?:$|[-_]))/i;
      const nonFgDangerRe = /(?:bg|background|surface|border|tint|soft|light|pale|subtle|shadow)/i;
      let namedDangerToken = null;
      let fallbackDangerToken = null;
      const rootCs = getComputedStyle(document.documentElement);
      const probeSpan = document.createElement("span");
      probeSpan.style.display = "none";
      document.body.appendChild(probeSpan);
      const tokenBg = effectiveBg(surfaceContainer || document.body);
      for (const sheet of Array.from(document.styleSheets)) {
        try {
          for (const rule of Array.from(sheet.cssRules || [])) {
            if (!rule.style) continue;
            for (const prop of Array.from(rule.style)) {
              if (!prop.startsWith("--")) continue;
              const raw = rootCs.getPropertyValue(prop).trim();
              if (!raw) continue;
              probeSpan.style.color = "";
              probeSpan.style.color = raw;
              if (!probeSpan.style.color) continue;
              const parsed = parseRgba(getComputedStyle(probeSpan).color);
              if (!parsed) continue;
              if (!namedDangerToken && dangerNameRe.test(prop) && !nonFgDangerRe.test(prop)) {
                namedDangerToken = { name: `danger_token(${prop})`, fg: parsed.slice(0, 3), bg: tokenBg };
              } else if (
                !fallbackDangerToken &&
                parsed[0] > 140 &&
                parsed[0] > parsed[1] * 1.9 &&
                parsed[0] > parsed[2] * 1.9
              ) {
                fallbackDangerToken = { name: `danger_token(${prop})`, fg: parsed.slice(0, 3), bg: tokenBg };
              }
            }
            if (namedDangerToken) break;
          }
        } catch (_) {}
        if (namedDangerToken) break;
      }
      const dangerToken = namedDangerToken || fallbackDangerToken;
      probeSpan.remove();

      return { samples, dangerToken };
    });

    await page.goto(targetUrl, { waitUntil: "networkidle" });
    const home = await extractContrastSamples();
    await page.goto(targetUrl + "tarifas/", { waitUntil: "networkidle" });
    const tarifas = await extractContrastSamples();
    await context.close();
    return { home, tarifas };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)

    def rel_lum(rgb: list[float]) -> float:
        lin = [
            (c / 255.0) / 12.92 if (c / 255.0) <= 0.04045 else (((c / 255.0) + 0.055) / 1.055) ** 2.4
            for c in rgb
        ]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    def contrast(fg: list[float], bg: list[float]) -> float:
        l1, l2 = sorted([rel_lum(fg), rel_lum(bg)], reverse=True)
        return (l1 + 0.05) / (l2 + 0.05)

    all_samples = list(res["home"]["samples"]) + list(res["tarifas"]["samples"])
    names = {s["name"] for s in all_samples}
    for req in ("body", "h1", "surface", "muted", "accent"):
        assert req in names, f"Failed to probe live rendered {req!r} contrast sample; got {names}"

    danger_checked = [s for s in all_samples if s["name"] == "danger_dom"]
    if not danger_checked:
        tok = res["tarifas"]["dangerToken"] or res["home"]["dangerToken"]
        assert tok is not None, "Neither rendered danger element nor live :root danger color token was found"
        all_samples.append(tok)

    assert len(all_samples) >= 6
    for s in all_samples:
        ratio = contrast(s["fg"], s["bg"])
        assert ratio >= 4.5, (
            f"Live rendered WCAG AA contrast failure for {s['name']} "
            f"(fg={s['fg']}, bg={s['bg']}, ratio={ratio:.2f} < 4.5)"
        )


def test_t2_f16_05_zero_100vw_anti_pattern_in_css(
    repo_root: Path, built_dashboard_subpath: Path
) -> None:
    css_files = list((repo_root / "dashboard" / "src").rglob("*.css")) + list(built_dashboard_subpath.rglob("*.css"))
    assert css_files
    for f in css_files:
        txt = f.read_text(encoding="utf-8", errors="ignore")
        assert "100vw" not in txt, f"100vw scrollbar-overflow anti-pattern found in {f}"


def test_t2_f16_06_sticky_header_remains_top_zero_no_shadow_on_scroll(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl, { waitUntil: "networkidle" });
    await page.evaluate(() => window.scrollTo(0, 600));
    await page.waitForTimeout(100);
    const info = await page.evaluate(() => {
      const h = document.querySelector("header");
      return { top: h.getBoundingClientRect().top, shadow: getComputedStyle(h).boxShadow, pos: getComputedStyle(h).position };
    });
    await context.close();
    return info;
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["pos"] in ("sticky", "fixed") and abs(res["top"]) <= 1.0
    assert res["shadow"] == "none"


# ===========================================================================
# F17 — Single-word Spanish pages & zero jargon boundaries (6 tests)
# ===========================================================================

def test_t2_f17_01_dynamic_ui_states_jargon_and_single_word_audit(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    const snapshots = [];
    for (const route of ["tarifas/", "datos/"]) {
      await page.goto(targetUrl + route, { waitUntil: "networkidle" });
      const tabs = page.locator('[role="tab"]');
      const n = await tabs.count();
      for (let i = 0; i < n; i++) {
        await tabs.nth(i).click();
        await page.waitForTimeout(100);
        snapshots.push(await page.evaluate((tag) => ({
          tag,
          text: document.body.innerText,
          headings: Array.from(document.querySelectorAll('h1, h2, h3, [role="tab"]'))
            .filter(el => el.offsetParent !== null)
            .map(el => el.textContent.trim()),
        }), `${route}#tab${i}`));
      }
    }
    await context.close();
    return { snapshots };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert len(res["snapshots"]) >= 2, (
        f"Expected >= 2 tab snapshots across /tarifas/ and /datos/, got {len(res['snapshots'])}"
    )
    for snap in res["snapshots"]:
        assert find_forbidden_jargon(snap["text"]) == [], f"Jargon in dynamic state {snap['tag']}"
        assert len(snap["headings"]) >= 1, f"No visible headings/tabs captured in {snap['tag']}"
        for h in snap["headings"]:
            assert is_single_word(h), f"Multi-word heading in {snap['tag']}: {h!r}"


def test_t2_f17_02_flight_timestamps_not_false_positived_as_1_to_0(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    # Confirm helper regex itself distinguishes 11:05 vs standalone 1:0
    assert find_forbidden_jargon("Vuelo 11:05 salida 21:00 llegada 01:00") == []
    assert find_forbidden_jargon("Cuarentena 1:0") != []
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl + "vuelos/", { waitUntil: "networkidle" });
    const text = await page.evaluate(() => document.body.innerText);
    await context.close();
    return { text };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert find_forbidden_jargon(res["text"]) == []


def test_t2_f17_03_empty_search_state_polite_jargon_free_copy(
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
    await page.locator("dialog[open] input").first().fill("AtlantidaInexistenteXYZ");
    await page.waitForTimeout(150);
    const text = await page.evaluate(() => document.querySelector("dialog[open]")?.innerText || "");
    await context.close();
    return { text };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert len(res["text"].strip()) > 0, "Empty search state dialog did not render visible copy"
    low = res["text"].lower()
    assert "undefined" not in low and "nan" not in low and "null" not in low
    assert find_forbidden_jargon(res["text"]) == []


def test_t2_f17_04_accented_spanish_utf8_zero_mojibake(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = f"""
    const context = await browser.newContext({{ viewport: {{ width: 1440, height: 900 }} }});
    const page = await context.newPage();
    let blob = "";
    for (const r of {json.dumps(PUBLIC_ROUTES)}) {{
      await page.goto(targetUrl + r.replace(/^\\//, ""), {{ waitUntil: "networkidle" }});
      blob += "\\n" + await page.evaluate(() => document.body.innerText);
    }}
    await context.close();
    return {{ blob }};
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    for bad in ("Ã©", "Ã¡", "Ã³", "Ã­", "Ãº", "Ã±", "\ufffd"):
        assert bad not in res["blob"], f"UTF-8 mojibake {bad!r} detected in rendered UI"


def test_t2_f17_05_nav_aria_label_no_redundant_navegacion(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl, { waitUntil: "networkidle" });
    const labels = await page.evaluate(() =>
      Array.from(document.querySelectorAll("nav")).map(n => n.getAttribute("aria-label") || "")
    );
    await context.close();
    return { labels };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["labels"], "No <nav> element found"
    for lbl in res["labels"]:
        assert lbl.strip() != "", "<nav> missing aria-label"
        assert "navegaci" not in lbl.lower() and "navigation" not in lbl.lower(), (
            f"Redundant 'navegación'/'navigation' in <nav aria-label>: {lbl!r}"
        )


def test_t2_f17_06_datos_csv_downloads_rfc4180_utf8_no_bom_lf(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl + "datos/", { waitUntil: "networkidle" });
    const urls = await page.evaluate(() =>
      Array.from(document.querySelectorAll('a[href$=".csv"], a[download]')).map(a => a.href)
    );
    const payloads = [];
    for (const u of urls) {
      const r = await page.request.get(u);
      payloads.push({ url: u, status: r.status(), text: await r.text() });
    }
    await context.close();
    return { payloads };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["payloads"]
    for item in res["payloads"]:
        assert item["status"] == 200
        assert not item["text"].startswith("\ufeff") and "\r" not in item["text"]
        first_line = item["text"].splitlines()[0]
        assert find_forbidden_jargon(first_line) == [], f"Technical CSV header leaked: {first_line!r}"


# ===========================================================================
# F18 — Offline Bolivia SVG map & charts boundaries (6 tests)
# ===========================================================================

def test_t2_f18_01_keyboard_navigation_on_bolivia_map_departments(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    const errs = [];
    page.on("pageerror", e => errs.push(String(e)));
    await page.goto(targetUrl + "territorio/", { waitUntil: "networkidle" });
    const dept = page.locator(
      'svg .map-dept, svg path[data-dept], svg path[data-code], svg path[data-ine], ' +
      'svg path[data-codigo], svg path[data-departamento], svg path[class*="dept"], ' +
      'svg [aria-label="geo"] path, svg g[data-departamento] path'
    ).first();
    const attrs = await dept.evaluate(el => ({
      tabindex: el.getAttribute("tabindex"),
      ariaLabel: el.getAttribute("aria-label") || el.querySelector("title")?.textContent || "",
    }));
    await dept.focus();
    await page.keyboard.press("Enter");
    await context.close();
    return { attrs, errs };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["errs"] == []
    assert res["attrs"]["tabindex"] == "0"
    assert res["attrs"]["ariaLabel"].strip() != ""


def test_t2_f18_02_sparse_departments_render_without_nan_or_missing_path(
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
      let deptPaths = 0;
      for (const sel of deptSels) {
        const found = document.querySelectorAll(sel).length;
        if (found > 0) { deptPaths = found; break; }
      }
      return {
        deptPaths,
        tableRows: document.querySelectorAll("table tbody tr").length,
        text: document.body.innerText,
      };
    });
    await context.close();
    return info;
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["deptPaths"] == 9
    assert res["tableRows"] >= 9
    assert "NaN" not in res["text"] and "undefined" not in res["text"]


def test_t2_f18_03_rapid_sequential_map_filter_switching_no_layer_duplication(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl + "territorio/", { waitUntil: "networkidle" });
    const totalNodes = () => page.evaluate(() => {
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
      for (const sel of arcSels) {
        const found = document.querySelectorAll(sel).length;
        if (found > 0) return found;
      }
      return 0;
    });
    const initial = await totalNodes();
    for (const label of ["Aéreo", "Terrestre", "Todos", "Aéreo", "Todos"]) {
      await page.getByRole("tab", { name: new RegExp("^" + label + "$", "i") })
        .or(page.getByRole("button", { name: new RegExp("^" + label + "$", "i") })).first().click();
    }
    const finalCount = await totalNodes();
    await context.close();
    return { initial, finalCount };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["initial"] > 0 and res["finalCount"] == res["initial"]


def test_t2_f18_04_mobile_390x844_svg_map_and_charts_scaling(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = r"""
    const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
    const page = await context.newPage();
    const issues = [];
    for (const r of ["/", "/territorio/", "/tarifas/", "/vuelos/"]) {
      await page.goto(targetUrl + r.replace(/^\//, ""), { waitUntil: "networkidle" });
      const svgs = await page.evaluate(() =>
        Array.from(document.querySelectorAll("main svg"))
          .filter(s => s.getBoundingClientRect().width > 50)
          .map(s => ({ w: s.getBoundingClientRect().width, h: s.getBoundingClientRect().height }))
      );
      if (svgs.length === 0) issues.push({ route: r, err: "no svgs" });
      for (const s of svgs) {
        if (s.w > 392) issues.push({ route: r, err: "wider than 390", ...s });
      }
    }
    await context.close();
    return { issues };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["issues"] == [], f"Mobile SVG scaling issues: {res['issues']}"


def test_t2_f18_05_air_gapped_route_abort_blocks_all_external_hosts(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = f"""
    const context = await browser.newContext({{ viewport: {{ width: 1440, height: 900 }} }});
    const blocked = [];
    await context.route("**/*", (route) => {{
      const u = route.request().url();
      if (u.startsWith("http://127.0.0.1:") || u.startsWith("data:") || u.startsWith("blob:")) {{
        return route.continue();
      }}
      blocked.push(u);
      return route.abort();
    }});
    const page = await context.newPage();
    const errs = [];
    page.on("pageerror", e => errs.push(String(e)));
    for (const r of {json.dumps(PUBLIC_ROUTES)}) {{
      const resp = await page.goto(targetUrl + r.replace(/^\\//, ""), {{ waitUntil: "networkidle" }});
      if (resp.status() !== 200) errs.push("non-200:" + r);
    }}
    await context.close();
    return {{ blocked, errs }};
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["blocked"] == [], f"Air-gap interceptor blocked external requests: {res['blocked']}"
    assert res["errs"] == [], f"Air-gap errors: {res['errs']}"


def test_t2_f18_06_geojson_svg_path_d_no_nan_coordinates(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl + "territorio/", { waitUntil: "networkidle" });
    const info = await page.evaluate(() => {
      const paths = Array.from(document.querySelectorAll("svg path"));
      const bad = paths
        .map(p => p.getAttribute("d") || "")
        .filter(d => d.includes("NaN") || d.includes("Infinity"));
      return { totalPaths: paths.length, bad };
    });
    await context.close();
    return info;
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["totalPaths"] >= 9, f"Expected >= 9 SVG paths on /territorio/, got {res['totalPaths']}"
    assert res["bad"] == [], f"Invalid NaN/Infinity SVG path coordinates: {res['bad']}"


# ===========================================================================
# F19 — modern-web-guidance UI boundaries (6 tests)
# ===========================================================================

def test_t2_f19_01_chrome135_invoker_single_click_no_double_sort(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl + "tarifas/", { waitUntil: "networkidle" });
    const btn = page.locator('table th:not([aria-sort="ascending"]):not([aria-sort="descending"]) button').first();
    const btnCount = await btn.count();
    if (!btnCount) {
      await context.close();
      return { btnCount, sortState: null };
    }
    const handle = await btn.elementHandle();
    await btn.click();
    const sortState = await handle.evaluate(el => el.closest("th").getAttribute("aria-sort"));
    await context.close();
    return { btnCount, sortState };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["btnCount"] >= 1, "No initially unsorted sortable column found on /tarifas/"
    assert res["sortState"] == "ascending", (
        f"Single click on unsorted column should yield 'ascending' (no double-sort bug), got {res['sortState']!r}"
    )


def test_t2_f19_02_missing_numeric_cells_sort_numerically_without_nan(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = r"""
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    const errs = [];
    page.on("pageerror", e => errs.push(String(e)));
    await page.goto(targetUrl + "tarifas/", { waitUntil: "networkidle" });

    const colInfo = await page.evaluate(() => {
      const tables = Array.from(document.querySelectorAll("table")).filter(t => t.offsetParent !== null);
      for (const tbl of tables) {
        const ths = Array.from(tbl.querySelectorAll("thead th"));
        const explicitIdx = ths.findIndex(th => th.getAttribute("data-type") === "number" && th.querySelector("button"));
        if (explicitIdx >= 0) {
          ths[explicitIdx].setAttribute("data-e2e-num-col", "1");
          return { found: true, colIdx: explicitIdx };
        }
        const rows = Array.from(tbl.querySelectorAll("tbody tr"));
        for (let i = 0; i < ths.length; i++) {
          if (!ths[i].querySelector("button")) continue;
          let numCount = 0;
          for (const tr of rows) {
            const cell = tr.children[i];
            const raw = (cell?.getAttribute("data-value") ?? cell?.textContent ?? "").trim();
            if (/^(?:Bs\.?\s*)?[+-]?\d[\d.,]*\s*%?$/i.test(raw)) numCount += 1;
          }
          if (numCount >= 2) {
            ths[i].setAttribute("data-e2e-num-col", "1");
            return { found: true, colIdx: i };
          }
        }
      }
      return { found: false, colIdx: -1 };
    });

    if (!colInfo.found) {
      await context.close();
      return { foundNumericCol: false, ariaSort: null, valsAsc: [], errs };
    }

    const numBtn = page.locator('th[data-e2e-num-col="1"] button').first();
    await numBtn.click();
    let ariaSort = await numBtn.evaluate(el => el.closest("th")?.getAttribute("aria-sort"));
    if (ariaSort === "descending") {
      await numBtn.click();
      ariaSort = await numBtn.evaluate(el => el.closest("th")?.getAttribute("aria-sort"));
    }
    const valsAsc = await page.evaluate((idx) => {
      const th = document.querySelector('th[data-e2e-num-col="1"]');
      if (!th) return [];
      return Array.from(th.closest("table").querySelectorAll("tbody tr"))
        .map(tr => tr.children[idx]?.getAttribute("data-value") ?? tr.children[idx]?.textContent?.trim() ?? "");
    }, colInfo.colIdx);
    await context.close();
    return { foundNumericCol: true, ariaSort, valsAsc, errs };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["errs"] == [], f"Page errors during numeric sort: {res['errs']}"
    assert res["foundNumericCol"] is True, "No sortable numeric column found on /tarifas/"
    assert res["ariaSort"] == "ascending", f"Expected ascending sort state, got {res['ariaSort']!r}"
    assert len(res["valsAsc"]) >= 2, f"Expected >= 2 rows in sorted numeric column, got {res['valsAsc']}"

    nums: list[float] = []
    for v in res["valsAsc"]:
        s = str(v).strip()
        assert "NaN" not in s and "undefined" not in s, f"Rendered NaN/undefined in numeric cell: {s!r}"
        cleaned = re.sub(r"[^\d.,+-]", "", s)
        if not cleaned or cleaned in {"-", "+", ".", ","}:
            continue
        if "," in cleaned and "." in cleaned:
            cleaned = cleaned.replace(".", "").replace(",", ".") if cleaned.rfind(",") > cleaned.rfind(".") else cleaned.replace(",", "")
        elif "," in cleaned:
            parts = cleaned.split(",")
            cleaned = cleaned.replace(",", "") if (len(parts) == 2 and len(parts[1]) == 3 and parts[0].lstrip("+-").isdigit()) else cleaned.replace(",", ".")
        nums.append(float(cleaned))

    assert len(nums) >= 2, f"Expected >= 2 parseable numeric values after sorting, got {res['valsAsc'][:10]}"
    assert nums == sorted(nums), f"Numeric sort failed (lexicographic bug?): {nums[:10]}"


def test_t2_f19_03_spanish_locale_collation_es_bo(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl + "territorio/", { waitUntil: "networkidle" });
    const typedTextBtn = page.locator('table th[data-type="text"] button');
    const textBtn = (await typedTextBtn.count()) > 0
      ? typedTextBtn.first()
      : page.locator('table th button').first();
    await textBtn.click();
    let ariaSort = await textBtn.evaluate(el => el.closest("th")?.getAttribute("aria-sort"));
    if (ariaSort === "descending") {
      await textBtn.click();
      ariaSort = await textBtn.evaluate(el => el.closest("th")?.getAttribute("aria-sort"));
    }
    const vals = await textBtn.evaluate((el) => {
      const th = el.closest("th");
      const table = el.closest("table");
      if (!th || !table) return [];
      const idx = Array.from(th.parentElement.children).indexOf(th);
      return Array.from(table.querySelectorAll("tbody tr"))
        .map(tr => (tr.children[idx]?.textContent || "").trim());
    });
    const collator = new Intl.Collator("es-BO", { numeric: true, sensitivity: "base" });
    const sortedVals = [...vals].sort(collator.compare);
    await context.close();
    return { ariaSort, vals, sortedVals };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["ariaSort"] == "ascending", f"Expected ascending sort state, got {res['ariaSort']!r}"
    assert len(res["vals"]) >= 2
    assert res["vals"] == res["sortedVals"], (
        f"Spanish es-BO collation mismatch: got {res['vals']} vs expected {res['sortedVals']}"
    )


def test_t2_f19_04_drag_safe_dialog_light_dismiss(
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
    const box = await page.locator("dialog[open]").boundingBox();
    // Drag from inside dialog to outside backdrop
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(5, 5);
    await page.mouse.up();
    const stillOpenAfterDrag = await page.evaluate(() => Boolean(document.querySelector("dialog[open]")));
    // Now click outside (both down & up outside)
    await page.mouse.click(5, 5);
    const openAfterOutsideClick = await page.evaluate(() => Boolean(document.querySelector("dialog[open]")));
    await context.close();
    return { stillOpenAfterDrag, openAfterOutsideClick };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["stillOpenAfterDrag"] is True, "Dialog closed on drag from inside to backdrop!"
    assert res["openAfterOutsideClick"] is False, "Dialog failed to dismiss on genuine outside backdrop click"


def test_t2_f19_05_narrow_mobile_container_table_no_overflow(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
    const page = await context.newPage();
    await page.goto(targetUrl + "tarifas/", { waitUntil: "networkidle" });
    const state = await page.evaluate(() => ({
      sw: document.documentElement.scrollWidth,
      cw: document.documentElement.clientWidth,
      wrapFocusable: Array.from(document.querySelectorAll('[tabindex="0"]')).some(
        el => el.querySelector("table") !== null
      ),
    }));
    await context.close();
    return state;
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["sw"] <= res["cw"] + 1, f"Mobile table overflow: {res}"
    assert res["wrapFocusable"] is True


def test_t2_f19_06_keyboard_tablist_navigation_and_hidden_panel_zero_height(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl + "datos/", { waitUntil: "networkidle" });
    const firstTab = page.locator('[role="tab"]').first();
    await firstTab.focus();
    await page.evaluate(() => { window.__e2eFirstTab = document.activeElement; });
    await page.keyboard.press("ArrowRight");
    const activeInfo = await page.evaluate(() => {
      const panels = Array.from(document.querySelectorAll('[role="tabpanel"]'));
      const hiddenHeights = panels.filter(p => p.hidden).map(p => p.getBoundingClientRect().height);
      return {
        tabCount: document.querySelectorAll('[role="tab"]').length,
        panelCount: panels.length,
        movedFocus: document.activeElement !== window.__e2eFirstTab,
        focusedRole: document.activeElement?.getAttribute("role"),
        initialText: (window.__e2eFirstTab?.textContent || "").trim(),
        activeText: (document.activeElement?.textContent || "").trim(),
        hiddenHeights,
      };
    });
    await context.close();
    return activeInfo;
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["tabCount"] >= 2, f"Expected >= 2 tabs on /datos/, got {res['tabCount']}"
    assert res["movedFocus"] is True, (
        f"ArrowRight did not move focus off initial tab {res['initialText']!r}: {res}"
    )
    assert res["focusedRole"] == "tab", f"ArrowRight left tablist unexpectedly: {res}"
    assert len(res["hiddenHeights"]) >= 1, (
        f"Expected >= 1 hidden [role='tabpanel'] (with `hidden` attribute), got {res}"
    )
    assert all(h == 0 for h in res["hiddenHeights"]), (
        f"Hidden tabpanels occupy non-zero height: {res['hiddenHeights']}"
    )


# ===========================================================================
# F20 — Split pipeline.yml boundaries (5 tests)
# ===========================================================================

def test_t2_f20_01_no_broken_step_level_env_if_antipattern(repo_root: Path) -> None:
    wf = parse_yaml(assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "pipeline.yml"))
    jobs = wf.get("jobs") or {}
    assert jobs, "pipeline.yml defines no jobs"
    wf_env = wf.get("env") or {}
    steps_checked = 0
    for job in jobs.values():
        inherited_env = {**wf_env, **(job.get("env") or {})}
        for step in (job.get("steps") or []):
            steps_checked += 1
            cond = str(step.get("if", ""))
            step_env = step.get("env") or {}
            if (
                "env.KAGGLE_API_TOKEN" in cond
                and "KAGGLE_API_TOKEN" in step_env
                and "KAGGLE_API_TOKEN" not in inherited_env
            ):
                pytest.fail(
                    "Broken GitHub Actions anti-pattern: step `if: env.KAGGLE_API_TOKEN` cannot read same-step `env:`!"
                )
    assert steps_checked >= 1, "pipeline.yml defines 0 steps across all jobs"


def test_t2_f20_02_cron_is_valid_five_field_twice_daily(repo_root: Path) -> None:
    wf = parse_yaml(assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "pipeline.yml"))
    on_block = wf.get("on") or wf.get(True)
    schedules = on_block.get("schedule") or []
    assert schedules
    for s in schedules:
        fields = str(s.get("cron", "")).split()
        assert len(fields) == 5, f"Invalid 5-field cron: {s}"


def test_t2_f20_03_all_pipeline_actions_version_pinned(repo_root: Path) -> None:
    wf = parse_yaml(assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "pipeline.yml"))
    uses_list = [
        step["uses"]
        for job in (wf.get("jobs") or {}).values()
        for step in (job.get("steps") or [])
        if "uses" in step
    ]
    assert uses_list
    for u in uses_list:
        assert "@" in u
        ref = u.rsplit("@", 1)[1]
        assert ref not in {"main", "master", "latest"}, f"Floating action pin forbidden: {u}"


def test_t2_f20_04_no_hardcoded_secrets_in_pipeline_yml(repo_root: Path) -> None:
    txt = assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "pipeline.yml")
    assert not re.search(r"\b(KGAT_|ghp_|github_pat_)\w+", txt)


def test_t2_f20_05_timeout_and_no_write_all_in_pipeline_yml(repo_root: Path) -> None:
    wf = parse_yaml(assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "pipeline.yml"))
    assert wf.get("permissions") != "write-all"
    for job in (wf.get("jobs") or {}).values():
        tm = job.get("timeout-minutes")
        assert isinstance(tm, int) and 1 <= tm <= 60, f"Expected timeout-minutes <= 60, got {tm!r}"


# ===========================================================================
# F21 — Split deploy-pages.yml boundaries (5 tests)
# ===========================================================================

def test_t2_f21_01_pull_request_skips_pages_deploy_and_upload(repo_root: Path) -> None:
    wf = parse_yaml(assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "deploy-pages.yml"))
    jobs = wf.get("jobs") or {}
    assert jobs, "deploy-pages.yml defines no jobs"
    checked_actions = 0
    for jname, job in jobs.items():
        job_if = str(job.get("if", ""))
        for step in (job.get("steps") or []):
            uses = str(step.get("uses", ""))
            if any(a in uses for a in ("configure-pages", "upload-pages-artifact", "deploy-pages")):
                checked_actions += 1
                step_if = str(step.get("if", ""))
                combined_if = f"{job_if} {step_if}"
                pr_guarded = bool(
                    re.search(r"event_name\s*!=\s*['\"]pull_request['\"]", combined_if)
                    or re.search(r"event_name\s*==\s*['\"](?:push|workflow_dispatch)['\"]", combined_if)
                )
                assert pr_guarded, (
                    f"Pages action {uses} in job {jname} lacks a negative PR guard "
                    f"(expected != 'pull_request' or == 'push'/'workflow_dispatch'): {combined_if!r}"
                )
    assert checked_actions >= 3, (
        f"Expected >= 3 Pages actions (configure-pages, upload-pages-artifact, deploy-pages), found {checked_actions}"
    )


def test_t2_f21_02_site_url_has_pr_fallback(repo_root: Path) -> None:
    txt = assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "deploy-pages.yml")
    m = re.search(r"SITE_URL:\s*(.+)", txt)
    assert m, "SITE_URL missing in deploy-pages.yml"
    val = m.group(1)
    assert "||" in val or "github.io" in val, f"SITE_URL lacks PR fallback: {val!r}"


def test_t2_f21_03_base_path_ends_with_trailing_slash(repo_root: Path) -> None:
    txt = assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "deploy-pages.yml")
    matches = re.findall(r"BASE_PATH:\s*([^\n]+)", txt)
    assert matches, "BASE_PATH missing in deploy-pages.yml"
    for val in matches:
        clean = val.strip().strip('"').strip("'")
        assert clean.endswith("/"), f"BASE_PATH must end with trailing '/': {clean!r}"


def test_t2_f21_04_exact_pages_action_major_versions(repo_root: Path) -> None:
    wf = parse_yaml(assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "deploy-pages.yml"))
    uses = {
        step["uses"]
        for job in (wf.get("jobs") or {}).values()
        for step in (job.get("steps") or [])
        if "uses" in step
    }
    assert "actions/configure-pages@v5" in uses
    assert "actions/upload-pages-artifact@v3" in uses
    assert "actions/deploy-pages@v4" in uses


def test_t2_f21_05_uv_sync_frozen_no_dev_and_no_pip_requirements(repo_root: Path) -> None:
    txt = assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "deploy-pages.yml")
    assert "uv sync --frozen --no-dev" in txt
    assert "pip install -r" not in txt


# ===========================================================================
# F22 — Repo-root README.md boundaries (5 tests)
# ===========================================================================

def test_t2_f22_01_zero_obsolete_mefp_or_quarto_active_references(repo_root: Path) -> None:
    txt = assert_utf8_no_bom_lf(repo_root / "README.md")
    for obsolete in ("mefp-uie", "quarto render", "docs/index.html"):
        assert obsolete not in txt.lower(), f"Obsolete reference {obsolete!r} found in README.md"


def test_t2_f22_02_bundles_yaml_strict_types_and_no_leading_slash_subpath(repo_root: Path) -> None:
    txt = assert_utf8_no_bom_lf(repo_root / "README.md")
    blocks = re.findall(r"```ya?ml\s*\n(.*?)```", txt, flags=re.DOTALL | re.IGNORECASE)
    matching = [b for b in blocks if "pasajes-y-vuelos" in b and "subpath" in b]
    assert matching
    parsed = parse_yaml(matching[0])
    entry = parsed[0] if isinstance(parsed, list) else (parsed.get("bundles", [parsed])[0] if isinstance(parsed, dict) and "bundles" in parsed else parsed)
    assert isinstance(entry.get("max_size_mb"), int) and entry["max_size_mb"] <= 50
    assert not str(entry.get("subpath", "")).startswith("/")
    assert str(entry.get("repo", "")).endswith(".git")
    assert "sha" in entry


def test_t2_f22_03_knowledge_readme_strictly_absent(repo_root: Path) -> None:
    assert not (repo_root / "knowledge" / "README.md").exists()


def test_t2_f22_04_documented_repo_paths_exist_on_disk(repo_root: Path) -> None:
    txt = assert_utf8_no_bom_lf(repo_root / "README.md")
    checked = 0
    for rel in (
        ".github/workflows/pipeline.yml",
        ".github/workflows/deploy-pages.yml",
        "data/reference",
        "data/processed",
        "knowledge",
        "dashboard",
        "pyproject.toml",
    ):
        if rel in txt:
            checked += 1
            assert (repo_root / rel).exists(), f"Path referenced in README.md does not exist: {rel}"
    assert checked >= 4, (
        f"Expected >= 4 core repo paths documented in README.md, matched only {checked}"
    )


def test_t2_f22_05_no_accidental_todo_or_example_placeholders(repo_root: Path) -> None:
    txt = assert_utf8_no_bom_lf(repo_root / "README.md")
    for bad in ("TODO", "FIXME", "TBD", "example.com"):
        assert bad not in txt, f"Accidental template placeholder {bad!r} left in README.md"
