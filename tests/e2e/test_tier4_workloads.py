"""Tier 4 — Real-World Civic-Data & Operator End-to-End Workloads (W01–W12, 12 tests).

Models full end-to-end journeys for journalists, researchers, data-mesh consumers,
mobile commuters, and CI/CD operators strictly through public opaque-box interfaces.
"""

from __future__ import annotations

import csv
import io
import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from urllib.request import urlopen

import pytest

from _e2e_helpers import (
    HEURISTIC_PROXY_RE,
    INE_DPA_CODES,
    PUBLIC_ROUTES,
    assert_utf8_no_bom_lf,
    build_astro_into,
    check_csv_parquet_parity,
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
    serve_static_subpath,
    sha256_file,
    snapshot_tree_hashes,
    write_synthetic_fids_csv,
    write_synthetic_pasajes_csv,
)

pytestmark = pytest.mark.tier4


def test_t4_w01_full_historical_dirty_data_reconciliation(
    repo_root: Path, tmp_path: Path
) -> None:
    """W01: Reconcile full historical dirty Git snapshots (753a68b^ + historical FIDS) in tmp_path."""
    raw_dir = tmp_path / "hist_raw"
    out_dir = tmp_path / "hist_proc"
    raw_dir.mkdir(parents=True)

    # Extract exact 13,343-row historical TodoPasaje snapshot from git history
    git_pas = run_cmd(["git", "show", "753a68b^:vuelos_pasajes.csv"], cwd=repo_root)
    assert git_pas.returncode == 0 and len(git_pas.stdout) > 1000, (
        f"Failed to read 753a68b^:vuelos_pasajes.csv: {git_pas.stderr}"
    )
    (raw_dir / "vuelos_pasajes.csv").write_bytes(git_pas.stdout.encode("utf-8"))

    # Extract historical FIDS via fallback CLI (or git history)
    fb_fids = run_cli("extract-fids", "--fallback", "--output-dir", str(raw_dir), repo_root=repo_root)
    assert fb_fids.returncode == 0, f"extract-fids --fallback failed: {fb_fids.stderr}"
    fids_files = list(raw_dir.rglob("*fids*.csv"))
    assert fids_files
    if fids_files[0] != raw_dir / "vuelos_fids.csv":
        shutil.copy2(fids_files[0], raw_dir / "vuelos_fids.csv")

    t0 = time.monotonic()
    rec = run_cli(
        "reconcile",
        "--raw-dir", str(raw_dir),
        "--reference-dir", str(repo_root / "data" / "reference"),
        "--processed-dir", str(out_dir),
        repo_root=repo_root,
        timeout=120,
    )
    elapsed = time.monotonic() - t0
    assert rec.returncode == 0, f"Historical reconcile failed: {rec.stderr}\n{rec.stdout}"
    assert elapsed < 30.0, f"Reconciliation took too long: {elapsed:.2f}s"

    report = json.loads(assert_utf8_no_bom_lf(out_dir / "reconciliation_report.json"))
    ds = report.get("datasets", report)
    for key in ("vuelos_fids", "vuelos_pasajes"):
        inp = ds[key].get("input_rows", ds[key].get("total_rows"))
        assert inp > 0 and inp == ds[key]["mapped_rows"] + ds[key]["quarantined_rows"]

    # Check real historical invariants on vuelos_pasajes
    _, pas_rows = read_csv_strict(out_dir / "vuelos_pasajes.csv")
    assert len(pas_rows) >= 10_000
    zero_price_rows = [r for r in pas_rows if r["precio_bob"].strip() in {"0", "0.0", "0.00", ""}]
    assert len(zero_price_rows) >= 100
    assert all(parse_bool_csv(r["sin_tarifa_publicada"]) for r in zero_price_rows)

    expected_minors = {
        "LLALLAGUA": "05",
        "PUERTO QUIJARRO": "07",
        "SAN IGNACIO DE VELASCO": "07",
    }
    minor_mapped = {
        r["destino_nombre"].strip().upper(): (parse_bool_csv(r["es_cuarentena"]), r["codigo_ine_destino"])
        for r in pas_rows
        if r["destino_nombre"].strip().upper() in expected_minors
    }
    assert set(minor_mapped.keys()) == set(expected_minors.keys()), (
        f"Expected all 3 minor domestic towns in historical snapshot, found {sorted(minor_mapped.keys())}"
    )
    for town, expected_ine in expected_minors.items():
        assert minor_mapped[town] == (False, expected_ine), f"Bad mapping for {town}: {minor_mapped[town]}"

    assert check_csv_parquet_parity(
        out_dir / "vuelos_fids.csv", out_dir / "vuelos_fids.parquet",
        ["codigo_ine_origen", "codigo_ine_destino"], repo_root=repo_root,
    )["parity_ok"]
    assert check_csv_parquet_parity(
        out_dir / "vuelos_pasajes.csv", out_dir / "vuelos_pasajes.parquet",
        ["codigo_ine_origen", "codigo_ine_destino"], repo_root=repo_root,
    )["parity_ok"]
    total_size = sum(p.stat().st_size for p in out_dir.rglob("*") if p.is_file())
    assert total_size < 10 * 1024 * 1024


