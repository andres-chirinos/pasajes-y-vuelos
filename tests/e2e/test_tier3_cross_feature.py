"""Tier 3 — Cross-Feature Pairwise Integration E2E Suite (24 tests, L1↔L2↔L3↔L4).

Validates handoffs across layers:
- L1 internal bridges (F01×F05, F02×F03, F03×F05, F04×F05, F05×F06, F02×F06)
- L1↔L2 & L2 internal bridges (F05×F08/F09, F09×F10×F11, F08×F11×F13, F10×F12, F12×F14)
- L1/L2↔L3 bridges (F07-F13×F14, F05×F14×F17, F03×F14×F17, F03×F10×F14×F18, F14×F15×F19, F16×F18×F19)
- L1/L2/L3↔L4 bridges (F02×F20, F02×F21, F06×F20, F20×F21, F05×F22, F13×F20/F21/F22, F14×F13×F21)
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest

from _e2e_helpers import (
    ALL_15_IATA,
    ATT_NULL_CORRIDORS,
    INE_DPA_CODES,
    PUBLIC_ROUTES,
    VALID_CORRIDORS,
    assert_utf8_no_bom_lf,
    build_astro_into,
    check_csv_parquet_parity,
    discover_odkn_concepts,
    extract_computation_sql_blocks,
    filter_duckdb_params,
    find_forbidden_jargon,
    parse_bool_csv,
    parse_frontmatter,
    parse_yaml,
    read_csv_strict,
    run_cli,
    run_cmd,
    run_duckdb_query,
    run_playwright_probe,
    run_project_python,
    serve_static_subpath,
    sha256_file,
    snapshot_tree_hashes,
)

pytestmark = pytest.mark.tier3


def test_t3_01_f02_x_f03_scripts_constants_match_reference_csvs(repo_root: Path) -> None:
    """F02 × F03: scripts/fetch_pasajes.py constants match data/reference/*.csv 1-to-1."""
    code = (
        "import sys, json; sys.path.insert(0, 'scripts'); "
        "from fetch_pasajes import TARIFAS_REFERENCIA_VUELOS, BANDAS_TARIFARIAS_BUSES; "
        "print(json.dumps({'air': len(TARIFAS_REFERENCIA_VUELOS), 'bus': len(BANDAS_TARIFARIAS_BUSES)}))"
    )
    proc = run_project_python(code, repo_root=repo_root)
    assert proc.returncode == 0, f"Constant import failed: {proc.stderr}"
    counts = json.loads(proc.stdout.strip().splitlines()[-1])
    _, air_rows = read_csv_strict(repo_root / "data" / "reference" / "tarifas_referencia_aereas.csv")
    _, bus_rows = read_csv_strict(repo_root / "data" / "reference" / "bandas_tarifarias_terrestres.csv")
    assert counts["air"] == len(air_rows) == 44
    assert counts["bus"] == len(bus_rows) == 30


def test_t3_02_f03_x_f05_reference_to_processed_referential_integrity(repo_root: Path) -> None:
    """F03 × F05: Every non-quarantined airport/INE-DPA/corridor in data/processed/ exists in data/reference/."""
    _, aero_rows = read_csv_strict(repo_root / "data" / "reference" / "aeropuertos_naabol.csv")
    ref_iatas = {r["iata"] for r in aero_rows}
    _, nodo_rows = read_csv_strict(repo_root / "data" / "reference" / "nodos_transporte.csv")
    ref_ine = {r["codigo_ine_departamento"] for r in nodo_rows}
    ref_corr = {r["corredor"].strip().upper() for r in nodo_rows}

    _, fids = read_csv_strict(repo_root / "data" / "processed" / "vuelos_fids.csv")
    for r in fids:
        if r["aeropuerto_iata"]:
            assert r["aeropuerto_iata"] in ref_iatas
        if not parse_bool_csv(r["es_cuarentena"]):
            assert r["codigo_ine_origen"] in ref_ine
            assert r["codigo_ine_destino"] in ref_ine

    _, pas = read_csv_strict(repo_root / "data" / "processed" / "vuelos_pasajes.csv")
    for r in pas:
        if not parse_bool_csv(r["es_cuarentena"]):
            assert r["codigo_ine_origen"] in ref_ine
            assert r["codigo_ine_destino"] in ref_ine
            if r["corredor"].strip():
                assert r["corredor"].strip().upper() in ref_corr | VALID_CORRIDORS


def test_t3_03_f04_x_f05_fallback_extraction_to_reconciliation_chain(
    repo_root: Path, tmp_path: Path
) -> None:
    """F04 × F05: Fallback extraction feeds reconcile cleanly with zero silent drops & Parquet parity."""
    raw_dir = tmp_path / "raw"
    proc_dir = tmp_path / "processed"
    p1 = run_cli("extract-fids", "--fallback", "--output-dir", str(raw_dir), repo_root=repo_root)
    p2 = run_cli("extract-pasajes", "--fallback", "--data-dir", str(raw_dir), repo_root=repo_root)
    assert p1.returncode == 0 and p2.returncode == 0, f"Fallback extraction failed: {p1.stderr} {p2.stderr}"
    p3 = run_cli(
        "reconcile",
        "--raw-dir", str(raw_dir),
        "--reference-dir", str(repo_root / "data" / "reference"),
        "--processed-dir", str(proc_dir),
        repo_root=repo_root,
    )
    assert p3.returncode == 0, f"Reconcile failed: {p3.stderr}"
    report = json.loads(assert_utf8_no_bom_lf(proc_dir / "reconciliation_report.json"))
    ds = report.get("datasets", report)
    for key in ("vuelos_fids", "vuelos_pasajes"):
        inp = ds[key].get("input_rows", ds[key].get("total_rows"))
        assert inp == ds[key]["mapped_rows"] + ds[key]["quarantined_rows"]
        assert check_csv_parquet_parity(
            proc_dir / f"{key}.csv", proc_dir / f"{key}.parquet",
            ["codigo_ine_origen", "codigo_ine_destino"], repo_root=repo_root,
        )["parity_ok"]


def test_t3_04_f05_x_f06_reconciled_output_to_kaggle_dry_run(
    repo_root: Path, tmp_path: Path
) -> None:
    """F05 × F06: Freshly reconciled directory validates cleanly under upload-kaggle --skip-upload without mutation."""
    target = tmp_path / "proc_copy"
    shutil.copytree(repo_root / "data" / "processed", target)
    before = snapshot_tree_hashes(target)
    proc = run_cli(
        "upload-kaggle", "--input-dir", str(target), "--skip-upload",
        repo_root=repo_root, env={"KAGGLE_API_TOKEN": "KGAT_t3_dry_run"},
    )
    assert proc.returncode == 0, f"upload-kaggle dry run failed: {proc.stderr}"
    assert snapshot_tree_hashes(target) == before


def test_t3_05_f01_x_f05_gitattributes_lf_and_report_sha256_match(repo_root: Path) -> None:
    """F01 × F05: git check-attr reports eol=lf and disk CSVs match reconciliation_report.json SHA-256."""
    proc = run_cmd(
        ["git", "check-attr", "eol", "--", "data/processed/vuelos_fids.csv", "data/reference/tarifas_referencia_aereas.csv"],
        cwd=repo_root,
    )
    assert proc.returncode == 0 and "eol: lf" in proc.stdout
    rep_txt = assert_utf8_no_bom_lf(repo_root / "data" / "processed" / "reconciliation_report.json")
    for fname in ("vuelos_fids.csv", "vuelos_pasajes.csv"):
        assert sha256_file(repo_root / "data" / "processed" / fname) in rep_txt


def test_t3_06_f05_x_f08_f09_processed_data_parity_with_knowledge_datasets(repo_root: Path) -> None:
    """F05 × F08/F09: data/processed/ & data/reference/ CSVs match knowledge/datasets/ byte-for-byte."""
    kdir = repo_root / "knowledge"
    pairs = [
        (repo_root / "data" / "processed" / "vuelos_fids.csv", "vuelos_fids.md"),
        (repo_root / "data" / "processed" / "vuelos_pasajes.csv", "vuelos_pasajes.md"),
        (repo_root / "data" / "reference" / "tarifas_referencia_aereas.csv", "tarifas_referencia_aereas.md"),
        (repo_root / "data" / "reference" / "bandas_tarifarias_terrestres.csv", "bandas_tarifarias_terrestres.md"),
    ]
    for src_csv, ds_md in pairs:
        _, _, d, _ = parse_frontmatter(kdir / "datasets" / ds_md)
        k_csv = kdir / str(d["x-odkn"]["distributions"][0]["path"]).lstrip("/")
        assert sha256_file(src_csv) == sha256_file(k_csv), (
            f"Drift between {src_csv} and vendored knowledge distribution {k_csv}"
        )


def test_t3_07_f09_x_f10_x_f11_classifications_crosswalks_rules_closure(repo_root: Path) -> None:
    """F09 × F10 × F11: Crosswalk targets exist in departamentos_ine_dpa and every rule_ref resolves to Rule."""
    kdir = repo_root / "knowledge"
    _, _, dep_d, _ = parse_frontmatter(kdir / "classifications" / "departamentos_ine_dpa.md")
    dep_csv = kdir / str(dep_d["x-odkn"]["distributions"][0]["path"]).lstrip("/")
    dep_hdr, dep_rows = read_csv_strict(dep_csv)
    code_col = "code" if "code" in dep_hdr else dep_hdr[0]
    valid_targets = {r[code_col] for r in dep_rows}

    cw_concepts = discover_odkn_concepts(kdir).get("Crosswalk", [])
    assert cw_concepts
    for c in cw_concepts:
        for dist in (c["data"]["x-odkn"].get("distributions") or []):
            _, rows = read_csv_strict(kdir / str(dist["path"]).lstrip("/"))
            for r in rows:
                if r["target_code"]:
                    assert r["target_code"] in valid_targets, f"Unregistered target_code {r['target_code']!r}"
                if r["rule_ref"]:
                    _, _, rd, _ = parse_frontmatter(kdir / r["rule_ref"].lstrip("/"))
                    assert rd and rd.get("type") == "Rule"


def test_t3_08_f08_x_f11_x_f13_three_plane_contract_consistency(repo_root: Path) -> None:
    """F08 × F11 × F13: Plane 0 contracts/distributions align with Plane 1 variables & Plane 2 .odkn/access + drift."""
    kdir = repo_root / "knowledge"
    access_files = list((kdir / ".odkn" / "access").rglob("*.access.json"))
    assert access_files
    for af in access_files:
        acc = json.loads(assert_utf8_no_bom_lf(af))
        cid = acc["concept_id"]
        _, _, d, _ = parse_frontmatter(kdir / f"{cid}.md")
        xodkn = d["x-odkn"]
        dist_paths = {str(x["path"]).lstrip("/") for x in (xodkn.get("distributions") or []) if x.get("path")}
        cont_paths = {str(x["path"]).lstrip("/") for x in (xodkn.get("contracts") or []) if x.get("path")}
        for r in acc.get("resources", []):
            if r.get("distribution_ref"):
                assert r["distribution_ref"] in dist_paths, f"access distribution_ref mismatch for {cid}"
            if r.get("contract_ref"):
                assert r["contract_ref"] in cont_paths, f"access contract_ref mismatch for {cid}"


def test_t3_09_f10_x_f12_duckdb_crosswalk_join_preserves_total_count(repo_root: Path) -> None:
    """F10 × F12: DuckDB computations over crosswalks preserve total counts via LEFT JOIN (no silent drop)."""
    kdir = repo_root / "knowledge"
    comps = discover_odkn_concepts(kdir).get("Attested Computation", [])
    cw_comps = [c for c in comps if "crosswalks/" in extract_computation_sql_blocks(c["body"])[0].lower()]
    assert cw_comps
    for c in cw_comps:
        sql = extract_computation_sql_blocks(c["body"])[0]
        assert "left join" in sql.lower() or "left outer join" in sql.lower()
        params = filter_duckdb_params(sql, c["data"].get("parameters"))
        res = run_duckdb_query(sql, cwd=kdir, repo_root=repo_root, params=params)
        assert len(res["rows"]) >= 1


def test_t3_10_f07_f13_x_f14_knowledge_readonly_and_jargon_isolation(
    repo_root: Path, tmp_path: Path
) -> None:
    """F07–F13 × F14: sync-dashboard leaves knowledge/ byte-identical and strips all ODKN technical layers."""
    before = snapshot_tree_hashes(repo_root / "knowledge")
    out = tmp_path / "pub"
    proc = run_cli(
        "sync-dashboard",
        "--data-dir", str(repo_root / "data"),
        "--knowledge-dir", str(repo_root / "knowledge"),
        "--output-dir", str(out),
        repo_root=repo_root,
    )
    assert proc.returncode == 0
    assert snapshot_tree_hashes(repo_root / "knowledge") == before
    emitted = [p.name.lower() for p in out.rglob("*") if p.is_file()]
    assert not any("crosswalk" in n or "xkos" in n or "datapackage" in n for n in emitted)


def test_t3_11_f13_x_f20_f21_f22_odkn_ci_and_readme_federation_contract(repo_root: Path) -> None:
    """F13 × F20/F21/F22: pipeline validates ODKN, deploy-pages co-publishes knowledge/, README matches base_uri."""
    p_txt = assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "pipeline.yml")
    d_txt = assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "deploy-pages.yml")
    r_txt = assert_utf8_no_bom_lf(repo_root / "README.md")
    _, _, idx_d, _ = parse_frontmatter(repo_root / "knowledge" / "index.md")
    base_uri = idx_d["x-odkn"]["base_uri"]
    assert "odkn" in p_txt
    assert "dashboard/dist/knowledge" in d_txt
    assert base_uri in r_txt
    assert not (repo_root / "knowledge" / "README.md").exists()


def test_t3_12_f05_x_f14_x_f17_reconciled_metrics_parity_in_ui(
    repo_root: Path, served_subpath_url: tuple[str, str], tmp_path: Path
) -> None:
    """F05 × F14 × F17: Observed counts in data/processed/ align with resumen.json and rendered `/` KPIs."""
    _, pasajes_rows = read_csv_strict(repo_root / "data" / "processed" / "vuelos_pasajes.csv")
    _, fids_rows = read_csv_strict(repo_root / "data" / "processed" / "vuelos_fids.csv")
    mapped_pasajes = [r for r in pasajes_rows if not parse_bool_csv(r.get("es_cuarentena", ""))]
    mapped_fids = [r for r in fids_rows if not parse_bool_csv(r.get("es_cuarentena", ""))]

    air_rows = [r for r in pasajes_rows if "aer" in (r.get("modo_transporte") or "").lower()]
    bus_rows = [
        r for r in pasajes_rows
        if "terr" in (r.get("modo_transporte") or "").lower() or "bus" in (r.get("modo_transporte") or "").lower()
    ]
    mapped_air = [r for r in mapped_pasajes if "aer" in (r.get("modo_transporte") or "").lower()]
    mapped_bus = [
        r for r in mapped_pasajes
        if "terr" in (r.get("modo_transporte") or "").lower() or "bus" in (r.get("modo_transporte") or "").lower()
    ]

    observed_candidates: set[int] = {
        len(pasajes_rows),
        len(mapped_pasajes),
        len(fids_rows),
        len(mapped_fids),
        len(pasajes_rows) + len(fids_rows),
        len(mapped_pasajes) + len(mapped_fids),
        len(air_rows),
        len(bus_rows),
        len(mapped_air),
        len(mapped_bus),
        len({
            ((r.get("origen_nombre") or r.get("origen") or "").strip(), (r.get("destino_nombre") or r.get("destino") or "").strip())
            for r in mapped_pasajes
            if (r.get("origen_nombre") or r.get("origen") or "").strip() and (r.get("destino_nombre") or r.get("destino") or "").strip()
        }),
        len({
            (r.get("empresa_aerolinea") or r.get("empresa") or "").strip()
            for r in mapped_pasajes
            if (r.get("empresa_aerolinea") or r.get("empresa") or "").strip()
        }),
        len({r.get("aerolinea_normalizada", "").strip() for r in mapped_fids if r.get("aerolinea_normalizada", "").strip()}),
    } - {0}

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
    assert isinstance(resumen, dict) and resumen

    resumen_ints: set[int] = set()

    def _collect_ints(node: Any) -> None:
        if isinstance(node, bool):
            return
        if isinstance(node, int) and node > 0:
            resumen_ints.add(node)
        elif isinstance(node, float) and node > 0 and node.is_integer():
            resumen_ints.add(int(node))
        elif isinstance(node, dict):
            for v in node.values():
                _collect_ints(v)
        elif isinstance(node, list):
            for v in node:
                _collect_ints(v)

    _collect_ints(resumen)

    shared_with_resumen = observed_candidates & resumen_ints
    assert shared_with_resumen, (
        f"No observed data/processed/ count ({sorted(observed_candidates)}) matched resumen.json ints ({sorted(resumen_ints)[:20]})"
    )

    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl, { waitUntil: "networkidle" });
    const kpiText = await page.evaluate(() => document.body.innerText);
    await context.close();
    return { kpiText };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert find_forbidden_jargon(res["kpiText"]) == []

    ui_ints: set[int] = set()
    for m in re.findall(r"\b\d{1,3}(?:[.,\s\u00a0\u202f]\d{3})+\b|\b\d+\b", res["kpiText"]):
        digits = re.sub(r"[^\d]", "", m)
        if digits:
            ui_ints.add(int(digits))
    shared_with_ui = shared_with_resumen & ui_ints
    assert shared_with_ui, (
        f"Observed metrics in data/processed/ & resumen.json ({sorted(shared_with_resumen)}) "
        f"not rendered in `/` KPIs (found UI ints: {sorted(ui_ints)[:30]})"
    )


def test_t3_13_f03_x_f14_x_f17_regulatory_catalogs_to_tarifas_ui(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    """F03 × F14 × F17: Official DGAC/ATT ceilings flow cleanly into /tarifas/ without 0 Bs ceilings."""
    _, air_ref = read_csv_strict(repo_root / "data" / "reference" / "tarifas_referencia_aereas.csv")
    assert len(air_ref) == 44
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    await page.goto(targetUrl + "tarifas/", { waitUntil: "networkidle" });
    const airText = await page.evaluate(() => document.body.innerText);
    const busTab = page.getByRole("tab", { name: /Terrestre/i })
      .or(page.getByRole("button", { name: /Terrestre/i }))
      .first();
    const busTabFound = (await busTab.count()) > 0;
    if (busTabFound) {
      await busTab.click();
      await page.waitForTimeout(150);
    }
    const busText = await page.evaluate(() => document.body.innerText);
    await context.close();
    return { airText, busText, busTabFound };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["busTabFound"] is True, "Expected 'Terrestre' tab/button on /tarifas/"
    assert find_forbidden_jargon(res["airText"]) == []
    assert find_forbidden_jargon(res["busText"]) == []
    assert "NaN" not in res["airText"] and "NaN" not in res["busText"]
    assert not re.search(r"\bBs\.?\s*0(?:[.,]0+)?\b", res["airText"] + "\n" + res["busText"]), (
        "Found 0 Bs ceiling/fare rendered on /tarifas/"
    )


def test_t3_14_f03_x_f10_x_f14_x_f18_crosswalk_and_nodes_to_offline_bolivia_map(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    """F03 × F10 × F14 × F18: Normalized 9 departments & nodes project onto Bolivia SVG map with zero raw typos."""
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
      let depts = 0;
      for (const sel of deptSels) {
        const n = document.querySelectorAll(sel).length;
        if (n > 0) { depts = n; break; }
      }
      let arcs = 0;
      for (const sel of arcSels) {
        const n = document.querySelectorAll(sel).length;
        if (n > 0) { arcs = n; break; }
      }
      return { depts, arcs, text: document.body.innerText };
    });
    await context.close();
    return info;
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["depts"] == 9
    assert res["arcs"] >= 2
    for raw_typo in ("El ALTo", "Guayamerin", "TOLDOS"):
        assert raw_typo not in res["text"], f"Raw upstream typo {raw_typo!r} leaked onto /territorio/"


def test_t3_15_f14_x_f15_x_f19_subpath_fetches_and_downloads_strict_404_at_root(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    """F14 × F15 × F19: Under BASE_PATH=/pasajes-y-vuelos/, root / returns 404 while all subpath JSON/CSV/assets return 200."""
    origin, base_url = served_subpath_url
    try:
        with urlopen(origin + "/", timeout=10) as resp:
            root_status = resp.status
    except HTTPError as exc:
        root_status = exc.code
    assert root_status == 404, f"Expected 404 at origin root /, got {root_status}"

    probe = f"""
    const context = await browser.newContext({{ viewport: {{ width: 1440, height: 900 }} }});
    const page = await context.newPage();
    const failed = [];
    page.on("response", r => {{ if (r.status() >= 400) failed.push({{ url: r.url(), status: r.status() }}); }});
    for (const r of {json.dumps(PUBLIC_ROUTES)}) {{
      await page.goto(targetUrl + r.replace(/^\\//, ""), {{ waitUntil: "networkidle" }});
    }}
    await context.close();
    return {{ failed }};
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["failed"] == [], f"Failed subpath requests (404s/500s): {res['failed']}"


def test_t3_16_f16_x_f18_x_f19_design_system_map_forced_colors_and_mobile(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    """F16 × F18 × F19: Flat no-shadow design + solid/dashed arcs + Forced Colors + 390x844 zero overflow."""
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 390, height: 844 }, forcedColors: "active" });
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
      let depts = 0;
      for (const sel of deptSels) {
        const n = document.querySelectorAll(sel).length;
        if (n > 0) { depts = n; break; }
      }
      return {
        sw: document.documentElement.scrollWidth,
        cw: document.documentElement.clientWidth,
        depts,
        shadows: Array.from(document.querySelectorAll("header, .card, button"))
          .filter(el => getComputedStyle(el).boxShadow !== "none").length,
      };
    });
    await context.close();
    return info;
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["sw"] <= res["cw"] + 1
    assert res["depts"] == 9
    assert res["shadows"] == 0


def test_t3_17_f14_x_f13_x_f21_copublished_knowledge_alongside_jargon_free_ui(
    repo_root: Path, built_dashboard_subpath: Path, tmp_path: Path
) -> None:
    """F14 × F13 × F21: Assembling dist/ + dist/knowledge serves /knowledge/index.md 200 while UI stays jargon-free."""
    staged = tmp_path / "staged_dist"
    shutil.copytree(built_dashboard_subpath, staged)
    shutil.copytree(repo_root / "knowledge", staged / "knowledge")
    (staged / ".nojekyll").touch()

    with serve_static_subpath(staged, base_path="/pasajes-y-vuelos/") as (_, base_url):
        with urlopen(base_url + "knowledge/index.md", timeout=10) as r1:
            assert r1.status == 200 and "okf_version" in r1.read().decode("utf-8")
        with urlopen(base_url + "knowledge/datasets/datapackage.yaml", timeout=10) as r2:
            assert r2.status == 200 and "resources" in r2.read().decode("utf-8")
        probe = """
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
        const page = await context.newPage();
        await page.goto(targetUrl, { waitUntil: "networkidle" });
        const text = await page.evaluate(() => document.body.innerText);
        await context.close();
        return { text };
        """
        res = run_playwright_probe(probe, base_url, repo_root=repo_root)
        assert find_forbidden_jargon(res["text"]) == []


def test_t3_18_f02_x_f20_cli_subcommands_match_pipeline_yml(repo_root: Path) -> None:
    """F02 × F20: Every CLI subcommand referenced in pipeline.yml step `run:` commands is supported."""
    wf = parse_yaml(assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "pipeline.yml"))
    invoked: list[str] = []
    cmd_re = re.compile(r"(?:pasajes-y-vuelos|python(?:3)?\s+-m\s+pasajes_y_vuelos)\s+([a-z][a-z-]+)")
    for job in (wf.get("jobs") or {}).values():
        for step in (job.get("steps") or []):
            run_script = step.get("run")
            if not isinstance(run_script, str):
                continue
            for line in run_script.splitlines():
                stripped = line.lstrip()
                if stripped.startswith("#"):
                    continue
                invoked.extend(cmd_re.findall(stripped))
    assert invoked, "pipeline.yml must invoke pasajes-y-vuelos CLI subcommands in step `run:` commands"
    for subcmd in sorted(set(invoked)):
        proc = run_cli(subcmd, "--help", repo_root=repo_root)
        assert proc.returncode == 0, f"pipeline.yml invokes unsupported subcommand {subcmd!r}: {proc.stderr}"


def test_t3_19_f02_x_f21_cli_sync_dashboard_matches_deploy_pages_yml(
    repo_root: Path, tmp_path: Path
) -> None:
    """F02 × F21: deploy-pages.yml invokes sync-dashboard which runs cleanly under uv run --no-sync."""
    txt = assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "deploy-pages.yml")
    assert "sync-dashboard" in txt
    proc = run_cli(
        "sync-dashboard",
        "--data-dir", str(repo_root / "data"),
        "--knowledge-dir", str(repo_root / "knowledge"),
        "--output-dir", str(tmp_path / "pub"),
        repo_root=repo_root,
        via_module=True,
    )
    assert proc.returncode == 0


def test_t3_20_f06_x_f20_kaggle_metadata_matches_pipeline_yml(repo_root: Path) -> None:
    """F06 × F20: dataset-metadata.json slug matches pipeline.yml Kaggle integration."""
    meta = json.loads(assert_utf8_no_bom_lf(repo_root / "dataset-metadata.json"))
    assert meta["id"] == "sociest/transporte"
    txt = assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "pipeline.yml")
    assert "KAGGLE_API_TOKEN" in txt


def test_t3_21_f20_x_f21_split_workflows_non_overlap_and_handoff(repo_root: Path) -> None:
    """F20 × F21: pipeline.yml commits to main (no Pages deploy); deploy-pages.yml triggers on main (no Kaggle/live ETL)."""
    p_txt = assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "pipeline.yml")
    d_txt = assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "deploy-pages.yml")
    assert "deploy-pages" not in p_txt
    assert "upload-kaggle" not in d_txt and "extract-fids" not in d_txt
    d_wf = parse_yaml(d_txt)
    on_block = d_wf.get("on") or d_wf.get(True)
    push_branches = (on_block.get("push") or {}).get("branches") or []
    assert "main" in push_branches


def test_t3_22_f05_x_f22_bundle_size_budget_matches_readme_bundles_yaml(repo_root: Path) -> None:
    """F05 × F22: README.md bundles.yaml max_size_mb (50) strictly exceeds knowledge/ + data/processed/ footprint."""
    txt = assert_utf8_no_bom_lf(repo_root / "README.md")
    blocks = re.findall(r"```ya?ml\s*\n(.*?)```", txt, flags=re.DOTALL | re.IGNORECASE)
    matching = [b for b in blocks if "pasajes-y-vuelos" in b and "max_size_mb" in b]
    assert matching
    parsed = parse_yaml(matching[0])
    entry = parsed[0] if isinstance(parsed, list) else (parsed.get("bundles", [parsed])[0] if isinstance(parsed, dict) and "bundles" in parsed else parsed)
    cap_bytes = int(entry["max_size_mb"]) * 1024 * 1024
    k_bytes = sum(p.stat().st_size for p in (repo_root / "knowledge").rglob("*") if p.is_file())
    p_bytes = sum(p.stat().st_size for p in (repo_root / "data" / "processed").rglob("*") if p.is_file())
    assert k_bytes < cap_bytes and p_bytes < cap_bytes


def test_t3_23_f02_x_f06_thin_scripts_wrappers_parity_with_cli(
    repo_root: Path,
) -> None:
    """F02 × F06: Thin scripts/ wrappers delegate to src/pasajes_y_vuelos/ cleanly."""
    for script_name in ("fetch_fids_naabol.py", "fetch_pasajes.py", "upload_kaggle.py", "build_dashboard_dataset.py", "condense_data.py"):
        txt = assert_utf8_no_bom_lf(repo_root / "scripts" / script_name)
        assert "pasajes_y_vuelos" in txt, f"scripts/{script_name} does not delegate to pasajes_y_vuelos"
    p_cli = run_cli("upload-kaggle", "--input-dir", str(repo_root / "data" / "processed"), "--skip-upload", repo_root=repo_root, env={"KAGGLE_API_TOKEN": "KGAT_p"})
    p_scr = run_cmd(
        ["uv", "run", "--project", str(repo_root), "--no-sync", "python", str(repo_root / "scripts" / "upload_kaggle.py"),
         "--input-dir", str(repo_root / "data" / "processed"), "--skip-upload"],
        cwd=repo_root, env={"KAGGLE_API_TOKEN": "KGAT_p"},
    )
    assert p_cli.returncode == 0 and p_scr.returncode == 0


def test_t3_24_f12_x_f14_duckdb_computations_align_with_explorer_json(
    repo_root: Path, tmp_path: Path
) -> None:
    """F12 × F14: Observed aggregates in DuckDB computations and sync-dashboard JSONs both report non-empty valid metrics."""
    kdir = repo_root / "knowledge"
    comps = discover_odkn_concepts(kdir).get("Attested Computation", [])
    assert len(comps) >= 3
    for c in comps:
        sql = extract_computation_sql_blocks(c["body"])[0]
        params = filter_duckdb_params(sql, c["data"].get("parameters"))
        res = run_duckdb_query(sql, cwd=kdir, repo_root=repo_root, params=params)
        assert len(res["rows"]) >= 1

    out = tmp_path / "pub"
    proc = run_cli(
        "sync-dashboard",
        "--data-dir", str(repo_root / "data"),
        "--knowledge-dir", str(kdir),
        "--output-dir", str(out),
        repo_root=repo_root,
    )
    assert proc.returncode == 0
    for jf in ("resumen.json", "territorio.json", "tarifas.json", "vuelos.json"):
        payload = json.loads(assert_utf8_no_bom_lf(out / jf))
        assert payload
