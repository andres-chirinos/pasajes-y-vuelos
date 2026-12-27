"""ODKN v0.4 / OKF v0.3 knowledge bundle synchronization and offline validation.

Synchronizes curated CSV distributions from ``data/processed/`` and ``data/reference/``
into ``knowledge/``, refreshes observed temporal bounds and SHA-256 checksums across
Plane 0/1 metadata, contracts, and distributions, updates ``max_bytes_hint`` in Plane 2
access descriptors if needed, regenerates ``variables/index.md`` via
``odkn.contracts.sync_schema_indexes``, and refreshes ``.odkn/drift/`` via
``odkn.profiler.profile_bundle_dir``.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import yaml
from odkn.contracts import sync_schema_indexes
from odkn.domain.models import ValidationOptions, sort_findings
from odkn.profiler import profile_bundle_dir
from odkn.validator import validate_bundle_dir

from pasajes_y_vuelos.extract import _resolve_reference_dir

_FRONTMATTER_RE = re.compile(r"\A---\n(.*?)\n---\n(.*)\Z", re.DOTALL)
_DATE_PREFIX_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")
_SHA256_LINE_RE = re.compile(
    r'^(\s*(?:-\s+)?sha256:)(?:[ \t]*(?:(["\'])([^"\']*)\2|([^"\'\s#]+)))?([ \t]*(?:#.*)?)$'
)
_PATH_LINE_RE = re.compile(r'^(\s*(?:-\s+)?path:\s*)(["\']?)([^"\'\s#]+)(["\']?)(\s*(?:#.*)?)$')
_BYTE_SIZE_LINE_RE = re.compile(r"^(\s*(?:-\s+)?byte_size:\s*)(\d+)(\s*(?:#.*)?)$")
_HASH_SECTIONS = frozenset({"metadata", "contracts", "distributions", "lineage", "relations", "in_series"})


class _StrictSafeLoader(yaml.SafeLoader):
    """YAML SafeLoader that rejects duplicate mapping keys."""


def _construct_mapping_no_duplicates(
    loader: _StrictSafeLoader, node: yaml.MappingNode, deep: bool = False
) -> dict[Any, Any]:
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise ValueError(f"Duplicate YAML mapping key: {key!r}")
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_StrictSafeLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_mapping_no_duplicates,
)


def _load_yaml_frontmatter(fm_text: str, md_path: Path) -> Any:
    """Parse YAML frontmatter, converting syntax or duplicate-key errors to ValueError."""
    try:
        return yaml.load(fm_text, Loader=_StrictSafeLoader)
    except (yaml.YAMLError, ValueError, TypeError) as exc:
        raise ValueError(f"Invalid YAML frontmatter in {md_path}: {exc}") from exc

# Deterministic mapping from (source_group, source_filename) -> bundle-relative target path
_SYNC_CSV_MAP: tuple[tuple[str, str, str], ...] = (
    ("processed", "vuelos_fids.csv", "datasets/data/vuelos_fids.csv"),
    ("processed", "vuelos_pasajes.csv", "datasets/data/vuelos_pasajes.csv"),
    ("reference", "tarifas_referencia_aereas.csv", "datasets/data/tarifas_referencia_aereas.csv"),
    ("reference", "bandas_tarifarias_terrestres.csv", "datasets/data/bandas_tarifarias_terrestres.csv"),
    ("reference", "nodos_transporte.csv", "classifications/data/nodos_transporte.csv"),
)


@dataclass(frozen=True)
class OdknSyncResult:
    """Result returned by :func:`sync_odkn`."""

    knowledge_dir: Path
    updated_files: list[Path] = field(default_factory=list)
    hashes: dict[str, str] = field(default_factory=dict)
    profiled: bool = False
    schema_index_updated: bool = False
    warnings: list[str] = field(default_factory=list)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _normalize_csv_bytes(raw: bytes) -> bytes:
    """Ensure UTF-8 without BOM, LF line endings, and a single trailing LF."""
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    text = raw.decode("utf-8")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if text and not text.endswith("\n"):
        text += "\n"
    return text.encode("utf-8")


def _write_if_changed(path: Path, data: bytes) -> bool:
    """Write ``data`` to ``path`` only when missing or content differs."""
    if path.exists() and path.read_bytes() == data:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return True


def _extract_observed_date_bounds(csv_path: Path, columns: tuple[str, ...]) -> tuple[str, str] | None:
    """Return ``(min_yyyy_mm_dd, max_yyyy_mm_dd)`` observed in the first non-empty column."""
    if not csv_path.exists():
        return None
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            return None
        present_cols = [col for col in columns if col in reader.fieldnames]
        if not present_cols:
            return None
        dates_by_col: dict[str, list[str]] = {col: [] for col in present_cols}
        for row in reader:
            for col in present_cols:
                val = (row.get(col) or "").strip()
                match = _DATE_PREFIX_RE.match(val)
                if match:
                    candidate = match.group(1)
                    try:
                        date.fromisoformat(candidate)
                    except ValueError:
                        continue
                    dates_by_col[col].append(candidate)
    for col in present_cols:
        if dates_by_col[col]:
            return min(dates_by_col[col]), max(dates_by_col[col])
    return None


def _iter_xodkn_entries(xodkn: dict[str, Any], section: str) -> list[dict[str, Any]]:
    raw = xodkn.get(section)
    if isinstance(raw, dict):
        return [raw]
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, dict)]
    return []


def _update_temporal_in_yaml_text(fm_text: str, start_date: str, end_date: str) -> str:
    """Surgically update ``coverage.temporal.{start,end}`` in YAML frontmatter text."""
    lines = fm_text.split("\n")
    in_temporal = False
    temporal_indent = -1
    out: list[str] = []
    for line in lines:
        stripped = line.lstrip(" ")
        indent = len(line) - len(stripped)
        if stripped.startswith("temporal:"):
            in_temporal = True
            temporal_indent = indent
            out.append(line)
            continue
        if in_temporal:
            if stripped and not stripped.startswith("#") and indent <= temporal_indent:
                in_temporal = False
            elif stripped.startswith("start:"):
                out.append(f'{" " * indent}start: "{start_date}"')
                continue
            elif stripped.startswith("end:"):
                out.append(f'{" " * indent}end: "{end_date}"')
                continue
        out.append(line)
    return "\n".join(out)


def _update_frontmatter_hashes(
    md_path: Path,
    knowledge_dir: Path,
    *,
    temporal_override: tuple[str, str] | None = None,
) -> tuple[bool, dict[str, str]]:
    """Verify and refresh SHA-256 digests (and optional byte_size/temporal) in concept YAML."""
    raw_text = md_path.read_text(encoding="utf-8")
    match = _FRONTMATTER_RE.match(raw_text)
    if not match:
        return False, {}

    fm_text, body_text = match.group(1), match.group(2)
    doc = _load_yaml_frontmatter(fm_text, md_path)
    if not isinstance(doc, dict):
        return False, {}

    xodkn = doc.get("x-odkn")
    if not isinstance(xodkn, dict):
        return False, {}

    # Compute ground-truth digests and sizes for all local paths declared in x-odkn
    expected_hashes: dict[str, str] = {}
    expected_sizes: dict[str, int] = {}
    require_sha_paths: set[str] = set()
    for section in ("metadata", "contracts", "distributions", "lineage", "relations", "in_series"):
        for entry in _iter_xodkn_entries(xodkn, section):
            loc = entry.get("path")
            if not isinstance(loc, str) or not loc.startswith("/"):
                continue
            rel = loc.lstrip("/")
            target = knowledge_dir / rel
            if not target.exists():
                raise FileNotFoundError(
                    f"Referenced ODKN local artifact missing for {md_path.relative_to(knowledge_dir)}: {loc}"
                )
            data = target.read_bytes()
            expected_hashes[loc] = _sha256_bytes(data)
            expected_sizes[loc] = len(data)
            if section in ("metadata", "contracts", "distributions"):
                require_sha_paths.add(loc)

    new_fm = fm_text
    if temporal_override is not None:
        new_fm = _update_temporal_in_yaml_text(new_fm, temporal_override[0], temporal_override[1])

    # Surgically update sha256 (and byte_size if present) per x-odkn mapping item,
    # independent of whether sha256/byte_size appears before or after path.
    lines = new_fm.split("\n")
    out_lines: list[str] = []
    in_xodkn = False
    xodkn_indent = -1
    xodkn_child_indent: int | None = None
    active_section: str | None = None
    section_indent = -1

    item_is_list = False
    item_base_indent = -1
    item_key_indent: int | None = None
    item_path: str | None = None
    item_sha_idx: int | None = None
    item_size_idx: int | None = None
    item_last_content_idx = -1

    def _flush_item() -> None:
        nonlocal item_is_list, item_base_indent, item_key_indent
        nonlocal item_path, item_sha_idx, item_size_idx, item_last_content_idx
        if item_path is not None and item_path in expected_hashes:
            if item_size_idx is not None:
                size_match = _BYTE_SIZE_LINE_RE.match(out_lines[item_size_idx])
                if size_match:
                    out_lines[item_size_idx] = (
                        f"{size_match.group(1)}{expected_sizes[item_path]}{size_match.group(3)}"
                    )
            if item_sha_idx is not None:
                sha_match = _SHA256_LINE_RE.match(out_lines[item_sha_idx])
                if sha_match:
                    prefix = sha_match.group(1)
                    quote = sha_match.group(2) or '"'
                    suffix = sha_match.group(5)
                    out_lines[item_sha_idx] = (
                        f"{prefix} {quote}{expected_hashes[item_path]}{quote}{suffix}"
                    )
            elif item_path in require_sha_paths:
                key_indent = (
                    item_key_indent
                    if item_key_indent is not None
                    else (item_base_indent + 2 if item_base_indent >= 0 else 6)
                )
                insert_at = item_last_content_idx + 1 if item_last_content_idx >= 0 else len(out_lines)
                out_lines.insert(
                    insert_at,
                    f'{" " * key_indent}sha256: "{expected_hashes[item_path]}"',
                )
        item_is_list = False
        item_base_indent = -1
        item_key_indent = None
        item_path = None
        item_sha_idx = None
        item_size_idx = None
        item_last_content_idx = -1

    for line in lines:
        stripped = line.lstrip(" ")
        indent = len(line) - len(stripped)

        if not stripped or stripped.startswith("#"):
            out_lines.append(line)
            continue

        if in_xodkn and indent <= xodkn_indent:
            _flush_item()
            in_xodkn = False
            xodkn_child_indent = None
            active_section = None

        if not in_xodkn:
            if stripped.startswith("x-odkn:"):
                in_xodkn = True
                xodkn_indent = indent
                xodkn_child_indent = None
                active_section = None
            out_lines.append(line)
            continue

        if xodkn_child_indent is None:
            xodkn_child_indent = indent

        if active_section is not None and indent <= section_indent:
            _flush_item()
            active_section = None

        if active_section is None:
            if indent == xodkn_child_indent and ":" in stripped:
                sec_key = stripped.split(":", 1)[0].strip()
                if sec_key in _HASH_SECTIONS and stripped.startswith(f"{sec_key}:"):
                    active_section = sec_key
                    section_indent = indent
            out_lines.append(line)
            continue

        if (stripped.startswith("- ") or stripped == "-") and (
            not item_is_list or indent <= item_base_indent
        ):
            _flush_item()
            item_is_list = True
            item_base_indent = indent
            if stripped.startswith("- "):
                after_dash = stripped[1:]
                spaces = len(after_dash) - len(after_dash.lstrip(" "))
                item_key_indent = indent + 1 + spaces
            out_lines.append(line)
            idx = len(out_lines) - 1
            item_last_content_idx = idx
            path_match = _PATH_LINE_RE.match(line)
            if path_match:
                item_path = path_match.group(3)
            elif _SHA256_LINE_RE.match(line):
                item_sha_idx = idx
            elif _BYTE_SIZE_LINE_RE.match(line):
                item_size_idx = idx
            continue

        if not item_is_list and item_base_indent == -1:
            item_base_indent = section_indent
            item_key_indent = indent
        elif item_key_indent is None:
            item_key_indent = indent

        out_lines.append(line)
        idx = len(out_lines) - 1
        item_last_content_idx = idx

        if indent == item_key_indent:
            path_match = _PATH_LINE_RE.match(line)
            if path_match:
                item_path = path_match.group(3)
            elif _SHA256_LINE_RE.match(line):
                item_sha_idx = idx
            elif _BYTE_SIZE_LINE_RE.match(line):
                item_size_idx = idx

    _flush_item()
    rebuilt_fm = "\n".join(out_lines)
    rebuilt_text = f"---\n{rebuilt_fm}\n---\n{body_text}"

    # Verify rewritten YAML parses cleanly with zero duplicate keys
    verified_doc = _load_yaml_frontmatter(rebuilt_fm, md_path)
    if not isinstance(verified_doc, dict):
        raise RuntimeError(f"Failed to serialize valid YAML frontmatter for {md_path}")

    rel_hashes = {loc.lstrip("/"): digest for loc, digest in expected_hashes.items()}
    changed = _write_if_changed(md_path, rebuilt_text.encode("utf-8"))
    return changed, rel_hashes


def _refresh_access_hints(knowledge_dir: Path) -> list[Path]:
    """Ensure every tabular-descriptor ``max_bytes_hint`` covers actual local CSV byte size."""
    access_root = knowledge_dir / ".odkn" / "access"
    if not access_root.exists():
        return []
    updated: list[Path] = []
    for access_path in sorted(access_root.rglob("*.access.json")):
        doc = json.loads(access_path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            raise ValueError(
                f"Access sidecar {access_path} must be a JSON object, got {type(doc).__name__}"
            )
        resources = doc.get("resources", [])
        if not isinstance(resources, list):
            raise ValueError(
                f"Access sidecar {access_path} field 'resources' must be a list, got {type(resources).__name__}"
            )
        changed = False
        for resource in resources:
            if not isinstance(resource, dict):
                raise ValueError(
                    f"Access sidecar {access_path} contains non-object resource entry: {type(resource).__name__}"
                )
            if resource.get("access_kind") != "tabular-descriptor":
                continue
            dist_ref = resource.get("distribution_ref")
            if not isinstance(dist_ref, str) or dist_ref.startswith(("http://", "https://", "/")):
                continue
            target = knowledge_dir / dist_ref
            if not target.exists():
                continue
            actual_bytes = target.stat().st_size
            raw_hint = resource.get("max_bytes_hint")
            if raw_hint is None:
                current_hint = 0
            elif isinstance(raw_hint, bool) or not isinstance(raw_hint, int):
                raise ValueError(
                    f"Access sidecar {access_path} field 'max_bytes_hint' must be an integer, "
                    f"got {type(raw_hint).__name__}: {raw_hint!r}"
                )
            else:
                current_hint = raw_hint
            if actual_bytes > current_hint or current_hint < 1:
                bumped = max(actual_bytes * 2, 65536)
                resource["max_bytes_hint"] = bumped
                changed = True
        if changed:
            payload = (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
            if _write_if_changed(access_path, payload):
                updated.append(access_path)
    return updated


def sync_odkn(
    data_dir: Path = Path("data"),
    knowledge_dir: Path = Path("knowledge"),
    *,
    run_profile: bool = True,
    run_schema_index: bool = True,
    reference_dir: Path | None = None,
) -> OdknSyncResult:
    """Sync curated CSVs, SHA-256 digests, schema-index, and drift sidecars into ``knowledge/``."""
    data_dir = Path(data_dir)
    knowledge_dir = Path(knowledge_dir)

    if not (knowledge_dir / "index.md").exists():
        raise FileNotFoundError(
            f"ODKN bundle root manifest not found: {knowledge_dir / 'index.md'}"
        )

    processed_dir = data_dir / "processed"
    if reference_dir is not None:
        resolved_ref_dir = Path(reference_dir)
    elif (data_dir / "reference").exists():
        resolved_ref_dir = data_dir / "reference"
    else:
        resolved_ref_dir = _resolve_reference_dir(None)

    updated_files: list[Path] = []
    hashes: dict[str, str] = {}
    warnings: list[str] = []

    # 1. Sync processed & reference CSVs into knowledge/ (UTF-8 no-BOM, LF)
    for source_group, filename, target_rel in _SYNC_CSV_MAP:
        src_base = processed_dir if source_group == "processed" else resolved_ref_dir
        src_path = src_base / filename
        if not src_path.exists():
            raise FileNotFoundError(
                f"Required source CSV not found for ODKN sync: {src_path}"
            )
        normalized = _normalize_csv_bytes(src_path.read_bytes())
        dst_path = knowledge_dir / target_rel
        if _write_if_changed(dst_path, normalized):
            updated_files.append(dst_path)
        hashes[target_rel] = _sha256_bytes(normalized)

    # 2. Compute observed temporal bounds for dynamic datasets
    temporal_overrides: dict[str, tuple[str, str]] = {}
    fids_bounds = _extract_observed_date_bounds(
        knowledge_dir / "datasets" / "data" / "vuelos_fids.csv",
        ("FECHA", "FECHA_HORA_FORMAT", "fecha_consulta"),
    )
    if fids_bounds is not None:
        temporal_overrides["datasets/vuelos_fids.md"] = fids_bounds

    pasajes_bounds = _extract_observed_date_bounds(
        knowledge_dir / "datasets" / "data" / "vuelos_pasajes.csv",
        ("fecha_salida", "fecha_hora_salida", "fecha_consulta"),
    )
    if pasajes_bounds is not None:
        temporal_overrides["datasets/vuelos_pasajes.md"] = pasajes_bounds

    # 3. Refresh SHA-256 digests across all concept Markdown files
    for md_path in sorted(knowledge_dir.rglob("*.md")):
        if md_path.name in ("index.md", "log.md"):
            continue
        rel_md = md_path.relative_to(knowledge_dir).as_posix()
        if rel_md.startswith(".odkn/"):
            continue
        changed, concept_hashes = _update_frontmatter_hashes(
            md_path,
            knowledge_dir,
            temporal_override=temporal_overrides.get(rel_md),
        )
        if changed:
            updated_files.append(md_path)
        hashes.update(concept_hashes)

    # 4. Ensure Plane 2 .odkn/access max_bytes_hint accommodates current distributions
    updated_files.extend(_refresh_access_hints(knowledge_dir))

    # 5. Regenerate Contract-First schema index in variables/index.md
    schema_index_updated = False
    if run_schema_index:
        si_res = sync_schema_indexes(knowledge_dir, check=False, stdout_only=False)
        for target in si_res.get("targets", []):
            if target.get("status") in ("created", "updated"):
                schema_index_updated = True
                target_path = knowledge_dir / str(target["path"])
                if target_path not in updated_files:
                    updated_files.append(target_path)

    # 6. Refresh Plane 2 .odkn/drift/ via odkn profiler (strict CSV mode)
    profiled = False
    if run_profile:
        drift_dir = knowledge_dir / ".odkn" / "drift"
        before_bytes: dict[Path, bytes] = {}
        if drift_dir.exists():
            before_bytes = {p: p.read_bytes() for p in drift_dir.rglob("*.json")}

        prof_res = profile_bundle_dir(
            knowledge_dir,
            concept_id=None,
            now=None,
            max_rows=500000,
            max_bytes=52428800,
            strict=True,
        )
        profiled = True
        warnings.extend(str(w) for w in prof_res.get("warnings", []))

        if drift_dir.exists():
            for drift_file in sorted(drift_dir.rglob("*.json")):
                if before_bytes.get(drift_file) != drift_file.read_bytes():
                    updated_files.append(drift_file)

    return OdknSyncResult(
        knowledge_dir=knowledge_dir,
        updated_files=updated_files,
        hashes=dict(sorted(hashes.items())),
        profiled=profiled,
        schema_index_updated=schema_index_updated,
        warnings=warnings,
    )


def validate_odkn_bundle(
    knowledge_dir: Path = Path("knowledge"),
    *,
    strict: bool = True,
    check_crosswalk: bool = True,
) -> list[dict[str, Any]]:
    """Run offline ODKN validation and return structured findings."""
    knowledge_dir = Path(knowledge_dir)
    if not knowledge_dir.exists():
        raise FileNotFoundError(f"ODKN bundle directory not found: {knowledge_dir}")

    opts = ValidationOptions(check_crosswalk=check_crosswalk, min_trust="discovery")
    findings = validate_bundle_dir(knowledge_dir, opts)
    sort_findings(findings)
    structured = [f.to_dict() for f in findings]
    if not strict:
        structured = [
            item for item in structured if str(item.get("severity", "")).lower() == "error"
        ]
    return structured
