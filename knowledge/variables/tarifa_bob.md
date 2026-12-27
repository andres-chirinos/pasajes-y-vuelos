---
type: "Variable"
title: "Tarifa observada en bolivianos"
description: "Precio publicado observado por pasaje en bolivianos (BOB) para una salida aérea o terrestre; 0.0 indica ausencia de tarifa publicada."
status: "draft"
resource: "/datasets/datapackage.yaml#vuelos_pasajes/precio_bob"
tags:
  - "TLP:CLEAR"
  - "variable"
  - "tarifas"
  - "bolivianos"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
x-odkn:
  labels:
    pref_label:
      es: "Tarifa observada en bolivianos"
      en: "Observed Ticket Fare (BOB)"
  relations:
    - predicate: "skos:related"
      path: "/rules/regla_tarifas_y_bandas_att.md"
    - predicate: "skos:related"
      path: "/datasets/vuelos_pasajes.md"
---

# Tarifa observada en bolivianos

Importe unitario publicado en moneda boliviana (BOB) registrado en [ofertas de pasajes](../datasets/vuelos_pasajes.md). Cuando el valor es menor o igual a `0.0` (`sin_tarifa_publicada = true`), la fila permanece en el conteo de frecuencias pero queda excluida de estadísticas tarifarias conforme a [la regla de tarifas y bandas ATT](../rules/regla_tarifas_y_bandas_att.md).
