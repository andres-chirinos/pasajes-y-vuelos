"""Unit and contract tests for M4 split CI/CD workflows and repository documentation."""

from __future__ import annotations

import json
import re
import shlex
from pathlib import Path
from typing import Any

import pytest
import yaml

from pasajes_y_vuelos.cli import build_parser

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"
PIPELINE_YML = WORKFLOWS_DIR / "pipeline.yml"
DEPLOY_PAGES_YML = WORKFLOWS_DIR / "deploy-pages.yml"
README_MD = REPO_ROOT / "README.md"
KNOWLEDGE_DIR = REPO_ROOT / "knowledge"
DASHBOARD_PKG_JSON = REPO_ROOT / "dashboard" / "package.json"
DATASET_METADATA_JSON = REPO_ROOT / "dataset-metadata.json"

EXPECTED_DEPLOY_PATHS = {
    "dashboard/**",
    "data/**",
    "knowledge/**",
    "src/**",
    "pyproject.toml",
    "uv.lock",
    ".github/workflows/deploy-pages.yml",
}
PINNED_OKF_COMMIT = "a63cb2eff6d21aaf8b63097cb68f103c9e1c7167"
PINNED_OKF_VALIDATE_SHA256 = (
    "7f92df7d6a2118a5b7e5c388aa97de48f6ad31b942abc9e2fc7d344830661f49"
)


class _StrictSafeLoader(yaml.SafeLoader):
    """YAML SafeLoader that rejects duplicate mapping keys."""


def _construct_mapping_no_duplicates(
    loader: yaml.SafeLoader,
    node: yaml.nodes.MappingNode,
    deep: bool = False,
) -> dict[Any, Any]:
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise ValueError(f"Duplicate YAML key detected: {key!r}")
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_StrictSafeLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_mapping_no_duplicates,
)


def _strict_yaml_load(text: str) -> Any:
    return yaml.load(text, Loader=_StrictSafeLoader)


def _load_workflow(path: Path) -> dict[Any, Any]:
    doc = _strict_yaml_load(path.read_text(encoding="utf-8"))
    assert isinstance(doc, dict), f"{path.name} must parse to a YAML mapping"
    return doc


def _get_triggers(wf: dict[Any, Any]) -> dict[str, Any]:
    # PyYAML 1.1 parses unquoted `on:` as boolean True.
    triggers = wf["on"] if "on" in wf else wf.get(True)
    assert isinstance(triggers, dict), "Workflow `on:` triggers must be a mapping"
    return triggers


def _parse_frontmatter(md_path: Path) -> dict[str, Any]:
    text = md_path.read_text(encoding="utf-8")
    match = re.match(r"\A---\n(.*?)\n---\n", text, flags=re.DOTALL)
    assert match is not None, f"Missing YAML frontmatter in {md_path}"
    data = _strict_yaml_load(match.group(1))
    assert isinstance(data, dict)
    return data


def _extract_cli_invocations(text: str) -> list[list[str]]:
    """Extract CLI argument vectors for python -m pasajes_y_vuelos / pasajes-y-vuelos."""
    joined = re.sub(r"\\\n\s*", " ", text)
    pattern = re.compile(
        r"(?:python\s+-m\s+pasajes_y_vuelos|(?<![\w/-])pasajes-y-vuelos)\s+([^\n`]+)"
    )
    invocations: list[list[str]] = []
    for line in joined.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        for match in pattern.finditer(line):
            raw_args = match.group(1).strip()
            # Skip prose documentation snippets such as `<subcomando>` or `[flags]`
            if "<" in raw_args or ">" in raw_args or raw_args.startswith("("):
                continue
            # Trim trailing markdown/shell separators if present
            raw_args = re.split(r"\s*(?:&&|\|\||;|\|)\s*", raw_args, maxsplit=1)[0]
            # Replace shell command substitutions like $(date ...) with a safe token
            normalized = re.sub(r"\$\([^)]*\)", "2026-12-27T00:00:00Z", raw_args)
            tokens = shlex.split(normalized)
            if tokens:
                invocations.append(tokens)
    return invocations


