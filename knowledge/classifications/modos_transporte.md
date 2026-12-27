---
type: "Classification"
title: "Modos de transporte"
description: "Clasificación controlada de los dos modos de transporte comercial interdepartamental cubiertos por el paquete: aéreo (AEREO) y terrestre (TERRESTRE)."
status: "draft"
tags:
  - "TLP:CLEAR"
  - "clasificacion"
  - "modos-transporte"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
sources:
  - id: "att-modos"
    title: "Marco sectorial de transporte aéreo y terrestre — ATT Bolivia"
    resource: "https://www.att.gob.bo/"
x-odkn:
  labels:
    pref_label:
      es: "Modos de transporte"
      en: "Transport Modes"
  metadata:
    - standard: "datapackage/2.0"
      path: "/classifications/datapackage.yaml"
      sha256: "bb2ba2bd85181f8a263fddc34b765d0490a050a404965af5f2553fc05522c4b5"
  contracts:
    - standard: "tableschema/2.0"
      path: "/classifications/modos_transporte.schema.json"
      sha256: "980dc3b8faf1cee26d2e7383d00d22e57968584ff8b7978480efbda0f12441bc"
  distributions:
    - media_type: "text/csv"
      format: "csv"
      path: "/classifications/data/modos_transporte.csv"
      sha256: "7adc7c44f559461d38cf350b9320826120b5a3931c3231f3d3e223ac3b622a64"
  relations:
    - predicate: "skos:related"
      path: "/datasets/vuelos_pasajes.md"
---

# Modos de transporte

Taxonomía binaria canónica que unifica el tipo de servicio observado en TodoPasaje (`VUELO` → `AEREO`, `BUS` → `TERRESTRE`) conforme al ámbito regulatorio de transporte interdepartamental en Bolivia[^att-modos].

Los valores válidos, descripciones y vigencias se declaran en `data/modos_transporte.csv` y `modos_transporte.schema.json`.
