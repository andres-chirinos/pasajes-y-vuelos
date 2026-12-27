---
type: "Variable"
title: "Estado operativo de vuelo"
description: "Estado operativo normalizado de salida o llegada aérea reportado en el tablero FIDS de NAABOL."
status: "draft"
resource: "/datasets/datapackage.yaml#vuelos_fids/estado_normalizado"
tags:
  - "TLP:CLEAR"
  - "variable"
  - "fids"
  - "puntualidad"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
x-odkn:
  labels:
    pref_label:
      es: "Estado operativo de vuelo"
      en: "Normalized Flight Operational Status"
  relations:
    - predicate: "dct:conformsTo"
      path: "/classifications/estados_vuelo_naabol.md"
    - predicate: "skos:exactMatch"
      path: "/classifications/estados_vuelo_naabol.md"
---

# Estado operativo de vuelo

Código canónico derivado de `OBSERVACION` y `OBSERVACION_INGLES` en NAABOL FIDS conforme a [estados operativos de vuelo NAABOL](../classifications/estados_vuelo_naabol.md). Al calcular tasas de puntualidad, los registros con `SIN_ESTADO` deben excluirse explícitamente del denominador.
