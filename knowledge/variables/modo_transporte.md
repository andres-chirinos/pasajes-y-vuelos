---
type: "Variable"
title: "Modo de transporte"
description: "Código canónico del modo de transporte comercial observado (AEREO o TERRESTRE)."
status: "draft"
resource: "/datasets/datapackage.yaml#vuelos_pasajes/modo_transporte"
tags:
  - "TLP:CLEAR"
  - "variable"
  - "modos-transporte"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
x-odkn:
  labels:
    pref_label:
      es: "Modo de transporte"
      en: "Transport Mode"
  relations:
    - predicate: "dct:conformsTo"
      path: "/classifications/modos_transporte.md"
    - predicate: "skos:exactMatch"
      path: "/classifications/modos_transporte.md"
---

# Modo de transporte

Variable categórica canónica que distingue las ofertas de aviación comercial (`AEREO`) de los servicios interdepartamentales en bus (`TERRESTRE`), conforme a la clasificación [modos de transporte](../classifications/modos_transporte.md).
