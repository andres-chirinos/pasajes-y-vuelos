---
type: "Classification"
title: "Departamentos de Bolivia (INE-DPA)"
description: "Clasificación oficial de los nueve departamentos del Estado Plurinacional de Bolivia conforme a los códigos de dos dígitos (01-09) de la División Político-Administrativa del INE."
status: "draft"
tags:
  - "TLP:CLEAR"
  - "clasificacion"
  - "ine-dpa"
  - "territorio"
  - "bolivia"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
sources:
  - id: "ine-dpa-bo"
    title: "División Político-Administrativa de Bolivia — Instituto Nacional de Estadística (INE)"
    resource: "https://datos.bo/bundles/ine-dpa/"
x-odkn:
  labels:
    pref_label:
      es: "Departamentos de Bolivia (INE-DPA)"
      en: "Departments of Bolivia (INE-DPA)"
  metadata:
    - standard: "datapackage/2.0"
      path: "/classifications/datapackage.yaml"
      sha256: "bb2ba2bd85181f8a263fddc34b765d0490a050a404965af5f2553fc05522c4b5"
  contracts:
    - standard: "tableschema/2.0"
      path: "/classifications/departamentos_ine_dpa.schema.json"
      sha256: "f2dfaa5a20db10dd6b497ad5c71f6b09fbb012ec03de716f33ece0230acad408"
  distributions:
    - media_type: "text/csv"
      format: "csv"
      path: "/classifications/data/departamentos_ine_dpa.csv"
      sha256: "57925b1fd3262b39982aec9aacbf4154d2b83cd88e8379219a027b2af404ea40"
  relations:
    - predicate: "dct:conformsTo"
      ref: "ine-dpa:departamentos"
    - predicate: "skos:exactMatch"
      ref: "ine-dpa:departamentos"
    - predicate: "skos:closeMatch"
      ref: "wd:Q250050"
---

# Departamentos de Bolivia (INE-DPA)

Tabla controlada de los nueve departamentos de Bolivia (`01` Chuquisaca a `09` Pando) alineada de forma exacta con el paquete hermano federado `datos-bo/ine-dpa`[^ine-dpa-bo].

## Reglas de uso

- Todos los códigos (`01`–`09`) se codifican como texto (`string` / `VARCHAR`) para preservar el cero inicial en cargas CSV y consultas DuckDB (`all_varchar=true`).
- Sirve como destino canónico para la correspondencia [topónimos de transporte a INE-DPA](../crosswalks/toponimos_transporte_a_ine_dpa.md) y para las variables departamentales del paquete.
- Los códigos y atributos de vigencia se encuentran en la distribución CSV `data/departamentos_ine_dpa.csv` y su contrato `departamentos_ine_dpa.schema.json`.
