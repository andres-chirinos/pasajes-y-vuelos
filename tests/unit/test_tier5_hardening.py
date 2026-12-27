"""Tier 5 white-box adversarial coverage & regression hardening tests (Layers 1-4).

Covers every verified production bug and coverage gap from Round 1, Round 2, & Round 3 Challengers:
- Round 1 Layers 1-2: L12-G01 through L12-G14
- Round 1 Layers 3-4: L3-BUG-01 through L3-BUG-10, L3-TEST-01, L3-TEST-03, L4-TEST-01
- Round 2 Layers 1-2: R2-L12-G01 through R2-L12-G07
- Round 2 Layers 3-4: L3-R2-BUG-01 through L3-R2-BUG-03
- Round 3 Layers 1-2: R3-L12-G01 and R3-L12-G02
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from odkn.contracts import sync_schema_indexes
from odkn.packager import pack_bundle_tar_gz
from odkn.verifier import BundleVerifier

from pasajes_y_vuelos.cli import main as cli_main
from pasajes_y_vuelos.explorer import _CATEGORIA_LABELS, sync_dashboard
from pasajes_y_vuelos.extract import (
    FIDS_RAW_COLUMNS,
    PASAJES_RAW_COLUMNS,
    extract_fids,
    extract_pasajes,
    fetch_buses_for_date,
    fetch_flights_for_date,
    write_raw_csv,
)
from pasajes_y_vuelos.kaggle import (
    _resolve_credentials,
    publish,
    resolve_kaggle_id,
    upload_dataset,
)
from pasajes_y_vuelos.odkn import (
    _refresh_access_hints,
    _update_frontmatter_hashes,
    sync_odkn,
    validate_odkn_bundle,
)
from pasajes_y_vuelos.transform import (
    FIDS_ARROW_SCHEMA,
    PASAJES_ARROW_SCHEMA,
    _clean_cell_str,
    _parse_float_safe,
    _parse_int_optional,
    fold_ascii_upper,
    reconcile,
    reconcile_fids_dataframe,
    reconcile_pasajes_dataframe,
    sha256_file,
    verify_csv_parquet_parity,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data"
REF_DIR = DATA_DIR / "reference"
KNOWLEDGE_DIR = REPO_ROOT / "knowledge"
DASHBOARD_DIR = REPO_ROOT / "dashboard"

_FRONTMATTER_RE = re.compile(r"\A---\n(.*?)\n---\n(.*)\Z", re.DOTALL)
_SQL_BLOCK_RE = re.compile(r"```sql\n(.*?)\n```", re.DOTALL)
_FORBIDDEN_CELL_RE = re.compile(
    r"\b(ODKN|OKF|ODCS|Plane\s*[012]|Drift|XKOS|Crosswalk|DuckDB|SQL|Tier\s*[12]|"
    r"st/v1|ine-dpa|TLP:CLEAR|SHA-256|RFC-4180|UTF-8|BOM|cuarentena|Datalake|DataMesh|"
    r"parquet|datapackage|tableschema|OpenAPI|MCP|OBSCD|MEFP|Ministerio\s+de\s+Econom[ií]a|"
    r"Quarto|Leaflet|Chart\.js|fue_reparado|esquema_taxonomico|codigo_ine|"
    r"pasajeros\s+estimados|consumo\s+econ[oó]mico|redacted|sidecar)\b"
    r"|(?<!\S)1:0(?!\S)|\b[a-z]{2,}_[a-z0-9_]+\b",
    re.IGNORECASE,
)


def _blank_fids_row(**overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {col: "" for col in FIDS_RAW_COLUMNS}
    row.update(
        {
            "fecha_consulta": "2026-12-27 10:00:00",
            "AEROPUERTO": "El ALTo",
            "TIPO_OPERACION": "S",
            "FECHA_HORA_FORMAT": "27/12/2026 11:00",
            "FECHA": "2026-12-27",
            "FECHA_HORA": "2026-12-27 11:00:00",
            "NRO_VUELO": "OB 100",
            "NOMBRE_AEROLINEA": "BOLIVIANA DE AVIACION",
            "RUTA0": "COCHABAMBA",
            "OBSERVACION": "EN HORARIO",
            "ID_ITINERARIO": "IT-100",
            "CORRELATIVO": "1",
        }
    )
    row.update(overrides)
    return row


def _blank_pasaje_row(**overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {col: "" for col in PASAJES_RAW_COLUMNS}
    row.update(
        {
            "fecha_consulta": "2026-12-27 10:00:00",
            "tipo_transporte": "VUELO",
            "fecha_salida": "2026-12-28",
            "origen_codigo": "LPB",
            "origen_nombre": "La Paz",
            "destino_codigo": "VVI",
            "destino_nombre": "Santa Cruz",
            "empresa_aerolinea": "Boliviana de Aviación",
            "codigo_empresa": "OB",
            "numero_vuelo_bus": "OB 610",
            "fecha_hora_salida": "2026-12-28 08:00:00",
            "fecha_hora_llegada": "2026-12-28 09:05:00",
            "categoria_cabina": "ECONOMICA",
            "detalles_vehiculo": "AVION",
            "escalas_duracion": "Directo (1h 05m)",
            "es_escala": "false",
            "numero_escalas": "0",
            "precio_bob": "713.0",
            "precio_max_bob": "713.0",
            "precio_minimo_bob": "713.0",
        }
    )
    row.update(overrides)
    return row


# ---------------------------------------------------------------------------
# Part A — Layers 1-2 Production Bug Regressions (L12-G01 .. L12-G09)
# ---------------------------------------------------------------------------


def test_l12_g01_parse_int_optional_finite_int64_and_cli_reconcile(tmp_path: Path) -> None:
    """L12-G01: _parse_int_optional rejects non-finite/out-of-int64 values without OverflowError."""
    for bad in (
        "inf",
        "-inf",
        "Infinity",
        "-Infinity",
        "1e400",
        "-1e400",
        "nan",
        float("inf"),
        float("-inf"),
        float("nan"),
        "1e30",
        1e30,
        2**63,
        "9223372036854775808",
        "",
        "   ",
        None,
        "abc",
    ):
        assert _parse_int_optional(bad) is None, f"Expected None for {bad!r}"

    assert _parse_int_optional(2**63 - 1) == 2**63 - 1
    assert _parse_int_optional("9223372036854775807") == 2**63 - 1
    assert _parse_int_optional(-5) == 0
    assert _parse_int_optional("-5") == 0
    assert _parse_int_optional("2.0") == 2
    assert _parse_int_optional(True) == 1
    assert _parse_int_optional(False) == 0

    raw_dir = tmp_path / "raw"
    proc_dir = tmp_path / "processed"
    raw_dir.mkdir()
    write_raw_csv(pd.DataFrame([_blank_fids_row()]), FIDS_RAW_COLUMNS, raw_dir / "vuelos_fids_raw.csv")
    write_raw_csv(
        pd.DataFrame(
            [
                _blank_pasaje_row(numero_vuelo_bus="OB 1", numero_escalas="inf", es_escala=""),
                _blank_pasaje_row(numero_vuelo_bus="OB 2", numero_escalas="1e30", es_escala=""),
            ]
        ),
        PASAJES_RAW_COLUMNS,
        raw_dir / "vuelos_pasajes_raw.csv",
    )

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pasajes_y_vuelos",
            "reconcile",
            "--raw-dir",
            str(raw_dir),
            "--reference-dir",
            str(REF_DIR),
            "--processed-dir",
            str(proc_dir),
        ],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=False,
    )
    assert proc.returncode == 0, f"stderr={proc.stderr}"
    assert "Traceback" not in proc.stderr
    report = json.loads((proc_dir / "reconciliation_report.json").read_text(encoding="utf-8"))
    assert report["parquet_parity"]["vuelos_pasajes"]["passed"] is True
    pq_tbl = pq.read_table(proc_dir / "vuelos_pasajes.parquet")
    assert pq_tbl["numero_escalas"].to_pylist() == [0, 0]


def test_l12_g02_es_escala_backfill_consistency() -> None:
    """L12-G02: explicit numero_escalas='0' with es_escala='' never yields contradictory (True, 0)."""
    df_raw = pd.DataFrame(
        [
            _blank_pasaje_row(
                numero_vuelo_bus="OB 201",
                es_escala="",
                numero_escalas="0",
                escalas_duracion="1 escala (CBB) - 02:00",
            ),
            _blank_pasaje_row(
                numero_vuelo_bus="OB 202",
                es_escala="",
                numero_escalas="",
                escalas_duracion="1 escala (CBB) - 02:00",
            ),
            _blank_pasaje_row(
                numero_vuelo_bus="OB 203",
                es_escala="",
                numero_escalas="",
                escalas_duracion="Directo (01:00)",
            ),
        ]
    )
    out, _ = reconcile_pasajes_dataframe(df_raw, REF_DIR)
    by_flight = {r["numero_vuelo_bus"]: (bool(r["es_escala"]), int(r["numero_escalas"])) for _, r in out.iterrows()}
    assert by_flight["OB 201"] == (False, 0)
    assert by_flight["OB 202"] == (True, 1)
    assert by_flight["OB 203"] == (False, 0)


@pytest.mark.parametrize("bad_json", ["{broken", "[]\n", "null\n", "123\n"])
def test_l12_g03_provenance_malformed_and_non_dict_json(tmp_path: Path, bad_json: str) -> None:
    """L12-G03: non-dict or malformed provenance JSON raises ValueError and CLI exits rc=1 without traceback."""
    raw_dir = tmp_path / "raw"
    proc_dir = tmp_path / "processed"
    raw_dir.mkdir()
    write_raw_csv(pd.DataFrame([_blank_fids_row()]), FIDS_RAW_COLUMNS, raw_dir / "vuelos_fids_raw.csv")
    write_raw_csv(pd.DataFrame([_blank_pasaje_row()]), PASAJES_RAW_COLUMNS, raw_dir / "vuelos_pasajes_raw.csv")
    (raw_dir / "vuelos_fids_raw.provenance.json").write_text(bad_json, encoding="utf-8")

    with pytest.raises(ValueError):
        reconcile(raw_dir=raw_dir, reference_dir=REF_DIR, processed_dir=proc_dir)

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pasajes_y_vuelos",
            "reconcile",
            "--raw-dir",
            str(raw_dir),
            "--reference-dir",
            str(REF_DIR),
            "--processed-dir",
            str(proc_dir),
        ],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=False,
    )
    assert proc.returncode == 1
    assert "Traceback" not in proc.stderr
    assert "[ERROR]" in proc.stderr


def test_l12_g04_write_raw_csv_na_nat_and_cr_sanitization(tmp_path: Path) -> None:
    """L12-G04: write_raw_csv maps pd.NA/pd.NaT/np.nan/None to '' and strips all 0x0D CR bytes."""
    cols = ["a", "b", "c", "d", "e", "f", "g", "h"]
    df = pd.DataFrame(
        {
            "a": pd.Series([pd.NA], dtype="object"),
            "b": pd.Series([pd.NaT], dtype="object"),
            "c": pd.Series([np.nan], dtype="object"),
            "d": pd.Series([None], dtype="object"),
            "e": pd.Series([True], dtype="object"),
            "f": pd.Series([False], dtype="object"),
            "g": pd.Series(["Line1\r\nLine2\rLine3"], dtype="object"),
            "h": pd.Series(["Normal"], dtype="object"),
        }
    )
    out_csv = tmp_path / "raw.csv"
    write_raw_csv(df, cols, out_csv)

    raw_bytes = out_csv.read_bytes()
    assert not raw_bytes.startswith(b"\xef\xbb\xbf")
    assert b"\r" not in raw_bytes
    assert b"<NA>" not in raw_bytes
    assert b"NaT" not in raw_bytes

    with out_csv.open("r", encoding="utf-8", newline="") as fh:
        rows = list(csv.reader(fh))
    assert rows[0] == cols
    assert rows[1] == ["", "", "", "", "true", "false", "Line1\nLine2\nLine3", "Normal"]


def test_l12_g05_live_fetchers_skip_non_dict_json_elements() -> None:
    """L12-G05: fetch_flights_for_date and fetch_buses_for_date skip null/non-dict entries cleanly."""

    class _FakeResp:
        def __init__(self, payload: Any, status_code: int = 200) -> None:
            self._payload = payload
            self.status_code = status_code

        def json(self) -> Any:
            return self._payload

    class _FakeSession:
        def __init__(self, post_payload: Any, get_payload: Any) -> None:
            self._post_payload = post_payload
            self._get_payload = get_payload

        def post(self, *args: Any, **kwargs: Any) -> _FakeResp:
            return _FakeResp(self._post_payload)

        def get(self, *args: Any, **kwargs: Any) -> _FakeResp:
            return _FakeResp(self._get_payload)

    flights_payload = {
        "groups": [
            None,
            "corrupted_group",
            {"priceTotal": 420.0, "departureFlights": "not_a_list"},
            {
                "priceTotal": 890.0,
                "departureFlights": [
                    None,
                    123,
                    {
                        "airline": {"name": "Boliviana de Aviación", "iata": "OB"},
                        "airportOrigin": {"iataCode": "LPB", "city": "La Paz"},
                        "airportDestiny": {"iataCode": "VVI", "city": "Santa Cruz"},
                        "departureDatetime": "2026-12-28 08:00:00",
                        "arrivalDatetime": "2026-12-28 10:30:00",
                        "duration": "2h 30m",
                        "connections": [
                            None,
                            "bad_conn",
                            {"flightNumber": "OB101", "destinyAirport": {"iataCode": "CBB"}},
                            {"flightNumber": "OB102", "destinyAirport": None},
                        ],
                    },
                ],
            },
        ]
    }
    buses_payload = [
        None,
        "bad_bus",
        42,
        {
            "price": 180.0,
            "priceMax": 200.0,
            "minimum": 150.0,
            "hours": 8,
            "minutes": 30,
            "codBus": "B-99",
            "origin": "COCHABAMBA",
            "destination": "SANTA CRUZ",
            "nameCompany": "Trans Copacabana",
            "company": "TC",
            "departureDate": "2026-12-28 20:00:00",
            "arrivalDate": "2026-12-29 04:30:00",
            "category": "CAMA",
            "typeBus": "BUS CAMA",
        },
    ]

    session = _FakeSession(flights_payload, buses_payload)
    flight_rows = fetch_flights_for_date(
        token="tok",
        target_date="2026-12-28",
        now_str="2026-12-27 10:00:00",
        rutas_vuelos=[("LPB", "VVI")],
        session=session,  # type: ignore[arg-type]
        request_delay=0.0,
    )
    assert len(flight_rows) == 1
    assert flight_rows[0]["numero_vuelo_bus"] == "OB101 / OB102"
    assert flight_rows[0]["numero_escalas"] == 1
    assert flight_rows[0]["es_escala"] is True

    bus_rows = fetch_buses_for_date(
        token="tok",
        target_date="2026-12-28",
        now_str="2026-12-27 10:00:00",
        rutas_flota=[("COCHABAMBA", "SANTA CRUZ")],
        session=session,  # type: ignore[arg-type]
        request_delay=0.0,
    )
    # 2 bus endpoints (online + windows) each returning 1 valid item
    assert len(bus_rows) == 2
    assert all(r["empresa_aerolinea"] == "Trans Copacabana" for r in bus_rows)


@pytest.mark.parametrize("meta_raw", ["null", "[]", "123", "{broken", '{"id": "   "}', "{}"])
def test_l12_g06_resolve_kaggle_id_validation_and_cli_no_traceback(
    tmp_path: Path, meta_raw: str
) -> None:
    """L12-G06: whitespace kaggle_id and non-dict/empty dataset-metadata.json raise ValueError cleanly."""
    with pytest.raises(ValueError):
        resolve_kaggle_id("   ", tmp_path)
    with pytest.raises(ValueError):
        resolve_kaggle_id("", tmp_path)
    assert resolve_kaggle_id("  sociest/transporte  ", tmp_path) == "sociest/transporte"

    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    (repo_dir / "dataset-metadata.json").write_text(meta_raw, encoding="utf-8")
    in_dir = tmp_path / "in"
    in_dir.mkdir()

    with pytest.raises(ValueError):
        resolve_kaggle_id(None, repo_dir)

    env = {k: v for k, v in os.environ.items() if not k.startswith("KAGGLE_")}
    env["KAGGLE_API_TOKEN"] = "KGAT_test_token"
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pasajes_y_vuelos",
            "upload-kaggle",
            "--input-dir",
            str(in_dir),
            "--repo-root",
            str(repo_dir),
            "--skip-upload",
        ],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env=env,
        check=False,
    )
    assert proc.returncode == 1
    assert "Traceback" not in proc.stderr
    assert "[ERROR]" in proc.stderr


def test_l12_g07_upload_dataset_file_input_and_dry_run_no_home_mutation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L12-G07: regular file input_dir raises FileNotFoundError and --skip-upload never writes ~/.kaggle/kaggle.json."""
    dummy_file = tmp_path / "not_a_dir.csv"
    dummy_file.write_text("a,b\n1,2\n", encoding="utf-8")
    monkeypatch.setenv("KAGGLE_API_TOKEN", "KGAT_dummy")
    with pytest.raises(FileNotFoundError):
        upload_dataset(input_dir=dummy_file, kaggle_id="sociest/transporte", skip_upload=True)

    valid_dir = tmp_path / "payload"
    valid_dir.mkdir()
    (valid_dir / "x.csv").write_text("a\n1\n", encoding="utf-8")
    fake_home = tmp_path / "isolated_home"
    fake_home.mkdir()

    env = {k: v for k, v in os.environ.items() if not k.startswith("KAGGLE_")}
    env["HOME"] = str(fake_home)
    env["KAGGLE_USERNAME"] = "legacy_user"
    env["KAGGLE_KEY"] = "legacy_secret_key"

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pasajes_y_vuelos",
            "upload-kaggle",
            "--input-dir",
            str(valid_dir),
            "--kaggle-id",
            "sociest/transporte",
            "--skip-upload",
        ],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, f"stderr={proc.stderr}"
    assert not (fake_home / ".kaggle" / "kaggle.json").exists()