def _extract_yaml_code_blocks(markdown_text: str) -> list[str]:
    return re.findall(r"```yaml\n(.*?)\n```", markdown_text, flags=re.DOTALL)


@pytest.mark.parametrize(
    "path",
    [PIPELINE_YML, DEPLOY_PAGES_YML, README_MD],
    ids=["pipeline.yml", "deploy-pages.yml", "README.md"],
)
def test_m4_deliverables_encoding_lf_and_trailing_newline(path: Path) -> None:
    assert path.is_file(), f"Expected deliverable missing: {path}"
    raw = path.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), f"UTF-8 BOM forbidden in {path}"
    assert b"\r" not in raw, f"CR/CRLF forbidden in {path}"
    assert raw.endswith(b"\n"), f"Trailing LF newline required in {path}"
    raw.decode("utf-8")


def test_workflow_directory_and_repo_hygiene() -> None:
    assert WORKFLOWS_DIR.is_dir()
    workflow_files = {p.name for p in WORKFLOWS_DIR.iterdir() if p.is_file()}
    assert workflow_files == {"pipeline.yml", "deploy-pages.yml"}

    # OKF v0.3 strictly forbids README.md anywhere under knowledge/
    knowledge_readmes = [
        p for p in KNOWLEDGE_DIR.rglob("*") if p.is_file() and p.name.lower() == "readme.md"
    ]
    assert knowledge_readmes == [], f"Forbidden README inside knowledge/: {knowledge_readmes}"

    # Legacy artifacts must stay deleted
    for legacy in (
        REPO_ROOT / "docs",
        REPO_ROOT / "_quarto.yml",
        REPO_ROOT / "index.qmd",
        REPO_ROOT / "dashboard.qmd",
        REPO_ROOT / "datapackage.json",
        REPO_ROOT / "scripts" / "requirements.txt",
    ):
        assert not legacy.exists(), f"Legacy artifact should not exist: {legacy}"


