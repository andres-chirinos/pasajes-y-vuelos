---
type: "Variable"
title: "Tarifa máxima de referencia más DUA"
description: "Valor total de referencia de un billete aéreo nacional directo en bolivianos (TMR + DUA de 15 BOB) definido por DGAC/NAABOL."
status: "draft"
resource: "/datasets/datapackage.yaml#tarifas_referencia_aereas/valor_billete_bob"
tags:
  - "TLP:CLEAR"
  - "variable"
  - "tarifas"
  - "dgac"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
x-odkn:
  labels:
    pref_label:
      es: "Tarifa máxima de referencia más DUA"
      en: "Aerial Maximum Reference Fare plus Airport Fee (TMR + DUA)"
  relations:
    - predicate: "skos:related"
      path: "/datasets/tarifas_referencia_aereas.md"
    - predicate: "skos:related"
      path: "/rules/regla_tarifas_y_bandas_att.md"
---

# Tarifa máxima de referencia más DUA

Suma exacta de la Tarifa Máxima de Referencia (`tmr_bob`) y el Derecho de Uso de Aeropuerto (`dua_bob = 15.0 BOB`) publicada en [tarifas de referencia aéreas](../datasets/tarifas_referencia_aereas.md). Aplica a tramos nacionales directos; las comparaciones frente a itinerarios con escalas deben reportarse por separado según [la regla de tarifas y bandas ATT](../rules/regla_tarifas_y_bandas_att.md).