def test_t4_w02_reconciliation_determinism_and_idempotency(
    repo_root: Path, tmp_path: Path
) -> None:
    """W02: Running reconcile twice on identical inputs produces byte-identical CSV SHA-256 digests."""
    raw = tmp_path / "raw"
    out1 = tmp_path / "out1"
    out2 = tmp_path / "out2"
    write_synthetic_fids_csv(
        raw / "vuelos_fids.csv",
        [
            {"AEROPUERTO": "El ALTo", "RUTA0": "SANTA CRUZ"},
            {"AEROPUERTO": "Viru Viru", "RUTA0": "MIAMI"},
            {"AEROPUERTO": "Guayamerin", "RUTA0": "000"},
        ],
    )
    write_synthetic_pasajes_csv(
        raw / "vuelos_pasajes.csv",
        [
            {"tipo_transporte": "VUELO", "origen_nombre": "LA PAZ", "destino_nombre": "SANTA CRUZ", "precio_bob": "950.0"},
            {"tipo_transporte": "BUS", "origen_nombre": "ORURO", "destino_nombre": "LLALLAGUA", "categoria_cabina": "SEMI CAMA", "precio_bob": "0.0"},
        ],
    )
    for out in (out1, out2):
        proc = run_cli(
            "reconcile",
            "--raw-dir", str(raw),
            "--reference-dir", str(repo_root / "data" / "reference"),
            "--processed-dir", str(out),
            repo_root=repo_root,
        )
        assert proc.returncode == 0, f"reconcile failed: {proc.stderr}"

    assert sha256_file(out1 / "vuelos_fids.csv") == sha256_file(out2 / "vuelos_fids.csv")
    assert sha256_file(out1 / "vuelos_pasajes.csv") == sha256_file(out2 / "vuelos_pasajes.csv")
    r1 = json.loads(assert_utf8_no_bom_lf(out1 / "reconciliation_report.json"))
    r2 = json.loads(assert_utf8_no_bom_lf(out2 / "reconciliation_report.json"))
    ds1, ds2 = r1.get("datasets", r1), r2.get("datasets", r2)
    for key in ("vuelos_fids", "vuelos_pasajes"):
        assert ds1[key]["mapped_rows"] == ds2[key]["mapped_rows"]
        assert ds1[key]["quarantined_rows"] == ds2[key]["quarantined_rows"]


def test_t4_w03_offline_layer1_pipeline_dry_run(repo_root: Path, tmp_path: Path) -> None:
    """W03: Full offline L1 pipeline chain (fallback extract -> reconcile -> upload-kaggle --skip-upload) with 0 repo mutation."""
    before_data = snapshot_tree_hashes(repo_root / "data")
    raw = tmp_path / "raw"
    proc_dir = tmp_path / "processed"
    dead_proxy = {"HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9"}

    assert run_cli("extract-fids", "--fallback", "--output-dir", str(raw), repo_root=repo_root, env=dead_proxy).returncode == 0
    assert run_cli("extract-pasajes", "--fallback", "--data-dir", str(raw), repo_root=repo_root, env=dead_proxy).returncode == 0
    assert run_cli(
        "reconcile", "--raw-dir", str(raw),
        "--reference-dir", str(repo_root / "data" / "reference"),
        "--processed-dir", str(proc_dir),
        repo_root=repo_root, env=dead_proxy,
    ).returncode == 0
    assert run_cli(
        "upload-kaggle", "--input-dir", str(proc_dir), "--skip-upload",
        repo_root=repo_root, env={**dead_proxy, "KAGGLE_API_TOKEN": "KGAT_w03_offline"},
    ).returncode == 0
    assert snapshot_tree_hashes(repo_root / "data") == before_data