def test_pipeline_workflow_contracts_and_step_ordering() -> None:
    raw_text = PIPELINE_YML.read_text(encoding="utf-8")
    wf = _load_workflow(PIPELINE_YML)
    triggers = _get_triggers(wf)

    assert "schedule" in triggers
    assert "workflow_dispatch" in triggers
    assert "push" not in triggers
    assert "pull_request" not in triggers

    crons = [item.get("cron") for item in triggers["schedule"] if isinstance(item, dict)]
    assert "0 */12 * * *" in crons

    assert wf.get("permissions") == {"contents": "write"}

    concurrency = wf.get("concurrency")
    assert isinstance(concurrency, dict)
    assert concurrency.get("group") and concurrency.get("group") != "pages"
    assert concurrency.get("cancel-in-progress") is False

    jobs = wf.get("jobs")
    assert isinstance(jobs, dict) and "etl" in jobs
    etl = jobs["etl"]
    assert etl.get("runs-on") == "ubuntu-latest"
    assert isinstance(etl.get("timeout-minutes"), int) and etl["timeout-minutes"] > 0

    steps = etl.get("steps")
    assert isinstance(steps, list) and len(steps) >= 8

    # Verify checkout, uv setup, and frozen non-dev sync
    uses_list = [s.get("uses", "") for s in steps]
    assert "actions/checkout@v4" in uses_list
    uv_steps = [s for s in steps if s.get("uses") == "astral-sh/setup-uv@v5"]
    assert len(uv_steps) == 1
    assert uv_steps[0].get("with", {}).get("enable-cache") is True

    # Locate key lifecycle stages and enforce strict ordering
    def _step_index(predicate) -> int:
        for idx, step in enumerate(steps):
            if predicate(step):
                return idx
        raise AssertionError("Required step not found in pipeline.yml")

    idx_sync = _step_index(lambda s: "uv sync --frozen --no-dev" in s.get("run", ""))
    idx_etl = _step_index(
        lambda s: "python -m pasajes_y_vuelos pipeline --merge-existing --skip-kaggle"
        in s.get("run", "")
    )
    idx_odkn_gates = _step_index(
        lambda s: "odkn validate knowledge --check-crosswalk --strict --json" in s.get("run", "")
    )
    idx_okf_gate = _step_index(
        lambda s: "validate.py" in s.get("run", "") and "--strict knowledge" in s.get("run", "")
    )
    idx_kaggle_auth = _step_index(lambda s: s.get("id") == "kaggle_auth")
    idx_kaggle_upload = _step_index(lambda s: "upload-kaggle" in s.get("run", ""))
    idx_commit = _step_index(lambda s: "git commit" in s.get("run", ""))

    assert idx_sync < idx_etl < idx_odkn_gates < idx_kaggle_upload
    assert idx_etl < idx_okf_gate < idx_kaggle_upload
    assert idx_odkn_gates < idx_commit
    assert idx_okf_gate < idx_commit
    assert idx_kaggle_auth < idx_kaggle_upload

    # Verify all ODKN gates and temp-dir hygiene
    odkn_run = steps[idx_odkn_gates]["run"]
    assert 'test "$OUT_VALIDATE" = "[]"' in odkn_run
    assert "odkn check-crosswalk knowledge --strict --json" in odkn_run
    assert 'test "$OUT_CROSSWALK" = "[]"' in odkn_run
    assert "odkn schema-index knowledge --check" in odkn_run
    assert 'odkn pack knowledge -o "$RUNNER_TEMP/pasajes-y-vuelos-knowledge.tar.gz"' in odkn_run
    assert (
        'odkn verify "$RUNNER_TEMP/pasajes-y-vuelos-knowledge.tar.gz" --all --min-trust discovery --json'
        in odkn_run
    )

    okf_run = steps[idx_okf_gate]["run"]
    assert PINNED_OKF_COMMIT in okf_run
    assert PINNED_OKF_VALIDATE_SHA256 in okf_run
    assert "$RUNNER_TEMP/validate.py" in okf_run
    assert "sha256sum -c -" in okf_run

    # Verify safe conditional Kaggle gating (no secrets.* in if:, no same-step env.* in if:)
    wf_env = set((wf.get("env") or {}).keys())
    job_env = set((etl.get("env") or {}).keys())
    for step in steps:
        if_expr = str(step.get("if", ""))
        assert "secrets." not in if_expr, f"Forbidden secrets.* in step if: {if_expr}"
        step_only_env = set((step.get("env") or {}).keys()) - wf_env - job_env
        for var in step_only_env:
            assert f"env.{var}" not in if_expr, (
                f"Step if: cannot reference same-step env.{var}: {if_expr}"
            )
    assert "secrets." not in str(etl.get("if", ""))

    auth_step = steps[idx_kaggle_auth]
    auth_env = auth_step.get("env", {})
    assert auth_env.get("KAGGLE_API_TOKEN") == "${{ secrets.KAGGLE_API_TOKEN }}"
    assert auth_env.get("KAGGLE_USERNAME") == "${{ secrets.KAGGLE_USERNAME }}"
    assert auth_env.get("KAGGLE_KEY") == "${{ secrets.KAGGLE_KEY }}"
    assert "GITHUB_OUTPUT" in auth_step.get("run", "")
    assert "enabled=true" in auth_step.get("run", "")
    assert "enabled=false" in auth_step.get("run", "")

    upload_step = steps[idx_kaggle_upload]
    assert upload_step.get("if") == "steps.kaggle_auth.outputs.enabled == 'true'"
    upload_env = upload_step.get("env", {})
    assert upload_env.get("KAGGLE_API_TOKEN") == "${{ secrets.KAGGLE_API_TOKEN }}"
    assert "--input-dir data/processed" in upload_step["run"]
    assert "--kaggle-id sociest/transporte" in upload_step["run"]

    # Verify conditional main-branch commit & push
    commit_step = steps[idx_commit]
    assert commit_step.get("if") == "github.ref == 'refs/heads/main'"
    commit_run = commit_step["run"]
    assert "github-actions[bot]" in commit_run
    assert "git add data/processed knowledge" in commit_run
    assert "git add -A" not in commit_run
    assert "git add ." not in commit_run
    assert (
        "git diff --cached --quiet" in commit_run
        or "git diff --quiet --cached" in commit_run
    )
    assert "git push" in commit_run

    # Zero legacy references
    lowered = raw_text.lower()
    for forbidden in (
        "quarto",
        "gh-pages",
        "docs/",
        "scripts/requirements.txt",
        "pip install",
        "condense_data.py",
    ):
        assert forbidden not in lowered, f"Legacy reference {forbidden!r} found in pipeline.yml"


