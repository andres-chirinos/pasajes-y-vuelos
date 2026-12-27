---
type: "Attested Computation"
title: "Frecuencias y cobertura territorial"
description: "Consulta DuckDB que calcula frecuencias observadas, empresas activas y tarifas publicadas por par departamental INE-DPA, modo de transporte y corredor preservando filas 1:0."
status: "draft"
runtime: "duckdb"
parameters:
  - name: "dataset_pasajes"
    type: "string"
    default: "datasets/data/vuelos_pasajes.csv"
    description: "Ruta relativa desde la raíz del paquete hacia las ofertas de pasajes reconciliadas."
  - name: "clasificacion_departamentos"
    type: "string"
    default: "classifications/data/departamentos_ine_dpa.csv"
    description: "Ruta relativa hacia la tabla oficial de departamentos INE-DPA (01-09)."
  - name: "fecha_desde"
    type: "date"
    required: false
    description: "Fecha mínima opcional de salida (YYYY-MM-DD) para filtrar la ventana observada; NULL incluye todo el corte."
tags:
  - "TLP:CLEAR"
  - "computation"
  - "duckdb"
  - "cobertura-territorial"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
sources:
  - id: "src-pasajes-cob"
    title: "Ofertas de pasajes aéreos y terrestres"
    resource: "/datasets/vuelos_pasajes.md"
x-odkn:
  labels:
    pref_label:
      es: "Frecuencias y cobertura territorial"
      en: "Observed Frequencies and Territorial Coverage"
  lineage:
    - relation: "prov:used"
      path: "/datasets/vuelos_pasajes.md"
    - relation: "prov:used"
      path: "/classifications/departamentos_ine_dpa.md"
    - relation: "prov:used"
      path: "/classifications/corredores_transporte.md"
  relations:
    - predicate: "skos:related"
      path: "/rules/regla_tarifas_y_bandas_att.md"
---

# Frecuencias y cobertura territorial

Cómputo reproducible en DuckDB sobre [ofertas de pasajes](../datasets/vuelos_pasajes.md)[^src-pasajes-cob] que resume frecuencias directamente observadas, operadores activos y tarifas publicadas positivas (`precio_bob > 0`) por par departamental INE-DPA (`01`–`09`), modo de transporte y corredor, preservando explícitamente cualquier registro en cuarentena `1:0` mediante `LEFT JOIN`.

# Computation

```sql
WITH pasajes AS (
  SELECT
    *,
    TRY_CAST(NULLIF(TRIM(precio_bob), '') AS DOUBLE) AS precio_num
  FROM read_csv('datasets/data/vuelos_pasajes.csv', header = true, all_varchar = true)
  WHERE ($fecha_desde IS NULL OR TRIM(fecha_salida) >= CAST($fecha_desde AS VARCHAR))
),
dpa AS (
  SELECT codigo_ine, departamento
  FROM read_csv('classifications/data/departamentos_ine_dpa.csv', header = true, all_varchar = true)
)
SELECT
  COALESCE(NULLIF(TRIM(p.codigo_ine_origen), ''), 'SIN_MAPEAR') AS codigo_ine_origen,
  COALESCE(dep_o.departamento, 'SIN_MAPEAR') AS departamento_origen,
  COALESCE(NULLIF(TRIM(p.codigo_ine_destino), ''), 'SIN_MAPEAR') AS codigo_ine_destino,
  COALESCE(dep_d.departamento, 'SIN_MAPEAR') AS departamento_destino,
  COALESCE(NULLIF(UPPER(TRIM(p.modo_transporte)), ''), 'SIN_MODO') AS modo_transporte,
  COALESCE(NULLIF(TRIM(p.corredor), ''), 'SIN_CORREDOR') AS corredor,
  COUNT(*) AS frecuencias_observadas,
  COUNT(*) FILTER (WHERE LOWER(TRIM(p.es_cuarentena)) = 'true') AS filas_cuarentena,
  COUNT(DISTINCT NULLIF(TRIM(p.empresa_aerolinea), '')) AS operadores_activos,
  COUNT(*) FILTER (WHERE ISFINITE(p.precio_num) AND p.precio_num > 0) AS frecuencias_con_tarifa,
  ROUND(
    MEDIAN(p.precio_num)
      FILTER (WHERE ISFINITE(p.precio_num) AND p.precio_num > 0),
    2
  ) AS tarifa_mediana_bob,
  ROUND(
    AVG(p.precio_num)
      FILTER (WHERE ISFINITE(p.precio_num) AND p.precio_num > 0),
    2
  ) AS tarifa_promedio_bob
FROM pasajes p
LEFT JOIN dpa dep_o
  ON TRIM(p.codigo_ine_origen) = dep_o.codigo_ine
LEFT JOIN dpa dep_d
  ON TRIM(p.codigo_ine_destino) = dep_d.codigo_ine
GROUP BY
  COALESCE(NULLIF(TRIM(p.codigo_ine_origen), ''), 'SIN_MAPEAR'),
  COALESCE(dep_o.departamento, 'SIN_MAPEAR'),
  COALESCE(NULLIF(TRIM(p.codigo_ine_destino), ''), 'SIN_MAPEAR'),
  COALESCE(dep_d.departamento, 'SIN_MAPEAR'),
  COALESCE(NULLIF(UPPER(TRIM(p.modo_transporte)), ''), 'SIN_MODO'),
  COALESCE(NULLIF(TRIM(p.corredor), ''), 'SIN_CORREDOR')
ORDER BY frecuencias_observadas DESC, codigo_ine_origen, codigo_ine_destino, modo_transporte;
```