def test_l12_g08_upload_kaggle_wrapper_clean_systemexit(tmp_path: Path) -> None:
    """L12-G08: scripts/upload_kaggle.py exits cleanly without raw tracebacks on missing creds or metadata."""
    in_dir = tmp_path / "payload"
    in_dir.mkdir()
    empty_repo = tmp_path / "empty_repo"
    empty_repo.mkdir()
    base_env = {k: v for k, v in os.environ.items() if not k.startswith("KAGGLE_")}

    # Case 1: missing metadata
    env1 = dict(base_env, KAGGLE_API_TOKEN="KGAT_test")
    p1 = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "upload_kaggle.py"),
            "--input-dir",
            str(in_dir),
            "--repo-root",
            str(empty_repo),
            "--skip-upload",
        ],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env=env1,
        check=False,
    )
    assert p1.returncode != 0
    assert "Traceback" not in p1.stderr

    # Case 2: missing credentials
    p2 = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "upload_kaggle.py"),
            "--input-dir",
            str(in_dir),
            "--kaggle-id",
            "sociest/transporte",
            "--repo-root",
            str(empty_repo),
            "--skip-upload",
        ],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env=base_env,
        check=False,
    )
    assert p2.returncode != 0
    assert "Traceback" not in p2.stderr


def test_l12_g09_fids_hyphenated_international_destinations() -> None:
    """L12-G09: hyphenated international hubs without spaces classify as destino_internacional."""
    rows = [
        _blank_fids_row(NRO_VUELO="CM 101", RUTA0="PANAMA-TOCUMEN", ID_ITINERARIO="I1"),
        _blank_fids_row(NRO_VUELO="OB 736", RUTA0="SAO PAULO-GUARULHOS", ID_ITINERARIO="I2"),
        _blank_fids_row(NRO_VUELO="AR 1363", RUTA0="BUENOS AIRES-EZEIZA", ID_ITINERARIO="I3"),
        _blank_fids_row(NRO_VUELO="OB 500", RUTA0="COCHABAMBA-SANTA CRUZ", ID_ITINERARIO="I4"),
        _blank_fids_row(NRO_VUELO="OB 501", RUTA0="Potosí", ID_ITINERARIO="I5"),
        _blank_fids_row(NRO_VUELO="OB 502", RUTA0="Guayaramerín", ID_ITINERARIO="I6"),
        _blank_fids_row(NRO_VUELO="OB 503", AEROPUERTO="Santa Cruz", RUTA0="El  ALTo", ID_ITINERARIO="I7"),
    ]
    out, _ = reconcile_fids_dataframe(pd.DataFrame(rows), REF_DIR)
    by_v = {r["NRO_VUELO"]: r for _, r in out.iterrows()}

    for fl, orig in (
        ("CM 101", "PANAMA-TOCUMEN"),
        ("OB 736", "SAO PAULO-GUARULHOS"),
        ("AR 1363", "BUENOS AIRES-EZEIZA"),
    ):
        assert bool(by_v[fl]["es_cuarentena"]) is True
        assert by_v[fl]["motivo_cuarentena"] == "destino_internacional"
        assert by_v[fl]["ruta_raw"] == orig

    assert by_v["OB 500"]["motivo_cuarentena"] == "ruta_multitramo"
    assert by_v["OB 501"]["codigo_ine_destino"] == "05"
    assert by_v["OB 502"]["codigo_ine_destino"] == "08"
    assert by_v["OB 503"]["codigo_ine_destino"] == "02"


# ---------------------------------------------------------------------------
# Part A — Layers 1-2 Test Gaps (L12-G10 .. L12-G14)
# ---------------------------------------------------------------------------


def test_l12_g10_fallback_extract_both_to_reconcile_non_vacuous(tmp_path: Path) -> None:
    """L12-G10: BOTH extract-fids & extract-pasajes --fallback --output-dir -> reconcile non-vacuous."""
    raw_dir = tmp_path / "raw_fb"
    proc_dir = tmp_path / "processed_fb"

    rc1 = cli_main(["extract-fids", "--fallback", "--output-dir", str(raw_dir)])
    rc2 = cli_main(["extract-pasajes", "--fallback", "--output-dir", str(raw_dir)])
    rc3 = cli_main(
        [
            "reconcile",
            "--raw-dir",
            str(raw_dir),
            "--reference-dir",
            str(REF_DIR),
            "--processed-dir",
            str(proc_dir),
        ]
    )
    assert (rc1, rc2, rc3) == (0, 0, 0)

    report = json.loads((proc_dir / "reconciliation_report.json").read_text(encoding="utf-8"))
    assert report["datasets"]["vuelos_fids"]["input_rows"] > 0
    assert report["datasets"]["vuelos_pasajes"]["input_rows"] > 0
    assert report["totals"]["zero_silent_drops_verified"] is True

    for ds, schema in (("vuelos_fids", FIDS_ARROW_SCHEMA), ("vuelos_pasajes", PASAJES_ARROW_SCHEMA)):
        csv_p = proc_dir / f"{ds}.csv"
        pq_p = proc_dir / f"{ds}.parquet"
        assert sha256_file(csv_p) == report["files"][f"{ds}.csv"]["sha256"]
        assert sha256_file(pq_p) == report["files"][f"{ds}.parquet"]["sha256"]
        parity = verify_csv_parquet_parity(csv_p, pq_p, schema)
        assert parity["passed"] is True


def test_l12_g11_chronological_alias_dedup_and_merge_existing_sync_odkn_gate5(tmp_path: Path) -> None:
    """L12-G11: reverse-order alias keep='last' dedup + isolated --merge-existing -> sync-odkn -> Gate 5."""
    # 1. Reverse-order chronological alias-aware dedup (keep="last")
    newer = _blank_fids_row(
        fecha_consulta="2026-12-27 18:00:00",
        AEROPUERTO="El ALTo",
        OBSERVACION="DESPEGADO",
    )
    older = _blank_fids_row(
        fecha_consulta="2026-12-27 06:00:00",
        AEROPUERTO="Aeropuerto Internacional El Alto",
        OBSERVACION="EN HORARIO",
    )
    df_dedup, stats = reconcile_fids_dataframe(pd.DataFrame([newer, older]), REF_DIR)
    assert len(df_dedup) == 1
    assert stats["dedup_removed_rows"] == 1
    assert df_dedup.iloc[0]["fecha_consulta"] == "2026-12-27 18:00:00"
    assert df_dedup.iloc[0]["estado_normalizado"] == "DESPEGADO"

    # 2. Isolated --merge-existing -> sync-odkn --profile -> Gate 5 pack + verify
    work_data = tmp_path / "data"
    work_knowledge = tmp_path / "knowledge"
    shutil.copytree(DATA_DIR, work_data)
    shutil.copytree(KNOWLEDGE_DIR, work_knowledge)

    fids_sha_before = sha256_file(work_data / "processed" / "vuelos_fids.csv")
    pas_sha_before = sha256_file(work_data / "processed" / "vuelos_pasajes.csv")

    raw_new = tmp_path / "raw_new"
    raw_new.mkdir()
    write_raw_csv(
        pd.DataFrame([_blank_fids_row(NRO_VUELO="OB 9999", ID_ITINERARIO="NEW-9999", CORRELATIVO="999")]),
        FIDS_RAW_COLUMNS,
        raw_new / "vuelos_fids_raw.csv",
    )
    write_raw_csv(
        pd.DataFrame([_blank_pasaje_row(numero_vuelo_bus="OB 9999", fecha_salida="2026-12-30")]),
        PASAJES_RAW_COLUMNS,
        raw_new / "vuelos_pasajes_raw.csv",
    )

    rec_res = reconcile(
        raw_dir=raw_new,
        reference_dir=work_data / "reference",
        processed_dir=work_data / "processed",
        merge_existing=True,
    )
    assert rec_res.report["datasets"]["vuelos_fids"]["input_rows"] == 457
    assert rec_res.report["datasets"]["vuelos_pasajes"]["input_rows"] == 513
    assert sha256_file(work_data / "processed" / "vuelos_fids.csv") != fids_sha_before
    assert sha256_file(work_data / "processed" / "vuelos_pasajes.csv") != pas_sha_before

    odkn_res = sync_odkn(data_dir=work_data, knowledge_dir=work_knowledge, run_profile=True)
    assert odkn_res.profiled is True

    hb = json.loads((work_knowledge / ".odkn" / "drift" / "_run.json").read_text(encoding="utf-8"))
    assert hb["drifted_count"] == 0
    assert hb["error_count"] == 0
    assert validate_odkn_bundle(work_knowledge, strict=True, check_crosswalk=True) == []
    assert sync_schema_indexes(work_knowledge, check=True, stdout_only=False)["stale"] is False

    archive = tmp_path / "merged_bundle.tar.gz"
    pack_bundle_tar_gz(work_knowledge, archive)
    verifier = BundleVerifier(archive, min_trust="discovery", allow_default_paths=False)
    results = verifier.verify_all()
    assert len(results) == 31
    assert all(r.ok is True for r in results)