def test_deploy_pages_workflow_contracts_and_pr_gating() -> None:
    raw_text = DEPLOY_PAGES_YML.read_text(encoding="utf-8")
    wf = _load_workflow(DEPLOY_PAGES_YML)
    triggers = _get_triggers(wf)

    assert {"push", "pull_request", "workflow_dispatch"} <= set(triggers.keys())
    for event_name in ("push", "pull_request"):
        ev = triggers[event_name]
        assert isinstance(ev, dict)
        assert ev.get("branches") == ["main"]
        assert set(ev.get("paths", [])) == EXPECTED_DEPLOY_PATHS

    assert wf.get("permissions") == {
        "contents": "read",
        "pages": "write",
        "id-token": "write",
    }
    assert wf.get("concurrency") == {
        "group": "pages",
        "cancel-in-progress": False,
    }

    jobs = wf.get("jobs")
    assert isinstance(jobs, dict) and {"build", "deploy"} <= set(jobs.keys())

    build = jobs["build"]
    assert build.get("runs-on") == "ubuntu-latest"
    assert isinstance(build.get("timeout-minutes"), int) and build["timeout-minutes"] > 0
    steps = build.get("steps")
    assert isinstance(steps, list)

    def _step_index(predicate) -> int:
        for idx, step in enumerate(steps):
            if predicate(step):
                return idx
        raise AssertionError("Required step not found in deploy-pages.yml")

    idx_checkout = _step_index(lambda s: s.get("uses") == "actions/checkout@v4")
    idx_cfg_pages = _step_index(lambda s: s.get("uses") == "actions/configure-pages@v5")
    idx_uv = _step_index(lambda s: s.get("uses") == "astral-sh/setup-uv@v5")
    idx_uv_sync = _step_index(lambda s: "uv sync --frozen --no-dev" in s.get("run", ""))
    idx_node = _step_index(lambda s: s.get("uses") == "actions/setup-node@v4")
    idx_sync_dash = _step_index(
        lambda s: "python -m pasajes_y_vuelos sync-dashboard" in s.get("run", "")
    )
    idx_npm_ci = _step_index(lambda s: s.get("run", "").strip() == "npm ci")
    idx_build = _step_index(lambda s: s.get("run", "").strip() == "npm run build")
    idx_pw_install = _step_index(
        lambda s: "npx playwright install --with-deps chromium" in s.get("run", "")
    )
    idx_verify = _step_index(lambda s: s.get("run", "").strip() == "npm run verify")
    idx_copub = _step_index(
        lambda s: "cp -R knowledge dashboard/dist/knowledge" in s.get("run", "")
    )
    idx_upload = _step_index(lambda s: s.get("uses") == "actions/upload-pages-artifact@v3")

    assert (
        idx_checkout
        < idx_cfg_pages
        < idx_uv
        < idx_uv_sync
        < idx_node
        < idx_sync_dash
        < idx_npm_ci
        < idx_build
        < idx_pw_install
        < idx_verify
        < idx_copub
        < idx_upload
    )

    assert steps[idx_checkout].get("with", {}).get("persist-credentials") is False

    cfg_step = steps[idx_cfg_pages]
    assert cfg_step.get("id") == "pages"
    assert cfg_step.get("if") == "github.event_name != 'pull_request'"
    assert cfg_step.get("with", {}).get("enablement") is True

    assert steps[idx_uv].get("with", {}).get("enable-cache") is True

    node_with = steps[idx_node].get("with", {})
    assert str(node_with.get("node-version")) == "22"
    assert node_with.get("cache") == "npm"
    assert node_with.get("cache-dependency-path") == "dashboard/package-lock.json"

    # sync-dashboard MUST run from repo root, NOT inside dashboard/
    assert "working-directory" not in steps[idx_sync_dash]
    assert steps[idx_npm_ci].get("working-directory") == "dashboard"
    assert steps[idx_build].get("working-directory") == "dashboard"
    assert steps[idx_pw_install].get("working-directory") == "dashboard"
    assert steps[idx_verify].get("working-directory") == "dashboard"
    assert "working-directory" not in steps[idx_copub]

    build_env = steps[idx_build].get("env", {})
    assert str(build_env.get("ASTRO_TELEMETRY_DISABLED")) == "1"
    assert "steps.pages.outputs.origin" in str(build_env.get("SITE_URL", ""))
    assert "github.repository_owner" in str(build_env.get("SITE_URL", ""))
    assert build_env.get("BASE_PATH") == "/${{ github.event.repository.name }}/"

    verify_env = steps[idx_verify].get("env", {})
    assert verify_env.get("BASE_PATH") == "/${{ github.event.repository.name }}/"

    assert "touch dashboard/dist/.nojekyll" in steps[idx_copub]["run"]

    upload_step = steps[idx_upload]
    assert upload_step.get("if") == "github.event_name != 'pull_request'"
    assert upload_step.get("with", {}).get("path") == "dashboard/dist"

    deploy = jobs["deploy"]
    assert deploy.get("if") == "github.event_name != 'pull_request'"
    assert deploy.get("needs") == "build" or deploy.get("needs") == ["build"]
    assert deploy.get("runs-on") == "ubuntu-latest"
    assert deploy.get("environment") == {
        "name": "github-pages",
        "url": "${{ steps.deployment.outputs.page_url }}",
    }
    deploy_steps = deploy.get("steps", [])
    assert len(deploy_steps) == 1
    assert deploy_steps[0].get("id") == "deployment"
    assert deploy_steps[0].get("uses") == "actions/deploy-pages@v4"

    # Zero legacy references
    lowered = raw_text.lower()
    for forbidden in ("quarto", "gh-pages", "docs/"):
        assert forbidden not in lowered, f"Legacy reference {forbidden!r} found in deploy-pages.yml"


