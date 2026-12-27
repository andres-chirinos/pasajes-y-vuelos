---
type: "Attested Computation"
title: "Puntualidad y estados operativos de NAABOL"
description: "Consulta DuckDB sobre operaciones FIDS de NAABOL que resume estados normalizados, puntualidad sobre estados informados y conteo explícito de filas mapeadas frente a cuarentena 1:0."
status: "draft"
runtime: "duckdb"
parameters:
  - name: "dataset_fids"
    type: "string"
    default: "datasets/data/vuelos_fids.csv"
    description: "Ruta relativa hacia las operaciones aéreas FIDS de NAABOL."
  - name: "clasificacion_nodos"
    type: "string"
    default: "classifications/data/nodos_transporte.csv"
    description: "Ruta relativa hacia el catálogo de nodos de transporte (aeropuertos y terminales)."
  - name: "clasificacion_estados"
    type: "string"
    required: false
    default: "classifications/data/estados_vuelo_naabol.csv"
    description: "Ruta relativa hacia la clasificación de estados operativos de vuelo NAABOL."
  - name: "crosswalk_toponimos"
    type: "string"
    required: false
    default: "crosswalks/data/toponimos_transporte_a_ine_dpa.csv"
    description: "Ruta relativa hacia el crosswalk XKOS de topónimos de transporte hacia INE-DPA."
tags:
  - "TLP:CLEAR"
  - "computation"
  - "duckdb"
  - "fids"
  - "puntualidad"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
sources:
  - id: "src-fids-calc"
    title: "Operaciones aéreas FIDS de NAABOL"
    resource: "/datasets/vuelos_fids.md"
x-odkn:
  labels:
    pref_label:
      es: "Puntualidad y estados operativos de NAABOL"
      en: "NAABOL FIDS Punctuality and Operational Statuses"
  lineage:
    - relation: "prov:used"
      path: "/datasets/vuelos_fids.md"
    - relation: "prov:used"
      path: "/classifications/nodos_transporte.md"
    - relation: "prov:used"
      path: "/classifications/estados_vuelo_naabol.md"
    - relation: "prov:used"
      path: "/crosswalks/toponimos_transporte_a_ine_dpa.md"
  relations:
    - predicate: "skos:related"
      path: "/rules/cuarentena_destinos_internacionales.md"
    - predicate: "skos:related"
      path: "/rules/cuarentena_registros_no_mapeados.md"
---

# Puntualidad y estados operativos de NAABOL

Resume todas las operaciones registradas en [operaciones aéreas FIDS](../datasets/vuelos_fids.md)[^src-fids-calc] por aeropuerto y tipo de operación (`S`/`L`), enlazando mediante `LEFT JOIN` el [crosswalk de topónimos hacia INE-DPA](../crosswalks/toponimos_transporte_a_ine_dpa.md) sobre `ruta_raw` para separar explícitamente las filas mapeadas de los destinos en cuarentena `1:0` y las rutas vacías sin perder ningún registro, y calculando el porcentaje de puntualidad estrictamente sobre las operaciones con estado operativo informado (`estado_normalizado <> 'SIN_ESTADO'`).

# Computation

