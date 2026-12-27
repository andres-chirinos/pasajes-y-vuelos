---
type: "Variable"
title: "Categoría de cabina o bus"
description: "Categoría de servicio normalizada de cabina aérea o clase de bus interdepartamental."
status: "draft"
resource: "/datasets/datapackage.yaml#vuelos_pasajes/categoria_normalizada"
tags:
  - "TLP:CLEAR"
  - "variable"
  - "categorias"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
x-odkn:
  labels:
    pref_label:
      es: "Categoría de cabina o bus"
      en: "Normalized Cabin or Bus Category"
  relations:
    - predicate: "dct:conformsTo"
      path: "/classifications/categorias_cabina.md"
    - predicate: "skos:exactMatch"
      path: "/classifications/categorias_cabina.md"
---

# Categoría de cabina o bus

Variable canónica conforme a [categorías de cabina y servicio](../classifications/categorias_cabina.md) (`ECONOMICA`, `NORMAL`, `SEMICAMA`, `CAMA`, `SUITE`, `SIN_CATEGORIA`). Solo las categorías terrestres `NORMAL`, `SEMICAMA` y `CAMA` son evaluables contra bandas tarifarias ATT donde exista regulación vigente.