def test_readme_sections_neutrality_and_bundles_yaml_snippet() -> None:
    text = README_MD.read_text(encoding="utf-8")
    lowered = text.lower()

    # Neutrality & zero legacy proxies / workflows
    for banned in (
        "mefp",
        "ministerio de economía",
        "pasajeros estimados",
        "consumo económico",
        "quarto",
        "gh-pages",
        "docs/",
    ):
        assert banned not in lowered, f"Forbidden term {banned!r} found in README.md"

    # Required architectural, operational, validation, and Pages configuration elements
    knowledge_fm = _parse_frontmatter(KNOWLEDGE_DIR / "index.md")
    canonical_base_uri = knowledge_fm["x-odkn"]["base_uri"]
    assert canonical_base_uri == "https://andres-chirinos.github.io/pasajes-y-vuelos/knowledge/"

    for required_fragment in (
        "src/pasajes_y_vuelos/",
        "data/reference/",
        "data/processed/",
        "knowledge/",
        "dashboard/",
        ".github/workflows/",
        "NAABOL",
        "DGAC",
        "ATT-DJ-RAR-TR LP 32 2025",
        "TodoPasaje",
        "datos-bo/ine-dpa",
        "CC-BY-4.0",
        "CC0-1.0",
        "KAGGLE_API_TOKEN",
        "KAGGLE_USERNAME",
        "KAGGLE_KEY",
        "TLP:CLEAR",
        "knowledge/variables/index.md",
        "knowledge/README.md",
        PINNED_OKF_COMMIT,
        PINNED_OKF_VALIDATE_SHA256,
        "odkn validate knowledge --check-crosswalk --strict --json",
        "odkn check-crosswalk knowledge --strict --json",
        "odkn schema-index knowledge --check",
        "odkn profile knowledge --strict --json",
        "odkn pack knowledge",
        "odkn verify",
        "CHROME_PATH",
        "pipeline.yml",
        "deploy-pages.yml",
        "https://andres-chirinos.github.io/pasajes-y-vuelos/",
        canonical_base_uri,
        "GitHub Actions",
        "build_type: workflow",
        "GITHUB_TOKEN",
    ):
        assert required_fragment in text, f"Missing required README.md fragment: {required_fragment!r}"

    # Extract and strictly parse datos-bo/bundles.yaml snippet
    yaml_blocks = _extract_yaml_code_blocks(text)
    assert yaml_blocks, "README.md must include a fenced ```yaml block for datos-bo/bundles.yaml"

    matching_entry: dict[str, Any] | None = None
    for block in yaml_blocks:
        parsed = _strict_yaml_load(block)
        entries = parsed if isinstance(parsed, list) else [parsed]
        for entry in entries:
            if isinstance(entry, dict) and entry.get("id") == "pasajes-y-vuelos":
                matching_entry = entry
                break

    assert matching_entry is not None, "Could not parse pasajes-y-vuelos bundles.yaml entry"
    assert matching_entry["repo"] == "https://github.com/andres-chirinos/pasajes-y-vuelos.git"
    assert matching_entry["subpath"] == "knowledge"
    assert matching_entry["status"] == "active"
    assert matching_entry["max_size_mb"] == 50
    assert isinstance(matching_entry["title"], str) and len(matching_entry["title"]) > 10
    assert isinstance(matching_entry["sha"], str) and len(matching_entry["sha"]) > 0

    attributions = matching_entry.get("attributions")
    assert isinstance(attributions, list) and len(attributions) >= 2
    for attr in attributions:
        assert isinstance(attr, dict)
        assert {"name", "role", "uri"} <= set(attr.keys())

    notes = str(matching_entry.get("notes", ""))
    assert "TLP:CLEAR" in notes
    assert canonical_base_uri in notes


