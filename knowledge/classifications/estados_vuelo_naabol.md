---
type: "Classification"
title: "Estados operativos de vuelo NAABOL"
description: "Clasificación canónica de los 11 estados operativos normalizados a partir de las observaciones en español e inglés del tablero FIDS de NAABOL."
status: "draft"
tags:
  - "TLP:CLEAR"
  - "clasificacion"
  - "fids"
  - "naabol"
  - "puntualidad"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
sources:
  - id: "naabol-estados"
    title: "Glosario de estados operativos publicados en el tablero FIDS de NAABOL"
    resource: "https://fids.naabol.gob.bo/"
x-odkn:
  labels:
    pref_label:
      es: "Estados operativos de vuelo NAABOL"
      en: "NAABOL Flight Operational Statuses"
  metadata:
    - standard: "datapackage/2.0"
      path: "/classifications/datapackage.yaml"
      sha256: "bb2ba2bd85181f8a263fddc34b765d0490a050a404965af5f2553fc05522c4b5"
  contracts:
    - standard: "tableschema/2.0"
      path: "/classifications/estados_vuelo_naabol.schema.json"
      sha256: "27fc742bb4573769b1a741fd679fc0509ec8cef43aa2e05d4e0aaf9a8b49e4b6"
  distributions:
    - media_type: "text/csv"
      format: "csv"
      path: "/classifications/data/estados_vuelo_naabol.csv"
      sha256: "12cda553eb64fa146122385dae066db1408a209c6cfef3fccd611c561ce0619d"
  relations:
    - predicate: "skos:related"
      path: "/datasets/vuelos_fids.md"
    - predicate: "skos:related"
      path: "/computations/puntualidad_y_estados_naabol.md"
---

# Estados operativos de vuelo NAABOL

Catálogo controlado de los 11 códigos canónicos que unifican las etiquetas bilingües de `OBSERVACION` y `OBSERVACION_INGLES` del tablero FIDS de NAABOL[^naabol-estados], distinguiendo entre estados puntuales, incidencias (`DEMORADO`, `CANCELADO`), informativos y ausencia de reporte (`SIN_ESTADO`).

El detalle de códigos y sinónimos se encuentra en `data/estados_vuelo_naabol.csv` bajo el contrato `estados_vuelo_naabol.schema.json`.
