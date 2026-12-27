---
type: "Classification"
title: "Categorías de cabina y servicio"
description: "Clasificación normalizada de categorías de cabina aérea y clases de servicio terrestre en bus (ECONOMICA, NORMAL, SEMICAMA, CAMA, SUITE y SIN_CATEGORIA)."
status: "draft"
tags:
  - "TLP:CLEAR"
  - "clasificacion"
  - "categorias"
  - "att"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
sources:
  - id: "att-categorias"
    title: "Categorías reguladas de transporte terrestre — ATT-DJ-RAR-TR LP 32 2025"
    resource: "https://www.att.gob.bo/"
x-odkn:
  labels:
    pref_label:
      es: "Categorías de cabina y servicio"
      en: "Cabin and Bus Service Categories"
  metadata:
    - standard: "datapackage/2.0"
      path: "/classifications/datapackage.yaml"
      sha256: "bb2ba2bd85181f8a263fddc34b765d0490a050a404965af5f2553fc05522c4b5"
  contracts:
    - standard: "tableschema/2.0"
      path: "/classifications/categorias_cabina.schema.json"
      sha256: "de56b380375e121fc8f101dd41c9d5fa111df2ff0454073304a40da101ac4a5b"
  distributions:
    - media_type: "text/csv"
      format: "csv"
      path: "/classifications/data/categorias_cabina.csv"
      sha256: "86d1ea49ac4c156d118f043fbac87ef5f85567cc6a905cfe1d939d8f71b0fa00"
  relations:
    - predicate: "skos:related"
      path: "/datasets/bandas_tarifarias_terrestres.md"
    - predicate: "skos:related"
      path: "/rules/regla_tarifas_y_bandas_att.md"
---

# Categorías de cabina y servicio

Catálogo controlado de las seis categorías canónicas resultantes de normalizar las etiquetas crudas de TodoPasaje (por ejemplo `SEMI CAMA` y `SEMI-CAMA` → `SEMICAMA`; `BUS CAMA SUITE` → `SUITE`), indicando explícitamente cuáles están sujetas a bandas tarifarias de la ATT[^att-categorias].

Los códigos y atributos se almacenan en `data/categorias_cabina.csv` bajo el contrato `categorias_cabina.schema.json`.
