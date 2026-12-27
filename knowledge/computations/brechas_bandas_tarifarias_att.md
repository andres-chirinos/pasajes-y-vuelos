---
type: "Attested Computation"
title: "Brechas respecto a bandas tarifarias terrestres ATT"
description: "Consulta DuckDB que evalúa tarifas terrestres publicadas frente al sobre regulatorio único 1:1 por corredor de ATT-DJ-RAR-TR LP 32 2025 sin inflación por doble carretera."
status: "draft"
runtime: "duckdb"
parameters:
  - name: "dataset_pasajes"
    type: "string"
    default: "datasets/data/vuelos_pasajes.csv"
    description: "Ruta relativa hacia las ofertas de pasajes reconciliadas."
  - name: "dataset_bandas_att"
    type: "string"
    default: "datasets/data/bandas_tarifarias_terrestres.csv"
    description: "Ruta relativa hacia la tabla oficial de bandas tarifarias terrestres ATT 32/2025."
tags:
  - "TLP:CLEAR"
  - "computation"
  - "duckdb"
  - "tarifas-terrestres"
  - "att"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
sources:
  - id: "src-bandas-calc"
    title: "Bandas tarifarias terrestres interdepartamentales (ATT)"
    resource: "/datasets/bandas_tarifarias_terrestres.md"
x-odkn:
  labels:
    pref_label:
      es: "Brechas respecto a bandas tarifarias terrestres ATT"
      en: "Interdepartmental Bus Fare Gaps vs ATT Bands"
  lineage:
    - relation: "prov:used"
      path: "/datasets/vuelos_pasajes.md"
    - relation: "prov:used"
      path: "/datasets/bandas_tarifarias_terrestres.md"
    - relation: "prov:used"
      path: "/classifications/categorias_cabina.md"
  relations:
    - predicate: "skos:related"
      path: "/rules/regla_tarifas_y_bandas_att.md"
---

# Brechas respecto a bandas tarifarias terrestres ATT

Evalúa las ofertas terrestres (`modo_transporte = 'TERRESTRE'`) frente a las bandas oficiales `ATT-DJ-RAR-TR LP 32 2025`[^src-bandas-calc] colapsando previamente en una CTE 1:1 los corredores con doble trazado carretero (`COCHABAMBA - SANTA CRUZ` y `LA PAZ - SANTA CRUZ`), excluyendo `precio_bob <= 0` de las métricas tarifarias y marcando explícitamente las categorías o corredores sin banda regulada conforme a [la regla de tarifas y bandas ATT](../rules/regla_tarifas_y_bandas_att.md).

# Computation