def _load_comp_sql(comp_path: Path) -> tuple[dict[str, Any], str]:
    match = _FRONTMATTER_RE.match(comp_path.read_text(encoding="utf-8"))
    assert match is not None
    doc = yaml.safe_load(match.group(1))
    blocks = _SQL_BLOCK_RE.findall(match.group(2))
    assert len(blocks) == 1
    return doc, blocks[0]


def test_l12_g12_duckdb_computations_matrix_empty_and_synthetic(tmp_path: Path) -> None:
    """L12-G12: All 4 DuckDB computations on real, $fecha_desde matrix, empty CSVs, and synthetic edges."""
    comp_dir = KNOWLEDGE_DIR / "computations"
    comp_files = sorted(p for p in comp_dir.glob("*.md") if p.name != "index.md")
    assert len(comp_files) == 4

    # (a) Real knowledge/: all 9 INE-DPA codes + $fecha_desde matrix
    orig_cwd = os.getcwd()
    try:
        os.chdir(KNOWLEDGE_DIR)
        con = duckdb.connect(":memory:")
        _, freq_sql = _load_comp_sql(comp_dir / "frecuencias_y_cobertura_territorial.md")
        cur = con.execute(freq_sql, {"fecha_desde": None})
        cols = [d[0] for d in cur.description]
        rows_none = cur.fetchall()
        assert {r[cols.index("codigo_ine_origen")] for r in rows_none} == {f"0{i}" for i in range(1, 10)}
        total_all = sum(r[cols.index("frecuencias_observadas")] for r in rows_none)
        assert total_all == 512

        for param in ("", "2000-01-01"):
            rows_p = con.execute(freq_sql, {"fecha_desde": param}).fetchall()
            assert sum(r[cols.index("frecuencias_observadas")] for r in rows_p) == 512

        rows_str_mid = con.execute(freq_sql, {"fecha_desde": "2026-12-27"}).fetchall()
        rows_date_mid = con.execute(freq_sql, {"fecha_desde": dt.date(2026, 12, 27)}).fetchall()
        assert rows_str_mid == rows_date_mid
        assert 0 < sum(r[cols.index("frecuencias_observadas")] for r in rows_str_mid) <= 512
        assert con.execute(freq_sql, {"fecha_desde": "2099-01-01"}).fetchall() == []
    finally:
        os.chdir(orig_cwd)

    # (b) Header-only empty CSVs -> 0 rows, 0 SQL errors across all 4 computations
    empty_k = tmp_path / "empty_knowledge"
    shutil.copytree(KNOWLEDGE_DIR, empty_k)
    for rel_csv in ("datasets/data/vuelos_fids.csv", "datasets/data/vuelos_pasajes.csv"):
        p = empty_k / rel_csv
        header = p.read_text(encoding="utf-8").splitlines()[0]
        p.write_text(header + "\n", encoding="utf-8")

    try:
        os.chdir(empty_k)
        con_empty = duckdb.connect(":memory:")
        for md_path in sorted(p for p in (empty_k / "computations").glob("*.md") if p.name != "index.md"):
            doc, sql = _load_comp_sql(md_path)
            params = {
                p["name"]: p.get("default")
                for p in (doc.get("parameters") or [])
                if isinstance(p.get("name"), str) and re.search(rf"\${re.escape(p['name'])}\b", sql)
            }
            res = con_empty.execute(sql, params).fetchall() if params else con_empty.execute(sql).fetchall()
            assert res == [], f"Expected 0 rows on empty CSVs for {md_path.name}"
    finally:
        os.chdir(orig_cwd)

    # (c) Synthetic bidirectional dual-highway ATT + unregulated (0,0) NULL bands + accented/uncataloged FIDS
    syn_k = tmp_path / "syn_knowledge"
    shutil.copytree(KNOWLEDGE_DIR, syn_k)
    syn_pasajes_df, _ = reconcile_pasajes_dataframe(
        pd.DataFrame(
            [
                _blank_pasaje_row(
                    tipo_transporte="BUS",
                    origen_codigo="COCHABAMBA",
                    origen_nombre="Cochabamba",
                    destino_codigo="SANTA CRUZ",
                    destino_nombre="Santa Cruz",
                    categoria_cabina="CAMA",
                    numero_vuelo_bus="B1",
                    precio_bob="170.0",
                ),
                _blank_pasaje_row(
                    tipo_transporte="BUS",
                    origen_codigo="SANTA CRUZ",
                    origen_nombre="Santa Cruz",
                    destino_codigo="COCHABAMBA",
                    destino_nombre="Cochabamba",
                    categoria_cabina="CAMA",
                    numero_vuelo_bus="B2",
                    precio_bob="180.0",
                ),
                _blank_pasaje_row(
                    tipo_transporte="BUS",
                    origen_codigo="COCHABAMBA",
                    origen_nombre="Cochabamba",
                    destino_codigo="SANTA CRUZ",
                    destino_nombre="Santa Cruz",
                    categoria_cabina="SUITE",
                    numero_vuelo_bus="B3",
                    precio_bob="260.0",
                ),
            ]
        ),
        REF_DIR,
    )
    syn_fids_df, _ = reconcile_fids_dataframe(
        pd.DataFrame(
            [
                _blank_fids_row(NRO_VUELO="F1", RUTA0="Potosí", ID_ITINERARIO="F1"),
                _blank_fids_row(NRO_VUELO="F2", RUTA0="DESCONOCIDO_XYZ", ID_ITINERARIO="F2"),
                _blank_fids_row(NRO_VUELO="F3", RUTA0="", ID_ITINERARIO="F3"),
                _blank_fids_row(NRO_VUELO="F4", RUTA0="MIAMI", ID_ITINERARIO="F4"),
            ]
        ),
        REF_DIR,
    )
    # Write directly to synthetic knowledge CSVs with LF
    syn_pasajes_df.to_csv(syn_k / "datasets/data/vuelos_pasajes.csv", index=False, lineterminator="\n")
    syn_fids_df.to_csv(syn_k / "datasets/data/vuelos_fids.csv", index=False, lineterminator="\n")
    # Convert boolean column casing to lowercase true/false matching curated contract
    for rel in ("datasets/data/vuelos_pasajes.csv", "datasets/data/vuelos_fids.csv"):
        p = syn_k / rel
        txt = p.read_text(encoding="utf-8").replace(",True,", ",true,").replace(",False,", ",false,")
        txt = re.sub(r",True$", ",true", txt, flags=re.MULTILINE)
        txt = re.sub(r",False$", ",false", txt, flags=re.MULTILINE)
        p.write_text(txt, encoding="utf-8")

    try:
        os.chdir(syn_k)
        con_syn = duckdb.connect(":memory:")
        _, att_sql = _load_comp_sql(syn_k / "computations/brechas_bandas_tarifarias_att.md")
        cur_att = con_syn.execute(att_sql)
        att_cols = [d[0] for d in cur_att.description]
        att_rows = cur_att.fetchall()
        # Zero dual-highway row inflation: exact 3 bus rows total
        assert sum(r[att_cols.index("frecuencias_terrestres")] for r in att_rows) == 3
        suite_rows = [r for r in att_rows if r[att_cols.index("categoria_normalizada")] == "SUITE"]
        assert len(suite_rows) == 1
        assert suite_rows[0][att_cols.index("banda_max_bob")] is None
        assert suite_rows[0][att_cols.index("ofertas_no_reguladas")] == 1

        _, punt_sql = _load_comp_sql(syn_k / "computations/puntualidad_y_estados_naabol.md")
        cur_punt = con_syn.execute(punt_sql)
        p_cols = [d[0] for d in cur_punt.description]
        p_rows = cur_punt.fetchall()
        assert sum(r[p_cols.index("operaciones_totales")] for r in p_rows) == 4
        assert sum(r[p_cols.index("rutas_mapeadas")] for r in p_rows) == 1
        assert sum(r[p_cols.index("rutas_cuarentena")] for r in p_rows) == 3
    finally:
        os.chdir(orig_cwd)


def test_l12_g13_extract_fallback_hierarchy_and_odkn_edge_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L12-G13: extract auto/local_fallback/no-source branches + odkn missing sha/byte_size/index/negative hint."""
    # 1. extract mode="auto" live failure -> git fallback
    monkeypatch.setattr(
        "pasajes_y_vuelos.extract.fetch_fids_live",
        lambda **kw: (_ for _ in ()).throw(RuntimeError("simulated network block")),
    )
    res_auto_fids = extract_fids(data_dir=tmp_path / "auto_data", mode="auto", repo_root=REPO_ROOT)
    assert res_auto_fids.source_mode == "git_fallback"
    assert res_auto_fids.row_count > 0

    monkeypatch.setattr(
        "pasajes_y_vuelos.extract.fetch_pasajes_live",
        lambda **kw: (_ for _ in ()).throw(RuntimeError("simulated network block")),
    )
    res_auto_pas = extract_pasajes(data_dir=tmp_path / "auto_data", mode="auto", repo_root=REPO_ROOT)
    assert res_auto_pas.source_mode == "git_fallback"
    assert res_auto_pas.row_count > 0

    # 2. local_fallback when .git is absent
    no_git_root = tmp_path / "no_git_repo"
    (no_git_root / "data" / "processed").mkdir(parents=True)
    shutil.copy2(DATA_DIR / "processed" / "vuelos_fids.csv", no_git_root / "data" / "processed" / "vuelos_fids.csv")
    shutil.copy2(DATA_DIR / "processed" / "vuelos_pasajes.csv", no_git_root / "data" / "processed" / "vuelos_pasajes.csv")

    res_local_fids = extract_fids(data_dir=no_git_root / "data", mode="fallback", repo_root=no_git_root)
    assert res_local_fids.source_mode == "local_fallback"
    assert res_local_fids.row_count == 456

    res_local_pas = extract_pasajes(data_dir=no_git_root / "data", mode="fallback", repo_root=no_git_root)
    assert res_local_pas.source_mode == "local_fallback"
    assert res_local_pas.row_count == 512

    # 3. RuntimeError when neither git nor local fallback exists
    barren_root = tmp_path / "barren_repo"
    barren_root.mkdir()
    with pytest.raises(RuntimeError):
        extract_fids(data_dir=barren_root / "data", mode="fallback", repo_root=barren_root)
    with pytest.raises(RuntimeError):
        extract_pasajes(data_dir=barren_root / "data", mode="fallback", repo_root=barren_root)

    # 4. odkn.py edge branches
    with pytest.raises(FileNotFoundError):
        sync_odkn(data_dir=DATA_DIR, knowledge_dir=tmp_path / "missing_k_dir", run_profile=False)

    work_k = tmp_path / "edge_k"
    shutil.copytree(KNOWLEDGE_DIR, work_k)

    # 4a. Missing sha256 insertion + byte_size refresh
    fids_md = work_k / "datasets" / "vuelos_fids.md"
    orig_md_text = fids_md.read_text(encoding="utf-8")
    # Remove sha256 line under distributions and inject stale byte_size
    modified_md = re.sub(
        r'(\s+path: "/datasets/data/vuelos_fids\.csv"\n)(\s+sha256: "[^"]+"\n)',
        r"\1      byte_size: 1\n",
        orig_md_text,
    )
    assert modified_md != orig_md_text
    fids_md.write_text(modified_md, encoding="utf-8")
    changed, rel_hashes = _update_frontmatter_hashes(fids_md, work_k)
    assert changed is True
    expected_sha = rel_hashes["datasets/data/vuelos_fids.csv"]
    rebuilt = fids_md.read_text(encoding="utf-8")
    assert f'sha256: "{expected_sha}"' in rebuilt
    actual_size = (work_k / "datasets/data/vuelos_fids.csv").stat().st_size
    assert f"byte_size: {actual_size}" in rebuilt

    # 4b. Negative max_bytes_hint repaired
    acc_path = work_k / ".odkn" / "access" / "datasets" / "vuelos_fids.access.json"
    acc_doc = json.loads(acc_path.read_text(encoding="utf-8"))
    acc_doc["resources"][0]["max_bytes_hint"] = -50
    acc_path.write_text(json.dumps(acc_doc, indent=2) + "\n", encoding="utf-8")
    updated_acc = _refresh_access_hints(work_k)
    assert acc_path in updated_acc
    repaired_hint = json.loads(acc_path.read_text(encoding="utf-8"))["resources"][0]["max_bytes_hint"]
    assert repaired_hint >= actual_size

    # 4c. Missing referenced artifact raises FileNotFoundError
    (work_k / "datasets" / "data" / "vuelos_fids.csv").unlink()
    with pytest.raises(FileNotFoundError):
        _update_frontmatter_hashes(fids_md, work_k)


def test_l12_g14_kaggle_errors_cli_exit_codes_pipeline_and_parity_corruption(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L12-G14: kaggle errors, CLI exit=2 args, full pipeline with sync-odkn, and parity corruption matrix."""
    # 1. kaggle.py error paths
    for var in ("KAGGLE_API_TOKEN", "KAGGLE_USERNAME", "KAGGLE_KEY"):
        monkeypatch.delenv(var, raising=False)
    with pytest.raises(EnvironmentError):
        _resolve_credentials()

    up_dir = tmp_path / "k_in"
    up_dir.mkdir()
    (up_dir / "a.csv").write_text("x\n1\n", encoding="utf-8")

    # Missing kagglehub ImportError -> RuntimeError
    monkeypatch.setitem(sys.modules, "kagglehub", None)  # type: ignore[arg-type]
    with pytest.raises(RuntimeError, match="kagglehub"):
        publish(up_dir, "sociest/transporte", "msg")

    # Non-403 error -> RuntimeError
    fake_kh = types.SimpleNamespace(
        dataset_upload=lambda *a, **kw: (_ for _ in ()).throw(ValueError("HTTP 500 Internal Server Error"))
    )
    monkeypatch.setitem(sys.modules, "kagglehub", fake_kh)
    with pytest.raises(RuntimeError, match="500"):
        publish(up_dir, "sociest/transporte", "msg")

    # 2. CLI argparse validation (rc=2, zero traceback)
    for bad_args in (
        ["extract-fids", "--live", "--fallback"],
        ["extract-pasajes", "--days", "abc"],
        ["unknown-subcmd"],
        [],
    ):
        proc = subprocess.run(
            [sys.executable, "-m", "pasajes_y_vuelos", *bad_args],
            capture_output=True,
            text=True,
            cwd=REPO_ROOT,
            check=False,
        )
        assert proc.returncode == 2, f"Expected rc=2 for {bad_args}, got {proc.returncode}"
        assert "Traceback" not in proc.stderr

    # 3. Full pipeline --fallback --skip-kaggle WITH sync-odkn enabled
    pipe_data = tmp_path / "pipe_data"
    pipe_k = tmp_path / "pipe_knowledge"
    shutil.copytree(KNOWLEDGE_DIR, pipe_k)
    rc_pipe = cli_main(
        [
            "pipeline",
            "--fallback",
            "--skip-kaggle",
            "--data-dir",
            str(pipe_data),
            "--knowledge-dir",
            str(pipe_k),
        ]
    )
    assert rc_pipe == 0
    assert validate_odkn_bundle(pipe_k, strict=True, check_crosswalk=True) == []

    # 4. verify_csv_parquet_parity corruption matrix
    base_csv = tmp_path / "base_pas.csv"
    base_pq = tmp_path / "base_pas.parquet"
    shutil.copy2(DATA_DIR / "processed" / "vuelos_pasajes.csv", base_csv)
    shutil.copy2(DATA_DIR / "processed" / "vuelos_pasajes.parquet", base_pq)
    assert verify_csv_parquet_parity(base_csv, base_pq, PASAJES_ARROW_SCHEMA)["passed"] is True

    # 4a. BOM corruption
    bom_csv = tmp_path / "bom.csv"
    bom_csv.write_bytes(b"\xef\xbb\xbf" + base_csv.read_bytes())
    assert verify_csv_parquet_parity(bom_csv, base_pq, PASAJES_ARROW_SCHEMA)["passed"] is False

    # 4b. CR corruption
    cr_csv = tmp_path / "cr.csv"
    cr_csv.write_bytes(base_csv.read_bytes().replace(b"\n", b"\r\n"))
    assert verify_csv_parquet_parity(cr_csv, base_pq, PASAJES_ARROW_SCHEMA)["passed"] is False

    # 4c. Stripped leading zero ("2") in codigo_ine_origen inside Parquet
    tbl = pq.read_table(base_pq)
    bad_ine = ["2" if i == 0 else v for i, v in enumerate(tbl["codigo_ine_origen"].to_pylist())]
    bad_tbl = tbl.set_column(tbl.schema.get_field_index("codigo_ine_origen"), "codigo_ine_origen", pa.array(bad_ine, type=pa.string()))
    bad_ine_pq = tmp_path / "bad_ine.parquet"
    pq.write_table(bad_tbl, bad_ine_pq)
    res_ine = verify_csv_parquet_parity(base_csv, bad_ine_pq, PASAJES_ARROW_SCHEMA)
    assert res_ine["ine_codes_string_typed"] is False
    assert res_ine["passed"] is False

    # 4d. Column mismatch
    bad_col_csv = tmp_path / "bad_col.csv"
    lines = base_csv.read_text(encoding="utf-8").splitlines()
    bad_col_csv.write_text(lines[0].replace("precio_bob", "precio_mal") + "\n" + "\n".join(lines[1:]) + "\n", encoding="utf-8")
    res_col = verify_csv_parquet_parity(bad_col_csv, base_pq, PASAJES_ARROW_SCHEMA)
    assert res_col["columns_equal"] is False
    assert res_col["passed"] is False

    # 4e. Row-count mismatch
    short_csv = tmp_path / "short.csv"
    short_csv.write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")
    res_row = verify_csv_parquet_parity(short_csv, base_pq, PASAJES_ARROW_SCHEMA)
    assert res_row["row_count_equal"] is False
    assert res_row["passed"] is False