def test_t4_w04_portable_odkn_pack_verify_and_mcp_serve_handshake(
    repo_root: Path, odkn_cmd: list[str], tmp_path: Path
) -> None:
    """W04: Pack knowledge/ to isolated .tar.gz, verify offline, and execute odkn mcp serve JSON-RPC initialize."""
    archive = tmp_path / "portable_bundle.tar.gz"
    p_pack = run_odkn(odkn_cmd, "pack", "knowledge", "-o", str(archive), cwd=repo_root)
    assert p_pack.returncode == 0 and archive.exists(), f"odkn pack failed: {p_pack.stderr}"

    isolated_dir = tmp_path / "airgap_consumer"
    isolated_dir.mkdir()
    isolated_archive = isolated_dir / archive.name
    shutil.copy2(archive, isolated_archive)

    p_ver = run_odkn(
        odkn_cmd, "verify", "--all", "--min-trust", "discovery", "--json", str(isolated_archive),
        cwd=isolated_dir,
    )
    assert p_ver.returncode == 0, f"Offline verify failed: {p_ver.stdout}\n{p_ver.stderr}"
    v_data = json.loads(p_ver.stdout)
    plans = (
        v_data
        if isinstance(v_data, list)
        else v_data.get("concepts", v_data.get("results", [v_data]))
    )
    assert isinstance(plans, list) and len(plans) >= 10, f"Expected >= 10 verified concepts, got {plans!r}"
    assert all(p.get("ok") is True for p in plans), f"Some concepts failed discovery verify: {plans}"
    assert all((p.get("concept_report") or {}).get("trust_tier") == "unverified" for p in plans), (
        f"Expected trust_tier == 'unverified' (zero forged verified[]), got: {plans}"
    )
    assert "TLP:CLEAR" in json.dumps(v_data)

    # JSON-RPC initialize handshake over stdio with `odkn mcp serve`
    init_req = json.dumps({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "e2e-w04", "version": "1.0.0"},
        },
    }) + "\n"
    mcp_proc = subprocess.run(
        list(odkn_cmd) + ["mcp", "serve", "--bundle", str(isolated_archive), "--min-trust", "discovery"],
        cwd=str(isolated_dir),
        input=init_req,
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )
    resp_lines = [ln.strip() for ln in mcp_proc.stdout.splitlines() if ln.strip().startswith("{")]
    assert resp_lines, f"No JSON-RPC response from odkn mcp serve:\nSTDERR: {mcp_proc.stderr}\nSTDOUT: {mcp_proc.stdout}"
    init_resp = json.loads(resp_lines[0])
    odkn_caps = (
        init_resp.get("result", {})
        .get("capabilities", {})
        .get("experimental", {})
        .get("odkn", {})
    )
    assert odkn_caps.get("bundle_tlp_ceiling") == "TLP:CLEAR", f"Unexpected MCP ODKN capabilities: {init_resp}"
    assert odkn_caps.get("restricted") is False


def test_t4_w05_zero_infra_og_rag_analytical_audit_in_duckdb(repo_root: Path) -> None:
    """W05: External analyst discovers bundle via knowledge/index.md & runs all DuckDB computations."""
    kdir = repo_root / "knowledge"
    has_fm, _, root_meta, _ = parse_frontmatter(kdir / "index.md")
    assert has_fm and root_meta["x-odkn"]["base_uri"] == "https://andres-chirinos.github.io/pasajes-y-vuelos/knowledge/"
    assert "## Schema Index" in assert_utf8_no_bom_lf(kdir / "variables" / "index.md")
    dp = parse_yaml(assert_utf8_no_bom_lf(kdir / "datasets" / "datapackage.yaml"))
    assert len(dp.get("resources", [])) >= 4

    comps = discover_odkn_concepts(kdir).get("Attested Computation", [])
    assert len(comps) >= 3
    for c in comps:
        sql = extract_computation_sql_blocks(c["body"])[0]
        assert not HEURISTIC_PROXY_RE.findall(sql)
        params = filter_duckdb_params(sql, c["data"].get("parameters"))
        res = run_duckdb_query(sql, cwd=kdir, repo_root=repo_root, params=params)
        assert len(res["rows"]) >= 1, f"Empty result in analytical audit for {c['rel_path']}"


