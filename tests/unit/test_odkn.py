"""Unit and integration tests for Milestone M2: ODKN v0.4 / OKF v0.3 bundle & odkn.py sync."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import re
import shutil
from pathlib import Path

import duckdb
import pytest
import yaml
from odkn.contracts import sync_schema_indexes
from odkn.crosswalk import validate_crosswalks_and_variables
from odkn.packager import open_bundle, pack_bundle_tar_gz
from odkn.verifier import BundleVerifier

from pasajes_y_vuelos.cli import main as cli_main
from pasajes_y_vuelos.odkn import (
    OdknSyncResult,
    _extract_observed_date_bounds,
    _update_frontmatter_hashes,
    sync_odkn,
    validate_odkn_bundle,
)
from pasajes_y_vuelos.transform import (
    INTERNATIONAL_FIDS_DESTINATIONS,
    INTERNATIONAL_IATAS,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
KNOWLEDGE_DIR = REPO_ROOT / "knowledge"
DATA_DIR = REPO_ROOT / "data"

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
FRONTMATTER_RE = re.compile(r"\A---\n(.*?)\n---\n(.*)\Z", re.DOTALL)
SQL_BLOCK_RE = re.compile(r"```sql\n(.*?)\n```", re.DOTALL)

EXPECTED_DATA_CONCEPTS = {
    "datasets/vuelos_fids",
    "datasets/vuelos_pasajes",
    "datasets/tarifas_referencia_aereas",
    "datasets/bandas_tarifarias_terrestres",
    "classifications/departamentos_ine_dpa",
    "classifications/nodos_transporte",
    "classifications/modos_transporte",
    "classifications/categorias_cabina",
    "classifications/corredores_transporte",
    "classifications/estados_vuelo_naabol",
    "crosswalks/toponimos_transporte_a_ine_dpa",
}


def _parse_frontmatter(md_path: Path) -> tuple[dict, str]:
    text = md_path.read_text(encoding="utf-8")
    match = FRONTMATTER_RE.match(text)
    assert match is not None, f"Missing YAML frontmatter in {md_path}"
    doc = yaml.safe_load(match.group(1))
    assert isinstance(doc, dict), f"Frontmatter must be a mapping in {md_path}"
    return doc, match.group(2)


def test_knowledge_root_hygiene_and_invariants() -> None:
    assert (KNOWLEDGE_DIR / ".gitattributes").read_text(encoding="utf-8").strip() == "* text=auto eol=lf"

    # Zero README.md inside knowledge/
    readmes = [p for p in KNOWLEDGE_DIR.rglob("*") if p.name.lower() == "readme.md"]
    assert readmes == [], f"Unexpected README.md inside knowledge/: {readmes}"

    # Zero .parquet inside knowledge/
    parquets = list(KNOWLEDGE_DIR.rglob("*.parquet"))
    assert parquets == [], f"Unexpected parquet files inside knowledge/: {parquets}"

    # Zero UTF-8 BOM and zero CR across every text file in knowledge/
    for path in sorted(KNOWLEDGE_DIR.rglob("*")):
        if not path.is_file():
            continue
        raw = path.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"UTF-8 BOM detected in {path}"
        assert b"\r" not in raw, f"CR byte detected in {path}"
        raw.decode("utf-8")

    # Root index.md OKF v0.3 + ODKN v0.4 invariants
    root_doc, _ = _parse_frontmatter(KNOWLEDGE_DIR / "index.md")
    assert root_doc["okf_version"] == "0.3"
    assert root_doc["status"] == "draft"
    assert "verified" not in root_doc
    xodkn = root_doc["x-odkn"]
    assert xodkn["base_uri"] == "https://andres-chirinos.github.io/pasajes-y-vuelos/knowledge/"
    assert xodkn["tlp_ceiling"] == "TLP:CLEAR"
    assert xodkn["trust_policy"] == "gradual"
    assert xodkn["type_map"] == {"Classification": "data", "Crosswalk": "data"}
    assert xodkn["prefixes"]["ine-dpa"] == "https://datos.bo/bundles/ine-dpa/"

    # log.md and subdir index.md MUST NOT have YAML frontmatter
    log_text = (KNOWLEDGE_DIR / "log.md").read_text(encoding="utf-8")
    assert not log_text.startswith("---")
    for subdir in ("datasets", "classifications", "crosswalks", "variables", "rules", "computations"):
        idx_text = (KNOWLEDGE_DIR / subdir / "index.md").read_text(encoding="utf-8")
        assert not idx_text.startswith("---"), f"Frontmatter forbidden on {subdir}/index.md"

    # Concept counts, draft status, TLP:CLEAR tag, and zero verified[]
    concept_paths = [
        p
        for p in sorted(KNOWLEDGE_DIR.rglob("*.md"))
        if p.name not in ("index.md", "log.md") and ".odkn" not in p.parts
    ]
    assert len(concept_paths) == 31
    for md_path in concept_paths:
        doc, _ = _parse_frontmatter(md_path)
        assert doc["status"] == "draft", f"{md_path} must be draft"
        assert "verified" not in doc, f"verified[] forbidden on agent-authored {md_path}"
        assert "TLP:CLEAR" in doc.get("tags", []), f"TLP:CLEAR tag missing in {md_path}"


def test_plane0_sha256_digests_and_plane2_sidecars() -> None:
    verified_concepts: set[str] = set()
    for md_path in sorted(KNOWLEDGE_DIR.rglob("*.md")):
        if md_path.name in ("index.md", "log.md") or ".odkn" in md_path.parts:
            continue
        doc, _ = _parse_frontmatter(md_path)
        xodkn = doc.get("x-odkn") or {}
        cid = md_path.relative_to(KNOWLEDGE_DIR).as_posix()[:-3]

        for section in ("metadata", "contracts", "distributions"):
            entries = xodkn.get(section) or []
            if isinstance(entries, dict):
                entries = [entries]
            for entry in entries:
                loc = entry.get("path")
                if not isinstance(loc, str) or not loc.startswith("/"):
                    continue
                target = KNOWLEDGE_DIR / loc.lstrip("/")
                assert target.exists(), f"Missing {loc} referenced by {cid}"
                if section == "distributions":
                    assert target.suffix == ".csv", f"Only CSV distributions allowed in knowledge/: {loc}"
                digest = entry.get("sha256", "")
                assert SHA256_RE.match(digest), f"Invalid sha256 on {cid} -> {loc}"
                actual = hashlib.sha256(target.read_bytes()).hexdigest()
                assert digest == actual, f"SHA-256 mismatch on {cid} -> {loc}"

        if doc["type"] in ("Dataset", "Classification", "Crosswalk"):
            verified_concepts.add(cid)
            acc_path = KNOWLEDGE_DIR / ".odkn" / "access" / f"{cid}.access.json"
            pol_path = KNOWLEDGE_DIR / ".odkn" / "policy" / f"{cid}.policy.json"
            drift_path = KNOWLEDGE_DIR / ".odkn" / "drift" / f"{cid}.json"
            assert acc_path.exists(), f"Missing access descriptor for {cid}"
            assert pol_path.exists(), f"Missing policy descriptor for {cid}"
            assert drift_path.exists(), f"Missing drift sidecar for {cid}"

            acc = json.loads(acc_path.read_text(encoding="utf-8"))
            assert acc["schema_version"] == "0.4"
            assert acc["concept_id"] == cid
            for res in acc["resources"]:
                assert not res["distribution_ref"].startswith("/")
                assert not res["contract_ref"].startswith("/")
                assert res["contract_ref"].endswith(".schema.json")
                actual_size = (KNOWLEDGE_DIR / res["distribution_ref"]).stat().st_size
                assert res["max_bytes_hint"] >= actual_size >= 1

            pol = json.loads(pol_path.read_text(encoding="utf-8"))
            assert pol["schema_version"] == "0.3"
            assert pol["concept_id"] == cid
            assert pol["authoritative"] is False
            assert pol["access_tier_hint"] == "L0"
            assert pol["client_guardrails"] == {
                "allow_external_llm_context": True,
                "has_personal_data": False,
            }

            drift = json.loads(drift_path.read_text(encoding="utf-8"))
            assert drift["status"] == "ok", f"Drift status not ok for {cid}: {drift}"

    assert verified_concepts == EXPECTED_DATA_CONCEPTS

    run_hb = json.loads((KNOWLEDGE_DIR / ".odkn" / "drift" / "_run.json").read_text(encoding="utf-8"))
    assert run_hb["concepts_checked"] == 11
    assert run_hb["drifted_count"] == 0
    assert run_hb["error_count"] == 0


def test_crosswalk_domain_completeness_and_quarantine_rules() -> None:
    cw_csv = KNOWLEDGE_DIR / "crosswalks" / "data" / "toponimos_transporte_a_ine_dpa.csv"
    with cw_csv.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))

    by_source: dict[str, dict[str, str]] = {}
    for row in rows:
        src = row["source_code"].strip()
        assert src != "", "Crosswalk CSV must not contain empty source_code"
        assert src not in by_source, f"Duplicate source_code after strip: {src!r}"
        by_source[src] = row
        assert row["rule_ref"].startswith("/rules/")
        assert (KNOWLEDGE_DIR / row["rule_ref"].lstrip("/")).exists()

    # NAABOL critical typos & variants
    assert by_source["El ALTo"]["target_code"] == "02"
    assert by_source["Guayamerin"]["target_code"] == "08"
    assert by_source["Potosi"]["target_code"] == "05"
    assert by_source["Viru Viru"]["target_code"] == "07"
    assert by_source["Jorge Wilstermann"]["target_code"] == "03"
    assert by_source["Alcantarí"]["target_code"] == "01"

    # All 15 Bolivian IATA codes
    for iata in ("LPB", "VVI", "CBB", "SRE", "TJA", "TDD", "UYU", "ORU", "POI", "CIJ", "RIB", "RBQ", "GYA", "BYC", "PSZ"):
        assert iata in by_source and by_source[iata]["cardinality"] == "N:1"

    # All 28 international FIDS destinations & 20 international IATAs as explicit 1:0
    for token in INTERNATIONAL_FIDS_DESTINATIONS | INTERNATIONAL_IATAS:
        assert token in by_source, f"Missing international token in crosswalk: {token}"
        assert by_source[token]["cardinality"] == "1:0"
        assert by_source[token]["target_code"] == ""
        assert by_source[token]["rule_ref"] == "/rules/cuarentena_destinos_internacionales.md"

    # Dummy, private airstrip, and all observed multi-leg FIDS routes as 1:0
    with (KNOWLEDGE_DIR / "datasets" / "data" / "vuelos_fids.csv").open("r", encoding="utf-8", newline="") as handle:
        multilegs = {
            r["ruta_raw"] for r in csv.DictReader(handle) if r["motivo_cuarentena"] == "ruta_multitramo"
        }
    for token in {"000", "TOLDOS"} | multilegs:
        assert token in by_source, f"Missing unmapped/multileg token in crosswalk: {token}"
        assert by_source[token]["cardinality"] == "1:0"
        assert by_source[token]["target_code"] == ""
        assert by_source[token]["rule_ref"] == "/rules/cuarentena_registros_no_mapeados.md"


def test_offline_odkn_validators_schema_index_and_pack_verify(tmp_path: Path) -> None:
    # 1. validate_odkn_bundle (strict + crosswalk)
    findings = validate_odkn_bundle(KNOWLEDGE_DIR, strict=True, check_crosswalk=True)
    assert findings == [], f"Unexpected ODKN findings: {findings}"

    # 2. Standalone crosswalk + variable validation
    bundle = open_bundle(KNOWLEDGE_DIR)
    cw_findings = validate_crosswalks_and_variables(bundle)
    assert cw_findings == [], f"Unexpected crosswalk findings: {cw_findings}"

    # 3. schema-index --check
    si = sync_schema_indexes(KNOWLEDGE_DIR, check=True, stdout_only=False)
    assert si["stale"] is False, f"Stale schema index: {si}"

    # 4. pack + verify --all --min-trust discovery
    archive = tmp_path / "bundle.tar.gz"
    pack_bundle_tar_gz(KNOWLEDGE_DIR, archive)
    assert archive.exists() and archive.stat().st_size > 0

    verifier = BundleVerifier(archive, min_trust="discovery", allow_default_paths=False)
    results = verifier.verify_all()
    assert len(results) == 31
    for res in results:
        assert res.ok is True, f"Concept failed discovery verification: {res.concept_id} -> {res.error}"
        assert res.effective_tlp == "TLP:CLEAR"
        assert res.allow_external_llm_context is True


def test_all_duckdb_computations_execute_with_exact_observed_totals() -> None:
    comp_dir = KNOWLEDGE_DIR / "computations"
    comp_files = sorted(p for p in comp_dir.glob("*.md") if p.name != "index.md")
    assert len(comp_files) == 4

    orig_cwd = os.getcwd()
    os.chdir(KNOWLEDGE_DIR)
    try:
        con = duckdb.connect(":memory:")
        for md_path in comp_files:
            doc, body = _parse_frontmatter(md_path)
            assert doc["type"] == "Attested Computation"
            assert doc["runtime"] == "duckdb"
            assert "contracts" not in (doc.get("x-odkn") or {})
            blocks = SQL_BLOCK_RE.findall(body)
            assert len(blocks) == 1, f"{md_path.name} must contain exactly 1 fenced sql block"

            sql = blocks[0]
            bound_params = {
                p["name"]: p.get("default")
                for p in (doc.get("parameters") or [])
                if isinstance(p.get("name"), str)
                and re.search(rf"\${re.escape(p['name'])}\b", sql)
            }
            cursor = con.execute(sql, bound_params) if bound_params else con.execute(sql)
            cols = [desc[0] for desc in cursor.description]
            rows = cursor.fetchall()
            assert len(rows) > 0, f"{md_path.name} returned 0 rows"

            if md_path.name == "frecuencias_y_cobertura_territorial.md":
                assert bound_params == {"fecha_desde": None}
                assert sum(r[cols.index("frecuencias_observadas")] for r in rows) == 512
                ine_codes = {r[cols.index("codigo_ine_origen")] for r in rows}
                assert ine_codes == {f"0{i}" for i in range(1, 10)}
                assert all(isinstance(code, str) and code.startswith("0") for code in ine_codes)
                # Future date filter returns 0 rows cleanly without NaN/Inf or SQL error
                empty_rows = con.execute(sql, {"fecha_desde": "2099-01-01"}).fetchall()
                assert empty_rows == []

            elif md_path.name == "brechas_tarifarias_aereas_tmr_dua.md":
                assert sum(r[cols.index("frecuencias_aereas")] for r in rows) == 174
                direct_over = sum(
                    r[cols.index("ofertas_sobre_tmr_dua")]
                    for r in rows
                    if r[cols.index("es_escala")] == "false"
                )
                stop_over = sum(
                    r[cols.index("ofertas_sobre_tmr_dua")]
                    for r in rows
                    if r[cols.index("es_escala")] == "true"
                )
                assert direct_over == 0
                assert stop_over == 59

            elif md_path.name == "brechas_bandas_tarifarias_att.md":
                # Zero dual-highway row inflation: exact 338 terrestrial bus rows
                assert sum(r[cols.index("frecuencias_terrestres")] for r in rows) == 338
                assert sum(r[cols.index("frecuencias_sin_tarifa")] for r in rows) == 64
                assert sum(r[cols.index("ofertas_sobre_techo")] for r in rows) == 228
                assert sum(r[cols.index("ofertas_bajo_piso")] for r in rows) == 6
                assert sum(r[cols.index("ofertas_dentro_banda")] for r in rows) == 19
                assert sum(r[cols.index("ofertas_no_reguladas")] for r in rows) == 21

            elif md_path.name == "puntualidad_y_estados_naabol.md":
                # Explicit 1:0 preservation: exact 456 FIDS rows (58 mapped + 398 quarantined)
                assert sum(r[cols.index("operaciones_totales")] for r in rows) == 456
                assert sum(r[cols.index("rutas_mapeadas")] for r in rows) == 58
                assert sum(r[cols.index("rutas_cuarentena")] for r in rows) == 398
                assert sum(r[cols.index("destinos_en_cuarentena_1_a_0")] for r in rows) == 46
                assert sum(r[cols.index("rutas_vacias_sin_toponimo")] for r in rows) == 352
                assert sum(r[cols.index("operaciones_con_estado")] for r in rows) == 57
    finally:
        os.chdir(orig_cwd)


def test_sync_odkn_isolated_repair_idempotency_and_cli(tmp_path: Path) -> None:
    work_data = tmp_path / "data"
    work_knowledge = tmp_path / "knowledge"
    shutil.copytree(DATA_DIR, work_data)
    shutil.copytree(KNOWLEDGE_DIR, work_knowledge)

    # Inject UTF-8 BOM + CRLF in source CSV, stale hash in concept MD, and tiny max_bytes_hint
    fids_src = work_data / "processed" / "vuelos_fids.csv"
    fids_src.write_bytes(b"\xef\xbb\xbf" + fids_src.read_bytes().replace(b"\n", b"\r\n"))

    fids_md = work_knowledge / "datasets" / "vuelos_fids.md"
    fids_md.write_text(
        re.sub(r'sha256: "[0-9a-f]{64}"', 'sha256: "' + ("0" * 64) + '"', fids_md.read_text(encoding="utf-8")),
        encoding="utf-8",
    )

    acc_path = work_knowledge / ".odkn" / "access" / "datasets" / "vuelos_fids.access.json"
    acc_doc = json.loads(acc_path.read_text(encoding="utf-8"))
    acc_doc["resources"][0]["max_bytes_hint"] = 10
    acc_path.write_text(json.dumps(acc_doc, indent=2) + "\n", encoding="utf-8")

    # First sync repairs stale hash, normalizes CSV, and bumps max_bytes_hint
    res1 = sync_odkn(data_dir=work_data, knowledge_dir=work_knowledge, run_profile=False)
    assert isinstance(res1, OdknSyncResult)
    assert res1.profiled is False
    assert fids_md in res1.updated_files
    assert acc_path in res1.updated_files
    synced_fids_bytes = (work_knowledge / "datasets" / "data" / "vuelos_fids.csv").read_bytes()
    assert not synced_fids_bytes.startswith(b"\xef\xbb\xbf")
    assert b"\r" not in synced_fids_bytes
    repaired_acc = json.loads(acc_path.read_text(encoding="utf-8"))
    assert repaired_acc["resources"][0]["max_bytes_hint"] >= len(synced_fids_bytes)

    # Second sync with run_profile=False is 100% idempotent (0 updated files)
    res2 = sync_odkn(data_dir=work_data, knowledge_dir=work_knowledge, run_profile=False)
    assert res2.updated_files == []
    assert res2.schema_index_updated is False

    # Third sync with run_profile=True produces ok drift heartbeat and passes strict validation
    res3 = sync_odkn(data_dir=work_data, knowledge_dir=work_knowledge, run_profile=True)
    assert res3.profiled is True
    assert validate_odkn_bundle(work_knowledge, strict=True, check_crosswalk=True) == []
    hb = json.loads((work_knowledge / ".odkn" / "drift" / "_run.json").read_text(encoding="utf-8"))
    assert hb["drifted_count"] == 0 and hb["error_count"] == 0

    # CLI sync-odkn success path (isolated to tmp_path)
    rc_ok = cli_main(
        [
            "sync-odkn",
            "--data-dir",
            str(work_data),
            "--knowledge-dir",
            str(work_knowledge),
            "--no-profile",
        ]
    )
    assert rc_ok == 0

    # CLI sync-odkn missing-data error path returns graceful exit code 1
    empty_data = tmp_path / "empty_data"
    empty_data.mkdir()
    rc_missing = cli_main(
        [
            "sync-odkn",
            "--data-dir",
            str(empty_data),
            "--knowledge-dir",
            str(work_knowledge),
            "--no-profile",
        ]
    )
    assert rc_missing == 1

    with pytest.raises(FileNotFoundError):
        validate_odkn_bundle(tmp_path / "nonexistent_knowledge")


def test_all_knowledge_csvs_rfc4180_schema_and_duckdb_strict_parity() -> None:
    csv_files: list[Path] = []
    for subdir in ("datasets", "classifications", "crosswalks"):
        csv_files.extend(sorted((KNOWLEDGE_DIR / subdir / "data").glob("*.csv")))
    assert len(csv_files) == 11

    for csv_path in csv_files:
        schema_path = csv_path.parent.parent / f"{csv_path.stem}.schema.json"
        assert schema_path.exists(), f"Missing schema.json for {csv_path}"
        schema_doc = json.loads(schema_path.read_text(encoding="utf-8"))
        expected_fields = [field["name"] for field in schema_doc["fields"]]

        with csv_path.open("r", encoding="utf-8", newline="") as handle:
            rows = list(csv.reader(handle))
        assert len(rows) >= 2, f"Expected header + data rows in {csv_path}"
        header, data_rows = rows[0], rows[1:]
        assert header == expected_fields, f"Header mismatch in {csv_path}: {header} != {expected_fields}"
        for line_no, row in enumerate(data_rows, start=2):
            assert len(row) == len(header), (
                f"RFC-4180 column count mismatch in {csv_path}:{line_no}: "
                f"got {len(row)}, expected {len(header)}"
            )

        rel_str = csv_path.as_posix().replace("'", "''")
        rel = duckdb.sql(
            f"SELECT * FROM read_csv('{rel_str}', delim=',', header=true, all_varchar=true, strict_mode=true)"
        )
        assert rel.columns == expected_fields, (
            f"DuckDB strict_mode column mismatch in {csv_path}: {rel.columns} != {expected_fields}"
        )
        ddb_rows = rel.fetchall()
        assert len(ddb_rows) == len(data_rows), (
            f"DuckDB strict_mode row count mismatch in {csv_path}: {len(ddb_rows)} != {len(data_rows)}"
        )


def test_sql_null_accounting_partitions_on_synthetic_empty_fields(tmp_path: Path) -> None:
    work_knowledge = tmp_path / "knowledge"
    shutil.copytree(KNOWLEDGE_DIR, work_knowledge)

    # 1. brechas_bandas_tarifarias_att.md: synthetic rows with empty/non-numeric precio_bob and empty origen/destino
    pasajes_csv = work_knowledge / "datasets" / "data" / "vuelos_pasajes.csv"
    with pasajes_csv.open("r", encoding="utf-8", newline="") as handle:
        pasajes_header = next(csv.reader(handle))

    def _pasaje_row(**overrides: str) -> dict[str, str]:
        base = {col: "" for col in pasajes_header}
        base["modo_transporte"] = "TERRESTRE"
        base["origen_codigo"] = "LA PAZ"
        base["destino_codigo"] = "SANTA CRUZ"
        base["codigo_ine_origen"] = "02"
        base["codigo_ine_destino"] = "07"
        base["categoria_normalizada"] = "CAMA"
        base.update(overrides)
        return base

    synthetic_pasajes = [
        _pasaje_row(precio_bob=""),
        _pasaje_row(precio_bob="NO_NUMERICO"),
        _pasaje_row(precio_bob="0"),
        _pasaje_row(precio_bob="250"),
        _pasaje_row(origen_codigo="", destino_codigo="", codigo_ine_origen="", codigo_ine_destino="", precio_bob=""),
    ]
    with pasajes_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=pasajes_header, lineterminator="\n")
        writer.writeheader()
        writer.writerows(synthetic_pasajes)

    att_md = work_knowledge / "computations" / "brechas_bandas_tarifarias_att.md"
    _, att_body = _parse_frontmatter(att_md)
    att_sql = SQL_BLOCK_RE.findall(att_body)[0]

    # 2. puntualidad_y_estados_naabol.md: synthetic rows with empty estado_normalizado + parameter check
    fids_csv = work_knowledge / "datasets" / "data" / "vuelos_fids.csv"
    with fids_csv.open("r", encoding="utf-8", newline="") as handle:
        fids_header = next(csv.reader(handle))

    def _fids_row(**overrides: str) -> dict[str, str]:
        base = {col: "" for col in fids_header}
        base["aeropuerto_iata"] = "LPB"
        base["aeropuerto_canonico"] = "El Alto"
        base["codigo_ine_aeropuerto"] = "02"
        base["TIPO_OPERACION"] = "S"
        base["es_cuarentena"] = "false"
        base.update(overrides)
        return base

    synthetic_fids = [
        _fids_row(estado_normalizado=""),
        _fids_row(estado_normalizado="   "),
        _fids_row(estado_normalizado="SIN_ESTADO"),
        _fids_row(estado_normalizado="EN_HORARIO"),
        _fids_row(aeropuerto_iata="", aeropuerto_canonico="", codigo_ine_aeropuerto="", es_cuarentena="true", estado_normalizado=""),
    ]
    with fids_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fids_header, lineterminator="\n")
        writer.writeheader()
        writer.writerows(synthetic_fids)

    fids_md = work_knowledge / "computations" / "puntualidad_y_estados_naabol.md"
    fids_doc, fids_body = _parse_frontmatter(fids_md)
    param_names = {p["name"] for p in fids_doc.get("parameters", [])}
    assert {"dataset_fids", "clasificacion_nodos", "clasificacion_estados"} <= param_names
    fids_sql = SQL_BLOCK_RE.findall(fids_body)[0]

    orig_cwd = os.getcwd()
    os.chdir(work_knowledge)
    try:
        con = duckdb.connect(":memory:")

        cur_att = con.execute(att_sql)
        att_cols = [d[0] for d in cur_att.description]
        att_rows = cur_att.fetchall()
        total_terr = sum(r[att_cols.index("frecuencias_terrestres")] for r in att_rows)
        sin_tarifa = sum(r[att_cols.index("frecuencias_sin_tarifa")] for r in att_rows)
        con_tarifa = sum(r[att_cols.index("frecuencias_con_tarifa")] for r in att_rows)
        assert total_terr == 5
        assert sin_tarifa == 4
        assert con_tarifa == 1
        assert total_terr == sin_tarifa + con_tarifa
        for row in att_rows:
            assert row[att_cols.index("origen_ciudad")] is not None
            assert row[att_cols.index("destino_ciudad")] is not None
        assert any(
            r[att_cols.index("origen_ciudad")] == "SIN_MAPEAR"
            and r[att_cols.index("destino_ciudad")] == "SIN_MAPEAR"
            for r in att_rows
        )

        cur_fids = con.execute(fids_sql)
        fids_cols = [d[0] for d in cur_fids.description]
        fids_rows = cur_fids.fetchall()
        op_tot = sum(r[fids_cols.index("operaciones_totales")] for r in fids_rows)
        op_con = sum(r[fids_cols.index("operaciones_con_estado")] for r in fids_rows)
        op_sin = sum(r[fids_cols.index("operaciones_sin_estado")] for r in fids_rows)
        assert op_tot == 5
        assert op_con == 1
        assert op_sin == 4
        assert op_tot == op_con + op_sin
    finally:
        os.chdir(orig_cwd)


def test_odkn_defensive_hardening_date_fallback_sha_order_and_yaml_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # H2: _extract_observed_date_bounds falls back when first candidate column exists but is empty/non-ISO
    csv_path = tmp_path / "dates.csv"
    csv_path.write_text(
        "fecha_salida,fecha_hora_salida,fecha_consulta\n"
        ",not-a-date,2026-12-27T01:00:00Z\n"
        "  ,,2026-12-29 12:30:00\n",
        encoding="utf-8",
    )
    assert _extract_observed_date_bounds(
        csv_path, ("fecha_salida", "fecha_hora_salida", "fecha_consulta")
    ) == ("2026-12-27", "2026-12-29")

    # H1: _update_frontmatter_hashes updates sha256 in place when sha256 precedes path (no duplicate keys)
    work_knowledge = tmp_path / "knowledge"
    shutil.copytree(KNOWLEDGE_DIR, work_knowledge)

    corr_md = work_knowledge / "classifications" / "corredores_transporte.md"
    corr_csv = work_knowledge / "classifications" / "data" / "corredores_transporte.csv"
    corr_schema = work_knowledge / "classifications" / "corredores_transporte.schema.json"
    expected_csv_sha = hashlib.sha256(corr_csv.read_bytes()).hexdigest()
    expected_schema_sha = hashlib.sha256(corr_schema.read_bytes()).hexdigest()
    stale = "0" * 64

    # Test both indented sha256-before-path and dash-prefixed `- sha256:` before `path:`
    reordered_text = (
        "---\n"
        'type: "Classification"\n'
        'title: "Corredores de transporte interdepartamental"\n'
        'status: "draft"\n'
        "tags:\n"
        '  - "TLP:CLEAR"\n'
        "x-odkn:\n"
        "  contracts:\n"
        f'    - sha256: "{stale}"\n'
        '      standard: "tableschema/2.0"\n'
        '      path: "/classifications/corredores_transporte.schema.json"\n'
        "  distributions:\n"
        '    - media_type: "text/csv"\n'
        f'      sha256: "{stale}"\n'
        '      format: "csv"\n'
        '      path: "/classifications/data/corredores_transporte.csv"\n'
        "---\n\n"
        "# Corredores\n"
    )
    corr_md.write_text(reordered_text, encoding="utf-8")

    changed, rel_hashes = _update_frontmatter_hashes(corr_md, work_knowledge)
    assert changed is True
    assert rel_hashes["classifications/data/corredores_transporte.csv"] == expected_csv_sha
    assert rel_hashes["classifications/corredores_transporte.schema.json"] == expected_schema_sha

    updated_text = corr_md.read_text(encoding="utf-8")
    assert updated_text.count("sha256:") == 2
    assert f'    - sha256: "{expected_schema_sha}"' in updated_text
    assert f'      sha256: "{expected_csv_sha}"' in updated_text

    # Second call is idempotent and yields zero duplicate keys
    changed_again, _ = _update_frontmatter_hashes(corr_md, work_knowledge)
    assert changed_again is False

    # H3: Corrupt YAML frontmatter raises ValueError in sync_odkn and exits cleanly with rc=1 in CLI
    work_data = tmp_path / "data"
    shutil.copytree(DATA_DIR, work_data)
    corrupt_md = work_knowledge / "classifications" / "corredores_transporte.md"
    corrupt_md.write_text("---\ntitle: [unclosed\n---\n# Broken\n", encoding="utf-8")

    with pytest.raises(ValueError, match="Invalid YAML frontmatter"):
        sync_odkn(data_dir=work_data, knowledge_dir=work_knowledge, run_profile=False)

    rc = cli_main(
        [
            "sync-odkn",
            "--data-dir",
            str(work_data),
            "--knowledge-dir",
            str(work_knowledge),
            "--no-profile",
        ]
    )
    captured = capsys.readouterr()
    assert rc == 1
    assert "[ERROR] Invalid YAML frontmatter" in captured.err
    assert "Traceback" not in captured.err


def test_computations_adversarial_null_whitespace_nan_inf_and_cuarentena(tmp_path: Path) -> None:
    work_knowledge = tmp_path / "knowledge"
    shutil.copytree(KNOWLEDGE_DIR, work_knowledge)

    # Verify vuelos_pasajes.schema.json allows empty origen_codigo/destino_codigo for 1:0 quarantine
    vp_schema = json.loads(
        (work_knowledge / "datasets" / "vuelos_pasajes.schema.json").read_text(encoding="utf-8")
    )
    fields_by_name = {f["name"]: f for f in vp_schema["fields"]}
    assert not fields_by_name["origen_codigo"].get("constraints", {}).get("required", False)
    assert not fields_by_name["destino_codigo"].get("constraints", {}).get("required", False)

    pasajes_csv = work_knowledge / "datasets" / "data" / "vuelos_pasajes.csv"
    with pasajes_csv.open("r", encoding="utf-8", newline="") as handle:
        pasajes_header = next(csv.reader(handle))

    def _p_row(**overrides: str) -> dict[str, str]:
        row = {col: "" for col in pasajes_header}
        row["es_cuarentena"] = "false"
        row["es_escala"] = "false"
        row.update(overrides)
        return row

    synthetic_pasajes = [
        # Aerial: empty endpoints, whitespace endpoints, NaN/Inf/negative/non-numeric prices, valid prices
        _p_row(
            modo_transporte="AEREO",
            origen_codigo="",
            destino_codigo="",
            es_escala="",
            precio_bob="",
            es_cuarentena="true",
            motivo_cuarentena="origen_o_destino_vacio",
        ),
        _p_row(
            modo_transporte="AEREO",
            origen_codigo="   ",
            destino_codigo="   ",
            es_escala="   ",
            precio_bob="N/A",
            es_cuarentena="true",
            motivo_cuarentena="origen_o_destino_vacio",
        ),
        _p_row(
            modo_transporte="AEREO",
            origen_codigo="LPB",
            destino_codigo="CBB",
            codigo_ine_origen="02",
            codigo_ine_destino="03",
            es_escala="false",
            precio_bob="NaN",
            empresa_aerolinea="BoA",
        ),
        _p_row(
            modo_transporte="AEREO",
            origen_codigo="LPB",
            destino_codigo="CBB",
            codigo_ine_origen="02",
            codigo_ine_destino="03",
            es_escala="false",
            precio_bob="Inf",
            empresa_aerolinea="BoA",
        ),
        _p_row(
            modo_transporte="AEREO",
            origen_codigo="LPB",
            destino_codigo="CBB",
            codigo_ine_origen="02",
            codigo_ine_destino="03",
            es_escala="false",
            precio_bob="-5",
            empresa_aerolinea="BoA",
        ),
        _p_row(
            modo_transporte="AEREO",
            origen_codigo="LPB",
            destino_codigo="CBB",
            codigo_ine_origen="02",
            codigo_ine_destino="03",
            es_escala="false",
            precio_bob="420.0",
            empresa_aerolinea="BoA",
        ),
        # Terrestrial: NaN, Inf, -Inf, negative, and valid fares on a regulated corridor
        _p_row(
            modo_transporte="TERRESTRE",
            origen_codigo="LA PAZ",
            destino_codigo="SANTA CRUZ",
            codigo_ine_origen="02",
            codigo_ine_destino="07",
            categoria_normalizada="CAMA",
            precio_bob="NaN",
            es_cuarentena=" FALSE ",
        ),
        _p_row(
            modo_transporte="TERRESTRE",
            origen_codigo="LA PAZ",
            destino_codigo="SANTA CRUZ",
            codigo_ine_origen="02",
            codigo_ine_destino="07",
            categoria_normalizada="CAMA",
            precio_bob="Inf",
            es_cuarentena=" TRUE ",
        ),
        _p_row(
            modo_transporte="TERRESTRE",
            origen_codigo="LA PAZ",
            destino_codigo="SANTA CRUZ",
            codigo_ine_origen="02",
            codigo_ine_destino="07",
            categoria_normalizada="CAMA",
            precio_bob="-Inf",
            es_cuarentena="false",
        ),
        _p_row(
            modo_transporte="TERRESTRE",
            origen_codigo="LA PAZ",
            destino_codigo="SANTA CRUZ",
            codigo_ine_origen="02",
            codigo_ine_destino="07",
            categoria_normalizada="CAMA",
            precio_bob="250.0",
            es_cuarentena="false",
        ),
    ]
    with pasajes_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=pasajes_header, lineterminator="\n")
        writer.writeheader()
        writer.writerows(synthetic_pasajes)

    fids_csv = work_knowledge / "datasets" / "data" / "vuelos_fids.csv"
    with fids_csv.open("r", encoding="utf-8", newline="") as handle:
        fids_header = next(csv.reader(handle))

    def _f_row(**overrides: str) -> dict[str, str]:
        row = {col: "" for col in fids_header}
        row["aeropuerto_iata"] = "LPB"
        row["aeropuerto_canonico"] = "El Alto"
        row["codigo_ine_aeropuerto"] = "02"
        row["TIPO_OPERACION"] = "S"
        row["estado_normalizado"] = "EN_HORARIO"
        row.update(overrides)
        return row

    synthetic_fids = [
        _f_row(es_cuarentena=" FALSE "),
        _f_row(es_cuarentena=" TRUE "),
        _f_row(es_cuarentena=""),
        _f_row(es_cuarentena="   ", TIPO_OPERACION="   ", estado_normalizado=""),
    ]
    with fids_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fids_header, lineterminator="\n")
        writer.writeheader()
        writer.writerows(synthetic_fids)

    def _load_sql(name: str) -> str:
        _, body = _parse_frontmatter(work_knowledge / "computations" / name)
        return SQL_BLOCK_RE.findall(body)[0]

    orig_cwd = os.getcwd()
    os.chdir(work_knowledge)
    try:
        con = duckdb.connect(":memory:")

        # 1. brechas_tarifarias_aereas_tmr_dua.md
        cur = con.execute(_load_sql("brechas_tarifarias_aereas_tmr_dua.md"))
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        assert sum(r["frecuencias_aereas"] for r in rows) == 6
        assert sum(r["frecuencias_con_tarifa"] for r in rows) == 1
        assert sum(r["ofertas_sobre_tmr_dua"] for r in rows) == 0
        for row in rows:
            for key in (
                "origen_iata",
                "destino_iata",
                "origen_ciudad",
                "destino_ciudad",
                "codigo_ine_origen",
                "codigo_ine_destino",
                "es_escala",
            ):
                assert row[key] is not None and row[key] != "", f"Leaky key {key}: {row}"
            for stat in ("tarifa_mediana_bob", "tarifa_promedio_bob", "tarifa_min_bob", "tarifa_max_bob"):
                if row[stat] is not None:
                    assert math.isfinite(row[stat]), f"Non-finite {stat}: {row}"
        unmapped = [r for r in rows if r["origen_iata"] == "SIN_MAPEAR"]
        assert len(unmapped) == 1
        assert unmapped[0]["destino_iata"] == "SIN_MAPEAR"
        assert unmapped[0]["origen_ciudad"] == "SIN_MAPEAR"
        assert unmapped[0]["destino_ciudad"] == "SIN_MAPEAR"
        assert unmapped[0]["es_escala"] == "SIN_DATO"
        assert unmapped[0]["frecuencias_aereas"] == 2
        assert unmapped[0]["frecuencias_con_tarifa"] == 0

        # 2. brechas_bandas_tarifarias_att.md
        cur = con.execute(_load_sql("brechas_bandas_tarifarias_att.md"))
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        assert len(rows) == 1
        att_row = rows[0]
        assert att_row["frecuencias_terrestres"] == 4
        assert att_row["frecuencias_sin_tarifa"] == 3
        assert att_row["frecuencias_con_tarifa"] == 1
        assert att_row["frecuencias_terrestres"] == att_row["frecuencias_sin_tarifa"] + att_row["frecuencias_con_tarifa"]
        assert (
            att_row["ofertas_bajo_piso"]
            + att_row["ofertas_dentro_banda"]
            + att_row["ofertas_sobre_techo"]
            + att_row["ofertas_no_reguladas"]
            == att_row["frecuencias_con_tarifa"]
        )
        assert att_row["tarifa_mediana_bob"] == 250.0
        assert math.isfinite(att_row["tarifa_promedio_bob"])

        # 3. frecuencias_y_cobertura_territorial.md
        cur = con.execute(_load_sql("frecuencias_y_cobertura_territorial.md"), {"fecha_desde": None})
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        assert sum(r["frecuencias_observadas"] for r in rows) == 10
        assert sum(r["frecuencias_con_tarifa"] for r in rows) == 2
        assert sum(r["filas_cuarentena"] for r in rows) == 3
        for row in rows:
            for stat in ("tarifa_mediana_bob", "tarifa_promedio_bob"):
                if row[stat] is not None:
                    assert math.isfinite(row[stat]), f"Non-finite {stat}: {row}"

        # 4. puntualidad_y_estados_naabol.md
        cur = con.execute(_load_sql("puntualidad_y_estados_naabol.md"))
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        assert sum(r["operaciones_totales"] for r in rows) == 4
        assert sum(r["rutas_mapeadas"] for r in rows) == 1
        assert sum(r["rutas_cuarentena"] for r in rows) == 3
        assert sum(r["operaciones_con_estado"] for r in rows) == 3
        assert sum(r["operaciones_sin_estado"] for r in rows) == 1
        for row in rows:
            assert row["operaciones_totales"] == row["rutas_mapeadas"] + row["rutas_cuarentena"]
            assert row["operaciones_totales"] == row["operaciones_con_estado"] + row["operaciones_sin_estado"]
            assert row["tipo_operacion"] is not None and row["tipo_operacion"] != ""
    finally:
        os.chdir(orig_cwd)


def test_odkn_empty_sha256_placeholders_and_impossible_calendar_dates(tmp_path: Path) -> None:
    # LOW-1: Empty quoted ("" / '') and bare null (sha256:) placeholders repaired in place with 0 duplicates
    work_knowledge = tmp_path / "knowledge"
    shutil.copytree(KNOWLEDGE_DIR, work_knowledge)

    corr_md = work_knowledge / "classifications" / "corredores_transporte.md"
    corr_dp = work_knowledge / "classifications" / "datapackage.yaml"
    corr_schema = work_knowledge / "classifications" / "corredores_transporte.schema.json"
    corr_csv = work_knowledge / "classifications" / "data" / "corredores_transporte.csv"
    expected_dp = hashlib.sha256(corr_dp.read_bytes()).hexdigest()
    expected_schema = hashlib.sha256(corr_schema.read_bytes()).hexdigest()
    expected_csv = hashlib.sha256(corr_csv.read_bytes()).hexdigest()

    placeholder_text = (
        "---\n"
        'type: "Classification"\n'
        'title: "Corredores de transporte interdepartamental"\n'
        'status: "draft"\n'
        "tags:\n"
        '  - "TLP:CLEAR"\n'
        "x-odkn:\n"
        "  metadata:\n"
        '    - sha256: "" # empty double quotes\n'
        '      standard: "datapackage/2.0"\n'
        '      path: "/classifications/datapackage.yaml"\n'
        "  contracts:\n"
        "    - sha256: '' # empty single quotes\n"
        '      standard: "tableschema/2.0"\n'
        '      path: "/classifications/corredores_transporte.schema.json"\n'
        "  distributions:\n"
        "    - sha256:   # bare empty placeholder\n"
        '      media_type: "text/csv"\n'
        '      format: "csv"\n'
        '      path: "/classifications/data/corredores_transporte.csv"\n'
        "---\n\n"
        "# Corredores\n"
    )
    corr_md.write_text(placeholder_text, encoding="utf-8")

    changed, rel_hashes = _update_frontmatter_hashes(corr_md, work_knowledge)
    assert changed is True
    assert rel_hashes["classifications/datapackage.yaml"] == expected_dp
    assert rel_hashes["classifications/corredores_transporte.schema.json"] == expected_schema
    assert rel_hashes["classifications/data/corredores_transporte.csv"] == expected_csv

    updated = corr_md.read_text(encoding="utf-8")
    assert updated.count("sha256:") == 3
    assert f'    - sha256: "{expected_dp}" # empty double quotes' in updated
    assert f"    - sha256: '{expected_schema}' # empty single quotes" in updated
    assert f'    - sha256: "{expected_csv}"   # bare empty placeholder' in updated

    # Idempotent on second pass
    changed_again, _ = _update_frontmatter_hashes(corr_md, work_knowledge)
    assert changed_again is False

    # LOW-2: Impossible calendar dates skipped in favor of valid secondary ISO dates
    bad_dates_csv = tmp_path / "impossible_dates.csv"
    bad_dates_csv.write_text(
        "fecha_salida,fecha_hora_salida,fecha_consulta\n"
        "2026-13-45,2026-02-29 10:00,2026-03-15 08:00:00\n"
        "9999-99-99,2026-00-10 10:00,2026-03-20T12:00:00Z\n",
        encoding="utf-8",
    )
    assert _extract_observed_date_bounds(
        bad_dates_csv, ("fecha_salida", "fecha_hora_salida", "fecha_consulta")
    ) == ("2026-03-15", "2026-03-20")

    all_impossible_csv = tmp_path / "all_impossible.csv"
    all_impossible_csv.write_text(
        "fecha_salida,fecha_consulta\n"
        "2026-13-45,9999-99-99\n"
        "2026-02-29,2026-04-31\n",
        encoding="utf-8",
    )
    assert _extract_observed_date_bounds(all_impossible_csv, ("fecha_salida", "fecha_consulta")) is None

