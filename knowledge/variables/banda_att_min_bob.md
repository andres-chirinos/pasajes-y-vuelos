---
type: "Variable"
title: "Piso de banda tarifaria ATT"
description: "Límite tarifario inferior en bolivianos (BOB) establecido por la resolución ATT-DJ-RAR-TR LP 32 2025 para un corredor y categoría terrestre regulada."
status: "draft"
resource: "/datasets/datapackage.yaml#bandas_tarifarias_terrestres/normal_min_bob"
tags:
  - "TLP:CLEAR"
  - "variable"
  - "tarifas"
  - "att"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
x-odkn:
  labels:
    pref_label:
      es: "Piso de banda tarifaria ATT"
      en: "ATT Bus Fare Band Floor (BOB)"
  relations:
    - predicate: "skos:related"
      path: "/datasets/bandas_tarifarias_terrestres.md"
    - predicate: "skos:related"
      path: "/rules/regla_tarifas_y_bandas_att.md"
---

# Piso de banda tarifaria ATT

Tarifa mínima regulada en bolivianos (BOB) en [bandas tarifarias terrestres](../datasets/bandas_tarifarias_terrestres.md) para el servicio `NORMAL` (análogo a `semicama_min_bob` y `cama_min_bob` cuando esas categorías están reguladas). En corredores con doble carretera, el piso consolidado corresponde al mínimo entre ambas variantes según [la regla de tarifas y bandas ATT](../rules/regla_tarifas_y_bandas_att.md).
