---
type: "Crosswalk"
title: "Topónimos y códigos de transporte hacia departamentos INE-DPA"
description: "Correspondencia direccional XKOS que normaliza variantes NAABOL, códigos IATA y ciudades bolivianas hacia departamentos INE-DPA (01-09) y preserva explícitamente cuarentenas 1:0."
status: "draft"
tags:
  - "TLP:CLEAR"
  - "crosswalk"
  - "xkos"
  - "ine-dpa"
  - "cuarentena"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
sources:
  - id: "ine-dpa-target"
    title: "Clasificación oficial de departamentos — datos-bo/ine-dpa"
    resource: "https://datos.bo/bundles/ine-dpa/"
  - id: "naabol-source"
    title: "Topónimos y parámetros observados en NAABOL FIDS y TodoPasaje"
    resource: "https://fids.naabol.gob.bo/"
x-odkn:
  labels:
    pref_label:
      es: "Topónimos y códigos de transporte hacia departamentos INE-DPA"
      en: "Transport Toponyms and Codes to INE-DPA Departments Crosswalk"
  metadata:
    - standard: "datapackage/2.0"
      path: "/crosswalks/datapackage.yaml"
      sha256: "285a4827aacd73cfa9cf2b5d8e3a972dbacc1c9fc7f499efa88ff3fb5578b758"
  contracts:
    - standard: "tableschema/2.0"
      path: "/crosswalks/toponimos_transporte_a_ine_dpa.schema.json"
      sha256: "281181a0352e273a1ddb7217d82696d6267cd88d5b76436ca67c345943e648c1"
  distributions:
    - media_type: "text/csv"
      format: "csv"
      path: "/crosswalks/data/toponimos_transporte_a_ine_dpa.csv"
      sha256: "8c42be89c57e88eb290e2ce927b6dc6fb4239b931e5ffe5c31352f84108da566"
  lineage:
    - relation: "prov:used"
      path: "/classifications/nodos_transporte.md"
    - relation: "prov:used"
      ref: "ine-dpa:departamentos"
  relations:
    - predicate: "dct:conformsTo"
      ref: "ine-dpa:departamentos"
    - predicate: "skos:related"
      path: "/rules/normalizacion_toponimos_naabol.md"
    - predicate: "skos:related"
      path: "/rules/cuarentena_destinos_internacionales.md"
    - predicate: "skos:related"
      path: "/rules/cuarentena_registros_no_mapeados.md"
---

# Topónimos y códigos de transporte hacia departamentos INE-DPA

Correspondencia XKOS direccional desde los topónimos, códigos IATA y variantes ortográficas de NAABOL y TodoPasaje[^naabol-source] hacia los códigos departamentales oficiales de dos dígitos (`01`–`09`) de `datos-bo/ine-dpa`[^ine-dpa-target].

## Alcance y disciplina de unión

- **Mapeos nacionales (`N:1`)**: unifica los 15 códigos IATA bolivianos, las 22 ciudades y terminales en mayúsculas y título, los nombres oficiales de aeropuertos y las variantes/typos conocidos de NAABOL (`El ALTo`, `Guayamerin`, `Potosi`, `Viru Viru`, `Jorge Wilstermann`, `Alcantarí`), gobernados por [normalización de topónimos NAABOL](../rules/normalizacion_toponimos_naabol.md).
- **Cuarentena internacional explícita (`1:0`)**: registra con `target_code` vacío los 28 destinos internacionales observados en FIDS (incluyendo `PANAMA - TOCUMEN`, `SAO PAULO`, `BUENOS AIRES`, `LIMA`, `MADRID`, `MIAMI`, `IQUIQUE`, `CUZCO`, `ASUNCION` y `PUNTA DEL ESTE`) y los 20 códigos IATA internacionales, enlazados a [cuarentena de destinos internacionales](../rules/cuarentena_destinos_internacionales.md).
- **Cuarentena de registros no mapeados (`1:0`)**: consigna explícitamente la operación dummy `000`, la pista privada `TOLDOS` y las 15 cadenas multitramo observadas en `vuelos_fids.csv`, enlazados a [cuarentena de registros no mapeados](../rules/cuarentena_registros_no_mapeados.md).
- **Uniones seguras**: toda consulta sobre esta tabla debe utilizar `LEFT JOIN` y lectura `all_varchar=true` para preservar ceros iniciales y no descartar jamás filas `1:0` ni rutas vacías (`""`).
