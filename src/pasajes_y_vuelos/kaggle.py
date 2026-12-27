"""Kaggle dataset publisher supporting kagglehub token and legacy kaggle.json auth."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class KaggleUploadResult:
    """Structured summary of a Kaggle dataset publish or dry-run validation."""

    kaggle_id: str
    input_dir: Path
    auth_mode: str
    uploaded: bool
    version_message: str


def _load_dotenv(repo_root: Path) -> None:
    """Load variables from .env if present without overriding existing environment variables."""
    for candidate in (repo_root / ".env", Path.cwd() / ".env"):
        if not candidate.exists():
            continue
        for raw in candidate.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            if "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip("\"'")
            if key:
                os.environ.setdefault(key, value)
        break


def _resolve_credentials() -> tuple[str, str, str]:
    """Return ``(username, key, api_token)`` preferring ``KAGGLE_API_TOKEN``."""

    def _clean(value: str | None) -> str:
        return (value or "").strip().strip("\"'")

    username = _clean(os.getenv("KAGGLE_USERNAME"))
    key = _clean(os.getenv("KAGGLE_KEY"))
    api_token = _clean(os.getenv("KAGGLE_API_TOKEN"))

    # Promote KGAT_ token if placed in KAGGLE_KEY
    if not api_token and key.startswith("KGAT_"):
        api_token = key

    if api_token:
        os.environ["KAGGLE_API_TOKEN"] = api_token
        return username, key, api_token

    missing = [
        name
        for name, val in (("KAGGLE_USERNAME", username), ("KAGGLE_KEY", key))
        if not val
    ]
    if missing:
        raise EnvironmentError(
            "Faltan credenciales de Kaggle. "
            "Define KAGGLE_API_TOKEN o el par KAGGLE_USERNAME + KAGGLE_KEY. "
            f"Faltantes: {', '.join(missing)}"
        )
    return username, key, api_token


def _write_kaggle_json(username: str, key: str, *, home_dir: Path | None = None) -> Path:
    """Write ``~/.kaggle/kaggle.json`` with ``0600`` permissions for legacy authentication."""
    base_home = home_dir if home_dir is not None else Path.home()
    kaggle_dir = base_home / ".kaggle"
    kaggle_dir.mkdir(parents=True, exist_ok=True)
    kaggle_json = kaggle_dir / "kaggle.json"
    kaggle_json.write_text(json.dumps({"username": username, "key": key}), encoding="utf-8")
    kaggle_json.chmod(0o600)
    return kaggle_json


def resolve_kaggle_id(kaggle_id: str | None, repo_root: Path | None = None) -> str:
    """Resolve dataset slug from explicit flag or ``dataset-metadata.json``."""
    if kaggle_id is not None:
        cleaned = kaggle_id.strip()
        if not cleaned:
            raise ValueError(
                "El valor de --kaggle-id no puede estar vacío ni contener solo espacios."
            )
        return cleaned

    if repo_root is not None:
        candidates = (
            Path(repo_root) / "dataset-metadata.json",
            Path.cwd() / "dataset-metadata.json",
        )
    else:
        candidates = (
            Path.cwd() / "dataset-metadata.json",
            Path(__file__).resolve().parents[2] / "dataset-metadata.json",
        )

    for candidate in candidates:
        if candidate.exists():
            meta = json.loads(candidate.read_text(encoding="utf-8"))
            if not isinstance(meta, dict):
                raise ValueError(
                    f"El archivo {candidate} debe contener un objeto JSON válido con el campo 'id'."
                )
            raw_id = meta.get("id")
            if isinstance(raw_id, str) and raw_id.strip():
                cleaned_id = raw_id.strip()
                print(f"kaggle-id leído de {candidate}: {cleaned_id}")
                return cleaned_id
            raise ValueError(
                f"El archivo {candidate} no contiene un campo 'id' válido y no vacío."
            )

    raise ValueError(
        "No se pudo determinar el kaggle-id. "
        "Usa --kaggle-id o crea un dataset-metadata.json con el campo 'id'."
    )


def publish(input_dir: Path, kaggle_id: str, version_message: str) -> None:
    """Stage ``input_dir`` into a temporary directory and upload via ``kagglehub``."""
    try:
        import kagglehub
    except ImportError as exc:
        raise RuntimeError(
            "Paquete 'kagglehub' no encontrado. "
            "Instálalo con: uv add kagglehub"
        ) from exc

    print(f"Publicando dataset: {kaggle_id}")
    print(f"Directorio fuente: {input_dir}")
    print(f"Mensaje de versión: {version_message!r}")

    with tempfile.TemporaryDirectory(prefix="kaggle-upload-") as tmp:
        upload_dir = Path(tmp)
        for item in input_dir.iterdir():
            dest = upload_dir / item.name
            if item.is_dir():
                shutil.copytree(item, dest)
            else:
                shutil.copy2(item, dest)

        try:
            kagglehub.dataset_upload(kaggle_id, str(upload_dir), version_notes=version_message)
        except Exception as exc:
            msg = str(exc).lower()
            if "403" in msg or "forbidden" in msg:
                raise PermissionError(
                    f"Kaggle devolvió 403 Forbidden. "
                    f"Verifica autenticación y que el dataset '{kaggle_id}' exista y sea tuyo."
                ) from exc
            raise RuntimeError(f"Fallo en kagglehub.dataset_upload: {exc}") from exc

    print("Publicación completada.")


def upload_dataset(
    input_dir: Path = Path("data/processed"),
    *,
    kaggle_id: str | None = None,
    version_message: str = "Actualización automática",
    repo_root: Path | None = None,
    skip_upload: bool = False,
) -> KaggleUploadResult:
    """Validate credentials/inputs and optionally publish a new dataset version to Kaggle."""
    resolved_root = repo_root if repo_root is not None else Path(__file__).resolve().parents[2]
    _load_dotenv(resolved_root)

    if not input_dir.exists() or not input_dir.is_dir():
        raise FileNotFoundError(
            f"Error: el directorio de entrada no existe o no es un directorio: {input_dir}"
        )

    resolved_id = resolve_kaggle_id(kaggle_id, repo_root)
    username, key, api_token = _resolve_credentials()

    if api_token:
        auth_mode = "kagglehub_token"
        print("Autenticación: kagglehub (KAGGLE_API_TOKEN)")
    else:
        auth_mode = "legacy_kaggle_json"
        print(f"Autenticación: legacy kaggle.json (usuario: {username})")

    if skip_upload:
        print("--skip-upload activo. No se realizó ninguna subida.")
        return KaggleUploadResult(
            kaggle_id=resolved_id,
            input_dir=input_dir,
            auth_mode=auth_mode,
            uploaded=False,
            version_message=version_message,
        )

    if not api_token:
        _write_kaggle_json(username, key)

    publish(
        input_dir=input_dir,
        kaggle_id=resolved_id,
        version_message=version_message,
    )
    return KaggleUploadResult(
        kaggle_id=resolved_id,
        input_dir=input_dir,
        auth_mode=auth_mode,
        uploaded=True,
        version_message=version_message,
    )