def test_t4_w06_incremental_update_and_drift_lifecycle(
    repo_root: Path, odkn_cmd: list[str], okf_validate_script: Path, tmp_path: Path
) -> None:
    """W06: Incremental dirty batch -> reconcile -> sync-odkn --profile -> all 5 strict gates pass in isolated git repo."""
    work = tmp_path / "inc_repo"
    work.mkdir()
    shutil.copytree(repo_root / "data", work / "data")
    shutil.copytree(repo_root / "knowledge", work / "knowledge")
    # Initialize temporary git repo so odkn profile records valid 40-hex git_main_sha
    assert run_cmd(["git", "init", "-q"], cwd=work).returncode == 0
    assert run_cmd(["git", "config", "user.email", "e2e@example.org"], cwd=work).returncode == 0
    assert run_cmd(["git", "config", "user.name", "E2E Test"], cwd=work).returncode == 0
    assert run_cmd(["git", "add", "."], cwd=work).returncode == 0
    assert run_cmd(["git", "commit", "-q", "-m", "initial"], cwd=work).returncode == 0

    raw_batch = tmp_path / "batch_raw"
    write_synthetic_fids_csv(
        raw_batch / "vuelos_fids.csv",
        [
            {"AEROPUERTO": "El ALTo", "RUTA0": "SANTA CRUZ"},
            {"AEROPUERTO": "Viru Viru", "RUTA0": "LIMA"},
            {"AEROPUERTO": "Guayamerin", "RUTA0": "TRINIDAD"},
        ],
    )
    write_synthetic_pasajes_csv(
        raw_batch / "vuelos_pasajes.csv",
        [
            {"tipo_transporte": "VUELO", "origen_nombre": "LA PAZ", "destino_nombre": "SANTA CRUZ", "precio_bob": "990.0"},
            {"tipo_transporte": "BUS", "origen_nombre": "LA PAZ", "destino_nombre": "SANTA CRUZ", "categoria_cabina": "SEMI CAMA", "precio_bob": "0.0"},
            {"tipo_transporte": "BUS", "origen_nombre": "LA PAZ", "destino_nombre": "COCHABAMBA", "categoria_cabina": "SEMI CAMA", "precio_bob": "75.0"},
        ],
    )

    p_rec = run_cli(
        "reconcile",
        "--raw-dir", str(raw_batch),
        "--reference-dir", str(work / "data" / "reference"),
        "--processed-dir", str(work / "data" / "processed"),
        repo_root=repo_root,
    )
    assert p_rec.returncode == 0, f"Incremental reconcile failed: {p_rec.stderr}"

    p_sync = run_cli(
        "sync-odkn",
        "--data-dir", str(work / "data"),
        "--knowledge-dir", str(work / "knowledge"),
        "--profile",
        repo_root=repo_root,
        cwd=work,
    )
    assert p_sync.returncode == 0, f"Incremental sync-odkn --profile failed: {p_sync.stderr}\n{p_sync.stdout}"

    # Verify all strict gates on updated temporary knowledge/
    g1_proc, _ = run_okf_validate(okf_validate_script, work / "knowledge", cwd=work)
    assert g1_proc.returncode == 0, f"Incremental OKF validate failed:\n{g1_proc.stdout}\n{g1_proc.stderr}"
    g2 = run_odkn(odkn_cmd, "validate", "--check-crosswalk", "--strict", "--json", str(work / "knowledge"), cwd=work)
    assert g2.returncode == 0 and json.loads(g2.stdout) == [], f"Incremental odkn validate failed: {g2.stdout}"
    g3 = run_odkn(odkn_cmd, "schema-index", "--check", str(work / "knowledge"), cwd=work)
    assert g3.returncode == 0, f"Incremental schema-index failed: {g3.stdout}"
    run_doc = json.loads(assert_utf8_no_bom_lf(work / "knowledge" / ".odkn" / "drift" / "_run.json"))
    assert int(run_doc.get("drifted_count", -1)) == 0


