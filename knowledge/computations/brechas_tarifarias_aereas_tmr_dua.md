---
type: "Attested Computation"
title: "Brechas tarifarias aéreas respecto a TMR + DUA"
description: "Consulta DuckDB que evalúa las tarifas aéreas observadas frente a la referencia oficial TMR + DUA por par IATA y condición de escala preservando rutas sin referencia."
status: "draft"
runtime: "duckdb"
parameters:
  - name: "dataset_pasajes"
    type: "string"
    default: "datasets/data/vuelos_pasajes.csv"
    description: "Ruta relativa hacia las ofertas de pasajes reconciliadas."
  - name: "dataset_tmr_dua"
    type: "string"
    default: "datasets/data/tarifas_referencia_aereas.csv"
    description: "Ruta relativa hacia el cuadro oficial de tarifas máximas aéreas (TMR + DUA)."
tags:
  - "TLP:CLEAR"
  - "computation"
  - "duckdb"
  - "tarifas-aereas"
  - "dgac"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
sources:
  - id: "src-tmr-calc"
    title: "Tarifas máximas de referencia aéreas (TMR + DUA)"
    resource: "/datasets/tarifas_referencia_aereas.md"
x-odkn:
  labels:
    pref_label:
      es: "Brechas tarifarias aéreas respecto a TMR + DUA"
      en: "Aerial Fare Gaps vs Official TMR + DUA Reference"
  lineage:
    - relation: "prov:used"
      path: "/datasets/vuelos_pasajes.md"
    - relation: "prov:used"
      path: "/datasets/tarifas_referencia_aereas.md"
  relations:
    - predicate: "skos:related"
      path: "/rules/regla_tarifas_y_bandas_att.md"
---

# Brechas tarifarias aéreas respecto a TMR + DUA

Compara las tarifas aéreas publicadas positivas (`modo_transporte = 'AEREO'`) contra el valor de referencia oficial `valor_billete_bob` (`tmr_bob + dua_bob`)[^src-tmr-calc] mediante `LEFT JOIN` sobre códigos IATA en mayúsculas, estratificando explícitamente por `es_escala` conforme a [la regla de tarifas y bandas ATT](../rules/regla_tarifas_y_bandas_att.md).

# Computation

```sql
WITH aereo AS (
  SELECT
    COALESCE(NULLIF(UPPER(TRIM(origen_codigo)), ''), 'SIN_MAPEAR') AS origen_iata,
    COALESCE(NULLIF(UPPER(TRIM(destino_codigo)), ''), 'SIN_MAPEAR') AS destino_iata,
    COALESCE(NULLIF(LOWER(TRIM(es_escala)), ''), 'SIN_DATO') AS es_escala,
    COALESCE(NULLIF(TRIM(codigo_ine_origen), ''), 'SIN_MAPEAR') AS codigo_ine_origen,
    COALESCE(NULLIF(TRIM(codigo_ine_destino), ''), 'SIN_MAPEAR') AS codigo_ine_destino,
    TRY_CAST(NULLIF(TRIM(precio_bob), '') AS DOUBLE) AS precio_num,
    empresa_aerolinea
  FROM read_csv('datasets/data/vuelos_pasajes.csv', header = true, all_varchar = true)
  WHERE modo_transporte = 'AEREO'
),
tmr AS (
  SELECT
    UPPER(TRIM(origen_iata)) AS origen_iata,
    UPPER(TRIM(destino_iata)) AS destino_iata,
    origen_ciudad,
    destino_ciudad,
    TRY_CAST(NULLIF(TRIM(tmr_bob), '') AS DOUBLE) AS tmr_bob,
    TRY_CAST(NULLIF(TRIM(dua_bob), '') AS DOUBLE) AS dua_bob,
    TRY_CAST(NULLIF(TRIM(valor_billete_bob), '') AS DOUBLE) AS valor_billete_bob
  FROM read_csv('datasets/data/tarifas_referencia_aereas.csv', header = true, all_varchar = true)
)
SELECT
  a.origen_iata,
  a.destino_iata,
  COALESCE(NULLIF(TRIM(t.origen_ciudad), ''), a.origen_iata) AS origen_ciudad,
  COALESCE(NULLIF(TRIM(t.destino_ciudad), ''), a.destino_iata) AS destino_ciudad,
  a.codigo_ine_origen,
  a.codigo_ine_destino,
  a.es_escala,
  CASE
    WHEN t.valor_billete_bob IS NULL THEN 'SIN_REFERENCIA_TMR'
    ELSE 'CON_REFERENCIA_TMR'
  END AS estado_referencia,
  COUNT(*) AS frecuencias_aereas,
  COUNT(*) FILTER (WHERE ISFINITE(a.precio_num) AND a.precio_num > 0) AS frecuencias_con_tarifa,
  COUNT(DISTINCT NULLIF(TRIM(a.empresa_aerolinea), '')) AS operadores_aereos_activos,
  ROUND(MEDIAN(a.precio_num) FILTER (WHERE ISFINITE(a.precio_num) AND a.precio_num > 0), 2) AS tarifa_mediana_bob,
  ROUND(AVG(a.precio_num) FILTER (WHERE ISFINITE(a.precio_num) AND a.precio_num > 0), 2) AS tarifa_promedio_bob,
  ROUND(MIN(a.precio_num) FILTER (WHERE ISFINITE(a.precio_num) AND a.precio_num > 0), 2) AS tarifa_min_bob,
  ROUND(MAX(a.precio_num) FILTER (WHERE ISFINITE(a.precio_num) AND a.precio_num > 0), 2) AS tarifa_max_bob,
  ROUND(MAX(t.valor_billete_bob), 2) AS tmr_dua_bob,
  ROUND(
    ((MEDIAN(a.precio_num) FILTER (WHERE ISFINITE(a.precio_num) AND a.precio_num > 0)) - MAX(t.valor_billete_bob))
      / NULLIF(MAX(t.valor_billete_bob), 0) * 100.0,
    2
  ) AS brecha_mediana_pct,
  COUNT(*) FILTER (
    WHERE ISFINITE(a.precio_num)
      AND a.precio_num > 0
      AND t.valor_billete_bob IS NOT NULL
      AND a.precio_num > t.valor_billete_bob
  ) AS ofertas_sobre_tmr_dua
FROM aereo a
LEFT JOIN tmr t
  ON a.origen_iata = t.origen_iata
 AND a.destino_iata = t.destino_iata
GROUP BY
  a.origen_iata,
  a.destino_iata,
  COALESCE(NULLIF(TRIM(t.origen_ciudad), ''), a.origen_iata),
  COALESCE(NULLIF(TRIM(t.destino_ciudad), ''), a.destino_iata),
  a.codigo_ine_origen,
  a.codigo_ine_destino,
  a.es_escala,
  CASE
    WHEN t.valor_billete_bob IS NULL THEN 'SIN_REFERENCIA_TMR'
    ELSE 'CON_REFERENCIA_TMR'
  END
ORDER BY frecuencias_aereas DESC, a.origen_iata, a.destino_iata, a.es_escala;
```
