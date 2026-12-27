"""Unified command-line interface for pasajes-y-vuelos."""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

from pasajes_y_vuelos.explorer import sync_dashboard
from pasajes_y_vuelos.extract import (
    ExtractMode,
    _resolve_reference_dir,
    extract_fids,
    extract_pasajes,
)
from pasajes_y_vuelos.kaggle import upload_dataset
from pasajes_y_vuelos.odkn import sync_odkn
from pasajes_y_vuelos.transform import reconcile


def _positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"Se esperaba un entero positivo, se recibió: {value!r}"
        ) from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError(
            f"El valor debe ser un entero >= 1, se recibió: {parsed}"
        )
    return parsed


def _resolve_extract_mode(args: argparse.Namespace) -> ExtractMode:
    if getattr(args, "live", False):
        return "live"
    if getattr(args, "fallback", False):
        return "fallback"
    return "auto"


def _add_extract_mode_group(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--live",
        action="store_true",
        help="Solo extracción en vivo (falla si el host externo no responde o devuelve 0 filas).",
    )
    group.add_argument(
        "--fallback",
        action="store_true",
        help="Omitir red y usar únicamente el respaldo determinista del historial Git local.",
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level CLI parser with all 7 contracted subcommands."""
    parser = argparse.ArgumentParser(
        prog="pasajes-y-vuelos",
        description=(
            "Pipeline modular de extracción, reconciliación, paquete ODKN v0.4 "
            "y sincronización del explorador editorial de movilidad en Bolivia."
        ),
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Habilitar registro detallado (DEBUG).",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # 1. extract-fids
    p_fids = subparsers.add_parser(
        "extract-fids",
        help="Extrae itinerarios FIDS de NAABOL (o respaldo offline desde historial Git).",
    )
    p_fids.add_argument("--data-dir", type=Path, default=Path("data"))
    p_fids.add_argument("--output-dir", type=Path, default=None)
    _add_extract_mode_group(p_fids)

    # 2. extract-pasajes
    p_pasajes = subparsers.add_parser(
        "extract-pasajes",
        help="Extrae pasajes aéreos y terrestres de TodoPasaje (o respaldo offline Git).",
    )
    p_pasajes.add_argument("--data-dir", type=Path, default=Path("data"))
    p_pasajes.add_argument("--output-dir", type=Path, default=None)
    p_pasajes.add_argument("--days", type=_positive_int, default=3)
    _add_extract_mode_group(p_pasajes)

    # 3. reconcile
    p_rec = subparsers.add_parser(
        "reconcile",
        help="Normaliza, etiqueta cuarentena 1:0 y genera CSV + Parquet + reconciliation_report.json.",
    )
    p_rec.add_argument("--raw-dir", type=Path, default=Path("data/raw"))
    p_rec.add_argument("--reference-dir", type=Path, default=None)
    p_rec.add_argument("--processed-dir", type=Path, default=Path("data/processed"))
    p_rec.add_argument(
        "--merge-existing",
        action="store_true",
        help="Combina registros existentes en processed-dir antes de deduplicar.",
    )

    # 4. sync-odkn
    p_odkn = subparsers.add_parser(
        "sync-odkn",
        help="Sincroniza distribuciones, SHA-256, schema-index y drift en knowledge/.",
    )
    p_odkn.add_argument("--data-dir", type=Path, default=Path("data"))
    p_odkn.add_argument("--knowledge-dir", type=Path, default=Path("knowledge"))
    p_odkn.add_argument(
        "--profile",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Ejecutar odkn profile para regenerar sidecars .odkn/drift/.",
    )

    # 5. sync-dashboard
    p_dash = subparsers.add_parser(
        "sync-dashboard",
        help="Sincronización estrictamente read-only hacia dashboard/public/data/.",
    )
    p_dash.add_argument("--data-dir", type=Path, default=Path("data"))
    p_dash.add_argument("--knowledge-dir", type=Path, default=Path("knowledge"))
    p_dash.add_argument("--output-dir", type=Path, default=Path("dashboard/public/data"))

    # 6. upload-kaggle
    p_kag = subparsers.add_parser(
        "upload-kaggle",
        help="Publica el directorio curado como nueva versión en Kaggle (sociest/transporte).",
    )
    p_kag.add_argument("--input-dir", type=Path, default=Path("data/processed"))
    p_kag.add_argument("--kaggle-id", type=str, default=None)
    p_kag.add_argument(
        "--version-message",
        type=str,
        default="Actualización automática",
    )
    p_kag.add_argument("--repo-root", type=Path, default=None)
    p_kag.add_argument("--skip-upload", action="store_true")

    # 7. pipeline
    p_pipe = subparsers.add_parser(
        "pipeline",
        help="Ejecuta el pipeline completo: extract -> reconcile -> sync-odkn -> upload-kaggle.",
    )
    p_pipe.add_argument("--data-dir", type=Path, default=Path("data"))
    p_pipe.add_argument("--reference-dir", type=Path, default=None)
    p_pipe.add_argument("--knowledge-dir", type=Path, default=Path("knowledge"))
    p_pipe.add_argument("--days", type=_positive_int, default=3)
    _add_extract_mode_group(p_pipe)
    p_pipe.add_argument("--merge-existing", action="store_true")
    p_pipe.add_argument("--skip-odkn", action="store_true")
    p_pipe.add_argument("--skip-kaggle", action="store_true")
    p_pipe.add_argument("--kaggle-id", type=str, default=None)
    p_pipe.add_argument(
        "--version-message",
        type=str,
        default="Actualización automática",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint returning process exit code."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    try:
        if args.command == "extract-fids":
            res = extract_fids(
                data_dir=args.data_dir,
                output_dir=args.output_dir,
                mode=_resolve_extract_mode(args),
            )
            print(
                f"FIDS extraído ({res.source_mode}): {res.row_count} filas -> {res.output_path}"
            )
            return 0

        if args.command == "extract-pasajes":
            res = extract_pasajes(
                data_dir=args.data_dir,
                output_dir=args.output_dir,
                days=args.days,
                mode=_resolve_extract_mode(args),
            )
            print(
                f"Pasajes extraídos ({res.source_mode}): {res.row_count} filas -> {res.output_path}"
            )
            return 0

        if args.command == "reconcile":
            res = reconcile(
                raw_dir=args.raw_dir,
                reference_dir=args.reference_dir,
                processed_dir=args.processed_dir,
                merge_existing=args.merge_existing,
            )
            totals = res.report["totals"]
            print(
                f"Reconciliación completada: {totals['input_rows']} filas "
                f"({totals['mapped_rows']} mapeadas, {totals['quarantined_rows']} cuarentena) "
                f"-> {res.report_path}"
            )
            return 0

        if args.command == "sync-odkn":
            res = sync_odkn(
                data_dir=args.data_dir,
                knowledge_dir=args.knowledge_dir,
                run_profile=args.profile,
            )
            print(f"ODKN sincronizado en {res.knowledge_dir} ({len(res.updated_files)} archivos)")
            return 0

        if args.command == "sync-dashboard":
            res = sync_dashboard(
                data_dir=args.data_dir,
                knowledge_dir=args.knowledge_dir,
                output_dir=args.output_dir,
            )
            print(
                f"Dashboard sincronizado en {res.output_dir} "
                f"({len(res.generated_json)} JSON, {len(res.generated_csv)} CSV)"
            )
            return 0

        if args.command == "upload-kaggle":
            res = upload_dataset(
                input_dir=args.input_dir,
                kaggle_id=args.kaggle_id,
                version_message=args.version_message,
                repo_root=args.repo_root,
                skip_upload=args.skip_upload,
            )
            status = "publicado" if res.uploaded else "validado (--skip-upload)"
            print(f"Kaggle {status}: {res.kaggle_id} ({res.auth_mode})")
            return 0

        if args.command == "pipeline":
            mode = _resolve_extract_mode(args)
            data_dir: Path = args.data_dir
            if args.reference_dir is not None:
                reference_dir = args.reference_dir
            elif (data_dir / "reference").exists():
                reference_dir = data_dir / "reference"
            else:
                reference_dir = _resolve_reference_dir(None)
            extract_fids(data_dir=data_dir, mode=mode, reference_dir=reference_dir)
            extract_pasajes(
                data_dir=data_dir,
                days=args.days,
                mode=mode,
                reference_dir=reference_dir,
            )
            reconcile(
                raw_dir=data_dir / "raw",
                reference_dir=reference_dir,
                processed_dir=data_dir / "processed",
                merge_existing=args.merge_existing,
            )
            if not args.skip_odkn:
                sync_odkn(
                    data_dir=data_dir,
                    knowledge_dir=args.knowledge_dir,
                    reference_dir=reference_dir,
                )
            if not args.skip_kaggle:
                upload_dataset(
                    input_dir=data_dir / "processed",
                    kaggle_id=args.kaggle_id,
                    version_message=args.version_message,
                )
            return 0

    except NotImplementedError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2
    except (FileNotFoundError, EnvironmentError, PermissionError, ValueError, RuntimeError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    return 1