```sql
WITH bandas_sobre AS (
  SELECT
    LEAST(UPPER(TRIM(origen_ciudad)), UPPER(TRIM(destino_ciudad))) AS ciudad_a,
    GREATEST(UPPER(TRIM(origen_ciudad)), UPPER(TRIM(destino_ciudad))) AS ciudad_b,
    COUNT(*) AS variantes_carretera,
    MIN(TRY_CAST(NULLIF(TRIM(normal_min_bob), '') AS DOUBLE)) AS normal_min_bob,
    MAX(TRY_CAST(NULLIF(TRIM(normal_max_bob), '') AS DOUBLE)) AS normal_max_bob,
    MIN(TRY_CAST(NULLIF(TRIM(semicama_min_bob), '') AS DOUBLE)) AS semicama_min_bob,
    MAX(TRY_CAST(NULLIF(TRIM(semicama_max_bob), '') AS DOUBLE)) AS semicama_max_bob,
    MIN(TRY_CAST(NULLIF(TRIM(cama_min_bob), '') AS DOUBLE)) AS cama_min_bob,
    MAX(TRY_CAST(NULLIF(TRIM(cama_max_bob), '') AS DOUBLE)) AS cama_max_bob
  FROM read_csv('datasets/data/bandas_tarifarias_terrestres.csv', header = true, all_varchar = true)
  GROUP BY
    LEAST(UPPER(TRIM(origen_ciudad)), UPPER(TRIM(destino_ciudad))),
    GREATEST(UPPER(TRIM(origen_ciudad)), UPPER(TRIM(destino_ciudad)))
),
terrestre AS (
  SELECT
    COALESCE(NULLIF(UPPER(TRIM(p.origen_codigo)), ''), 'SIN_MAPEAR') AS origen_ciudad,
    COALESCE(NULLIF(UPPER(TRIM(p.destino_codigo)), ''), 'SIN_MAPEAR') AS destino_ciudad,
    COALESCE(NULLIF(TRIM(p.codigo_ine_origen), ''), 'SIN_MAPEAR') AS codigo_ine_origen,
    COALESCE(NULLIF(TRIM(p.codigo_ine_destino), ''), 'SIN_MAPEAR') AS codigo_ine_destino,
    COALESCE(NULLIF(UPPER(TRIM(p.categoria_normalizada)), ''), 'SIN_CATEGORIA') AS categoria_normalizada,
    TRY_CAST(NULLIF(TRIM(p.precio_bob), '') AS DOUBLE) AS precio_num,
    b.variantes_carretera,
    CASE UPPER(TRIM(p.categoria_normalizada))
      WHEN 'NORMAL' THEN b.normal_min_bob
      WHEN 'SEMICAMA' THEN b.semicama_min_bob
      WHEN 'CAMA' THEN b.cama_min_bob
      ELSE NULL
    END AS banda_min_bob,
    CASE UPPER(TRIM(p.categoria_normalizada))
      WHEN 'NORMAL' THEN b.normal_max_bob
      WHEN 'SEMICAMA' THEN b.semicama_max_bob
      WHEN 'CAMA' THEN b.cama_max_bob
      ELSE NULL
    END AS banda_max_bob
  FROM read_csv('datasets/data/vuelos_pasajes.csv', header = true, all_varchar = true) p
  LEFT JOIN bandas_sobre b
    ON LEAST(UPPER(TRIM(p.origen_codigo)), UPPER(TRIM(p.destino_codigo))) = b.ciudad_a
   AND GREATEST(UPPER(TRIM(p.origen_codigo)), UPPER(TRIM(p.destino_codigo))) = b.ciudad_b
  WHERE p.modo_transporte = 'TERRESTRE'
)
SELECT
  origen_ciudad,
  destino_ciudad,
  codigo_ine_origen,
  codigo_ine_destino,
  categoria_normalizada,
  COALESCE(MAX(variantes_carretera), 0) AS variantes_carretera,
  COUNT(*) AS frecuencias_terrestres,
  COUNT(*) FILTER (WHERE precio_num IS NULL OR NOT ISFINITE(precio_num) OR precio_num <= 0) AS frecuencias_sin_tarifa,
  COUNT(*) FILTER (WHERE ISFINITE(precio_num) AND precio_num > 0) AS frecuencias_con_tarifa,
  ROUND(MEDIAN(precio_num) FILTER (WHERE ISFINITE(precio_num) AND precio_num > 0), 2) AS tarifa_mediana_bob,
  ROUND(AVG(precio_num) FILTER (WHERE ISFINITE(precio_num) AND precio_num > 0), 2) AS tarifa_promedio_bob,
  ROUND(MAX(banda_min_bob), 2) AS banda_min_bob,
  ROUND(MAX(banda_max_bob), 2) AS banda_max_bob,
  COUNT(*) FILTER (
    WHERE ISFINITE(precio_num) AND precio_num > 0 AND banda_min_bob IS NOT NULL AND precio_num < banda_min_bob
  ) AS ofertas_bajo_piso,
  COUNT(*) FILTER (
    WHERE ISFINITE(precio_num)
      AND precio_num > 0
      AND banda_min_bob IS NOT NULL
      AND banda_max_bob IS NOT NULL
      AND precio_num >= banda_min_bob
      AND precio_num <= banda_max_bob
  ) AS ofertas_dentro_banda,
  COUNT(*) FILTER (
    WHERE ISFINITE(precio_num) AND precio_num > 0 AND banda_max_bob IS NOT NULL AND precio_num > banda_max_bob
  ) AS ofertas_sobre_techo,
  COUNT(*) FILTER (
    WHERE ISFINITE(precio_num) AND precio_num > 0 AND banda_max_bob IS NULL
  ) AS ofertas_no_reguladas
FROM terrestre
GROUP BY
  origen_ciudad,
  destino_ciudad,
  codigo_ine_origen,
  codigo_ine_destino,
  categoria_normalizada
ORDER BY frecuencias_terrestres DESC, origen_ciudad, destino_ciudad, categoria_normalizada;
```
