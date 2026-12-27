---
type: "Variable"
title: "Ruta cruda NAABOL"
description: "Cadena de ruta publicada por el servicio FIDS de NAABOL tras colapsar espacios múltiples, sujeta a normalización XKOS o cuarentena 1:0."
status: "draft"
resource: "/datasets/datapackage.yaml#vuelos_fids/ruta_raw"
tags:
  - "TLP:CLEAR"
  - "variable"
  - "naabol"
  - "fids"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
x-odkn:
  labels:
    pref_label:
      es: "Ruta cruda NAABOL"
      en: "NAABOL Raw Route String"
  relations:
    - predicate: "skos:closeMatch"
      path: "/classifications/departamentos_ine_dpa.md"
    - predicate: "skos:related"
      path: "/crosswalks/toponimos_transporte_a_ine_dpa.md"
    - predicate: "skos:related"
      path: "/rules/normalizacion_toponimos_naabol.md"
---

# Ruta cruda NAABOL

Valor fuente derivado de `RUTA0` en [operaciones aéreas FIDS](../datasets/vuelos_fids.md) tras colapsar espacios repetidos sin sobrescribir la denominación reportada por NAABOL.

## Advertencias metodológicas

- Contiene tanto ciudades bolivianas válidas como destinos internacionales (`PANAMA - TOCUMEN`, `SAO PAULO`), cadenas multitramo (`SANTA CRUZ - LIMA - MADRID`), valores dummy (`000`) y cadenas vacías (`""`).
- Su enlace con departamentos INE-DPA tiene fidelidad aproximada (`skos:closeMatch`) y debe realizarse mediante [la correspondencia XKOS](../crosswalks/toponimos_transporte_a_ine_dpa.md) y `LEFT JOIN`, respetando las reglas de cuarentena `1:0`.