def test_t4_w07_datamesh_bolivia_federation_audit(repo_root: Path) -> None:
    """W07: Validate datos-bo/bundles.yaml snippet, 50 MiB/2000 files cap, zero BOM CSVs, and ine-dpa CURIE expansion."""
    readme_txt = assert_utf8_no_bom_lf(repo_root / "README.md")
    blocks = re.findall(r"```ya?ml\s*\n(.*?)```", readme_txt, flags=re.DOTALL | re.IGNORECASE)
    matching = [b for b in blocks if "pasajes-y-vuelos" in b and "subpath" in b]
    assert matching
    parsed = parse_yaml(matching[0])
    entry = parsed[0] if isinstance(parsed, list) else (parsed.get("bundles", [parsed])[0] if isinstance(parsed, dict) and "bundles" in parsed else parsed)
    assert entry["subpath"] == "knowledge" and entry["max_size_mb"] == 50

    kdir = repo_root / "knowledge"
    all_files = [p for p in kdir.rglob("*") if p.is_file()]
    assert len(all_files) < 2000
    assert sum(p.stat().st_size for p in all_files) < 50 * 1024 * 1024
    for csv_f in kdir.rglob("*.csv"):
        assert_utf8_no_bom_lf(csv_f)

    _, _, root_d, _ = parse_frontmatter(kdir / "index.md")
    prefixes = root_d["x-odkn"]["prefixes"]
    assert prefixes.get("ine-dpa") == "https://datos.bo/bundles/ine-dpa/"


def test_t4_w08_desktop_journalist_and_citizen_research_journey(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    """W08: Full desktop 1440x900 air-gapped journey across all 5 pages, Buscar, map, tables, filters & CSV."""
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const blocked = [];
    await context.route("**/*", (route) => {
      const u = route.request().url();
      if (u.startsWith("http://127.0.0.1:") || u.startsWith("data:") || u.startsWith("blob:")) return route.continue();
      blocked.push(u);
      return route.abort();
    });
    const page = await context.newPage();
    const errs = [];
    page.on("console", m => { if (m.type() === "error") errs.push(m.text()); });
    page.on("pageerror", e => errs.push(String(e)));

    const visitedTexts = [];
    // 1. Resumen + Buscar dialog via `/` shortcut
    await page.goto(targetUrl, { waitUntil: "networkidle" });
    visitedTexts.push(await page.evaluate(() => document.body.innerText));
    await page.keyboard.press("/");
    await page.waitForTimeout(100);
    if (!(await page.locator("dialog[open]").count())) {
      await page.getByRole("button", { name: /Buscar/i })
        .or(page.locator("#open-search-btn"))
        .or(page.locator("header button"))
        .first().click();
    }
    await page.locator("dialog[open] input").first().fill("Santa Cruz");
    await page.waitForTimeout(150);
    await page.keyboard.press("Escape");

    // 2. Territorio via navbar + mode toggles
    await page.locator("header nav a", { hasText: /^Territorio$/ }).click();
    await page.waitForLoadState("networkidle");
    visitedTexts.push(await page.evaluate(() => document.body.innerText));
    for (const m of ["Aéreo", "Terrestre", "Todos"]) {
      await page.getByRole("tab", { name: new RegExp("^" + m + "$", "i") })
        .or(page.getByRole("button", { name: new RegExp("^" + m + "$", "i") })).first().click();
    }

    // 3. Tarifas via navbar + tab switch + table sort
    await page.locator("header nav a", { hasText: /^Tarifas$/ }).click();
    await page.waitForLoadState("networkidle");
    visitedTexts.push(await page.evaluate(() => document.body.innerText));
    const sortBtn = page.locator("table th button").first();
    await sortBtn.click();
    const busTab = page.getByRole("tab", { name: /Terrestre/i })
      .or(page.getByRole("button", { name: /Terrestre/i }))
      .first();
    const busTabFound = (await busTab.count()) > 0;
    if (busTabFound) await busTab.click();

    // 4. Vuelos via navbar
    await page.locator("header nav a", { hasText: /^Vuelos$/ }).click();
    await page.waitForLoadState("networkidle");
    visitedTexts.push(await page.evaluate(() => document.body.innerText));

    // 5. Datos via navbar + row detail <dialog> open/close + CSV check
    await page.locator("header nav a", { hasText: /^Datos$/ }).click();
    await page.waitForLoadState("networkidle");
    visitedTexts.push(await page.evaluate(() => document.body.innerText));
    const rowTrigger = page.locator("table tbody tr button, table tbody tr").first();
    await rowTrigger.click();
    await page.waitForTimeout(150);
    const rowDialogText = await page.evaluate(() => {
      const d = document.querySelector("dialog[open]");
      return d ? d.innerText : null;
    });
    await page.keyboard.press("Escape");
    const rowDialogClosed = await page.evaluate(() => !document.querySelector("dialog[open]"));
    const csvHref = await page.locator('a[href$=".csv"], a[download]').first().getAttribute("href");
    const csvResp = await page.request.get(new URL(csvHref, page.url()).href);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1);
    await context.close();
    return { blocked, errs, visitedTexts, busTabFound, rowDialogText, rowDialogClosed, csvStatus: csvResp.status(), overflow };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["blocked"] == [] and res["errs"] == []
    assert res["busTabFound"] is True, "Expected Terrestre tab/button on /tarifas/"
    assert res["rowDialogText"] and len(res["rowDialogText"].strip()) > 10, (
        "Clicking a /datos/ row did not open a populated detail <dialog>"
    )
    assert res["rowDialogClosed"] is True, "/datos/ detail <dialog> did not close on Escape"
    assert find_forbidden_jargon(res["rowDialogText"]) == [], (
        f"Forbidden jargon inside /datos/ detail <dialog>: {res['rowDialogText']!r}"
    )
    assert res["csvStatus"] == 200 and res["overflow"] is False
    for idx, txt in enumerate(res["visitedTexts"]):
        assert find_forbidden_jargon(txt) == [], f"Jargon found on journey step {idx + 1}"


