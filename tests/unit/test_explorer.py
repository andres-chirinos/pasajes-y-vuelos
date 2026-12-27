"""Unit tests for M3 read-only explorer synchronization (src/pasajes_y_vuelos/explorer.py)."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
import stat
from pathlib import Path

import pytest

from pasajes_y_vuelos.cli import main as cli_main
from pasajes_y_vuelos.explorer import ExplorerSyncResult, sync_dashboard

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data"
KNOWLEDGE_DIR = REPO_ROOT / "knowledge"

_SNAKE_CASE_RE = re.compile(r"\b[a-z]{2,}_[a-z0-9_]+\b")
_FORBIDDEN_TEXT_RE = re.compile(
    r"\b(ODKN|OKF|ODCS|Plane\s*[012]|Drift|XKOS|Crosswalk|DuckDB|SQL|Tier\s*[12]|"
    r"ine-dpa|TLP:CLEAR|SHA-256|RFC-4180|cuarentena|Datalake|MEFP|"
    r"pasajeros\s+estimados|consumo\s+econ[oó]mico)\b",
    re.IGNORECASE,
)


def _tree_snapshot(root: Path) -> dict[str, str]:
    digests: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            digests[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return digests


def _chmod_tree(root: Path, file_mode: int, dir_mode: int) -> None:
    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        for fn in filenames:
            os.chmod(Path(dirpath) / fn, file_mode)
        for dn in dirnames:
            os.chmod(Path(dirpath) / dn, dir_mode)
    os.chmod(root, dir_mode)


def test_sync_dashboard_real_snapshot_metrics_and_strict_read_only(tmp_path: Path) -> None:
    data_before = _tree_snapshot(DATA_DIR)
    knowledge_before = _tree_snapshot(KNOWLEDGE_DIR)

    out_dir = tmp_path / "public_data"
    result = sync_dashboard(
        data_dir=DATA_DIR,
        knowledge_dir=KNOWLEDGE_DIR,
        output_dir=out_dir,
    )

    assert isinstance(result, ExplorerSyncResult)
    assert result.output_dir == out_dir
    assert len(result.generated_json) == 5
    assert len(result.generated_csv) == 4

    # Strictly read-only: zero bytes mutated in data/ or knowledge/
    assert _tree_snapshot(DATA_DIR) == data_before
    assert _tree_snapshot(KNOWLEDGE_DIR) == knowledge_before

    # Verify all expected JSON & CSV files exist
    expected_json = {"resumen.json", "territorio.json", "tarifas.json", "vuelos.json", "search_index.json"}
    expected_csv = {"pasajes.csv", "vuelos.csv", "tarifas_aereas.csv", "bandas_terrestres.csv"}
    assert {p.name for p in result.generated_json} == expected_json
    assert {p.name for p in result.generated_csv} == expected_csv

    # 1. Validate resumen.json (observed metrics only, zero heuristic proxies)
    resumen_text = (out_dir / "resumen.json").read_text(encoding="utf-8")
    assert "pasajeros estimados" not in resumen_text.lower()
    assert "consumo econ" not in resumen_text.lower()
    resumen = json.loads(resumen_text)
    kpis = resumen["kpis"]
    assert kpis["frecuencias_totales"] == 512
    assert kpis["frecuencias_aereas"] == 174
    assert kpis["frecuencias_terrestres"] == 338
    assert kpis["frecuencias_con_tarifa"] == 448
    assert kpis["frecuencias_sin_tarifa"] == 64
    assert kpis["rutas_activas"] == 71
    assert kpis["rutas_aereas"] == 32
    assert kpis["rutas_terrestres"] == 39
    assert kpis["tarifa_mediana_aerea_bob"] == pytest.approx(1053.5, abs=0.01)
    assert kpis["tarifa_mediana_aerea_directa_bob"] == pytest.approx(713.0, abs=0.01)
    assert kpis["tarifa_mediana_terrestre_bob"] == pytest.approx(250.0, abs=0.01)
    assert kpis["puntualidad_pct"] == pytest.approx(100.0, abs=0.1)
    assert kpis["operaciones_fids_totales"] == 456
    assert kpis["operaciones_fids_con_estado"] == 57
    assert kpis["operadores_activos"] == 16
    assert kpis["departamentos_activos"] == 9
    assert kpis["departamentos_totales"] == 9
    assert {f["nombre"] for f in resumen["fuentes"]} == {"NAABOL", "ATT", "DGAC", "TodoPasaje"}

    # 2. Validate territorio.json (9 INE-DPA depts "01".."09", 22 nodes, 71 arcs)
    territorio = json.loads((out_dir / "territorio.json").read_text(encoding="utf-8"))
    depts = territorio["departamentos"]
    assert len(depts) == 9
    assert [d["codigo_ine"] for d in depts] == [f"{i:02d}" for i in range(1, 10)]
    assert sum(d["frecuencias_total"] for d in depts) == 512
    assert len(territorio["nodos"]) == 22
    assert len(territorio["arcos"]) == 71
    assert sum(a["frecuencias"] for a in territorio["arcos"]) == 512
    # Villazon-La Paz has 0 priced offers -> tarifa_mediana_bob is None
    lpz_vil = [a for a in territorio["arcos"] if a["origen_id"] == "la_paz" and a["destino_id"] == "villazon"]
    assert len(lpz_vil) == 1
    assert lpz_vil[0]["tarifa_mediana_bob"] is None

    # 3. Validate tarifas.json (aerial es_escala stratification + terrestrial 1:1 collapse & NULL ceilings)
    tarifas = json.loads((out_dir / "tarifas.json").read_text(encoding="utf-8"))
    res_air = tarifas["resumen"]["aereo"]
    assert res_air["total_ofertas"] == 174
    assert res_air["directo_ofertas"] == 86
    assert res_air["n_directo_sobre_techo"] == 0
    assert res_air["escala_ofertas"] == 88
    assert res_air["n_escala_sobre_techo"] == 59
    assert res_air["grupos_directo"] == 23
    assert res_air["grupos_escala"] == 19
    assert len(tarifas["aereo"]) == 42

    res_bus = tarifas["resumen"]["terrestre"]
    assert res_bus["total_ofertas"] == 338
    assert res_bus["con_tarifa"] == 274
    assert res_bus["sin_tarifa"] == 64
    assert res_bus["bajo_piso"] == 6
    assert res_bus["en_banda"] == 19
    assert res_bus["n_sobre_techo"] == 228
    assert res_bus["n_no_reguladas"] == 21
    assert res_bus["bajo_piso"] + res_bus["en_banda"] + res_bus["n_sobre_techo"] + res_bus["n_no_reguladas"] == 274
    assert len(tarifas["terrestre"]) == 50

    # Verify dual-highway corridor COCHABAMBA-SANTA CRUZ collapsed 1:1 (envelope [148, 207] for Cama)
    cbb_scz_cama = [
        r
        for r in tarifas["terrestre"]
        if r["origen"] == "Cochabamba" and r["destino"] == "Santa Cruz" and r["categoria"] == "Cama"
    ]
    assert len(cbb_scz_cama) == 1
    assert cbb_scz_cama[0]["banda_min_bob"] == 148.0
    assert cbb_scz_cama[0]["banda_max_bob"] == 207.0
    assert cbb_scz_cama[0]["variantes_carretera"] == 2

    # Verify NULL ATT unregulated categories never fabricate 0 ceilings (Tarija-Sucre Cama & Suite)
    tja_sre_cama = [
        r
        for r in tarifas["terrestre"]
        if {r["origen"], r["destino"]} == {"Tarija", "Sucre"} and r["categoria"] == "Cama"
    ]
    assert len(tja_sre_cama) >= 1
    for item in tja_sre_cama:
        assert item["banda_min_bob"] is None
        assert item["banda_max_bob"] is None
        assert item["estado"] == "No regulada"

    # 4. Validate vuelos.json (punctuality over reported, null when 0 reported, clean route/status labels)
    vuelos = json.loads((out_dir / "vuelos.json").read_text(encoding="utf-8"))
    vr = vuelos["resumen"]
    assert vr["total_registros"] == 456
    assert vr["salidas"] == 220
    assert vr["llegadas"] == 236
    assert vr["con_estado"] == 57
    assert vr["sin_estado"] == 399
    assert vr["puntuales"] == 57
    assert vr["puntualidad_pct"] == 100.0

    # Airports with 0 reported statuses MUST have puntualidad_pct == None (never 0.0)
    ap_by_iata = {a["iata"]: a for a in vuelos["aeropuertos"]}
    for iata in ("GYA", "BYC", "ORU", "RIB"):
        assert ap_by_iata[iata]["operaciones_con_estado"] == 0
        assert ap_by_iata[iata]["puntualidad_pct"] is None

    # Status labels must be natural Spanish (never raw EN_HORARIO / SIN_ESTADO)
    estado_labels = {e["estado"] for e in vuelos["estados"]}
    assert "En horario" in estado_labels
    assert "Sin reporte" in estado_labels
    assert not any("_" in lbl for lbl in estado_labels)

    # First schedule rows must be status-bearing and no row displays raw "000" route
    assert len(vuelos["vuelos"]) == 456
    assert vuelos["vuelos"][0]["tiene_estado"] is True
    assert all(row["ruta"] != "000" and row["ruta"] != "" for row in vuelos["vuelos"])

    # 5. Validate search_index.json has zero snake_case or technical jargon
    search_index = json.loads((out_dir / "search_index.json").read_text(encoding="utf-8"))
    assert len(search_index) > 50
    for item in search_index:
        for field in ("tipo", "titulo", "subtitulo", "meta"):
            text = item[field]
            assert not _SNAKE_CASE_RE.search(text), f"snake_case leak in search_index: {text}"
            assert not _FORBIDDEN_TEXT_RE.search(text), f"jargon leak in search_index: {text}"


def test_clean_thematic_csv_format_and_headers(tmp_path: Path) -> None:
    out_dir = tmp_path / "csv_out"
    result = sync_dashboard(data_dir=DATA_DIR, knowledge_dir=KNOWLEDGE_DIR, output_dir=out_dir)

    forbidden_cols = {
        "es_cuarentena",
        "motivo_cuarentena",
        "codigo_ine_origen",
        "codigo_ine_destino",
        "codigo_ine_aeropuerto",
        "sin_tarifa_publicada",
        "ruta_raw",
        "estado_normalizado",
    }

    for csv_path in result.generated_csv:
        raw = csv_path.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"BOM found in {csv_path.name}"
        assert b"\r\n" not in raw, f"CRLF found in {csv_path.name}"
        with csv_path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            assert reader.fieldnames
            for col in reader.fieldnames:
                assert col not in forbidden_cols
                assert not _SNAKE_CASE_RE.search(col), f"snake_case column in {csv_path.name}: {col}"
                assert not _FORBIDDEN_TEXT_RE.search(col), f"jargon column in {csv_path.name}: {col}"

    # Verify pasajes.csv leaves empty string for precio_bob <= 0 (64 rows)
    with (out_dir / "pasajes.csv").open("r", encoding="utf-8", newline="") as handle:
        p_rows = list(csv.DictReader(handle))
    assert len(p_rows) == 512
    assert sum(1 for r in p_rows if r["Tarifa (BOB)"] == "") == 64
    assert all(r["Tarifa (BOB)"] != "0" and r["Tarifa (BOB)"] != "0.0" for r in p_rows)

    # Verify bandas_terrestres.csv keeps unregulated ATT cells empty (4 rows)
    with (out_dir / "bandas_terrestres.csv").open("r", encoding="utf-8", newline="") as handle:
        b_rows = list(csv.DictReader(handle))
    assert len(b_rows) == 30
    assert sum(1 for r in b_rows if r["Cama máximo (BOB)"] == "") == 4


def test_sync_dashboard_enforces_read_only_on_chmod_protected_inputs(tmp_path: Path) -> None:
    ro_data = tmp_path / "ro_data"
    ro_knowledge = tmp_path / "ro_knowledge"
    shutil.copytree(DATA_DIR, ro_data)
    shutil.copytree(KNOWLEDGE_DIR / "classifications", ro_knowledge / "classifications")

    _chmod_tree(ro_data, 0o444, 0o555)
    _chmod_tree(ro_knowledge, 0o444, 0o555)
    try:
        out_dir = tmp_path / "out"
        res = sync_dashboard(
            data_dir=str(ro_data),  # type: ignore[arg-type]
            knowledge_dir=str(ro_knowledge),  # type: ignore[arg-type]
            output_dir=str(out_dir),  # type: ignore[arg-type]
        )
        assert res.record_counts["pasajes"] == 512
        assert res.record_counts["vuelos"] == 456
    finally:
        _chmod_tree(ro_data, 0o644, 0o755)
        _chmod_tree(ro_knowledge, 0o644, 0o755)


def test_sync_dashboard_handles_empty_header_only_csvs_gracefully(tmp_path: Path) -> None:
    proc_dir = tmp_path / "data" / "processed"
    proc_dir.mkdir(parents=True)
    (proc_dir / "vuelos_pasajes.csv").write_text(
        "fecha_consulta,tipo_transporte,fecha_salida,origen_codigo,origen_nombre,"
        "destino_codigo,destino_nombre,empresa_aerolinea,codigo_empresa,numero_vuelo_bus,"
        "fecha_hora_salida,fecha_hora_llegada,categoria_cabina,detalles_vehiculo,"
        "escalas_duracion,es_escala,numero_escalas,precio_bob,precio_max_bob,"
        "precio_minimo_bob,modo_transporte,categoria_normalizada,codigo_ine_origen,"
        "codigo_ine_destino,corredor,sin_tarifa_publicada,es_cuarentena,motivo_cuarentena\n",
        encoding="utf-8",
    )
    (proc_dir / "vuelos_fids.csv").write_text(
        "fecha_consulta,AEROPUERTO,TIPO_OPERACION,FECHA_HORA_FORMAT,FECHA,FECHA_HORA,"
        "NRO_VUELO,NOMBRE_AEROLINEA,ID_EMPRESA,RUTA0,HORA_ESTIMADA,HORA_REAL,NRO_PUERTA,"
        "OBSERVACION,OBSERVACION_INGLES,COD_COMENTARIO,IDDW_ITINERARIO,ID_ITINERARIO,"
        "CORRELATIVO,aeropuerto_canonico,aeropuerto_iata,codigo_ine_aeropuerto,ruta_raw,"
        "codigo_ine_origen,codigo_ine_destino,estado_normalizado,aerolinea_normalizada,"
        "es_cuarentena,motivo_cuarentena\n",
        encoding="utf-8",
    )

    out_dir = tmp_path / "empty_out"
    res = sync_dashboard(
        data_dir=tmp_path / "data",
        knowledge_dir=tmp_path / "missing_knowledge",
        output_dir=out_dir,
    )
    assert res.record_counts["pasajes"] == 0
    assert res.record_counts["vuelos"] == 0
    assert res.record_counts["departamentos"] == 9

    resumen = json.loads((out_dir / "resumen.json").read_text(encoding="utf-8"))
    assert resumen["kpis"]["frecuencias_totales"] == 0
    assert resumen["kpis"]["puntualidad_pct"] is None
    assert resumen["kpis"]["tarifa_mediana_aerea_bob"] is None
    assert resumen["kpis"]["tarifa_mediana_terrestre_bob"] is None


def test_cli_sync_dashboard_succeeds(tmp_path: Path) -> None:
    out_dir = tmp_path / "cli_out"
    rc = cli_main(
        [
            "sync-dashboard",
            "--data-dir",
            str(DATA_DIR),
            "--knowledge-dir",
            str(KNOWLEDGE_DIR),
            "--output-dir",
            str(out_dir),
        ]
    )
    assert rc == 0
    assert (out_dir / "resumen.json").exists()
    assert (out_dir / "pasajes.csv").exists()


_PASAJES_HEADER = (
    "fecha_consulta,tipo_transporte,fecha_salida,origen_codigo,origen_nombre,"
    "destino_codigo,destino_nombre,empresa_aerolinea,codigo_empresa,numero_vuelo_bus,"
    "fecha_hora_salida,fecha_hora_llegada,categoria_cabina,detalles_vehiculo,"
    "escalas_duracion,es_escala,numero_escalas,precio_bob,precio_max_bob,"
    "precio_minimo_bob,modo_transporte,categoria_normalizada,codigo_ine_origen,"
    "codigo_ine_destino,corredor,sin_tarifa_publicada,es_cuarentena,motivo_cuarentena\n"
)

_FIDS_HEADER = (
    "fecha_consulta,AEROPUERTO,TIPO_OPERACION,FECHA_HORA_FORMAT,FECHA,FECHA_HORA,"
    "NRO_VUELO,NOMBRE_AEROLINEA,ID_EMPRESA,RUTA0,HORA_ESTIMADA,HORA_REAL,NRO_PUERTA,"
    "OBSERVACION,OBSERVACION_INGLES,COD_COMENTARIO,IDDW_ITINERARIO,ID_ITINERARIO,"
    "CORRELATIVO,aeropuerto_canonico,aeropuerto_iata,codigo_ine_aeropuerto,ruta_raw,"
    "codigo_ine_origen,codigo_ine_destino,estado_normalizado,aerolinea_normalizada,"
    "es_cuarentena,motivo_cuarentena\n"
)


def _setup_synthetic_data_dir(tmp_path: Path) -> Path:
    data_dir = tmp_path / "data"
    shutil.copytree(DATA_DIR / "reference", data_dir / "reference")
    proc_dir = data_dir / "processed"
    proc_dir.mkdir(parents=True)
    (proc_dir / "vuelos_pasajes.csv").write_text(_PASAJES_HEADER, encoding="utf-8")
    (proc_dir / "vuelos_fids.csv").write_text(_FIDS_HEADER, encoding="utf-8")
    return data_dir


def test_sync_dashboard_literal_zero_att_bands_are_unregulated(tmp_path: Path) -> None:
    data_dir = _setup_synthetic_data_dir(tmp_path)
    (data_dir / "reference" / "bandas_tarifarias_terrestres.csv").write_text(
        "origen_ciudad,destino_ciudad,detalle_ruta,normal_min_bob,normal_max_bob,"
        "semicama_min_bob,semicama_max_bob,cama_min_bob,cama_max_bob,fuente_normativa\n"
        "TARIJA,SUCRE,,100,150,0,0,0,0,ATT-DJ-RAR-TR LP 32 2025\n",
        encoding="utf-8",
    )
    (data_dir / "processed" / "vuelos_pasajes.csv").write_text(
        _PASAJES_HEADER
        + "2026-04-01,BUS,2026-04-02,TARIJA,Tarija,SUCRE,Sucre,Expreso Sur,ES,101,"
        "2026-04-02 20:00,2026-04-03 07:00,Cama,Bus Cama,Directo,false,0,180.0,180.0,180.0,"
        "TERRESTRE,CAMA,06,01,SUR,false,false,\n"
        + "2026-04-01,BUS,2026-04-02,TARIJA,Tarija,SUCRE,Sucre,Expreso Sur,ES,102,"
        "2026-04-02 21:00,2026-04-03 08:00,Normal,Bus Normal,Directo,false,0,120.0,120.0,120.0,"
        "TERRESTRE,NORMAL,06,01,SUR,false,false,\n",
        encoding="utf-8",
    )

    out_dir = tmp_path / "out"
    sync_dashboard(data_dir=data_dir, knowledge_dir=KNOWLEDGE_DIR, output_dir=out_dir)

    tarifas = json.loads((out_dir / "tarifas.json").read_text(encoding="utf-8"))
    by_cat = {row["categoria"]: row for row in tarifas["terrestre"]}

    cama = by_cat["Cama"]
    assert cama["banda_min_bob"] is None
    assert cama["banda_max_bob"] is None
    assert cama["n_ofertas_no_reguladas"] == 1
    assert cama["n_ofertas_sobre_techo"] == 0
    assert cama["estado"] == "No regulada"

    normal = by_cat["Normal"]
    assert normal["banda_min_bob"] == 100.0
    assert normal["banda_max_bob"] == 150.0
    assert normal["estado"] == "En banda"

    with (out_dir / "bandas_terrestres.csv").open("r", encoding="utf-8", newline="") as handle:
        b_rows = list(csv.DictReader(handle))
    assert len(b_rows) == 1
    assert b_rows[0]["Normal mínimo (BOB)"] == "100"
    assert b_rows[0]["Normal máximo (BOB)"] == "150"
    assert b_rows[0]["Semicama mínimo (BOB)"] == ""
    assert b_rows[0]["Semicama máximo (BOB)"] == ""
    assert b_rows[0]["Cama mínimo (BOB)"] == ""
    assert b_rows[0]["Cama máximo (BOB)"] == ""


def test_sync_dashboard_unpriced_aerial_route_is_sin_tarifa_publicada(tmp_path: Path) -> None:
    data_dir = _setup_synthetic_data_dir(tmp_path)
    (data_dir / "processed" / "vuelos_pasajes.csv").write_text(
        _PASAJES_HEADER
        + "2026-04-01,VUELO,2026-04-02,LPB,La Paz,CBB,Cochabamba,BoA,OB,OB-100,"
        "2026-04-02 08:00,2026-04-02 08:45,Economica,737,Directo,false,0,0,0,0,"
        "AEREO,ECONOMICA,02,03,TRONCAL,true,false,\n"
        + "2026-04-01,VUELO,2026-04-02,LPB,La Paz,CBB,Cochabamba,BoA,OB,OB-101,"
        "2026-04-02 10:00,2026-04-02 10:45,Economica,737,Directo,false,0,-50,-50,-50,"
        "AEREO,ECONOMICA,02,03,TRONCAL,true,false,\n"
        + "2026-04-01,VUELO,2026-04-02,LPB,La Paz,CBB,Cochabamba,BoA,OB,OB-102,"
        "2026-04-02 12:00,2026-04-02 12:45,Economica,737,Directo,false,0,NaN,NaN,NaN,"
        "AEREO,ECONOMICA,02,03,TRONCAL,true,false,\n",
        encoding="utf-8",
    )

    out_dir = tmp_path / "out"
    res = sync_dashboard(data_dir=data_dir, knowledge_dir=KNOWLEDGE_DIR, output_dir=out_dir)

    def _reject_nan(token: str) -> None:
        raise ValueError(f"Invalid JSON constant: {token}")

    for json_path in res.generated_json:
        json.loads(json_path.read_text(encoding="utf-8"), parse_constant=_reject_nan)

    tarifas = json.loads((out_dir / "tarifas.json").read_text(encoding="utf-8"))
    assert len(tarifas["aereo"]) == 1
    row = tarifas["aereo"][0]
    assert row["origen_iata"] == "LPB"
    assert row["destino_iata"] == "CBB"
    assert row["tmr_dua_bob"] is not None and row["tmr_dua_bob"] > 0
    assert row["tarifa_mediana_bob"] is None
    assert row["estado"] == "Sin tarifa publicada"


def test_sync_dashboard_empty_codigo_ine_does_not_create_phantom_00(tmp_path: Path) -> None:
    data_dir = _setup_synthetic_data_dir(tmp_path)
    knowledge_dir = tmp_path / "knowledge"
    shutil.copytree(KNOWLEDGE_DIR / "classifications", knowledge_dir / "classifications")

    dept_csv = knowledge_dir / "classifications" / "data" / "departamentos_ine_dpa.csv"
    dept_csv.write_text(
        dept_csv.read_text(encoding="utf-8") + ",Desconocido,,XX\n",
        encoding="utf-8",
    )

    nodos_csv = data_dir / "reference" / "nodos_transporte.csv"
    nodos_csv.write_text(
        nodos_csv.read_text(encoding="utf-8")
        + "nodo_sin_ine,terminal,,Nodo Sin INE,Sin INE,,,OTRO,-17.0,-65.0\n",
        encoding="utf-8",
    )

    out_dir = tmp_path / "out"
    sync_dashboard(data_dir=data_dir, knowledge_dir=knowledge_dir, output_dir=out_dir)

    territorio = json.loads((out_dir / "territorio.json").read_text(encoding="utf-8"))
    codes = [d["codigo_ine"] for d in territorio["departamentos"]]
    assert codes == [f"{i:02d}" for i in range(1, 10)]
    assert "00" not in codes

    sin_ine = [n for n in territorio["nodos"] if n["id"] == "nodo_sin_ine"]
    assert len(sin_ine) == 1
    assert sin_ine[0]["codigo_ine"] == ""


def test_sync_dashboard_missing_data_dir_raises_and_writes_nothing(tmp_path: Path) -> None:
    empty_data = tmp_path / "empty_data"
    empty_data.mkdir()
    out_dir = tmp_path / "out_should_not_exist"

    with pytest.raises(FileNotFoundError):
        sync_dashboard(
            data_dir=empty_data,
            knowledge_dir=KNOWLEDGE_DIR,
            output_dir=out_dir,
        )

    assert not out_dir.exists()
    rc = cli_main(
        [
            "sync-dashboard",
            "--data-dir",
            str(empty_data),
            "--knowledge-dir",
            str(KNOWLEDGE_DIR),
            "--output-dir",
            str(out_dir),
        ]
    )
    assert rc == 1
    assert not (out_dir / "resumen.json").exists()


def test_dashboard_nav_links_and_tabs_emit_no_surrounding_whitespace() -> None:
    """Guard against Astro template newlines introducing untrimmed text inside nav/tab elements."""
    layout_path = REPO_ROOT / "dashboard" / "src" / "layouts" / "BaseLayout.astro"
    layout_src = layout_path.read_text(encoding="utf-8")

    nav_block_match = re.search(r"<nav\b[^>]*>(.*?)</nav>", layout_src, re.DOTALL)
    assert nav_block_match is not None, "BaseLayout.astro must contain a <nav> block"
    nav_anchors = re.findall(r"<a\b[^>]*>(.*?)</a>", nav_block_match.group(1), re.DOTALL)
    assert len(nav_anchors) == 2, f"Expected primaryNav loop anchor + Datos anchor, got {len(nav_anchors)}"
    for inner in nav_anchors:
        assert inner == inner.strip(), f"Nav link in BaseLayout.astro has surrounding whitespace: {inner!r}"
        assert "\n" not in inner and "\r" not in inner

    for page_path in sorted((REPO_ROOT / "dashboard" / "src" / "pages").glob("*.astro")):
        page_src = page_path.read_text(encoding="utf-8")
        tab_buttons = re.findall(r'<button\b[^>]*role="tab"[^>]*>(.*?)</button>', page_src, re.DOTALL)
        for inner in tab_buttons:
            assert inner == inner.strip(), f"Tab button in {page_path.name} has surrounding whitespace: {inner!r}"
        download_links = re.findall(r"<a\b[^>]*download=[^>]*>(.*?)</a>", page_src, re.DOTALL)
        for inner in download_links:
            assert inner == inner.strip(), f"Download link in {page_path.name} has surrounding whitespace: {inner!r}"