# ---------------------------------------------------------------------------
# Part B & C — Layers 3-4 Production Bug Regressions & Test Gaps
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("report_payload", ['["bad"]', '"just_a_string"', "123", "{malformed"])
def test_l3_bug_01_explorer_non_dict_reconciliation_report(tmp_path: Path, report_payload: str) -> None:
    """L3-BUG-01: non-dict or malformed reconciliation_report.json never crashes sync_dashboard."""
    work_data = tmp_path / "data"
    shutil.copytree(DATA_DIR, work_data)
    (work_data / "processed" / "reconciliation_report.json").write_text(report_payload, encoding="utf-8")
    out_dir = tmp_path / "out"

    res = sync_dashboard(data_dir=work_data, knowledge_dir=KNOWLEDGE_DIR, output_dir=out_dir)
    assert len(res.generated_json) == 5
    resumen = json.loads((out_dir / "resumen.json").read_text(encoding="utf-8"))
    assert re.match(r"^\d{4}-\d{2}-\d{2}$", resumen["actualizacion"])


def test_l3_bug_02_03_04_and_dept_dedup_in_explorer(tmp_path: Path) -> None:
    """L3-BUG-02 (ATT alias merge), L3-BUG-03 (no TRONCAL coercion), L3-BUG-04 (no self-loop), L3-TEST-03 (dept dedup)."""
    work_data = tmp_path / "data"
    work_k = tmp_path / "knowledge"
    (work_data / "processed").mkdir(parents=True)
    shutil.copytree(REF_DIR, work_data / "reference")
    shutil.copytree(KNOWLEDGE_DIR, work_k)

    # Inject duplicate "01" row into departamentos_ine_dpa.csv (L3-TEST-03 dept dedup)
    dept_csv = work_k / "classifications" / "data" / "departamentos_ine_dpa.csv"
    dept_lines = dept_csv.read_text(encoding="utf-8").splitlines()
    dept_csv.write_text("\n".join(dept_lines + [dept_lines[1]]) + "\n", encoding="utf-8")

    # Build curated pasajes covering L3-BUG-02, L3-BUG-03, and L3-BUG-04
    syn_pasajes = pd.DataFrame(
        [
            # L3-BUG-02: COCHABAMBA->SANTA CRUZ + alias CBB->VVI (both terrestrial CAMA, should merge & match ATT 148-207)
            {
                **_blank_pasaje_row(
                    tipo_transporte="BUS",
                    origen_codigo="COCHABAMBA",
                    origen_nombre="Cochabamba",
                    destino_codigo="SANTA CRUZ",
                    destino_nombre="Santa Cruz",
                    categoria_cabina="CAMA",
                    numero_vuelo_bus="B1",
                    precio_bob="170.0",
                ),
                "modo_transporte": "TERRESTRE",
                "categoria_normalizada": "CAMA",
                "codigo_ine_origen": "03",
                "codigo_ine_destino": "07",
                "corredor": "TRONCAL",
                "sin_tarifa_publicada": "false",
                "es_cuarentena": "false",
                "motivo_cuarentena": "",
            },
            {
                **_blank_pasaje_row(
                    tipo_transporte="BUS",
                    origen_codigo="CBB",
                    origen_nombre="CBB",
                    destino_codigo="VVI",
                    destino_nombre="VVI",
                    categoria_cabina="CAMA",
                    numero_vuelo_bus="B2",
                    precio_bob="180.0",
                ),
                "modo_transporte": "TERRESTRE",
                "categoria_normalizada": "CAMA",
                "codigo_ine_origen": "03",
                "codigo_ine_destino": "07",
                "corredor": "TRONCAL",
                "sin_tarifa_publicada": "false",
                "es_cuarentena": "false",
                "motivo_cuarentena": "",
            },
            # L3-BUG-03: Quarantined/international rows with empty & unknown corridor must NOT inflate TRONCAL
            {
                **_blank_pasaje_row(
                    tipo_transporte="VUELO",
                    origen_codigo="VVI",
                    origen_nombre="Santa Cruz",
                    destino_codigo="LIM",
                    destino_nombre="Lima",
                    numero_vuelo_bus="OB700",
                    precio_bob="1500.0",
                ),
                "modo_transporte": "AEREO",
                "categoria_normalizada": "ECONOMICA",
                "codigo_ine_origen": "07",
                "codigo_ine_destino": "",
                "corredor": "NO_MAPEADO",
                "sin_tarifa_publicada": "false",
                "es_cuarentena": "true",
                "motivo_cuarentena": "ruta_internacional",
            },
            {
                **_blank_pasaje_row(
                    tipo_transporte="BUS",
                    origen_codigo="TARIJA",
                    origen_nombre="Tarija",
                    destino_codigo="SALTA",
                    destino_nombre="Salta",
                    numero_vuelo_bus="B9",
                    precio_bob="300.0",
                ),
                "modo_transporte": "TERRESTRE",
                "categoria_normalizada": "SIN_CATEGORIA",
                "codigo_ine_origen": "06",
                "codigo_ine_destino": "",
                "corredor": "",
                "sin_tarifa_publicada": "false",
                "es_cuarentena": "true",
                "motivo_cuarentena": "ciudad_no_catalogada",
            },
            # L3-BUG-04: Self-loop LPB->LPB must produce 0 self-loop arcs
            {
                **_blank_pasaje_row(
                    tipo_transporte="VUELO",
                    origen_codigo="LPB",
                    origen_nombre="La Paz",
                    destino_codigo="LPB",
                    destino_nombre="La Paz",
                    numero_vuelo_bus="OB000",
                    precio_bob="500.0",
                ),
                "modo_transporte": "AEREO",
                "categoria_normalizada": "ECONOMICA",
                "codigo_ine_origen": "02",
                "codigo_ine_destino": "02",
                "corredor": "",
                "sin_tarifa_publicada": "false",
                "es_cuarentena": "false",
                "motivo_cuarentena": "",
            },
        ]
    )
    syn_pasajes.to_csv(work_data / "processed" / "vuelos_pasajes.csv", index=False, lineterminator="\n")
    # Empty valid FIDS CSV
    fids_header = (DATA_DIR / "processed" / "vuelos_fids.csv").read_text(encoding="utf-8").splitlines()[0]
    (work_data / "processed" / "vuelos_fids.csv").write_text(fids_header + "\n", encoding="utf-8")

    out_dir = tmp_path / "pub"
    sync_dashboard(data_dir=work_data, knowledge_dir=work_k, output_dir=out_dir)

    # Check dept dedup == 9
    territorio = json.loads((out_dir / "territorio.json").read_text(encoding="utf-8"))
    assert len(territorio["departamentos"]) == 9

    # Check L3-BUG-04: zero self-loop arcs
    assert all(a["origen_id"] != a["destino_id"] for a in territorio["arcos"])

    # Check L3-BUG-02: COCHABAMBA->SANTA CRUZ + CBB->VVI merged into 1 entry with ATT band (148, 207) En banda
    tarifas = json.loads((out_dir / "tarifas.json").read_text(encoding="utf-8"))
    cbb_vvi = [r for r in tarifas["terrestre"] if r["categoria"] == "Cama"]
    assert len(cbb_vvi) == 1
    assert cbb_vvi[0]["frecuencias"] == 2
    assert cbb_vvi[0]["banda_min_bob"] == 148.0
    assert cbb_vvi[0]["banda_max_bob"] == 207.0
    assert cbb_vvi[0]["estado"] == "En banda"

    # Check L3-BUG-03: TRONCAL only counted the 2 real TRONCAL rows, NOT the 3 unclassified/empty rows
    resumen = json.loads((out_dir / "resumen.json").read_text(encoding="utf-8"))
    troncal = next(c for c in resumen["corredores"] if c["corredor"] == "Eje Troncal")
    assert troncal["frecuencias"] == 2
    with (out_dir / "pasajes.csv").open("r", encoding="utf-8", newline="") as fh:
        csv_corredores = {r["Corredor"] for r in csv.DictReader(fh)}
    assert "No clasificado" in csv_corredores
    assert "NO_MAPEADO" not in csv_corredores