def test_t4_w09_mobile_commuter_touch_journey_390x844(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    """W09: Mobile commuter touch journey across all 5 pages at 390x844 with zero overflow and working modal."""
    _, base_url = served_subpath_url
    probe = f"""
    const context = await browser.newContext({{ viewport: {{ width: 390, height: 844 }}, hasTouch: true, isMobile: true }});
    const page = await context.newPage();
    const errs = [];
    page.on("pageerror", e => errs.push(String(e)));
    const overflows = [];
    for (const r of {json.dumps(PUBLIC_ROUTES)}) {{
      const resp = await page.goto(targetUrl + r.replace(/^\\//, ""), {{ waitUntil: "networkidle" }});
      const ov = await page.evaluate(() => ({{
        sw: document.documentElement.scrollWidth,
        cw: document.documentElement.clientWidth,
      }}));
      if (resp.status() !== 200 || ov.sw > ov.cw + 1) overflows.push({{ route: r, status: resp.status(), ...ov }});
    }}
    await page.goto(targetUrl, {{ waitUntil: "networkidle" }});
    await page.getByRole("button", {{ name: /Buscar/i }})
      .or(page.locator("#open-search-btn"))
      .or(page.locator("header button"))
      .first().tap();
    const dialogOpened = await page.evaluate(() => Boolean(document.querySelector("dialog[open]")));
    const rootLocked = await page.evaluate(() => getComputedStyle(document.body).overflow === "hidden");
    await page.keyboard.press("Escape");
    await context.close();
    return {{ errs, overflows, dialogOpened, rootLocked }};
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["errs"] == [] and res["overflows"] == []
    assert res["dialogOpened"] is True and res["rootLocked"] is False


def test_t4_w10_ci_deploy_pages_end_to_end_local_simulation(
    repo_root: Path, tmp_path: Path
) -> None:
    """W10: Simulate deploy-pages.yml assembly end-to-end proving source immutability and dual UI+ODKN serving."""
    data_before = snapshot_tree_hashes(repo_root / "data")
    know_before = snapshot_tree_hashes(repo_root / "knowledge")

    pub_data = repo_root / "dashboard" / "public" / "data"
    p_sync = run_cli(
        "sync-dashboard",
        "--data-dir", str(repo_root / "data"),
        "--knowledge-dir", str(repo_root / "knowledge"),
        "--output-dir", str(pub_data),
        repo_root=repo_root,
    )
    assert p_sync.returncode == 0, f"sync-dashboard failed: {p_sync.stderr}"

    staged_dist = tmp_path / "pages_dist"
    p_build = build_astro_into(
        repo_root / "dashboard", staged_dist,
        base_path="/pasajes-y-vuelos/",
        site_url="https://andres-chirinos.github.io",
    )
    assert p_build.returncode == 0, f"Astro build failed: {p_build.stderr}"

    shutil.copytree(repo_root / "knowledge", staged_dist / "knowledge")
    (staged_dist / ".nojekyll").touch()

    with serve_static_subpath(staged_dist, base_path="/pasajes-y-vuelos/") as (_, base_url):
        for route in PUBLIC_ROUTES:
            with urlopen(base_url + route.lstrip("/"), timeout=10) as r:
                assert r.status == 200
        with urlopen(base_url + "knowledge/index.md", timeout=10) as rk:
            assert rk.status == 200
        with urlopen(base_url + "knowledge/datasets/datapackage.yaml", timeout=10) as rdp:
            assert rdp.status == 200

    assert snapshot_tree_hashes(repo_root / "data") == data_before
    assert snapshot_tree_hashes(repo_root / "knowledge") == know_before


def test_t4_w11_full_repository_delivery_and_git_hygiene_audit(repo_root: Path) -> None:
    """W11: Holistic delivery readiness check across branch, LF, legacy removal, workflows, README & git hygiene."""
    assert run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root).stdout.strip() == "feat/odkn-editorial-dashboard"
    assert "* text=auto eol=lf" in assert_utf8_no_bom_lf(repo_root / ".gitattributes")
    for obsolete in ("docs", "_quarto.yml", "index.qmd", "dashboard.qmd", "datapackage.json", "knowledge/README.md"):
        assert not (repo_root / obsolete).exists(), f"Obsolete path must not exist: {obsolete}"
    assert json.loads(assert_utf8_no_bom_lf(repo_root / "dataset-metadata.json"))["id"] == "sociest/transporte"
    assert parse_yaml(assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "pipeline.yml"))
    assert parse_yaml(assert_utf8_no_bom_lf(repo_root / ".github" / "workflows" / "deploy-pages.yml"))
    assert "pasajes-y-vuelos" in assert_utf8_no_bom_lf(repo_root / "README.md")
    untracked_check = run_cmd(
        ["git", "ls-files", ".agents", "PROJECT.md", "TEST_INFRA.md", "TEST_READY.md"],
        cwd=repo_root,
    )
    assert untracked_check.stdout.strip() == ""


def test_t4_w12_air_gapped_public_csv_download_and_jargon_audit(
    repo_root: Path, served_subpath_url: tuple[str, str]
) -> None:
    """W12: Under strict external abort, download every public CSV on /datos/ and verify RFC-4180 + zero jargon."""
    _, base_url = served_subpath_url
    probe = """
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const blocked = [];
    await context.route("**/*", (route) => {
      const u = route.request().url();
      if (u.startsWith("http://127.0.0.1:") || u.startsWith("data:") || u.startsWith("blob:")) return route.continue();
      blocked.push(u);
      return route.abort();
    });
    const page = await context.newPage();
    await page.goto(targetUrl + "datos/", { waitUntil: "networkidle" });
    const uiText = await page.evaluate(() => document.body.innerText);
    const urls = await page.evaluate(() =>
      Array.from(document.querySelectorAll('a[href$=".csv"], a[download]')).map(a => a.href)
    );
    const csvs = [];
    for (const u of urls) {
      const r = await page.request.get(u);
      csvs.push({ url: u, status: r.status(), body: await r.text() });
    }
    await context.close();
    return { blocked, uiText, csvs };
    """
    res = run_playwright_probe(probe, base_url, repo_root=repo_root)
    assert res["blocked"] == []
    assert find_forbidden_jargon(res["uiText"]) == []
    assert len(res["csvs"]) >= 1
    for item in res["csvs"]:
        assert item["status"] == 200
        text = item["body"]
        assert not text.startswith("\ufeff") and "\r" not in text
        rows = list(csv.reader(io.StringIO(text, newline="")))
        assert len(rows) >= 2
        headers = rows[0]
        assert all(len(r) == len(headers) for r in rows[1:])
        for h in headers:
            assert find_forbidden_jargon(h) == [], f"Technical header leaked in public CSV {item['url']}: {h!r}"
