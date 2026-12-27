"""Unit tests for the 7 CLI subcommands, legacy scripts/ wrappers, and Kaggle auth."""

from __future__ import annotations

import importlib.util
import json
import os
import stat
import subprocess
import sys
import types
from pathlib import Path

import pytest

from pasajes_y_vuelos.cli import build_parser, main as cli_main
from pasajes_y_vuelos.kaggle import (
    _load_dotenv,
    _resolve_credentials,
    _write_kaggle_json,
    publish,
    resolve_kaggle_id,
    upload_dataset,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "scripts"


def _load_script_module(script_name: str):
    path = SCRIPTS_DIR / script_name
    spec = importlib.util.spec_from_file_location(f"_test_{path.stem}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cli_registers_all_7_subcommands_and_help() -> None:
    parser = build_parser()
    subcommands = set()
    for action in parser._actions:
        if getattr(action, "choices", None):
            subcommands.update(action.choices.keys())
    assert subcommands == {
        "extract-fids",
        "extract-pasajes",
        "reconcile",
        "sync-odkn",
        "sync-dashboard",
        "upload-kaggle",
        "pipeline",
    }

    for sub in sorted(subcommands):
        proc = subprocess.run(
            [sys.executable, "-m", "pasajes_y_vuelos", sub, "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"{sub} --help failed: {proc.stderr}"


def test_cli_offline_extract_and_reconcile_flow(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    proc_dir = tmp_path / "processed"

    rc_fids = cli_main(
        ["extract-fids", "--data-dir", str(tmp_path), "--output-dir", str(raw_dir), "--fallback"]
    )
    assert rc_fids == 0
    assert (raw_dir / "vuelos_fids_raw.csv").exists()

    rc_rec = cli_main(
        [
            "reconcile",
            "--raw-dir",
            str(raw_dir),
            "--reference-dir",
            str(REPO_ROOT / "data" / "reference"),
            "--processed-dir",
            str(proc_dir),
        ]
    )
    assert rc_rec == 0
    assert (proc_dir / "reconciliation_report.json").exists()

    # M3 read-only dashboard sync writes cleanly to isolated output directory
    assert cli_main(["sync-dashboard", "--data-dir", str(tmp_path), "--output-dir", str(tmp_path / "dashboard_data")]) == 0


def test_scripts_wrappers_preserve_legacy_exports_and_cli_help() -> None:
    fp = _load_script_module("fetch_pasajes.py")
    assert len(fp.TARIFAS_REFERENCIA_VUELOS) == 44
    assert fp.TARIFAS_REFERENCIA_VUELOS[("LPB", "CBB")]["valor_billete"] == 554.0
    assert len(fp.BANDAS_TARIFARIAS_BUSES) == 30
    # Legacy dict compatibility restores (0, 0) ONLY in legacy constant
    oruro_villazon = [
        b
        for b in fp.BANDAS_TARIFARIAS_BUSES
        if b["origen"] == "ORURO" and b["destino"] == "VILLAZON"
    ][0]
    assert oruro_villazon["semicama"] == (0, 0)
    assert len(fp.obtener_rutas_flota()) == 56
    assert len(fp.COLUMNAS_ORDEN) == 20

    ff = _load_script_module("fetch_fids_naabol.py")
    assert len(ff.AEROPUERTOS) == 14
    assert ff.AEROPUERTOS[0] == "El ALTo"
    assert "Guayamerin" in ff.AEROPUERTOS
    assert "Potosi" in ff.AEROPUERTOS
    assert len(ff.COLUMNAS_ORDEN) == 19

    watched_files = [
        REPO_ROOT / "data" / "processed" / "vuelos_fids.csv",
        REPO_ROOT / "data" / "processed" / "vuelos_pasajes.csv",
        REPO_ROOT / "data" / "processed" / "reconciliation_report.json",
    ]
    before_state = {
        p: (p.stat().st_mtime_ns, p.read_bytes()) for p in watched_files if p.exists()
    }
    dash_dir = REPO_ROOT / "dashboard" / "public" / "data"
    dash_before = (
        {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in sorted(dash_dir.glob("*")) if p.is_file()}
        if dash_dir.exists()
        else {}
    )

    for script_name in (
        "fetch_pasajes.py",
        "fetch_fids_naabol.py",
        "upload_kaggle.py",
        "build_dashboard_dataset.py",
        "condense_data.py",
    ):
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / script_name), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"{script_name} --help failed: {proc.stderr}"
        assert "usage:" in proc.stdout.lower(), f"{script_name} --help missing usage output"

    for p, prev in before_state.items():
        assert (p.stat().st_mtime_ns, p.read_bytes()) == prev, (
            f"--help mutated tracked processed file {p}"
        )
    if dash_dir.exists():
        dash_after = {
            p: (p.stat().st_mtime_ns, p.read_bytes())
            for p in sorted(dash_dir.glob("*"))
            if p.is_file()
        }
        assert dash_after == dash_before, "--help mutated dashboard/public/data/"


def test_kaggle_dotenv_credentials_promotion_legacy_json_and_403(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Clear Kaggle env vars
    for key in ("KAGGLE_API_TOKEN", "KAGGLE_USERNAME", "KAGGLE_KEY"):
        monkeypatch.delenv(key, raising=False)

    # .env non-override semantics
    env_file = tmp_path / ".env"
    env_file.write_text(
        '# comment\nexport KAGGLE_USERNAME="from_dotenv"\nKAGGLE_KEY=secret123\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("KAGGLE_USERNAME", "already_set")
    _load_dotenv(tmp_path)
    assert os.environ["KAGGLE_USERNAME"] == "already_set"
    assert os.environ["KAGGLE_KEY"] == "secret123"

    # Legacy credential resolution + 0600 file write
    user, key, token = _resolve_credentials()
    assert (user, key, token) == ("already_set", "secret123", "")
    kjson = _write_kaggle_json(user, key, home_dir=tmp_path)
    assert json.loads(kjson.read_text(encoding="utf-8")) == {
        "username": "already_set",
        "key": "secret123",
    }
    assert stat.S_IMODE(kjson.stat().st_mode) == 0o600

    # KGAT_ promotion from KAGGLE_KEY -> KAGGLE_API_TOKEN
    monkeypatch.delenv("KAGGLE_API_TOKEN", raising=False)
    monkeypatch.setenv("KAGGLE_KEY", "KGAT_promoted_token_xyz")
    _, _, promoted = _resolve_credentials()
    assert promoted == "KGAT_promoted_token_xyz"
    assert os.environ["KAGGLE_API_TOKEN"] == "KGAT_promoted_token_xyz"

    # Resolve kaggle_id from repo dataset-metadata.json
    assert resolve_kaggle_id(None, REPO_ROOT) == "sociest/transporte"

    # --skip-upload dry run via CLI & Python API
    upload_dir = tmp_path / "payload"
    upload_dir.mkdir()
    (upload_dir / "sample.csv").write_text("a,b\n1,2\n", encoding="utf-8")

    res = upload_dataset(
        input_dir=upload_dir,
        repo_root=REPO_ROOT,
        skip_upload=True,
    )
    assert res.kaggle_id == "sociest/transporte"
    assert res.auth_mode == "kagglehub_token"
    assert res.uploaded is False

    rc = cli_main(
        [
            "upload-kaggle",
            "--input-dir",
            str(upload_dir),
            "--repo-root",
            str(REPO_ROOT),
            "--skip-upload",
        ]
    )
    assert rc == 0

    # 403 error mapping to PermissionError
    fake_kagglehub = types.SimpleNamespace(
        dataset_upload=lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("HTTP 403 Forbidden"))
    )
    monkeypatch.setitem(sys.modules, "kagglehub", fake_kagglehub)
    with pytest.raises(PermissionError):
        publish(upload_dir, "sociest/transporte", "test update")


def test_cli_pipeline_fallback_succeeds_without_local_reference_dir(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    assert not (data_dir / "reference").exists()

    rc = cli_main(
        [
            "pipeline",
            "--fallback",
            "--skip-kaggle",
            "--skip-odkn",
            "--data-dir",
            str(data_dir),
        ]
    )
    assert rc == 0
    report_path = data_dir / "processed" / "reconciliation_report.json"
    assert report_path.exists()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["totals"]["zero_silent_drops_verified"] is True
    assert report["parquet_parity"]["vuelos_fids"]["passed"] is True
    assert report["parquet_parity"]["vuelos_pasajes"]["passed"] is True


def test_cli_upload_kaggle_resolves_repo_metadata_outside_repo_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    upload_dir = tmp_path / "processed"
    upload_dir.mkdir()
    (upload_dir / "vuelos_fids.csv").write_text("a,b\n1,2\n", encoding="utf-8")

    # Change CWD to an isolated directory without dataset-metadata.json
    outside_cwd = tmp_path / "outside"
    outside_cwd.mkdir()
    monkeypatch.chdir(outside_cwd)
    monkeypatch.setenv("KAGGLE_API_TOKEN", "KGAT_outside_test_token")

    assert resolve_kaggle_id(None, None) == "sociest/transporte"

    rc = cli_main(
        [
            "upload-kaggle",
            "--input-dir",
            str(upload_dir),
            "--skip-upload",
        ]
    )
    assert rc == 0


@pytest.mark.parametrize("bad_days", ["0", "-1"])
@pytest.mark.parametrize("subcommand", ["extract-pasajes", "pipeline"])
def test_cli_rejects_non_positive_days_without_traceback(
    tmp_path: Path, subcommand: str, bad_days: str
) -> None:
    cmd = [
        sys.executable,
        "-m",
        "pasajes_y_vuelos",
        subcommand,
        "--days",
        bad_days,
        "--fallback",
        "--data-dir",
        str(tmp_path),
    ]
    if subcommand == "pipeline":
        cmd.extend(["--skip-kaggle", "--skip-odkn"])
    proc = subprocess.run(
        cmd,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert "Traceback" not in proc.stderr


def test_extract_pasajes_and_fetch_live_reject_non_positive_days(tmp_path: Path) -> None:
    from pasajes_y_vuelos.extract import extract_pasajes, fetch_pasajes_live

    for bad_days in (0, -1):
        with pytest.raises(ValueError, match="days debe ser >= 1"):
            extract_pasajes(data_dir=tmp_path, days=bad_days, mode="fallback")
        with pytest.raises(ValueError, match="days debe ser >= 1"):
            fetch_pasajes_live(days=bad_days)


