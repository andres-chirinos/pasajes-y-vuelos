---
type: "Dataset"
title: "Tarifas máximas de referencia aéreas (TMR + DUA)"
description: "Cuadro regulatorio oficial de Tarifas Máximas de Referencia (TMR) y Derecho de Uso de Aeropuerto (DUA) para 44 rutas aéreas nacionales dirigidas en Bolivia."
status: "draft"
tags:
  - "TLP:CLEAR"
  - "transporte-aereo"
  - "regulacion"
  - "dgac"
  - "naabol"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
sources:
  - id: "dgac-naabol-tmr"
    title: "Cuadro de Tarifas Máximas de Referencia (TMR) y Derecho de Uso de Aeropuerto (DUA) — DGAC / NAABOL"
    resource: "https://www.att.gob.bo/"
x-odkn:
  labels:
    pref_label:
      es: "Tarifas máximas de referencia aéreas (TMR + DUA)"
      en: "Bolivia Aerial Reference Maximum Fares (TMR + DUA)"
    alt_label:
      es:
        - "Escala TMR + DUA de aviación nacional"
  coverage:
    spatial_bbox: [-69.64, -22.9, -57.45, -9.67]
    temporal:
      start: "2025-01-01"
      end: null
      accrual_periodicity: "P1Y"
  metadata:
    - standard: "datapackage/2.0"
      path: "/datasets/datapackage.yaml"
      sha256: "20554b153ce79745b06b34ac037ba885f750cfa193484d5d25f5813ca28065bb"
  contracts:
    - standard: "tableschema/2.0"
      path: "/datasets/tarifas_referencia_aereas.schema.json"
      sha256: "6fde3d60f73b5dc49ececf29201c1f039be57b3b0debc87960456175d304e6ac"
  distributions:
    - media_type: "text/csv"
      format: "csv"
      path: "/datasets/data/tarifas_referencia_aereas.csv"
      sha256: "b06e9bb0e01ea0eafb01ea2a4a302b49eaedcc7036087c111bcb01488aa66d14"
  lineage:
    - relation: "prov:used"
      path: "/classifications/nodos_transporte.md"
  relations:
    - predicate: "dct:spatial"
      ref: "ine-dpa:departamentos"
    - predicate: "skos:related"
      path: "/rules/regla_tarifas_y_bandas_att.md"
    - predicate: "skos:related"
      path: "/datasets/vuelos_pasajes.md"
---

# Tarifas máximas de referencia aéreas (TMR + DUA)

Tabla normativa de referencia que consolida la Tarifa Máxima de Referencia (`tmr_bob`), el Derecho de Uso de Aeropuerto nacional (`dua_bob = 15.0 BOB`) y el valor de referencia total del billete (`valor_billete_bob = tmr_bob + dua_bob`) para 22 pares simétricos (44 tramos dirigidos) entre 13 aeropuertos bolivianos[^dgac-naabol-tmr].

## Uso analítico

- Sirve como referencia directa en el cómputo [brechas tarifarias aéreas respecto a TMR + DUA](../computations/brechas_tarifarias_aereas_tmr_dua.md).
- El cruce con ofertas observadas debe ejecutarse por códigos IATA en mayúsculas (`origen_iata`, `destino_iata`) y estratificarse por `es_escala`, conforme a la [regla de tarifas y bandas ATT](../rules/regla_tarifas_y_bandas_att.md).
- La estructura de columnas y restricciones reside en el contrato Plane 0 `tarifas_referencia_aereas.schema.json`.