```sql
WITH fids AS (
  SELECT
    f.aeropuerto_iata,
    f.aeropuerto_canonico,
    f.codigo_ine_aeropuerto,
    TRIM(COALESCE(f.ruta_raw, '')) AS ruta_raw,
    COALESCE(NULLIF(UPPER(TRIM(f.TIPO_OPERACION)), ''), 'SIN_DATO') AS tipo_operacion,
    CASE
      WHEN LOWER(TRIM(f.es_cuarentena)) = 'false' THEN 'false'
      ELSE 'true'
    END AS es_cuarentena,
    COALESCE(NULLIF(TRIM(f.estado_normalizado), ''), 'SIN_ESTADO') AS estado_normalizado
  FROM read_csv('datasets/data/vuelos_fids.csv', header = true, all_varchar = true) f
),
aeropuertos AS (
  SELECT
    UPPER(TRIM(iata)) AS iata,
    nombre_canonico,
    ciudad,
    codigo_ine_departamento,
    departamento,
    corredor
  FROM read_csv('classifications/data/nodos_transporte.csv', header = true, all_varchar = true)
  WHERE tipo_nodo = 'aeropuerto'
),
estados AS (
  SELECT codigo, tipo_estado
  FROM read_csv('classifications/data/estados_vuelo_naabol.csv', header = true, all_varchar = true)
),
crosswalk_destinos AS (
  SELECT
    UPPER(TRIM(source_code)) AS source_key,
    target_code,
    cardinality
  FROM read_csv('crosswalks/data/toponimos_transporte_a_ine_dpa.csv', header = true, all_varchar = true)
  QUALIFY ROW_NUMBER() OVER (
    PARTITION BY UPPER(TRIM(source_code))
    ORDER BY CASE WHEN cardinality = '1:0' THEN 1 ELSE 0 END, source_code
  ) = 1
)
SELECT
  COALESCE(NULLIF(UPPER(TRIM(f.aeropuerto_iata)), ''), 'SIN_IATA') AS aeropuerto_iata,
  COALESCE(NULLIF(TRIM(f.aeropuerto_canonico), ''), a.nombre_canonico, 'SIN_MAPEAR') AS aeropuerto_canonico,
  COALESCE(NULLIF(TRIM(f.codigo_ine_aeropuerto), ''), a.codigo_ine_departamento, 'SIN_MAPEAR') AS codigo_ine_aeropuerto,
  COALESCE(a.corredor, 'SIN_CORREDOR') AS corredor,
  f.tipo_operacion,
  COUNT(*) AS operaciones_totales,
  COUNT(*) FILTER (WHERE f.es_cuarentena = 'false') AS rutas_mapeadas,
  COUNT(*) FILTER (WHERE f.es_cuarentena = 'true') AS rutas_cuarentena,
  COUNT(*) FILTER (WHERE cw.cardinality = '1:0') AS destinos_en_cuarentena_1_a_0,
  COUNT(*) FILTER (WHERE cw.source_key IS NULL) AS rutas_vacias_sin_toponimo,
  COUNT(*) FILTER (WHERE f.estado_normalizado <> 'SIN_ESTADO') AS operaciones_con_estado,
  COUNT(*) FILTER (WHERE f.estado_normalizado = 'SIN_ESTADO') AS operaciones_sin_estado,
  COUNT(*) FILTER (WHERE e.tipo_estado = 'PUNTUAL') AS operaciones_puntuales,
  COUNT(*) FILTER (WHERE f.estado_normalizado = 'DEMORADO') AS operaciones_demoradas,
  COUNT(*) FILTER (WHERE f.estado_normalizado = 'CANCELADO') AS operaciones_canceladas,
  ROUND(
    COUNT(*) FILTER (WHERE e.tipo_estado = 'PUNTUAL') * 100.0
      / NULLIF(COUNT(*) FILTER (WHERE f.estado_normalizado <> 'SIN_ESTADO'), 0),
    2
  ) AS tasa_puntualidad_sobre_informados_pct
FROM fids f
LEFT JOIN aeropuertos a
  ON UPPER(TRIM(f.aeropuerto_iata)) = a.iata
LEFT JOIN estados e
  ON f.estado_normalizado = e.codigo
LEFT JOIN crosswalk_destinos cw
  ON UPPER(f.ruta_raw) = cw.source_key
GROUP BY
  COALESCE(NULLIF(UPPER(TRIM(f.aeropuerto_iata)), ''), 'SIN_IATA'),
  COALESCE(NULLIF(TRIM(f.aeropuerto_canonico), ''), a.nombre_canonico, 'SIN_MAPEAR'),
  COALESCE(NULLIF(TRIM(f.codigo_ine_aeropuerto), ''), a.codigo_ine_departamento, 'SIN_MAPEAR'),
  COALESCE(a.corredor, 'SIN_CORREDOR'),
  f.tipo_operacion
ORDER BY operaciones_totales DESC, aeropuerto_iata, tipo_operacion;
```