def test_l3_test_01_xss_static_sink_guard_and_explorer_payload_hygiene(tmp_path: Path) -> None:
    """L3-TEST-01: Zero unsafe HTML sinks in dashboard/src/** and safe explorer sync with XSS payloads."""
    sink_re = re.compile(r"\b(innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval)\s*\(|\b(innerHTML|outerHTML)\s*=|set:html|\bnew\s+Function\b")
    for src_file in sorted((DASHBOARD_DIR / "src").rglob("*")):
        if src_file.suffix not in (".astro", ".js", ".ts", ".mjs"):
            continue
        content = src_file.read_text(encoding="utf-8")
        hit = sink_re.search(content)
        assert hit is None, f"Unsafe HTML/eval sink {hit.group(0)!r} found in {src_file}"

    # Explorer pass-through with XSS payload strings produces valid strict JSON without errors
    work_data = tmp_path / "data"
    (work_data / "processed").mkdir(parents=True)
    shutil.copytree(REF_DIR, work_data / "reference")
    xss = '<img src=x onerror="window.__xss=1">'
    df_p, _ = reconcile_pasajes_dataframe(
        pd.DataFrame([_blank_pasaje_row(empresa_aerolinea=xss, origen_nombre=xss)]), REF_DIR
    )
    df_f, _ = reconcile_fids_dataframe(
        pd.DataFrame([_blank_fids_row(NOMBRE_AEROLINEA=xss, NRO_VUELO=xss)]), REF_DIR
    )
    df_p.to_csv(work_data / "processed" / "vuelos_pasajes.csv", index=False, lineterminator="\n")
    df_f.to_csv(work_data / "processed" / "vuelos_fids.csv", index=False, lineterminator="\n")

    out_dir = tmp_path / "xss_out"
    res = sync_dashboard(data_dir=work_data, knowledge_dir=KNOWLEDGE_DIR, output_dir=out_dir)
    assert len(res.generated_json) == 5
    for jp in res.generated_json:
        json.loads(jp.read_text(encoding="utf-8"))


