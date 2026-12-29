---
type: "Dataset"
title: "Operaciones aéreas FIDS de NAABOL"
description: "Registro reconciliado de salidas y llegadas comerciales publicadas por el Sistema de Información de Vuelos (FIDS) de NAABOL en aeropuertos de Bolivia."
status: "draft"
tags:
  - "TLP:CLEAR"
  - "transporte-aereo"
  - "fids"
  - "naabol"
  - "bolivia"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
sources:
  - id: "naabol-fids"
    title: "Sistema de Información de Vuelos (FIDS) — NAABOL"
    resource: "https://fids.naabol.gob.bo/"
x-odkn:
  labels:
    pref_label:
      es: "Operaciones aéreas FIDS de NAABOL"
      en: "NAABOL FIDS Flight Operations"
    alt_label:
      es:
        - "Tablero de vuelos NAABOL"
        - "Itinerarios aeroportuarios de Bolivia"
  coverage:
    spatial_bbox: [-69.64, -22.9, -57.45, -9.67]
    temporal:
      start: "2026-12-26"
      end: "2026-12-29"
      accrual_periodicity: "PT12H"
  metadata:
    - standard: "datapackage/2.0"
      path: "/datasets/datapackage.yaml"
      sha256: "20554b153ce79745b06b34ac037ba885f750cfa193484d5d25f5813ca28065bb"
  contracts:
    - standard: "tableschema/2.0"
      path: "/datasets/vuelos_fids.schema.json"
      sha256: "fa4d245e4892884544cbb18ffca126f0525f6727696a0bfc20dd0fc3fec214bd"
  distributions:
    - media_type: "text/csv"
      format: "csv"
      path: "/datasets/data/vuelos_fids.csv"
      sha256: "48a5997674bcc1000dedae18a6c1de2f1a59bd03cf540ba84b912bf3bd8c1902"
  lineage:
    - relation: "prov:used"
      path: "/classifications/nodos_transporte.md"
    - relation: "prov:used"
      path: "/classifications/estados_vuelo_naabol.md"
    - relation: "prov:used"
      path: "/crosswalks/toponimos_transporte_a_ine_dpa.md"
  relations:
    - predicate: "dct:spatial"
      ref: "ine-dpa:departamentos"
    - predicate: "skos:related"
      path: "/rules/normalizacion_toponimos_naabol.md"
    - predicate: "skos:related"
      path: "/rules/cuarentena_destinos_internacionales.md"
    - predicate: "skos:related"
      path: "/rules/cuarentena_registros_no_mapeados.md"
---

# Operaciones aéreas FIDS de NAABOL

Este conjunto de datos recoge los registros operativos de salidas (`S`) y llegadas (`L`) publicados por Navegación Aérea y Aeropuertos Bolivianos (NAABOL)[^naabol-fids] tras el proceso de reconciliación sin descartes silenciosos.

## Alcance y criterios de calidad

- **Preservación de origen**: conserva intactas las columnas crudas del servicio FIDS junto a los campos normalizados de aeropuerto, departamento INE-DPA (`01`–`09`), estado operativo y aerolínea.
- **Cuarentena explícita `1:0`**: las operaciones con ruta vacía (`RUTA0`), códigos dummy (`000`), destinos internacionales o cadenas multitramo nunca se eliminan; se marcan con `es_cuarentena = true` y un `motivo_cuarentena` documentado en [cuarentena de destinos internacionales](../rules/cuarentena_destinos_internacionales.md) y [cuarentena de registros no mapeados](../rules/cuarentena_registros_no_mapeados.md).
- **Normalización territorial**: los topónimos y variantes ortográficas de NAABOL se enlazan con la clasificación [departamentos INE-DPA](../classifications/departamentos_ine_dpa.md) mediante la correspondencia [topónimos de transporte a INE-DPA](../crosswalks/toponimos_transporte_a_ine_dpa.md).
- **Contrato técnico**: la definición exhaustiva de columnas, tipos y restricciones reside exclusivamente en el contrato Plane 0 `vuelos_fids.schema.json` y el paquete `datapackage.yaml`.
