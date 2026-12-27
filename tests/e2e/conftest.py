"""Pytest configuration and shared opaque-box fixtures for tests/e2e/."""

from __future__ import annotations

import base64
import sys
from pathlib import Path
from typing import Callable, Iterator

import pytest

_E2E_DIR = Path(__file__).resolve().parent
if str(_E2E_DIR) not in sys.path:
    sys.path.insert(0, str(_E2E_DIR))

from _e2e_helpers import (  # noqa: E402
    REPO_ROOT,
    build_astro_into,
    resolve_odkn_cmd,
    run_cli,
    run_cmd,
    serve_static_subpath,
)


def pytest_configure(config: pytest.Config) -> None:
    """Register E2E tier markers programmatically to avoid unknown-marker warnings."""
    config.addinivalue_line(
        "markers",
        "tier1: Tier 1 isolated happy-path feature coverage tests (F01-F22)",
    )
    config.addinivalue_line(
        "markers",
        "tier2: Tier 2 boundary, negative, and fault-injection tests (F01-F22)",
    )
    config.addinivalue_line(
        "markers",
        "tier3: Tier 3 cross-feature pairwise integration tests (L1-L4)",
    )
    config.addinivalue_line(
        "markers",
        "tier4: Tier 4 end-to-end real-world civic-data and operator workloads",
    )


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture(scope="session")
def odkn_cmd(repo_root: Path) -> list[str]:
    """Resolve odkn CLI (`uv run --no-sync odkn` if in .venv, else pinned uvx)."""
    cmd = resolve_odkn_cmd(repo_root)
    probe = run_cmd(cmd + ["--help"], cwd=repo_root, timeout=60)
    assert probe.returncode == 0, (
        f"odkn CLI unavailable via {cmd}: {probe.stderr}\n{probe.stdout}"
    )
    return cmd


@pytest.fixture(scope="session")
def okf_validate_script(tmp_path_factory: pytest.TempPathFactory, repo_root: Path) -> Path:
    """Fetch upstream OKF v0.3 validate.py once into temporary session scratch dir."""
    tools_dir = tmp_path_factory.mktemp("okf_tools")
    target = tools_dir / "validate.py"
    proc = run_cmd(
        [
            "gh", "api",
            "repos/andres-chirinos/odkn/contents/skills/okf-generate/scripts/validate.py",
            "--jq", ".content",
        ],
        cwd=repo_root,
        timeout=60,
    )
    assert proc.returncode == 0 and proc.stdout.strip(), (
        f"Failed to fetch upstream OKF validate.py via gh api: {proc.stderr}"
    )
    raw_bytes = base64.b64decode(proc.stdout.strip())
    assert b"okf_version" in raw_bytes or b"def main" in raw_bytes, (
        "Fetched validate.py does not appear to be a valid OKF validator script"
    )
    target.write_bytes(raw_bytes)
    return target


@pytest.fixture(scope="session")
def serve_dist() -> Callable[..., object]:
    """Factory returning the serve_static_subpath context manager."""
    return serve_static_subpath


@pytest.fixture(scope="session")
def synced_dashboard_data(repo_root: Path) -> Path:
    """Sync fresh read-only data into gitignored dashboard/public/data once per session."""
    dashboard_dir = repo_root / "dashboard"
    assert dashboard_dir.exists(), f"Missing dashboard/ directory at {dashboard_dir}"

    public_data_dir = dashboard_dir / "public" / "data"
    sync_proc = run_cli(
        "sync-dashboard",
        "--data-dir", str(repo_root / "data"),
        "--knowledge-dir", str(repo_root / "knowledge"),
        "--output-dir", str(public_data_dir),
        repo_root=repo_root,
        timeout=120,
    )
    assert sync_proc.returncode == 0, (
        f"sync-dashboard failed during fixture setup:\n{sync_proc.stderr}\n{sync_proc.stdout}"
    )
    assert (public_data_dir / "resumen.json").exists(), (
        f"sync-dashboard did not emit resumen.json in {public_data_dir}"
    )
    return public_data_dir


@pytest.fixture(scope="session")
def built_dashboard_subpath(
    tmp_path_factory: pytest.TempPathFactory,
    repo_root: Path,
    synced_dashboard_data: Path,
) -> Path:
    """Build Astro under BASE_PATH=/pasajes-y-vuelos/ into an isolated tmp dir."""
    assert synced_dashboard_data.exists()
    dashboard_dir = repo_root / "dashboard"
    out_dir = tmp_path_factory.mktemp("dist_subpath")
    build_proc = build_astro_into(
        dashboard_dir,
        out_dir,
        base_path="/pasajes-y-vuelos/",
        site_url="https://andres-chirinos.github.io",
        timeout=180,
    )
    assert build_proc.returncode == 0, (
        f"Astro subpath build failed:\n{build_proc.stderr}\n{build_proc.stdout}"
    )
    assert (out_dir / "index.html").exists(), f"Astro build did not emit index.html in {out_dir}"
    return out_dir


@pytest.fixture(scope="session")
def served_subpath_url(built_dashboard_subpath: Path) -> Iterator[tuple[str, str]]:
    """Serve the subpath-built Astro site on an ephemeral 127.0.0.1:0 port under /pasajes-y-vuelos/."""
    with serve_static_subpath(built_dashboard_subpath, base_path="/pasajes-y-vuelos/") as urls:
        yield urls
