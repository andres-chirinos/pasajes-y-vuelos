---
type: "Variable"
title: "Techo de banda tarifaria ATT"
description: "Límite tarifario superior en bolivianos (BOB) establecido por la resolución ATT-DJ-RAR-TR LP 32 2025 para un corredor y categoría terrestre regulada."
status: "draft"
resource: "/datasets/datapackage.yaml#bandas_tarifarias_terrestres/normal_max_bob"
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
      es: "Techo de banda tarifaria ATT"
      en: "ATT Bus Fare Band Ceiling (BOB)"
  relations:
    - predicate: "skos:related"
      path: "/datasets/bandas_tarifarias_terrestres.md"
    - predicate: "skos:related"
      path: "/rules/regla_tarifas_y_bandas_att.md"
---

# Techo de banda tarifaria ATT

Tarifa máxima regulada en bolivianos (BOB) en [bandas tarifarias terrestres](../datasets/bandas_tarifarias_terrestres.md) para el servicio `NORMAL` (análogo a `semicama_max_bob` y `cama_max_bob` donde exista regulación vigente). En corredores con doble trazado carretero, el techo consolidado adopta el máximo entre carretera nueva y antigua según [la regla de tarifas y bandas ATT](../rules/regla_tarifas_y_bandas_att.md).
