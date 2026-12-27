"""Modular ETL, ODKN v0.4 sync, and editorial explorer package for pasajes-y-vuelos."""

from __future__ import annotations

__version__ = "0.1.0"

from pasajes_y_vuelos.explorer import ExplorerSyncResult, sync_dashboard
from pasajes_y_vuelos.extract import (
    ExtractionResult,
    extract_fids,
    extract_pasajes,
    load_aeropuertos_naabol,
    load_bandas_terrestres,
    load_nodos_transporte,
    load_tarifas_aereas,
    obtener_rutas_flota,
)
from pasajes_y_vuelos.kaggle import upload_dataset
from pasajes_y_vuelos.odkn import OdknSyncResult, sync_odkn, validate_odkn_bundle
from pasajes_y_vuelos.transform import (
    ReconciliationResult,
    assign_route_corridor,
    reconcile,
    reconcile_fids_dataframe,
    reconcile_pasajes_dataframe,
)

__all__ = [
    "__version__",
    "ExtractionResult",
    "ExplorerSyncResult",
    "OdknSyncResult",
    "ReconciliationResult",
    "assign_route_corridor",
    "extract_fids",
    "extract_pasajes",
    "load_aeropuertos_naabol",
    "load_bandas_terrestres",
    "load_nodos_transporte",
    "load_tarifas_aereas",
    "obtener_rutas_flota",
    "reconcile",
    "reconcile_fids_dataframe",
    "reconcile_pasajes_dataframe",
    "sync_dashboard",
    "sync_odkn",
    "upload_dataset",
    "validate_odkn_bundle",
]
