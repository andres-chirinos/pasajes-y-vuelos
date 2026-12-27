---
type: "Variable"
title: "Identificador de corredor"
description: "Corredor territorial mutuamente excluyente asignado a un nodo o par de nodos nacionales (TRONCAL, SUR, NORTE o FRONTERA)."
status: "draft"
resource: "/datasets/datapackage.yaml#vuelos_pasajes/corredor"
tags:
  - "TLP:CLEAR"
  - "variable"
  - "corredores"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
x-odkn:
  labels:
    pref_label:
      es: "Identificador de corredor"
      en: "Transport Corridor Identifier"
  relations:
    - predicate: "dct:conformsTo"
      path: "/classifications/corredores_transporte.md"
    - predicate: "skos:exactMatch"
      path: "/classifications/corredores_transporte.md"
---

# Identificador de corredor

Clasifica cada ruta nacional conforme a [corredores de transporte interdepartamental](../classifications/corredores_transporte.md) aplicando precedencia simétrica (`FRONTERA` > `NORTE` > `SUR` > `TRONCAL`) sobre los dos extremos de la ruta. Queda vacío únicamente en filas en cuarentena `1:0`.