def test_l3_bug_04_08_09_10_and_geo_winding_via_node() -> None:
    """L3-BUG-04, L3-BUG-08, L3-BUG-09, L3-BUG-10, L3-TEST-03: Node ESM tests for ui.js, geo.js, & tarifas.astro."""
    # Verify tarifas.astro covers all terrestrial _CATEGORIA_LABELS and aria-controls (L3-BUG-09)
    tarifas_src = (DASHBOARD_DIR / "src" / "pages" / "tarifas.astro").read_text(encoding="utf-8")
    assert 'aria-controls="panel-aereo"' in tarifas_src
    assert 'aria-controls="panel-terrestre"' in tarifas_src
    for key in ("NORMAL", "SEMICAMA", "CAMA", "SUITE", "SIN_CATEGORIA"):
        label = _CATEGORIA_LABELS[key]
        assert f'<option value="{label}">{label}</option>' in tarifas_src

    node_script = """
import assert from "node:assert/strict";
import { geoArea } from "d3-geo";
import { fmtInt, fmtBob, fmtPct, normalizeBasePath } from "./src/lib/ui.js";
import { renderBoliviaMap, rewindForD3Geo } from "./src/lib/geo.js";
import boliviaRawGeo from "./src/data/geo/bolivia_departments.json" with { type: "json" };

// L3-BUG-08: fmtInt / fmtBob / fmtPct finite & empty checks
for (const bad of [null, undefined, "", "   ", NaN, Infinity, -Infinity, "abc", true, false]) {
  assert.equal(fmtInt(bad), "—", `fmtInt(${String(bad)})`);
  assert.equal(fmtBob(bad), "—", `fmtBob(${String(bad)})`);
  assert.equal(fmtPct(bad), "—", `fmtPct(${String(bad)})`);
  assert.equal(fmtPct(bad, true), "—", `fmtPct(${String(bad)}, true)`);
}
assert.ok(fmtBob(0).includes("0") && fmtBob(0).endsWith("BOB"));
assert.ok(fmtPct(12.5, true).startsWith("+"));

// L3-BUG-10: BASE_PATH leading & trailing slash normalization
assert.equal(normalizeBasePath("/"), "/");
assert.equal(normalizeBasePath(""), "/");
assert.equal(normalizeBasePath("/pasajes-y-vuelos"), "/pasajes-y-vuelos/");
assert.equal(normalizeBasePath("/pasajes-y-vuelos/"), "/pasajes-y-vuelos/");
assert.equal(normalizeBasePath("pasajes-y-vuelos"), "/pasajes-y-vuelos/");
assert.equal(normalizeBasePath("pasajes-y-vuelos/"), "/pasajes-y-vuelos/");

// L3-TEST-03: bolivia_departments.json non-inverted spherical area after rewindForD3Geo()
const rewound = rewindForD3Geo(boliviaRawGeo);
assert.equal(rewound.features.length, 9);
for (const feat of rewound.features) {
  const area = geoArea(feat);
  assert.ok(area > 0 && area < 0.05, `Unexpected spherical geoArea=${area} for ${feat.properties?.codigo_ine}`);
}

// L3-BUG-04: renderBoliviaMap skips self-loops, dist<0.5, and non-finite coords (lat=95/-90/NaN)
class StubEl {
  constructor(tag) {
    this.tag = tag;
    this.attrs = {};
    this.children = [];
    this.textContent = "";
  }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = [...nodes]; }
  addEventListener() {}
  serialize() {
    const a = Object.entries(this.attrs).map(([k, v]) => `${k}="${v}"`).join(" ");
    const c = this.children.map((ch) => (typeof ch === "string" ? ch : ch.serialize())).join("");
    return `<${this.tag}${a ? " " + a : ""}>${this.textContent}${c}</${this.tag}>`;
  }
}
globalThis.document = {
  createElementNS: (_ns, tag) => new StubEl(tag),
};
const host = new StubEl("div");
const res = renderBoliviaMap(host, {
  departamentos: rewound.features.map((f) => ({
    codigo_ine: f.properties.codigo_ine,
    departamento: f.properties.departamento,
    frecuencias_total: 10,
    frecuencias_aereo: 5,
    frecuencias_terrestre: 5,
  })),
  nodos: [
    { id: "ok_lpz", nombre: "La Paz", tipo: "aeropuerto", tipo_etiqueta: "Aeropuerto", departamento: "La Paz", latitud: -16.5, longitud: -68.15 },
    { id: "bad_lat95", nombre: "Bad95", tipo: "aeropuerto", tipo_etiqueta: "Aeropuerto", departamento: "X", latitud: 95, longitud: -65 },
    { id: "bad_pole", nombre: "Pole", tipo: "aeropuerto", tipo_etiqueta: "Aeropuerto", departamento: "X", latitud: -90, longitud: -65 },
    { id: "bad_nan", nombre: "NaNNode", tipo: "terminal", tipo_etiqueta: "Terminal", departamento: "X", latitud: NaN, longitud: -65 },
  ],
  arcos: [
    // Self-loop must be skipped
    { origen_id: "ok_lpz", destino_id: "ok_lpz", origen_nombre: "LPZ", destino_nombre: "LPZ", modo: "aereo", modo_etiqueta: "Aéreo", frecuencias: 5, tarifa_mediana_bob: 500, origen_lat: -16.5, origen_lng: -68.15, destino_lat: -16.5, destino_lng: -68.15 },
    // Out-of-bounds latitude (lat=95 -> NaN) must be skipped
    { origen_id: "ok_lpz", destino_id: "bad_lat95", origen_nombre: "LPZ", destino_nombre: "Bad95", modo: "aereo", modo_etiqueta: "Aéreo", frecuencias: 5, tarifa_mediana_bob: 500, origen_lat: -16.5, origen_lng: -68.15, destino_lat: 95, destino_lng: -65 },
    // Pole latitude (lat=-90 -> Infinity) must be skipped
    { origen_id: "ok_lpz", destino_id: "bad_pole", origen_nombre: "LPZ", destino_nombre: "Pole", modo: "terrestre", modo_etiqueta: "Terrestre", frecuencias: 5, tarifa_mediana_bob: 200, origen_lat: -16.5, origen_lng: -68.15, destino_lat: -90, destino_lng: -65 },
    // Valid arc LPZ -> SCZ
    { origen_id: "ok_lpz", destino_id: "ok_scz", origen_nombre: "LPZ", destino_nombre: "SCZ", modo: "aereo", modo_etiqueta: "Aéreo", frecuencias: 12, tarifa_mediana_bob: 713, origen_lat: -16.5, origen_lng: -68.15, destino_lat: -17.64, destino_lng: -63.14 },
  ],
});
assert.equal(res.visibleArcsCount, 1, `Expected 1 valid rendered arc, got ${res.visibleArcsCount}`);
const svgMarkup = host.serialize();
assert.ok(!svgMarkup.includes("NaN"), "Found NaN in rendered SVG markup");
assert.ok(!svgMarkup.includes("Infinity"), "Found Infinity in rendered SVG markup");
console.log("NODE_TIER5_OK");
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", node_script],
        capture_output=True,
        text=True,
        cwd=DASHBOARD_DIR,
        check=False,
    )
    assert proc.returncode == 0, f"Node test failed:\nstdout={proc.stdout}\nstderr={proc.stderr}"
    assert "NODE_TIER5_OK" in proc.stdout


def test_l3_test_03_all_four_public_csvs_full_cell_hygiene(tmp_path: Path) -> None:
    """L3-TEST-03: Exact 4 thematic CSVs, UTF-8 no-BOM LF, zero jargon/snake_case across EVERY cell."""
    out_dir = tmp_path / "pub_data"
    res = sync_dashboard(data_dir=DATA_DIR, knowledge_dir=KNOWLEDGE_DIR, output_dir=out_dir)
    assert len(res.generated_csv) == 4

    for csv_path in sorted(res.generated_csv):
        raw = csv_path.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"BOM in {csv_path.name}"
        assert b"\r" not in raw, f"CR in {csv_path.name}"
        text = raw.decode("utf-8")
        with csv_path.open("r", encoding="utf-8", newline="") as fh:
            rows = list(csv.reader(fh))
        assert len(rows) >= 2, f"Expected rows in {csv_path.name}"
        for r_idx, row in enumerate(rows):
            for c_idx, cell in enumerate(row):
                hit = _FORBIDDEN_CELL_RE.search(cell)
                assert hit is None, (
                    f"Forbidden term {hit.group(0)!r} in {csv_path.name} row {r_idx} col {c_idx}: {cell!r}"
                )
        assert text.endswith("\n")


def test_l4_test_01_workflow_kaggle_auth_bash_matrix_and_deploy_copublish(tmp_path: Path) -> None:
    """L4-TEST-01: Execute pipeline.yml kaggle_auth bash across 6 secret matrices + deploy-pages.yml cp -R dotfiles."""
    pipeline_wf = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "pipeline.yml").read_text(encoding="utf-8"))
    auth_steps = [s for s in pipeline_wf["jobs"]["etl"]["steps"] if s.get("id") == "kaggle_auth"]
    assert len(auth_steps) == 1
    auth_script = auth_steps[0]["run"]

    matrix = [
        ({}, "enabled=false"),
        ({"KAGGLE_API_TOKEN": "KGAT_abc"}, "enabled=true"),
        ({"KAGGLE_USERNAME": "u", "KAGGLE_KEY": "k"}, "enabled=true"),
        ({"KAGGLE_KEY": "KGAT_promoted"}, "enabled=true"),
        ({"KAGGLE_USERNAME": "u"}, "enabled=false"),
        ({"KAGGLE_KEY": "non_kgat_key"}, "enabled=false"),
    ]
    for idx, (secrets_env, expected) in enumerate(matrix):
        gh_out = tmp_path / f"gh_out_{idx}.txt"
        gh_out.write_text("", encoding="utf-8")
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "GITHUB_OUTPUT": str(gh_out), **secrets_env}
        proc = subprocess.run(
            ["bash", "-c", auth_script],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        assert proc.returncode == 0, f"matrix {idx} failed: {proc.stderr}"
        assert gh_out.read_text(encoding="utf-8").strip() == expected, f"matrix {idx} mismatch"

    # Execute deploy-pages.yml co-publish step in isolated tmp_path and verify .odkn/ dotfiles & .nojekyll
    deploy_wf = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "deploy-pages.yml").read_text(encoding="utf-8"))
    build_steps = deploy_wf["jobs"]["build"]["steps"]
    build_step = next(s for s in build_steps if s.get("name") == "Build Astro 5 static site")
    assert "steps.pages.outputs.origin || format('https://{0}.github.io', github.repository_owner)" in str(
        build_step["env"]["SITE_URL"]
    )

    stage_root = tmp_path / "stage_repo"
    (stage_root / "dashboard" / "dist").mkdir(parents=True)
    shutil.copytree(KNOWLEDGE_DIR, stage_root / "knowledge")

    copub_step = next(s for s in build_steps if "Co-publish ODKN bundle" in s.get("name", ""))
    proc_cp = subprocess.run(
        ["bash", "-c", copub_step["run"]],
        capture_output=True,
        text=True,
        cwd=stage_root,
        check=False,
    )
    assert proc_cp.returncode == 0, f"cp step failed: {proc_cp.stderr}"
    dist_dir = stage_root / "dashboard" / "dist"
    assert (dist_dir / ".nojekyll").is_file()
    for rel in (
        "knowledge/.odkn/drift/_run.json",
        "knowledge/.odkn/access/datasets/vuelos_fids.access.json",
        "knowledge/.odkn/policy/datasets/vuelos_fids.policy.json",
    ):
        target = dist_dir / rel
        assert target.is_file(), f"Missing co-published dotfile: {rel}"
        json.loads(target.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Round 2 Tier 5 Regressions — Layers 1-2 (R2-L12-G01..G07) & Layers 3-4 (L3-R2-BUG-01..03)
# ---------------------------------------------------------------------------


def test_r2_l12_g01_live_fetchers_no_retry_duplication_silent_drop_or_null_corruption() -> None:
    """R2-L12-G01: Live fetchers never retry-duplicate, silently drop valid items, or corrupt JSON nulls."""

    class _FakeResp:
        def __init__(self, payload: Any, status_code: int = 200) -> None:
            self.status_code = status_code
            self._payload = payload

        def json(self) -> Any:
            return self._payload

    # 1a. Flights (groups format): valid row with JSON nulls + malformed price row + valid row 3
    flight_groups_payload = {
        "groups": [
            {
                "priceTotal": 500.0,
                "departureFlights": [
                    {
                        "flightNumber": "OB1",
                        "duration": "1h",
                        "airline": {"name": None, "iata": None},
                        "airportOrigin": {"iataCode": None, "city": None},
                        "airportDestiny": {"iataCode": None, "city": None},
                        "departureDatetime": None,
                        "arrivalDatetime": None,
                        "connections": [],
                    }
                ],
            },
            {
                "priceTotal": "N/A",
                "departureFlights": [
                    {
                        "flightNumber": "OB_BAD",
                        "airline": {"name": "BoA", "iata": "OB"},
                        "airportOrigin": {"iataCode": "LPB", "city": "La Paz"},
                        "airportDestiny": {"iataCode": "VVI", "city": "Santa Cruz"},
                        "connections": [],
                    }
                ],
            },
            {
                "priceTotal": 650.0,
                "departureFlights": [
                    {
                        "flightNumber": "8J200",
                        "airline": {"name": "EcoJet", "iata": "8J"},
                        "airportOrigin": {"iataCode": "LPB", "city": "La Paz"},
                        "airportDestiny": {"iataCode": "VVI", "city": "Santa Cruz"},
                        "connections": [],
                    }
                ],
            },
        ]
    }
    # 1b. Flights (Amadeus branch with non-list groups=123 & malformed segments=123)
    flight_amadeus_payload = {
        "groups": 123,
        "data": [
            {
                "price": {"total": 450.0, "max": None, "min": ""},
                "segments": [
                    {
                        "origin": None,
                        "destination": None,
                        "airline": "OB",
                        "flightNumber": "OB10",
                    }
                ],
            },
            {"price": {"total": 500.0}, "segments": 123},
            {
                "price": {"total": "N/A", "max": {}, "min": True},
                "segments": [
                    {
                        "origin": "CBB",
                        "destination": "VVI",
                        "airline": "OB",
                        "flightNumber": "OB_NA",
                    }
                ],
            },
            {
                "price": {"total": 700.0},
                "segments": [
                    {
                        "origin": "CBB",
                        "destination": "VVI",
                        "airline": "8J",
                        "flightNumber": "OB2",
                    }
                ],
            },
        ],
    }

    post_calls = 0
    flight_payloads = [flight_groups_payload, flight_amadeus_payload]

    class _FlightSession:
        def post(self, *args: Any, **kwargs: Any) -> _FakeResp:
            nonlocal post_calls
            payload = flight_payloads[post_calls]
            post_calls += 1
            return _FakeResp(payload)

    flight_rows = fetch_flights_for_date(
        token="tok",
        target_date="2026-12-28",
        now_str="2026-12-27 10:00:00",
        rutas_vuelos=[("LPB", "VVI"), ("CBB", "VVI")],
        session=_FlightSession(),  # type: ignore[arg-type]
        request_delay=0.0,
        max_attempts=3,
        sleep_fn=lambda _: None,
    )
    assert post_calls == 2, f"Expected exactly 1 POST per route (2 total), got {post_calls}"
    flight_nums = [r["numero_vuelo_bus"] for r in flight_rows]
    assert flight_nums == ["OB1", "OB_BAD", "8J200", "OB10", "OB_NA", "OB2"]
    # Explicit JSON nulls fall back to orig/dest and "" (never None or "None")
    ob1 = flight_rows[0]
    assert ob1["origen_codigo"] == "LPB"
    assert ob1["origen_nombre"] == "LPB"
    assert ob1["destino_codigo"] == "VVI"
    assert ob1["destino_nombre"] == "VVI"
    assert ob1["empresa_aerolinea"] == ""
    assert ob1["codigo_empresa"] == ""
    assert ob1["fecha_hora_salida"] == ""
    assert ob1["fecha_hora_llegada"] == ""
    # Malformed prices coerce cleanly to 0.0 without dropping subsequent valid rows
    assert flight_rows[1]["precio_bob"] == 0.0
    assert flight_rows[2]["precio_bob"] == 650.0
    # Amadeus null max/min fall back to price
    assert flight_rows[3]["precio_bob"] == 450.0
    assert flight_rows[3]["precio_max_bob"] == 450.0
    assert flight_rows[3]["precio_minimo_bob"] == 450.0
    assert flight_rows[3]["origen_codigo"] == "CBB"
    assert flight_rows[3]["destino_codigo"] == "VVI"
    assert flight_rows[4]["precio_bob"] == 0.0
    assert flight_rows[5]["precio_bob"] == 700.0

    # 2. Buses: online endpoint (nulls + malformed price + valid row 3) + counter windows (explicit 0.0)
    bus_online_payload = [
        {
            "origin": None,
            "destination": None,
            "nameCompany": "Trans Bolivar",
            "company": None,
            "codBus": "BOLIVAR",
            "departureDate": None,
            "arrivalDate": None,
            "category": None,
            "typeBus": None,
            "hours": None,
            "minutes": None,
            "price": 120.0,
            "priceMax": None,
            "minimum": None,
        },
        {
            "origin": "LA PAZ",
            "destination": "ORURO",
            "nameCompany": "Bad Co",
            "company": "BAD",
            "codBus": "BAD_CO",
            "price": "N/A",
            "priceMax": {},
            "minimum": True,
        },
        {
            "origin": "LA PAZ",
            "destination": "ORURO",
            "nameCompany": "Flota Sur",
            "company": 77,
            "codBus": "FLOTA_SUR",
            "hours": 3,
            "minutes": 30,
            "price": 140.0,
            "priceMax": 160.0,
            "minimum": 110.0,
        },
    ]
    bus_windows_payload = [
        {
            "origin": "LA PAZ",
            "destination": "ORURO",
            "nameCompany": "Ventanilla Express",
            "company": 0,
            "codBus": "VENT_0",
            "hours": 4,
            "minutes": 0,
            "price": 120.0,
            "priceMax": 0.0,
            "minimum": 0.0,
        }
    ]

    get_calls = 0
    bus_payloads = [bus_online_payload, bus_windows_payload]

    class _BusSession:
        def get(self, *args: Any, **kwargs: Any) -> _FakeResp:
            nonlocal get_calls
            payload = bus_payloads[get_calls]
            get_calls += 1
            return _FakeResp(payload)

    bus_rows = fetch_buses_for_date(
        token="tok",
        target_date="2026-12-28",
        now_str="2026-12-27 10:00:00",
        rutas_flota=[("LA PAZ", "ORURO")],
        session=_BusSession(),  # type: ignore[arg-type]
        request_delay=0.0,
        max_attempts=3,
        sleep_fn=lambda _: None,
    )
    assert get_calls == 2, f"Expected exactly 1 GET per bus endpoint (2 total), got {get_calls}"
    assert [r["numero_vuelo_bus"] for r in bus_rows] == ["BOLIVAR", "BAD_CO", "FLOTA_SUR", "VENT_0"]

    bolivar = bus_rows[0]
    assert bolivar["origen_codigo"] == "LA PAZ"
    assert bolivar["destino_codigo"] == "ORURO"
    assert bolivar["codigo_empresa"] == ""
    assert bolivar["escalas_duracion"] == "Directo (0h 0m)"
    assert bolivar["precio_bob"] == 120.0
    assert bolivar["precio_max_bob"] == 120.0
    assert bolivar["precio_minimo_bob"] == 120.0
    for row in bus_rows:
        for val in row.values():
            assert val != "None"
            if isinstance(val, str):
                assert "None" not in val

    assert bus_rows[1]["precio_bob"] == 0.0
    assert bus_rows[2]["precio_bob"] == 140.0
    assert bus_rows[2]["precio_max_bob"] == 160.0
    assert bus_rows[2]["precio_minimo_bob"] == 110.0

    # Counter windows preserve explicit 0.0 and company=0
    vent = bus_rows[3]
    assert vent["codigo_empresa"] == "0"
    assert vent["precio_bob"] == 120.0
    assert vent["precio_max_bob"] == 0.0
    assert vent["precio_minimo_bob"] == 0.0


def test_r2_l12_g02_escalas_duracion_int64_overflow_and_false_escala_backfill(tmp_path: Path) -> None:
    """R2-L12-G02: Huge escalas_duracion integer never overflows CLI reconcile, and es_escala='false' yields (False, 0)."""
    raw_dir = tmp_path / "raw"
    proc_dir = tmp_path / "processed"
    raw_dir.mkdir()

    write_raw_csv(pd.DataFrame([_blank_fids_row()]), FIDS_RAW_COLUMNS, raw_dir / "vuelos_fids.csv")
    write_raw_csv(
        pd.DataFrame(
            [
                _blank_pasaje_row(
                    numero_vuelo_bus="OB999",
                    es_escala="",
                    numero_escalas="",
                    escalas_duracion="99999999999999999999 escala (CBB)",
                ),
            ]
        ),
        PASAJES_RAW_COLUMNS,
        raw_dir / "vuelos_pasajes.csv",
    )

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pasajes_y_vuelos",
            "reconcile",
            "--raw-dir",
            str(raw_dir),
            "--reference-dir",
            str(REF_DIR),
            "--processed-dir",
            str(proc_dir),
        ],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=False,
    )
    assert proc.returncode == 0, f"CLI reconcile failed: stderr={proc.stderr}"
    assert "Traceback" not in proc.stderr
    tbl = pq.read_table(proc_dir / "vuelos_pasajes.parquet")
    assert tbl["numero_escalas"].to_pylist() == [0]
    assert tbl["es_escala"].to_pylist() == [False]

    # Direct DataFrame checks: es_escala="false" + empty numero_escalas + "1 escala" -> (False, 0)
    # and empty es_escala + empty numero_escalas + "2 escalas" -> (True, 2)
    df_out, _ = reconcile_pasajes_dataframe(
        pd.DataFrame(
            [
                _blank_pasaje_row(
                    numero_vuelo_bus="OB1",
                    es_escala="false",
                    numero_escalas="",
                    escalas_duracion="1 escala (CBB)",
                ),
                _blank_pasaje_row(
                    numero_vuelo_bus="OB2",
                    es_escala="",
                    numero_escalas="",
                    escalas_duracion="2 escalas (CBB, VVI)",
                ),
            ]
        ),
        REF_DIR,
    )
    by_num = {r["numero_vuelo_bus"]: (bool(r["es_escala"]), int(r["numero_escalas"])) for r in df_out.to_dict(orient="records")}
    assert by_num["OB1"] == (False, 0)
    assert by_num["OB2"] == (True, 2)


def test_r2_l12_g03_parity_rejects_null_boolean_parquet(tmp_path: Path) -> None:
    """R2-L12-G03: verify_csv_parquet_parity strictly rejects Arrow NULL in boolean columns."""
    base_csv = tmp_path / "pas.csv"
    base_pq = tmp_path / "pas.parquet"
    shutil.copy2(DATA_DIR / "processed" / "vuelos_pasajes.csv", base_csv)
    shutil.copy2(DATA_DIR / "processed" / "vuelos_pasajes.parquet", base_pq)

    assert verify_csv_parquet_parity(base_csv, base_pq, PASAJES_ARROW_SCHEMA)["passed"] is True

    tbl = pq.read_table(base_pq)
    vals = tbl["es_cuarentena"].to_pylist()
    # Find a row where CSV has "false" (Parquet False) and replace with Arrow NULL (None)
    false_idx = vals.index(False)
    vals[false_idx] = None
    null_tbl = tbl.set_column(
        tbl.schema.get_field_index("es_cuarentena"),
        "es_cuarentena",
        pa.array(vals, type=pa.bool_()),
    )
    null_pq = tmp_path / "null_bool.parquet"
    pq.write_table(null_tbl, null_pq)

    res = verify_csv_parquet_parity(base_csv, null_pq, PASAJES_ARROW_SCHEMA)
    assert res["cell_values_equal"] is False
    assert res["passed"] is False


def test_r2_l12_g04_pasajes_hyphenated_international_destinations() -> None:
    """R2-L12-G04: Hyphenated international hubs without spaces classify as ruta_internacional in pasajes."""
    hubs = ["PANAMA-TOCUMEN", "SAO PAULO-GUARULHOS", "BUENOS AIRES-EZEIZA", "PANAMA  -  TOCUMEN"]
    rows = []
    for idx, hub in enumerate(hubs):
        rows.append(
            _blank_pasaje_row(
                tipo_transporte="VUELO",
                origen_codigo="VVI",
                origen_nombre="Santa Cruz",
                destino_codigo=hub,
                destino_nombre=hub,
                numero_vuelo_bus=f"OB7{idx}",
            )
        )
        rows.append(
            _blank_pasaje_row(
                tipo_transporte="BUS",
                origen_codigo="SANTA CRUZ",
                origen_nombre="Santa Cruz",
                destino_codigo=hub,
                destino_nombre=hub,
                numero_vuelo_bus=f"BUS7{idx}",
            )
        )

    df_out, _ = reconcile_pasajes_dataframe(pd.DataFrame(rows), REF_DIR)
    assert len(df_out) == len(rows)
    for rec in df_out.to_dict(orient="records"):
        assert rec["es_cuarentena"] is True
        assert rec["motivo_cuarentena"] == "ruta_internacional", (
            f"Expected ruta_internacional for {rec['tipo_transporte']} {rec['destino_codigo']!r}, "
            f"got {rec['motivo_cuarentena']!r}"
        )


def test_r2_l12_g05_nat_sentinel_and_parse_float_safe_overflow() -> None:
    """R2-L12-G05: pd.NaT never leaks 'NaT'/'NAT' and _parse_float_safe catches OverflowError."""
    assert _parse_float_safe(10**400) == (0.0, True)
    assert _parse_float_safe(pd.NaT) == (0.0, True)
    assert _clean_cell_str(pd.NaT) == ("", False)
    assert fold_ascii_upper(pd.NaT) == ""

    df_fids, _ = reconcile_fids_dataframe(
        pd.DataFrame([_blank_fids_row(RUTA0=pd.NaT)]),
        REF_DIR,
    )
    assert len(df_fids) == 1
    row = df_fids.iloc[0]
    assert row["ruta_raw"] == ""
    assert bool(row["es_cuarentena"]) is True
    assert row["motivo_cuarentena"] == "ruta_vacia"


def test_r2_l12_g06_odkn_refresh_access_hints_malformed_json_no_traceback(tmp_path: Path) -> None:
    """R2-L12-G06: Malformed .access.json & boolean max_bytes_hint raise ValueError and exit rc=1 cleanly."""
    payloads = [
        "[]",
        '{"resources": null}',
        '{"resources": ["bad"]}',
        json.dumps(
            {
                "resources": [
                    {
                        "access_kind": "tabular-descriptor",
                        "distribution_ref": "datasets/data/vuelos_fids.csv",
                        "max_bytes_hint": True,
                    }
                ]
            }
        ),
    ]
    for idx, payload in enumerate(payloads):
        work_k = tmp_path / f"k_{idx}"
        shutil.copytree(KNOWLEDGE_DIR, work_k)
        acc_path = work_k / ".odkn" / "access" / "datasets" / "vuelos_fids.access.json"
        acc_path.write_text(payload + "\n", encoding="utf-8")

        with pytest.raises(ValueError):
            _refresh_access_hints(work_k)

        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "pasajes_y_vuelos",
                "sync-odkn",
                "--no-profile",
                "--data-dir",
                str(DATA_DIR),
                "--knowledge-dir",
                str(work_k),
            ],
            capture_output=True,
            text=True,
            cwd=REPO_ROOT,
            check=False,
        )
        assert proc.returncode == 1, f"case {idx}: expected rc=1, got {proc.returncode}"
        assert "[ERROR]" in proc.stderr, f"case {idx}: missing [ERROR] in stderr={proc.stderr!r}"
        assert "Traceback" not in proc.stderr, f"case {idx}: raw traceback leaked: {proc.stderr}"


def test_r2_l12_g07_legacy_wrappers_clean_systemexit_on_missing_dirs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2-L12-G07: scripts/condense_data.py and scripts/build_dashboard_dataset.py exit cleanly via SystemExit."""
    empty_data = tmp_path / "empty_data"
    empty_data.mkdir()

    for script_name in ("condense_data.py", "build_dashboard_dataset.py"):
        script_path = REPO_ROOT / "scripts" / script_name
        spec = importlib.util.spec_from_file_location(f"_tier5_{script_path.stem}", script_path)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        monkeypatch.setattr(mod, "DATA_DIR", empty_data)
        with pytest.raises(SystemExit) as exc_info:
            mod.main([])
        assert isinstance(exc_info.value.code, str) and len(exc_info.value.code.strip()) > 0


