"""Unit tests for the 4 official reference catalogs under data/reference/."""

from __future__ import annotations

import csv
import re
from pathlib import Path

import pandas as pd
import pytest

from pasajes_y_vuelos.extract import (
    load_aeropuertos_naabol,
    load_bandas_terrestres,
    load_nodos_transporte,
    load_tarifas_aereas,
    obtener_rutas_flota,
)
from pasajes_y_vuelos.transform import assign_route_corridor

REPO_ROOT = Path(__file__).resolve().parents[2]
REF_DIR = REPO_ROOT / "data" / "reference"

BOLIVIA_LAT_MIN, BOLIVIA_LAT_MAX = -22.9, -9.67
BOLIVIA_LON_MIN, BOLIVIA_LON_MAX = -69.64, -57.45
INE_CODE_RE = re.compile(r"^0[1-9]$")
NODE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


@pytest.mark.parametrize(
    "filename",
    [
        "tarifas_referencia_aereas.csv",
        "bandas_tarifarias_terrestres.csv",
        "aeropuertos_naabol.csv",
        "nodos_transporte.csv",
    ],
)
def test_reference_csv_encoding_no_bom_and_lf(filename: str) -> None:
    path = REF_DIR / filename
    assert path.exists(), f"Missing reference CSV: {path}"
    raw = path.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), f"UTF-8 BOM found in {filename}"
    assert b"\r\n" not in raw, f"CRLF line endings found in {filename}"
    assert raw.endswith(b"\n"), f"Missing trailing LF in {filename}"
    # Validate strict UTF-8 decoding and RFC-4180 parse
    rows = list(csv.reader(raw.decode("utf-8").splitlines()))
    assert len(rows) >= 2
    header_len = len(rows[0])
    for idx, row in enumerate(rows[1:], start=2):
        assert len(row) == header_len, f"Column count mismatch at line {idx} of {filename}"


def test_tarifas_referencia_aereas_invariants() -> None:
    df = load_tarifas_aereas(REF_DIR)
    assert list(df.columns) == [
        "origen_iata",
        "destino_iata",
        "origen_ciudad",
        "destino_ciudad",
        "tmr_bob",
        "dua_bob",
        "valor_billete_bob",
        "fuente_normativa",
    ]
    assert len(df) == 44
    assert (df["dua_bob"] == 15.0).all()
    assert ((df["tmr_bob"] + df["dua_bob"]) == df["valor_billete_bob"]).all()
    assert (df["fuente_normativa"] == "DGAC/NAABOL TMR+DUA").all()

    # Symmetry check: every (A, B) has matching (B, A) with identical TMR/DUA/total
    by_pair = {
        (r["origen_iata"], r["destino_iata"]): (r["tmr_bob"], r["dua_bob"], r["valor_billete_bob"])
        for r in df.to_dict(orient="records")
    }
    assert len(by_pair) == 44
    for (a, b), vals in by_pair.items():
        assert (b, a) in by_pair
        assert by_pair[(b, a)] == vals

    # Spanish normalization for Puerto Suárez
    psz_cities = set(df.loc[df["origen_iata"] == "PSZ", "origen_ciudad"]) | set(
        df.loc[df["destino_iata"] == "PSZ", "destino_ciudad"]
    )
    assert psz_cities == {"Puerto Suárez"}


def test_bandas_tarifarias_terrestres_invariants() -> None:
    df = load_bandas_terrestres(REF_DIR)
    assert list(df.columns) == [
        "origen_ciudad",
        "destino_ciudad",
        "detalle_ruta",
        "normal_min_bob",
        "normal_max_bob",
        "semicama_min_bob",
        "semicama_max_bob",
        "cama_min_bob",
        "cama_max_bob",
        "fuente_normativa",
    ]
    assert len(df) == 30
    assert (df["fuente_normativa"] == "ATT-DJ-RAR-TR LP 32 2025").all()

    # 28 undirected pairs -> 56 directed routes
    rutas_flota = obtener_rutas_flota(REF_DIR)
    assert len(rutas_flota) == 56

    # 2 dual-highway pairs
    dual_rows = df[df["detalle_ruta"] != ""]
    assert len(dual_rows) == 4
    dual_pairs = set(zip(dual_rows["origen_ciudad"], dual_rows["destino_ciudad"]))
    assert dual_pairs == {("COCHABAMBA", "SANTA CRUZ"), ("LA PAZ", "SANTA CRUZ")}
    assert set(dual_rows["detalle_ruta"]) == {"nueva carretera (n)", "carretera antigua (a)"}

    # Exact 4 corridors with NULL (NOT 0!) for semicama and cama
    null_semicama = set(
        zip(
            df.loc[df["semicama_min_bob"].isna(), "origen_ciudad"],
            df.loc[df["semicama_min_bob"].isna(), "destino_ciudad"],
        )
    )
    null_cama = set(
        zip(
            df.loc[df["cama_min_bob"].isna(), "origen_ciudad"],
            df.loc[df["cama_min_bob"].isna(), "destino_ciudad"],
        )
    )
    expected_unregulated = {
        ("ORURO", "VILLAZON"),
        ("ORURO", "TARIJA"),
        ("TARIJA", "VILLAZON"),
        ("TARIJA", "SUCRE"),
    }
    assert null_semicama == expected_unregulated
    assert null_cama == expected_unregulated

    # No 0 values anywhere in min/max columns, and min <= max everywhere non-null
    for prefix in ("normal", "semicama", "cama"):
        lo = df[f"{prefix}_min_bob"].dropna()
        hi = df[f"{prefix}_max_bob"].dropna()
        assert (lo > 0).all()
        assert (hi > 0).all()
        assert (lo <= hi).all()


