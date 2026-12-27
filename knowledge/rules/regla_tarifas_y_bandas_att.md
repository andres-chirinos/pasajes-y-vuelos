---
type: "Rule"
title: "Regla de evaluación de tarifas aéreas (TMR+DUA) y bandas terrestres (ATT)"
description: "Regla metodológica para comparar tarifas publicadas observadas frente a la escala aérea TMR+DUA y las bandas terrestres ATT 32/2025 evitando inflación de filas y sesgos por tarifas nulas."
status: "draft"
tags:
  - "TLP:CLEAR"
  - "tarifas"
  - "att"
  - "dgac"
  - "metodologia"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
sources:
  - id: "att-dgac-norma"
    title: "Marcos tarifarios vigentes ATT-DJ-RAR-TR LP 32 2025 y TMR+DUA DGAC/NAABOL"
    resource: "https://www.att.gob.bo/"
x-odkn:
  labels:
    pref_label:
      es: "Regla de evaluación de tarifas aéreas (TMR+DUA) y bandas terrestres (ATT)"
      en: "Aerial TMR+DUA and ATT Bus Fare Band Evaluation Rule"
  relations:
    - predicate: "skos:related"
      path: "/datasets/tarifas_referencia_aereas.md"
    - predicate: "skos:related"
      path: "/datasets/bandas_tarifarias_terrestres.md"
    - predicate: "skos:related"
      path: "/datasets/vuelos_pasajes.md"
---

# Regla de evaluación de tarifas aéreas (TMR+DUA) y bandas terrestres (ATT)

La comparación entre las tarifas observadas en [ofertas de pasajes](../datasets/vuelos_pasajes.md) y los cuadros regulatorios oficiales[^att-dgac-norma] debe respetar cuatro invariantes metodológicos estrictos:

1. **Exclusión de tarifas no publicadas (`precio_bob <= 0`)**: toda fila con `sin_tarifa_publicada = true` se mantiene en el conteo de frecuencias observadas, pero se excluye del cálculo de medianas, promedios y cumplimiento regulatorio.
2. **Estratificación aérea por escalas (`es_escala`)**: la referencia [TMR + DUA](../datasets/tarifas_referencia_aereas.md) aplica a tramos directos (`origen_iata`, `destino_iata`). El cruce debe ejecutarse por códigos IATA en mayúsculas (`LEFT JOIN`) separando vuelos directos (`es_escala = false`) de vuelos con escalas (`es_escala = true`), ya que los itinerarios con conexión combinan múltiples segmentos y superan el techo directo.
3. **Colapso 1:1 de corredores terrestres con doble carretera**: en [bandas tarifarias terrestres](../datasets/bandas_tarifarias_terrestres.md), los pares `COCHABAMBA - SANTA CRUZ` y `LA PAZ - SANTA CRUZ` presentan dos filas (`nueva carretera (n)` y `carretera antigua (a)`). Dado que TodoPasaje no especifica el trazado carretero, antes del `LEFT JOIN` bidireccional por par no ordenado (`LEAST`/`GREATEST`) se construye un sobre regulatorio único por corredor (`MIN(piso)` y `MAX(techo)`), evitando duplicar artificialmente las frecuencias terrestres.
4. **Tratamiento explícito de categorías no reguladas**: cuando `semicama_*` o `cama_*` está vacío (`""` → `NULL`) en los cuatro corredores no regulados, o cuando `categoria_normalizada` es `SUITE` o `SIN_CATEGORIA`, la fila se clasifica como `NO_REGULADA` y nunca se evalúa contra cero.
