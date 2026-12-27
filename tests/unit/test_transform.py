"""Unit tests for reconciliation, quarantine taxonomy, Parquet parity, and curated artifacts."""

from __future__ import annotations

import csv
import json
import math
import re
from pathlib import Path

import duckdb
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pasajes_y_vuelos.extract import FIDS_RAW_COLUMNS, PASAJES_RAW_COLUMNS, write_raw_csv
from pasajes_y_vuelos.transform import (
    FIDS_ARROW_SCHEMA,
    PASAJES_ARROW_SCHEMA,
    _parse_float_safe,
    reconcile,
    reconcile_fids_dataframe,
    reconcile_pasajes_dataframe,
    sha256_file,
    verify_csv_parquet_parity,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
REF_DIR = REPO_ROOT / "data" / "reference"
PROCESSED_DIR = REPO_ROOT / "data" / "processed"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
INE_RE = re.compile(r"^0[1-9]$")


def _make_fids_row(**overrides: str) -> dict[str, str]:
    base = {col: "" for col in FIDS_RAW_COLUMNS}
    base.update(
        {
            "fecha_consulta": "2026-12-27 10:00:00",
            "AEROPUERTO": "El ALTo",
            "TIPO_OPERACION": "S",
            "FECHA_HORA_FORMAT": "2026-12-27 12:00:00",
            "FECHA": "27/12/2026",
            "FECHA_HORA": "12:00",
            "NRO_VUELO": "601",
            "NOMBRE_AEROLINEA": "BOLIVIANA DE AVIACION",
            "ID_EMPRESA": "B50015",
            "RUTA0": "COCHABAMBA",
            "HORA_ESTIMADA": "12:00",
            "HORA_REAL": "",
            "NRO_PUERTA": "3",
            "OBSERVACION": "EN HORARIO",
            "OBSERVACION_INGLES": "ON TIME" + " " * 43,
            "COD_COMENTARIO": "8",
            "IDDW_ITINERARIO": "10",
            "ID_ITINERARIO": "20",
            "CORRELATIVO": "1",
        }
    )
    base.update(overrides)
    return base


def _make_pasajes_row(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "fecha_consulta": "2026-12-27 10:00:00",
        "tipo_transporte": "VUELO",
        "fecha_salida": "2026-12-27",
        "origen_codigo": "LPB",
        "origen_nombre": "La Paz",
        "destino_codigo": "CBB",
        "destino_nombre": "Cochabamba",
        "empresa_aerolinea": "BOLIVIANA DE AVIACION",
        "codigo_empresa": "OB",
        "numero_vuelo_bus": "603",
        "fecha_hora_salida": "2026-12-27 08:00",
        "fecha_hora_llegada": "2026-12-27 08:45",
        "categoria_cabina": "ECONOMICA",
        "detalles_vehiculo": "AVION",
        "escalas_duracion": "Directo (00:45)",
        "es_escala": "false",
        "numero_escalas": "0",
        "precio_bob": "553.0",
        "precio_max_bob": "553.0",
        "precio_minimo_bob": "553.0",
    }
    base.update(overrides)
    return base


def test_fids_quarantine_taxonomy_panama_trap_padding_and_aliases() -> None:
    rows = [
        # 1. Valid domestic Salida with NAABOL typo "El ALTo" and 50-char padded OBSERVACION_INGLES
        _make_fids_row(NRO_VUELO="101", AEROPUERTO="El ALTo", TIPO_OPERACION="S", RUTA0="SUCRE"),
        # 2. Valid domestic Llegada with TAMep alias and Guayamerin typo
        _make_fids_row(
            NRO_VUELO="102",
            AEROPUERTO="Guayamerin",
            TIPO_OPERACION="L",
            RUTA0="TRINIDAD",
            NOMBRE_AEROLINEA="TAMep",
            OBSERVACION="    ",
            OBSERVACION_INGLES="LANDED" + " " * 44,
        ),
        # 3. Empty RUTA0 -> ruta_vacia (zero silent drop!)
        _make_fids_row(NRO_VUELO="103", RUTA0="   ", OBSERVACION="    ", OBSERVACION_INGLES=" " * 50),
        # 4. Dummy '000' -> dummy_operacion
        _make_fids_row(NRO_VUELO="104", AEROPUERTO="Trinidad", RUTA0="000", NOMBRE_AEROLINEA="AAA"),
        # 5. Private mining airstrip 'TOLDOS' -> pista_privada_no_catalogada
        _make_fids_row(
            NRO_VUELO="105",
            AEROPUERTO="Potosi",
            RUTA0="TOLDOS",
            NOMBRE_AEROLINEA="MINERA SAN CRISTOBAL",
        ),
        # 6. CRITICAL TRAP: 'PANAMA  -  TOCUMEN' -> destino_internacional (NOT ruta_multitramo!)
        _make_fids_row(
            NRO_VUELO="106",
            AEROPUERTO="Viru Viru",
            TIPO_OPERACION="L",
            RUTA0="PANAMA  -  TOCUMEN",
            NOMBRE_AEROLINEA="AEROVIAS DEL CONTINENTE AMERICANO",
        ),
        # 7. Multi-leg hyphenated route -> ruta_multitramo
        _make_fids_row(
            NRO_VUELO="107",
            AEROPUERTO="Viru Viru",
            RUTA0="COCHABAMBA - SUCRE - TARIJA",
            NOMBRE_AEROLINEA="LATAM",
        ),
        # 8. Uncataloged reporting airport -> aeropuerto_no_catalogado
        _make_fids_row(
            NRO_VUELO="108",
            AEROPUERTO="AEROPUERTO INVENTADO",
            RUTA0="LA PAZ",
            NOMBRE_AEROLINEA="GOL",
        ),
        # 9. Uncataloged route token -> ruta_no_catalogada
        _make_fids_row(NRO_VUELO="109", AEROPUERTO="Viru Viru", RUTA0="PISTA DESCONOCIDA"),
    ]
    df, stats = reconcile_fids_dataframe(pd.DataFrame(rows), REF_DIR)

    assert stats["input_rows"] == 9
    assert stats["mapped_rows"] == 2
    assert stats["quarantined_rows"] == 7
    assert stats["input_rows"] == stats["mapped_rows"] + stats["quarantined_rows"]
    assert stats["zero_silent_drops_verified"] is True
    assert stats["quarantine_reasons"] == {
        "aeropuerto_no_catalogado": 1,
        "destino_internacional": 1,
        "dummy_operacion": 1,
        "pista_privada_no_catalogada": 1,
        "ruta_multitramo": 1,
        "ruta_no_catalogada": 1,
        "ruta_vacia": 1,
    }
    assert stats["repairs"]["observacion_ingles_depadded_rows"] >= 3

    by_vuelo = {r["NRO_VUELO"]: r for r in df.to_dict(orient="records")}

    # Directional INE-DPA codes (2-digit strings)
    assert by_vuelo["101"]["aeropuerto_iata"] == "LPB"
    assert by_vuelo["101"]["codigo_ine_origen"] == "02"
    assert by_vuelo["101"]["codigo_ine_destino"] == "01"
    assert by_vuelo["101"]["OBSERVACION_INGLES"] == "ON TIME"
    assert by_vuelo["101"]["es_cuarentena"] is False

    assert by_vuelo["102"]["aeropuerto_iata"] == "GYA"
    assert by_vuelo["102"]["codigo_ine_origen"] == "08"
    assert by_vuelo["102"]["codigo_ine_destino"] == "08"
    assert by_vuelo["102"]["aerolinea_normalizada"] == "TAM EP"
    assert by_vuelo["102"]["estado_normalizado"] == "EN_TIERRA"

    # Panama Tocumen must be destino_internacional, never ruta_multitramo!
    assert by_vuelo["106"]["motivo_cuarentena"] == "destino_internacional"
    assert by_vuelo["106"]["ruta_raw"] == "PANAMA - TOCUMEN"
    assert by_vuelo["106"]["aerolinea_normalizada"] == "AVIANCA"

    assert by_vuelo["103"]["motivo_cuarentena"] == "ruta_vacia"
    assert by_vuelo["103"]["estado_normalizado"] == "SIN_ESTADO"
    assert by_vuelo["104"]["motivo_cuarentena"] == "dummy_operacion"
    assert by_vuelo["105"]["motivo_cuarentena"] == "pista_privada_no_catalogada"
    assert by_vuelo["107"]["motivo_cuarentena"] == "ruta_multitramo"
    assert by_vuelo["107"]["aerolinea_normalizada"] == "LATAM AIRLINES"
    assert by_vuelo["108"]["motivo_cuarentena"] == "aeropuerto_no_catalogado"
    assert by_vuelo["108"]["aerolinea_normalizada"] == "GOL LINHAS AEREAS"
    assert by_vuelo["109"]["motivo_cuarentena"] == "ruta_no_catalogada"


def test_pasajes_normalization_quarantine_repairs_and_zero_price_flag() -> None:
    rows = [
        # 1. Valid domestic bus SEMI CAMA -> SEMICAMA + zero price -> sin_tarifa_publicada=True (NOT quarantined)
        _make_pasajes_row(
            tipo_transporte="BUS",
            origen_codigo="LA PAZ",
            origen_nombre="LA PAZ",
            destino_codigo="LLALLAGUA",
            destino_nombre="LLALLAGUA",
            numero_vuelo_bus="001",
            categoria_cabina="SEMI CAMA",
            es_escala="",
            numero_escalas="",
            precio_bob="0.0",
            precio_max_bob="0.0",
            precio_minimo_bob="0.0",
        ),
        # 2. Valid domestic bus SUITE preserved + promotional price_min > precio_bob preserved
        _make_pasajes_row(
            tipo_transporte="BUS",
            origen_codigo="COCHABAMBA",
            origen_nombre="COCHABAMBA",
            destino_codigo="SANTA CRUZ",
            destino_nombre="SANTA CRUZ",
            numero_vuelo_bus="002",
            categoria_cabina="SUITE",
            precio_bob="188.0",
            precio_max_bob="250.0",
            precio_minimo_bob="200.0",
        ),
        # 3. Legacy VUELO missing es_escala with "1 escala (CBB)" -> backfilled deterministically
        _make_pasajes_row(
            tipo_transporte="VUELO",
            origen_codigo="LPB",
            destino_codigo="TJA",
            numero_vuelo_bus="605",
            escalas_duracion="1 escala (CBB) - 02:30",
            es_escala="",
            numero_escalas="",
            precio_bob="1150.0",
            precio_max_bob="1150.0",
            precio_minimo_bob="1150.0",
        ),
        # 4. International flight CGB -> ruta_internacional
        _make_pasajes_row(
            tipo_transporte="VUELO",
            origen_codigo="VVI",
            destino_codigo="CGB",
            destino_nombre="Cuiaba",
            numero_vuelo_bus="700",
        ),
        # 5. International flight EZE -> ruta_internacional
        _make_pasajes_row(
            tipo_transporte="VUELO",
            origen_codigo="VVI",
            destino_codigo="EZE",
            destino_nombre="Buenos Aires",
            numero_vuelo_bus="701",
        ),
        # 6. International bus BUENOS AIRES -> ruta_internacional
        _make_pasajes_row(
            tipo_transporte="BUS",
            origen_codigo="LA PAZ",
            destino_codigo="BUENOS AIRES",
            destino_nombre="BUENOS AIRES",
            numero_vuelo_bus="702",
        ),
        # 7. Unknown city -> ciudad_no_catalogada
        _make_pasajes_row(
            tipo_transporte="BUS",
            origen_codigo="LA PAZ",
            destino_codigo="PUEBLO FANTASMA",
            destino_nombre="PUEBLO FANTASMA",
            numero_vuelo_bus="703",
        ),
        # 8. Empty destination -> origen_o_destino_vacio
        _make_pasajes_row(
            tipo_transporte="BUS",
            origen_codigo="LA PAZ",
            destino_codigo="",
            destino_nombre="",
            numero_vuelo_bus="704",
        ),
    ]
    df, stats = reconcile_pasajes_dataframe(pd.DataFrame(rows), REF_DIR)

    assert stats["input_rows"] == 8
    assert stats["mapped_rows"] == 3
    assert stats["quarantined_rows"] == 5
    assert stats["zero_silent_drops_verified"] is True
    assert stats["quarantine_reasons"] == {
        "ciudad_no_catalogada": 1,
        "origen_o_destino_vacio": 1,
        "ruta_internacional": 3,
    }
    assert stats["repairs"]["categoria_semicama_normalized"] == 1
    assert stats["repairs"]["es_escala_backfilled_rows"] == 2
    assert stats["repairs"]["sin_tarifa_publicada_rows"] == 1
    assert stats["repairs"]["precio_minimo_mayor_que_precio_flagged"] == 1

    by_num = {r["numero_vuelo_bus"]: r for r in df.to_dict(orient="records")}
    assert by_num["001"]["categoria_normalizada"] == "SEMICAMA"
    assert by_num["001"]["sin_tarifa_publicada"] is True
    assert by_num["001"]["es_cuarentena"] is False
    assert by_num["001"]["codigo_ine_origen"] == "02"
    assert by_num["001"]["codigo_ine_destino"] == "05"
    assert by_num["001"]["corredor"] == "SUR"

    assert by_num["002"]["categoria_normalizada"] == "SUITE"
    assert by_num["002"]["precio_bob"] == 188.0
    assert by_num["002"]["precio_minimo_bob"] == 200.0
    assert by_num["002"]["corredor"] == "TRONCAL"

    assert by_num["605"]["es_escala"] is True
    assert by_num["605"]["numero_escalas"] == 1

    for qnum in ("700", "701", "702"):
        assert by_num[qnum]["es_cuarentena"] is True
        assert by_num[qnum]["motivo_cuarentena"] == "ruta_internacional"
        assert by_num[qnum]["corredor"] == ""


def test_reconcile_end_to_end_parquet_parity_duckdb_varchar_and_determinism(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    out_a = tmp_path / "proc_a"
    out_b = tmp_path / "proc_b"

    write_raw_csv(pd.DataFrame([_make_fids_row(NRO_VUELO="007")]), FIDS_RAW_COLUMNS, raw_dir / "vuelos_fids_raw.csv")
    write_raw_csv(pd.DataFrame([_make_pasajes_row(numero_vuelo_bus="008")]), PASAJES_RAW_COLUMNS, raw_dir / "vuelos_pasajes_raw.csv")

    res_a = reconcile(raw_dir=raw_dir, reference_dir=REF_DIR, processed_dir=out_a)
    res_b = reconcile(raw_dir=raw_dir, reference_dir=REF_DIR, processed_dir=out_b)

    assert res_a.report["parquet_parity"]["vuelos_fids"]["passed"] is True
    assert res_a.report["parquet_parity"]["vuelos_pasajes"]["passed"] is True

    # Deterministic SHA-256 across independent runs for CSVs
    assert res_a.report["files"]["vuelos_fids.csv"]["sha256"] == res_b.report["files"]["vuelos_fids.csv"]["sha256"]
    assert res_a.report["files"]["vuelos_pasajes.csv"]["sha256"] == res_b.report["files"]["vuelos_pasajes.csv"]["sha256"]

    # Verify Parquet Arrow string types AND DuckDB VARCHAR types preserve leading zeros
    for parquet_name, expected_schema in (
        ("vuelos_fids.parquet", FIDS_ARROW_SCHEMA),
        ("vuelos_pasajes.parquet", PASAJES_ARROW_SCHEMA),
    ):
        pq_path = out_a / parquet_name
        table = pq.read_table(pq_path)
        assert table.column_names == list(expected_schema.names)
        for field in table.schema:
            if field.name.startswith("codigo_ine_"):
                assert pa.types.is_string(field.type)

        con = duckdb.connect()
        desc = {
            row[0]: row[1]
            for row in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{pq_path}')").fetchall()
        }
        for col, dtype in desc.items():
            if col.startswith("codigo_ine_"):
                assert dtype == "VARCHAR", f"DuckDB column {col} must be VARCHAR, got {dtype}"
        con.close()


def test_committed_processed_artifacts_valid_and_parity_verified() -> None:
    report_path = PROCESSED_DIR / "reconciliation_report.json"
    assert report_path.exists(), "Curated data/processed/reconciliation_report.json must exist"
    report = json.loads(report_path.read_text(encoding="utf-8"))

    assert report["totals"]["zero_silent_drops_verified"] is True
    assert report["totals"]["input_rows"] > 0
    assert report["datasets"]["vuelos_fids"]["input_rows"] > 0
    assert report["datasets"]["vuelos_pasajes"]["input_rows"] > 0

    total_bytes = 0
    for filename, meta in report["files"].items():
        fpath = PROCESSED_DIR / filename
        assert fpath.exists(), f"Missing processed artifact: {fpath}"
        assert SHA256_RE.match(meta["sha256"])
        assert sha256_file(fpath) == meta["sha256"]
        assert fpath.stat().st_size == meta["byte_size"]
        total_bytes += meta["byte_size"]
        if filename.endswith(".csv"):
            raw = fpath.read_bytes()
            assert not raw.startswith(b"\xef\xbb\xbf")
            assert b"\r\n" not in raw

    # Strictly within ODKN 50 MiB limit
    assert total_bytes < 50 * 1024 * 1024

    # Independently re-verify disk-read CSV <-> Parquet parity on committed artifacts
    fids_parity = verify_csv_parquet_parity(
        PROCESSED_DIR / "vuelos_fids.csv",
        PROCESSED_DIR / "vuelos_fids.parquet",
        FIDS_ARROW_SCHEMA,
    )
    pasajes_parity = verify_csv_parquet_parity(
        PROCESSED_DIR / "vuelos_pasajes.csv",
        PROCESSED_DIR / "vuelos_pasajes.parquet",
        PASAJES_ARROW_SCHEMA,
    )
    assert fids_parity["passed"] is True
    assert pasajes_parity["passed"] is True

    # Verify non-empty INE codes match ^0[1-9]$ in Parquet
    for pq_name in ("vuelos_fids.parquet", "vuelos_pasajes.parquet"):
        table = pq.read_table(PROCESSED_DIR / pq_name)
        for field in table.schema:
            if field.name.startswith("codigo_ine_"):
                assert pa.types.is_string(field.type)
                for val in table[field.name].to_pylist():
                    if val is not None:
                        assert INE_RE.match(val)


def test_embedded_crlf_and_lone_cr_cells_sanitized_with_zero_cr_bytes(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    proc_dir = tmp_path / "processed"
    raw_dir.mkdir(parents=True, exist_ok=True)

    fids_row = _make_fids_row(
        NRO_VUELO="201",
        NOMBRE_AEROLINEA="Line1\r\nLine2",
        OBSERVACION="EN\rHORARIO\r\n",
    )
    pasajes_row = _make_pasajes_row(
        numero_vuelo_bus="202",
        empresa_aerolinea="Flota\r\nAndina\rExpress",
        escalas_duracion="Directo\r(01:00)",
    )

    # Write RFC-4180 raw CSVs containing literal quoted \r\n and lone \r inside cells
    with (raw_dir / "vuelos_fids_raw.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(FIDS_RAW_COLUMNS)
        writer.writerow([fids_row[c] for c in FIDS_RAW_COLUMNS])

    with (raw_dir / "vuelos_pasajes_raw.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(PASAJES_RAW_COLUMNS)
        writer.writerow([pasajes_row[c] for c in PASAJES_RAW_COLUMNS])

    res = reconcile(raw_dir=raw_dir, reference_dir=REF_DIR, processed_dir=proc_dir)

    assert res.report["parquet_parity"]["vuelos_fids"]["passed"] is True
    assert res.report["parquet_parity"]["vuelos_pasajes"]["passed"] is True

    for csv_name in ("vuelos_fids.csv", "vuelos_pasajes.csv"):
        raw_bytes = (proc_dir / csv_name).read_bytes()
        assert not raw_bytes.startswith(b"\xef\xbb\xbf")
        assert b"\r" not in raw_bytes

    fids_out = pd.read_csv(proc_dir / "vuelos_fids.csv", dtype=str, keep_default_na=False)
    pasajes_out = pd.read_csv(proc_dir / "vuelos_pasajes.csv", dtype=str, keep_default_na=False)
    assert fids_out.loc[0, "NOMBRE_AEROLINEA"] == "Line1\nLine2"
    assert fids_out.loc[0, "OBSERVACION"] == "EN\nHORARIO"
    assert pasajes_out.loc[0, "empresa_aerolinea"] == "Flota\nAndina\nExpress"
    assert pasajes_out.loc[0, "escalas_duracion"] == "Directo\n(01:00)"

    # verify_csv_parquet_parity must reject a CSV with a stray lone CR byte
    corrupted_csv = tmp_path / "corrupted.csv"
    corrupted_csv.write_bytes((proc_dir / "vuelos_fids.csv").read_bytes() + b"\r")
    bad_parity = verify_csv_parquet_parity(
        corrupted_csv, proc_dir / "vuelos_fids.parquet", FIDS_ARROW_SCHEMA
    )
    assert bad_parity["passed"] is False


def test_fids_invalid_tipo_operacion_quarantined_and_mapped_ine_invariant() -> None:
    rows = [
        _make_fids_row(NRO_VUELO="301", AEROPUERTO="Viru Viru", TIPO_OPERACION="X", RUTA0="LA PAZ"),
        _make_fids_row(NRO_VUELO="302", AEROPUERTO="Viru Viru", TIPO_OPERACION="", RUTA0="COCHABAMBA"),
        _make_fids_row(NRO_VUELO="303", AEROPUERTO="Viru Viru", TIPO_OPERACION="S", RUTA0="LA PAZ"),
        _make_fids_row(NRO_VUELO="304", AEROPUERTO="Viru Viru", TIPO_OPERACION="L", RUTA0="SUCRE"),
    ]
    df, stats = reconcile_fids_dataframe(pd.DataFrame(rows), REF_DIR)

    assert stats["input_rows"] == 4
    assert stats["mapped_rows"] == 2
    assert stats["quarantined_rows"] == 2
    assert stats["quarantine_reasons"] == {"tipo_operacion_invalido": 2}

    by_vuelo = {r["NRO_VUELO"]: r for r in df.to_dict(orient="records")}
    for bad_num in ("301", "302"):
        assert by_vuelo[bad_num]["es_cuarentena"] is True
        assert by_vuelo[bad_num]["motivo_cuarentena"] == "tipo_operacion_invalido"
        assert by_vuelo[bad_num]["codigo_ine_origen"] == ""
        assert by_vuelo[bad_num]["codigo_ine_destino"] == ""

    # Every non-quarantined FIDS row MUST have valid ^0[1-9]$ origin and destination INE codes
    for rec in df.to_dict(orient="records"):
        if not rec["es_cuarentena"]:
            assert INE_RE.match(rec["codigo_ine_origen"])
            assert INE_RE.match(rec["codigo_ine_destino"])


def test_parse_float_safe_coerces_nonfinite_and_negative_and_parity_rejects_inf(
    tmp_path: Path,
) -> None:
    for bad_val in (
        float("inf"),
        float("-inf"),
        "inf",
        "-inf",
        float("nan"),
        "NaN",
        -10.0,
        "-10.0",
        True,
        False,
    ):
        val, coerced = _parse_float_safe(bad_val)
        assert val == 0.0
        assert coerced is True

    assert _parse_float_safe(0.0) == (0.0, False)
    assert _parse_float_safe(-0.0) == (0.0, False)
    assert _parse_float_safe("553.5") == (553.5, False)

    rows = [
        _make_pasajes_row(
            numero_vuelo_bus="401",
            precio_bob=float("inf"),
            precio_max_bob=float("-inf"),
            precio_minimo_bob=float("nan"),
        ),
        _make_pasajes_row(
            numero_vuelo_bus="402",
            precio_bob="-10.0",
            precio_max_bob=-5.0,
            precio_minimo_bob="-20.0",
        ),
        _make_pasajes_row(
            numero_vuelo_bus="403",
            precio_bob="inf",
            precio_max_bob="-inf",
            precio_minimo_bob="100.0",
        ),
    ]
    df, stats = reconcile_pasajes_dataframe(pd.DataFrame(rows), REF_DIR)

    assert stats["repairs"]["precio_nan_coerced_rows"] == 3
    assert stats["repairs"]["sin_tarifa_publicada_rows"] == 3
    for rec in df.to_dict(orient="records"):
        for col in ("precio_bob", "precio_max_bob", "precio_minimo_bob"):
            assert math.isfinite(rec[col])
            assert rec[col] >= 0.0
        assert rec["precio_bob"] == 0.0
        assert rec["sin_tarifa_publicada"] is True

    # End-to-end reconcile writes zero literal inf/-inf/negative prices
    raw_dir = tmp_path / "raw"
    proc_dir = tmp_path / "processed"
    write_raw_csv(pd.DataFrame(rows), PASAJES_RAW_COLUMNS, raw_dir / "vuelos_pasajes_raw.csv")
    res = reconcile(raw_dir=raw_dir, reference_dir=REF_DIR, processed_dir=proc_dir)
    assert res.report["parquet_parity"]["vuelos_pasajes"]["passed"] is True
    csv_text = (proc_dir / "vuelos_pasajes.csv").read_text(encoding="utf-8").lower()
    assert ",inf," not in csv_text
    assert ",-inf," not in csv_text
    assert ",-10.0," not in csv_text

    # verify_csv_parquet_parity explicitly fails if non-finite floats appear in CSV/Parquet
    bad_schema = pa.schema([pa.field("precio_bob", pa.float64(), nullable=False)])
    bad_csv = tmp_path / "inf.csv"
    bad_pq = tmp_path / "inf.parquet"
    bad_csv.write_text("precio_bob\ninf\n", encoding="utf-8")
    pq.write_table(pa.Table.from_pydict({"precio_bob": [float("inf")]}, schema=bad_schema), bad_pq)
    inf_parity = verify_csv_parquet_parity(bad_csv, bad_pq, bad_schema)
    assert inf_parity["passed"] is False
    assert inf_parity["cell_values_equal"] is False


def test_reconcile_missing_raw_dir_raises_without_writing_outputs(tmp_path: Path) -> None:
    missing_raw = tmp_path / "does_not_exist_raw"
    proc_dir = tmp_path / "processed_should_not_exist"

    with pytest.raises(FileNotFoundError):
        reconcile(raw_dir=missing_raw, reference_dir=REF_DIR, processed_dir=proc_dir)

    assert not proc_dir.exists()
    assert not (proc_dir / "reconciliation_report.json").exists()


def test_reconcile_strips_utf8_bom_and_preserves_fecha_consulta(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw_bom"
    raw_dir.mkdir(parents=True)
    proc_dir = tmp_path / "processed_bom"

    fids_row = _make_fids_row(fecha_consulta="2026-04-10T12:34:56-04:00", NRO_VUELO="501")
    pasajes_row = _make_pasajes_row(fecha_consulta="2026-04-10T12:34:56-04:00", numero_vuelo_bus="502")

    fids_csv_bytes = (
        b"\xef\xbb\xbf"
        + pd.DataFrame([fids_row], columns=FIDS_RAW_COLUMNS)
        .to_csv(index=False, lineterminator="\r\n")
        .encode("utf-8")
    )
    pasajes_csv_bytes = (
        b"\xef\xbb\xbf"
        + pd.DataFrame([pasajes_row], columns=PASAJES_RAW_COLUMNS)
        .to_csv(index=False, lineterminator="\r\n")
        .encode("utf-8")
    )
    (raw_dir / "vuelos_fids_raw.csv").write_bytes(fids_csv_bytes)
    (raw_dir / "vuelos_pasajes_raw.csv").write_bytes(pasajes_csv_bytes)

    res = reconcile(raw_dir=raw_dir, reference_dir=REF_DIR, processed_dir=proc_dir)
    assert res.report["parquet_parity"]["vuelos_fids"]["passed"] is True
    assert res.report["parquet_parity"]["vuelos_pasajes"]["passed"] is True

    out_fids_bytes = (proc_dir / "vuelos_fids.csv").read_bytes()
    out_pasajes_bytes = (proc_dir / "vuelos_pasajes.csv").read_bytes()
    assert not out_fids_bytes.startswith(b"\xef\xbb\xbf")
    assert not out_pasajes_bytes.startswith(b"\xef\xbb\xbf")
    assert b"\r\n" not in out_fids_bytes
    assert b"\r\n" not in out_pasajes_bytes

    out_fids = pd.read_csv(proc_dir / "vuelos_fids.csv", dtype=str, keep_default_na=False)
    out_pasajes = pd.read_csv(proc_dir / "vuelos_pasajes.csv", dtype=str, keep_default_na=False)
    assert out_fids.loc[0, "fecha_consulta"] == "2026-04-10T12:34:56-04:00"
    assert out_pasajes.loc[0, "fecha_consulta"] == "2026-04-10T12:34:56-04:00"