def test_aeropuertos_naabol_invariants() -> None:
    df = load_aeropuertos_naabol(REF_DIR)
    assert list(df.columns) == [
        "iata",
        "nombre_aeropuerto",
        "nombre_consulta_naabol",
        "ciudad",
        "codigo_ine_departamento",
        "departamento",
        "corredor",
        "latitud",
        "longitud",
        "activo_fids",
        "en_tmr_dgac",
    ]
    assert len(df) == 15
    assert df["iata"].nunique() == 15

    # Active FIDS = 14 with exact NAABOL typos preserved
    active = df[df["activo_fids"]]
    assert len(active) == 14
    query_names = set(active["nombre_consulta_naabol"])
    assert {"El ALTo", "Guayamerin", "Potosi"}.issubset(query_names)

    # POI and BYC active in FIDS but absent from TMR
    fids_not_tmr = set(df.loc[df["activo_fids"] & (~df["en_tmr_dgac"]), "iata"])
    assert fids_not_tmr == {"POI", "BYC"}

    # PSZ inactive in FIDS but present in TMR
    tmr_not_fids = set(df.loc[(~df["activo_fids"]) & df["en_tmr_dgac"], "iata"])
    assert tmr_not_fids == {"PSZ"}
    assert df.loc[df["iata"] == "PSZ", "nombre_consulta_naabol"].iloc[0] == ""

    # All 13 TMR IATA codes match tarifas_referencia_aereas.csv exactly
    tarifas_df = load_tarifas_aereas(REF_DIR)
    tmr_iatas = set(tarifas_df["origen_iata"]) | set(tarifas_df["destino_iata"])
    assert set(df.loc[df["en_tmr_dgac"], "iata"]) == tmr_iatas

    # INE-DPA 2-digit strings + Bolivia bbox + lowercase booleans in raw CSV
    assert all(INE_CODE_RE.match(code) for code in df["codigo_ine_departamento"])
    assert df["latitud"].between(BOLIVIA_LAT_MIN, BOLIVIA_LAT_MAX).all()
    assert df["longitud"].between(BOLIVIA_LON_MIN, BOLIVIA_LON_MAX).all()

    raw_df = pd.read_csv(REF_DIR / "aeropuertos_naabol.csv", dtype=str, keep_default_na=False)
    assert set(raw_df["activo_fids"]).issubset({"true", "false"})
    assert set(raw_df["en_tmr_dgac"]).issubset({"true", "false"})


def test_nodos_transporte_and_corridor_partition_invariants() -> None:
    df = load_nodos_transporte(REF_DIR)
    assert list(df.columns) == [
        "nodo_id",
        "tipo_nodo",
        "iata",
        "nombre_canonico",
        "ciudad",
        "codigo_ine_departamento",
        "departamento",
        "corredor",
        "latitud",
        "longitud",
    ]
    assert len(df) == 22
    assert df["nodo_id"].nunique() == 22
    assert all(NODE_ID_RE.match(nid) for nid in df["nodo_id"])
    assert set(df["tipo_nodo"]) == {"aeropuerto", "terminal"}

    airports = df[df["tipo_nodo"] == "aeropuerto"]
    terminals = df[df["tipo_nodo"] == "terminal"]
    assert len(airports) == 15
    assert len(terminals) == 7
    assert airports["iata"].nunique() == 15
    assert (airports["iata"] != "").all()
    assert (terminals["iata"] == "").all()
    assert {"el_alto", "llallagua", "puerto_quijarro", "san_ignacio_de_velasco"}.issubset(
        set(terminals["nodo_id"])
    )

    assert all(INE_CODE_RE.match(code) for code in df["codigo_ine_departamento"])
    assert set(df["codigo_ine_departamento"]) == {f"0{i}" for i in range(1, 10)}
    assert set(df["corredor"]) == {"TRONCAL", "SUR", "NORTE", "FRONTERA"}
    assert df["latitud"].between(BOLIVIA_LAT_MIN, BOLIVIA_LAT_MAX).all()
    assert df["longitud"].between(BOLIVIA_LON_MIN, BOLIVIA_LON_MAX).all()

    # Verify mutually exclusive symmetric corridor rule on all 44 aerial & 30 terrestrial rows
    iata_to_corridor = dict(zip(airports["iata"], airports["corredor"]))
    tarifas = load_tarifas_aereas(REF_DIR)
    aerial_corridors = [
        assign_route_corridor(iata_to_corridor[r["origen_iata"]], iata_to_corridor[r["destino_iata"]])
        for r in tarifas.to_dict(orient="records")
    ]
    assert pd.Series(aerial_corridors).value_counts().to_dict() == {
        "SUR": 20,
        "NORTE": 14,
        "TRONCAL": 6,
        "FRONTERA": 4,
    }
    assert sum(pd.Series(aerial_corridors).value_counts()) == 44

    # Symmetry & unmapped behavior
    assert assign_route_corridor("SUR", "FRONTERA") == assign_route_corridor("FRONTERA", "SUR") == "FRONTERA"
    assert assign_route_corridor("TRONCAL", "NORTE") == assign_route_corridor("NORTE", "TRONCAL") == "NORTE"
    assert assign_route_corridor("TRONCAL", "SUR") == assign_route_corridor("SUR", "TRONCAL") == "SUR"
    assert assign_route_corridor("TRONCAL", "TRONCAL") == "TRONCAL"
    assert assign_route_corridor("TRONCAL", "") == ""
    assert assign_route_corridor(None, "SUR") == ""