def test_r2_l3_bug_01_terrestrial_kpi_counts_real_and_aerial_only(tmp_path: Path) -> None:
    """L3-R2-BUG-01: resumen.json exposes terrestrial-only priced/unpriced KPIs on real & aerial-only data."""
    # 1. Real snapshot
    real_out = tmp_path / "real_out"
    sync_dashboard(data_dir=DATA_DIR, knowledge_dir=KNOWLEDGE_DIR, output_dir=real_out)
    resumen = json.loads((real_out / "resumen.json").read_text(encoding="utf-8"))
    kpis = resumen["kpis"]
    assert kpis["frecuencias_terrestres"] == 338
    assert kpis["frecuencias_terrestres_con_tarifa"] == 274
    assert kpis["frecuencias_terrestres_sin_tarifa"] == 64
    assert (
        kpis["frecuencias_terrestres_con_tarifa"] + kpis["frecuencias_terrestres_sin_tarifa"]
        == kpis["frecuencias_terrestres"]
    )
    # Legacy total keys preserved untouched
    assert kpis["frecuencias_con_tarifa"] == 448
    assert kpis["frecuencias_sin_tarifa"] == 64

    # 2. Aerial-only synthetic snapshot (1 priced flight, 0 buses)
    air_data = tmp_path / "air_data"
    (air_data / "processed").mkdir(parents=True)
    shutil.copytree(REF_DIR, air_data / "reference")
    df_air, _ = reconcile_pasajes_dataframe(
        pd.DataFrame([_blank_pasaje_row(precio_bob="500.0")]),
        REF_DIR,
    )
    df_air.to_csv(air_data / "processed" / "vuelos_pasajes.csv", index=False, lineterminator="\n")
    fids_header = (DATA_DIR / "processed" / "vuelos_fids.csv").read_text(encoding="utf-8").splitlines()[0]
    (air_data / "processed" / "vuelos_fids.csv").write_text(fids_header + "\n", encoding="utf-8")

    air_out = tmp_path / "air_out"
    sync_dashboard(data_dir=air_data, knowledge_dir=KNOWLEDGE_DIR, output_dir=air_out)
    air_kpis = json.loads((air_out / "resumen.json").read_text(encoding="utf-8"))["kpis"]
    assert air_kpis["frecuencias_terrestres"] == 0
    assert air_kpis["frecuencias_terrestres_con_tarifa"] == 0
    assert air_kpis["frecuencias_terrestres_sin_tarifa"] == 0
    assert air_kpis["frecuencias_con_tarifa"] == 1
    assert air_kpis["frecuencias_sin_tarifa"] == 0
    assert air_kpis["tarifa_mediana_terrestre_bob"] is None

    # Verify index.astro uses terrestrial-specific KPI fields
    index_src = (DASHBOARD_DIR / "src" / "pages" / "index.astro").read_text(encoding="utf-8")
    assert "frecuencias_terrestres_con_tarifa" in index_src
    assert "frecuencias_terrestres_sin_tarifa" in index_src


def test_r2_l3_bug_02_territorio_active_departments_computation(tmp_path: Path) -> None:
    """L3-R2-BUG-02: territorio.astro computes active departments dynamically matching resumen.json."""
    terr_src = (DASHBOARD_DIR / "src" / "pages" / "territorio.astro").read_text(encoding="utf-8")
    assert "${fmtInt(data.departamentos.length)} / 9" not in terr_src
    assert "frecuencias_total" in terr_src and "frecuencias_destino" in terr_src
    assert "activeDepts" in terr_src

    # Verify dynamic computation matches explorer.py departamentos_activos across empty, 2-dept, and full snapshots
    def _compute_territorio_active(territorio_json: dict[str, Any]) -> str:
        active = sum(
            1
            for d in territorio_json["departamentos"]
            if (float(d.get("frecuencias_total") or 0) > 0) or (float(d.get("frecuencias_destino") or 0) > 0)
        )
        return f"{active} / {len(territorio_json['departamentos'])}"

    # 1. Empty snapshot -> 0 / 9
    empty_data = tmp_path / "empty_snap"
    (empty_data / "processed").mkdir(parents=True)
    shutil.copytree(REF_DIR, empty_data / "reference")
    pas_header = (DATA_DIR / "processed" / "vuelos_pasajes.csv").read_text(encoding="utf-8").splitlines()[0]
    fids_header = (DATA_DIR / "processed" / "vuelos_fids.csv").read_text(encoding="utf-8").splitlines()[0]
    (empty_data / "processed" / "vuelos_pasajes.csv").write_text(pas_header + "\n", encoding="utf-8")
    (empty_data / "processed" / "vuelos_fids.csv").write_text(fids_header + "\n", encoding="utf-8")
    empty_out = tmp_path / "empty_out"
    sync_dashboard(data_dir=empty_data, knowledge_dir=KNOWLEDGE_DIR, output_dir=empty_out)
    e_res = json.loads((empty_out / "resumen.json").read_text(encoding="utf-8"))
    e_ter = json.loads((empty_out / "territorio.json").read_text(encoding="utf-8"))
    assert _compute_territorio_active(e_ter) == "0 / 9"
    assert f"{e_res['kpis']['departamentos_activos']} / {e_res['kpis']['departamentos_totales']}" == "0 / 9"

    # 2. Partial 2-dept snapshot (LPB -> CBB) -> 2 / 9
    part_data = tmp_path / "part_snap"
    (part_data / "processed").mkdir(parents=True)
    shutil.copytree(REF_DIR, part_data / "reference")
    df_part, _ = reconcile_pasajes_dataframe(
        pd.DataFrame([_blank_pasaje_row(origen_codigo="LPB", destino_codigo="CBB")]),
        REF_DIR,
    )
    df_part.to_csv(part_data / "processed" / "vuelos_pasajes.csv", index=False, lineterminator="\n")
    (part_data / "processed" / "vuelos_fids.csv").write_text(fids_header + "\n", encoding="utf-8")
    part_out = tmp_path / "part_out"
    sync_dashboard(data_dir=part_data, knowledge_dir=KNOWLEDGE_DIR, output_dir=part_out)
    p_res = json.loads((part_out / "resumen.json").read_text(encoding="utf-8"))
    p_ter = json.loads((part_out / "territorio.json").read_text(encoding="utf-8"))
    assert _compute_territorio_active(p_ter) == "2 / 9"
    assert f"{p_res['kpis']['departamentos_activos']} / {p_res['kpis']['departamentos_totales']}" == "2 / 9"

    # 3. Full real snapshot -> 9 / 9
    full_out = tmp_path / "full_out"
    sync_dashboard(data_dir=DATA_DIR, knowledge_dir=KNOWLEDGE_DIR, output_dir=full_out)
    f_res = json.loads((full_out / "resumen.json").read_text(encoding="utf-8"))
    f_ter = json.loads((full_out / "territorio.json").read_text(encoding="utf-8"))
    assert _compute_territorio_active(f_ter) == "9 / 9"
    assert f"{f_res['kpis']['departamentos_activos']} / {f_res['kpis']['departamentos_totales']}" == "9 / 9"