def test_cross_file_cli_npm_and_kaggle_consistency() -> None:
    parser = build_parser()

    # Validate every CLI invocation in both workflows and README.md against real argparse parser
    seen_commands_in_readme: set[str] = set()
    for path in (PIPELINE_YML, DEPLOY_PAGES_YML, README_MD):
        invocations = _extract_cli_invocations(path.read_text(encoding="utf-8"))
        assert invocations, f"No pasajes-y-vuelos CLI invocations found in {path.name}"
        for argv in invocations:
            ns = parser.parse_args(argv)
            if path == README_MD:
                seen_commands_in_readme.add(ns.command)

    expected_all_subcommands = {
        "extract-fids",
        "extract-pasajes",
        "reconcile",
        "sync-odkn",
        "sync-dashboard",
        "upload-kaggle",
        "pipeline",
    }
    assert seen_commands_in_readme == expected_all_subcommands

    # Validate every `npm run <script>` referenced in deploy-pages.yml and README.md
    pkg = json.loads(DASHBOARD_PKG_JSON.read_text(encoding="utf-8"))
    defined_scripts = set(pkg["scripts"].keys())
    for path in (DEPLOY_PAGES_YML, README_MD):
        referenced = re.findall(r"\bnpm\s+run\s+([A-Za-z0-9:_-]+)", path.read_text(encoding="utf-8"))
        assert referenced, f"Expected npm run commands in {path.name}"
        for script_name in referenced:
            assert script_name in defined_scripts, (
                f"Unknown npm script {script_name!r} in {path.name} (defined: {sorted(defined_scripts)})"
            )

    # Validate Kaggle slug matches dataset-metadata.json
    metadata = json.loads(DATASET_METADATA_JSON.read_text(encoding="utf-8"))
    kaggle_slug = metadata["id"]
    assert kaggle_slug == "sociest/transporte"
    assert kaggle_slug in PIPELINE_YML.read_text(encoding="utf-8")
    assert kaggle_slug in README_MD.read_text(encoding="utf-8")
