---
type: "Dataset"
title: "Bandas tarifarias terrestres interdepartamentales (ATT)"
description: "Bandas tarifarias máximas y mínimas vigentes para transporte interdepartamental en bus por categoría (Normal, Semicama y Cama) fijadas por ATT-DJ-RAR-TR LP 32 2025."
status: "draft"
tags:
  - "TLP:CLEAR"
  - "transporte-terrestre"
  - "regulacion"
  - "att"
  - "bolivia"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
sources:
  - id: "att-rar-32-2025"
    title: "Resolución Administrativa Regulatoria ATT-DJ-RAR-TR LP 32 2025 — Bandas tarifarias terrestres interdepartamentales"
    resource: "https://www.att.gob.bo/"
x-odkn:
  labels:
    pref_label:
      es: "Bandas tarifarias terrestres interdepartamentales (ATT)"
      en: "ATT Interdepartmental Bus Fare Bands"
    alt_label:
      es:
        - "Escala tarifaria ATT 32/2025"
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
      path: "/datasets/bandas_tarifarias_terrestres.schema.json"
      sha256: "a5626e7cc6e9b64f09ce0e3914dae4bf347d15e76179fbe95b6e27c8d4c48f5d"
  distributions:
    - media_type: "text/csv"
      format: "csv"
      path: "/datasets/data/bandas_tarifarias_terrestres.csv"
      sha256: "a23669ef24833595c8841efa703c665d25cb52c7d42b6b805c381597d71ff953"
  lineage:
    - relation: "prov:used"
      path: "/classifications/nodos_transporte.md"
    - relation: "prov:used"
      path: "/classifications/categorias_cabina.md"
  relations:
    - predicate: "dct:spatial"
      ref: "ine-dpa:departamentos"
    - predicate: "skos:related"
      path: "/rules/regla_tarifas_y_bandas_att.md"
    - predicate: "skos:related"
      path: "/datasets/vuelos_pasajes.md"
---

# Bandas tarifarias terrestres interdepartamentales (ATT)

Escala regulatoria oficial emitida por la Autoridad de Regulación y Fiscalización de Telecomunicaciones y Transportes (ATT) mediante la Resolución Administrativa Regulatoria `ATT-DJ-RAR-TR LP 32 2025`[^att-rar-32-2025], que fija pisos y techos en bolivianos (BOB) para 30 entradas correspondientes a 28 corredores bidireccionales interdepartamentales.

## Consideraciones estructurales

- **Doble trazado carretero**: los corredores `COCHABAMBA - SANTA CRUZ` y `LA PAZ - SANTA CRUZ` poseen dos filas diferenciadas por `detalle_ruta` (`nueva carretera (n)` y `carretera antigua (a)`). Al cruzar con ofertas sin indicación de carretera debe construirse un sobre regulatorio único 1:1 por par no ordenado de ciudades según la [regla de tarifas y bandas ATT](../rules/regla_tarifas_y_bandas_att.md).
- **Categorías sin banda regulada**: cuatro corredores (`ORURO-VILLAZON`, `ORURO-TARIJA`, `TARIJA-VILLAZON` y `TARIJA-SUCRE`) mantienen valores nulos (`""`) para `semicama` y `cama`; asimismo, la categoría `SUITE` no tiene banda fijada en la resolución.
- **Contrato técnico**: la definición completa de columnas y nulabilidad se encuentra en `bandas_tarifarias_terrestres.schema.json`.