def test_r2_l3_bug_03_explorer_write_csv_sanitizes_embedded_cr(tmp_path: Path) -> None:
    """L3-R2-BUG-03: _write_csv normalizes embedded CRLF and CR inside quoted fields to LF."""
    work_data = tmp_path / "cr_data"
    (work_data / "processed").mkdir(parents=True)
    shutil.copytree(REF_DIR, work_data / "reference")

    pas_row = {
        **_blank_pasaje_row(
            tipo_transporte="BUS",
            origen_codigo="COCHABAMBA",
            origen_nombre="Cochabamba",
            destino_codigo="SANTA CRUZ",
            destino_nombre="Santa Cruz",
            empresa_aerolinea="Trans\r\nBolivia",
            escalas_duracion="Directo\r4h",
            precio_bob="170.0",
        ),
        "modo_transporte": "TERRESTRE",
        "categoria_normalizada": "CAMA",
        "codigo_ine_origen": "03",
        "codigo_ine_destino": "07",
        "corredor": "TRONCAL",
        "sin_tarifa_publicada": "false",
        "es_cuarentena": "false",
        "motivo_cuarentena": "",
    }
    fids_row = {
        **_blank_fids_row(
            NOMBRE_AEROLINEA="Aerolinea\r\nSur",
            OBSERVACION="EN\rHORARIO",
        ),
        "aeropuerto_canonico": "El Alto",
        "aeropuerto_iata": "LPB",
        "codigo_ine_aeropuerto": "02",
        "ruta_raw": "COCHABAMBA",
        "codigo_ine_origen": "02",
        "codigo_ine_destino": "03",
        "estado_normalizado": "EN_HORARIO",
        "aerolinea_normalizada": "AEROLINEA\r\nSUR",
        "es_cuarentena": "false",
        "motivo_cuarentena": "",
    }

    # Write synthetic processed CSVs directly with embedded \r\n and \r inside quoted cells
    with (work_data / "processed" / "vuelos_pasajes.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(PASAJES_ARROW_SCHEMA.names), lineterminator="\n")
        w.writeheader()
        w.writerow(pas_row)
    with (work_data / "processed" / "vuelos_fids.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(FIDS_ARROW_SCHEMA.names), lineterminator="\n")
        w.writeheader()
        w.writerow(fids_row)

    out_dir = tmp_path / "cr_out"
    res = sync_dashboard(data_dir=work_data, knowledge_dir=KNOWLEDGE_DIR, output_dir=out_dir)
    assert len(res.generated_csv) == 4
    for csv_path in res.generated_csv:
        raw_bytes = csv_path.read_bytes()
        assert b"\r" not in raw_bytes, f"Found 0x0D CR byte in {csv_path.name}"

    with (out_dir / "pasajes.csv").open("r", encoding="utf-8", newline="") as fh:
        pas_rows = list(csv.DictReader(fh))
    assert pas_rows[0]["Operador"] == "Trans\nBolivia"
    assert pas_rows[0]["Duración y escalas"] == "Directo\n4h"

    with (out_dir / "vuelos.csv").open("r", encoding="utf-8", newline="") as fh:
        fids_rows = list(csv.DictReader(fh))
    assert fids_rows[0]["Aerolínea"] == "AEROLINEA\nSUR"


# ---------------------------------------------------------------------------
# Round 3 Tier 5 Regressions — Layers 1-2 (R3-L12-G01..G02)
# ---------------------------------------------------------------------------


def test_r3_l12_g01_parity_strict_arrow_types_and_no_overflow(tmp_path: Path) -> None:
    """R3-L12-G01: verify_csv_parquet_parity enforces strict Arrow column types, handles 0-row tables, and never raises OverflowError."""
    expected_keys = {
        "passed",
        "row_count_equal",
        "columns_equal",
        "ine_codes_string_typed",
        "cell_values_equal",
    }

    base_csv = tmp_path / "pas.csv"
    base_pq = tmp_path / "pas.parquet"
    shutil.copy2(DATA_DIR / "processed" / "vuelos_pasajes.csv", base_csv)
    shutil.copy2(DATA_DIR / "processed" / "vuelos_pasajes.parquet", base_pq)

    ok_res = verify_csv_parquet_parity(base_csv, base_pq, PASAJES_ARROW_SCHEMA)
    assert set(ok_res.keys()) == expected_keys
    assert ok_res["passed"] is True

    tbl = pq.read_table(base_pq)
    esc_idx = tbl.schema.get_field_index("numero_escalas")
    esc_vals = tbl["numero_escalas"].to_pylist()
    precio_idx = tbl.schema.get_field_index("precio_bob")
    precio_vals = tbl["precio_bob"].to_pylist()

    def _check_corrupt(corrupt_tbl: pa.Table, csv_path: Path, schema: pa.Schema, label: str) -> None:
        out_pq = tmp_path / f"corrupt_{label}.parquet"
        pq.write_table(corrupt_tbl, out_pq)
        res = verify_csv_parquet_parity(csv_path, out_pq, schema)
        assert set(res.keys()) == expected_keys, f"{label}: unexpected keys {res.keys()}"
        assert res["cell_values_equal"] is False, f"{label}: expected cell_values_equal=False, got {res}"
        assert res["passed"] is False, f"{label}: expected passed=False, got {res}"

    # 1. numero_escalas stored as pa.float64() with v + 0.9 (truncation bypass)
    _check_corrupt(
        tbl.set_column(esc_idx, "numero_escalas", pa.array([float(v) + 0.9 for v in esc_vals], type=pa.float64())),
        base_csv,
        PASAJES_ARROW_SCHEMA,
        "esc_float_trunc",
    )

    # 2. numero_escalas stored as pa.float64() with float("inf") (must NOT raise OverflowError)
    _check_corrupt(
        tbl.set_column(esc_idx, "numero_escalas", pa.array([float("inf")] * len(esc_vals), type=pa.float64())),
        base_csv,
        PASAJES_ARROW_SCHEMA,
        "esc_float_inf",
    )

    # 3. numero_escalas stored as pa.bool_()
    _check_corrupt(
        tbl.set_column(esc_idx, "numero_escalas", pa.array([bool(v) for v in esc_vals], type=pa.bool_())),
        base_csv,
        PASAJES_ARROW_SCHEMA,
        "esc_bool",
    )

    # 4. numero_escalas stored as pa.string()
    _check_corrupt(
        tbl.set_column(esc_idx, "numero_escalas", pa.array([str(v) for v in esc_vals], type=pa.string())),
        base_csv,
        PASAJES_ARROW_SCHEMA,
        "esc_string",
    )

    # 5. numero_escalas stored as pa.int64() containing Arrow NULL
    _check_corrupt(
        tbl.set_column(esc_idx, "numero_escalas", pa.array([None] + esc_vals[1:], type=pa.int64())),
        base_csv,
        PASAJES_ARROW_SCHEMA,
        "esc_null_int",
    )

    # 6. precio_bob stored as pa.string()
    _check_corrupt(
        tbl.set_column(precio_idx, "precio_bob", pa.array([str(v) for v in precio_vals], type=pa.string())),
        base_csv,
        PASAJES_ARROW_SCHEMA,
        "precio_string",
    )

    # 7. precio_bob stored as pa.bool_() matching CSV "1.0" (True == 1.0 coercion bypass)
    syn_csv = tmp_path / "syn_one.csv"
    one_row = {
        **_blank_pasaje_row(
            codigo_empresa="101",
            precio_bob="1.0",
            precio_max_bob="1.0",
            precio_minimo_bob="1.0",
            numero_escalas="0",
            es_escala="false",
        ),
        "modo_transporte": "AEREO",
        "categoria_normalizada": "ECONOMICA",
        "codigo_ine_origen": "02",
        "codigo_ine_destino": "07",
        "corredor": "TRONCAL",
        "sin_tarifa_publicada": "false",
        "es_cuarentena": "false",
        "motivo_cuarentena": "",
    }
    with syn_csv.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(PASAJES_ARROW_SCHEMA.names), lineterminator="\n")
        w.writeheader()
        w.writerow(one_row)
    syn_arrays: list[pa.Array] = []
    for f in PASAJES_ARROW_SCHEMA:
        v = one_row[f.name]
        if pa.types.is_boolean(f.type):
            syn_arrays.append(pa.array([v == "true"], type=pa.bool_()))
        elif pa.types.is_integer(f.type):
            syn_arrays.append(pa.array([int(v)], type=pa.int64()))
        elif pa.types.is_floating(f.type):
            syn_arrays.append(pa.array([float(v)], type=pa.float64()))
        else:
            syn_arrays.append(pa.array([v], type=pa.string()))
    syn_tbl = pa.Table.from_arrays(syn_arrays, schema=PASAJES_ARROW_SCHEMA)
    syn_ok_pq = tmp_path / "syn_ok.parquet"
    pq.write_table(syn_tbl, syn_ok_pq)
    assert verify_csv_parquet_parity(syn_csv, syn_ok_pq, PASAJES_ARROW_SCHEMA)["passed"] is True

    _check_corrupt(
        syn_tbl.set_column(precio_idx, "precio_bob", pa.array([True], type=pa.bool_())),
        syn_csv,
        PASAJES_ARROW_SCHEMA,
        "precio_bool",
    )

    # 8. Non-codigo_ine_* string column (codigo_empresa & CORRELATIVO) stored as pa.int64()
    emp_idx = syn_tbl.schema.get_field_index("codigo_empresa")
    _check_corrupt(
        syn_tbl.set_column(emp_idx, "codigo_empresa", pa.array([101], type=pa.int64())),
        syn_csv,
        PASAJES_ARROW_SCHEMA,
        "codigo_empresa_int64",
    )

    fids_csv = tmp_path / "fids_one.csv"
    fids_row = {
        **_blank_fids_row(CORRELATIVO="42"),
        "aeropuerto_canonico": "El Alto",
        "aeropuerto_iata": "LPB",
        "codigo_ine_aeropuerto": "02",
        "ruta_raw": "COCHABAMBA",
        "codigo_ine_origen": "02",
        "codigo_ine_destino": "03",
        "estado_normalizado": "EN_HORARIO",
        "aerolinea_normalizada": "BOA",
        "es_cuarentena": "false",
        "motivo_cuarentena": "",
    }
    with fids_csv.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(FIDS_ARROW_SCHEMA.names), lineterminator="\n")
        w.writeheader()
        w.writerow(fids_row)
    fids_arrays = [
        pa.array([fids_row[f.name] == "true"], type=pa.bool_())
        if pa.types.is_boolean(f.type)
        else pa.array([fids_row[f.name]], type=pa.string())
        for f in FIDS_ARROW_SCHEMA
    ]
    fids_tbl = pa.Table.from_arrays(fids_arrays, schema=FIDS_ARROW_SCHEMA)
    corr_idx = fids_tbl.schema.get_field_index("CORRELATIVO")
    _check_corrupt(
        fids_tbl.set_column(corr_idx, "CORRELATIVO", pa.array([42], type=pa.int64())),
        fids_csv,
        FIDS_ARROW_SCHEMA,
        "correlativo_int64",
    )

    # 9. 0-row Parquet table with mismatched Arrow column type (precio_bob as pa.string())
    zero_csv = tmp_path / "zero_pas.csv"
    with zero_csv.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(list(PASAJES_ARROW_SCHEMA.names))

    zero_ok_tbl = pa.Table.from_arrays(
        [pa.array([], type=f.type) for f in PASAJES_ARROW_SCHEMA],
        schema=PASAJES_ARROW_SCHEMA,
    )
    zero_ok_pq = tmp_path / "zero_ok.parquet"
    pq.write_table(zero_ok_tbl, zero_ok_pq)
    assert verify_csv_parquet_parity(zero_csv, zero_ok_pq, PASAJES_ARROW_SCHEMA)["passed"] is True

    zero_bad_tbl = zero_ok_tbl.set_column(precio_idx, "precio_bob", pa.array([], type=pa.string()))
    _check_corrupt(zero_bad_tbl, zero_csv, PASAJES_ARROW_SCHEMA, "zero_row_precio_string")


def test_r3_l12_g02_odkn_access_hints_strict_int_validation(tmp_path: Path) -> None:
    """R3-L12-G02: _refresh_access_hints strictly rejects float/str/list/dict/bool/Infinity max_bytes_hint while repairing None and negative ints."""
    base_access_path = KNOWLEDGE_DIR / ".odkn" / "access" / "datasets" / "vuelos_fids.access.json"
    base_doc = json.loads(base_access_path.read_text(encoding="utf-8"))
    fids_actual_bytes = (KNOWLEDGE_DIR / "datasets" / "data" / "vuelos_fids.csv").stat().st_size

    def _write_raw_hint(access_file: Path, raw_json_value: str) -> None:
        doc_copy = json.loads(json.dumps(base_doc))
        for res in doc_copy["resources"]:
            if res.get("distribution_ref") == "datasets/data/vuelos_fids.csv":
                res["max_bytes_hint"] = "__SENTINEL_HINT__"
        serialized = json.dumps(doc_copy, indent=2, ensure_ascii=False) + "\n"
        access_file.write_text(
            serialized.replace('"__SENTINEL_HINT__"', raw_json_value),
            encoding="utf-8",
        )

    invalid_cases = [
        ("float_500000_5", "500000.5"),
        ("str_500000", '"500000"'),
        ("empty_str", '""'),
        ("empty_list", "[]"),
        ("empty_dict", "{}"),
        ("json_infinity", "Infinity"),
        ("json_nan", "NaN"),
        ("bool_false", "false"),
    ]
    for label, raw_json_val in invalid_cases:
        work_k = tmp_path / f"invalid_{label}"
        shutil.copytree(KNOWLEDGE_DIR, work_k)
        acc_path = work_k / ".odkn" / "access" / "datasets" / "vuelos_fids.access.json"
        _write_raw_hint(acc_path, raw_json_val)

        with pytest.raises(ValueError, match="max_bytes_hint"):
            _refresh_access_hints(work_k)

        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "pasajes_y_vuelos",
                "sync-odkn",
                "--no-profile",
                "--data-dir",
                str(DATA_DIR),
                "--knowledge-dir",
                str(work_k),
            ],
            capture_output=True,
            text=True,
            cwd=REPO_ROOT,
            check=False,
        )
        assert proc.returncode == 1, f"{label}: expected rc=1, got {proc.returncode}"
        assert "[ERROR]" in proc.stderr, f"{label}: missing [ERROR] in stderr={proc.stderr!r}"
        assert "Traceback" not in proc.stderr, f"{label}: raw traceback leaked: {proc.stderr}"

    # Repairable cases: None (null) and negative integer (-50) repair cleanly to >= actual_bytes
    for label, raw_json_val in [("null_hint", "null"), ("neg_50", "-50")]:
        work_k = tmp_path / f"repair_{label}"
        shutil.copytree(KNOWLEDGE_DIR, work_k)
        acc_path = work_k / ".odkn" / "access" / "datasets" / "vuelos_fids.access.json"
        _write_raw_hint(acc_path, raw_json_val)

        updated = _refresh_access_hints(work_k)
        assert acc_path in updated, f"{label}: expected {acc_path} to be updated"
        repaired_doc = json.loads(acc_path.read_text(encoding="utf-8"))
        fids_res = next(
            r for r in repaired_doc["resources"] if r.get("distribution_ref") == "datasets/data/vuelos_fids.csv"
        )
        repaired_hint = fids_res["max_bytes_hint"]
        assert isinstance(repaired_hint, int) and not isinstance(repaired_hint, bool)
        assert repaired_hint >= fids_actual_bytes
        assert repaired_hint == max(fids_actual_bytes * 2, 65536)
        assert validate_odkn_bundle(work_k, strict=True, check_crosswalk=True) == []
