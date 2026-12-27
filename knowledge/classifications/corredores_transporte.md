---
type: "Classification"
title: "Corredores de transporte interdepartamental"
description: "Clasificación mutuamente excluyente de los cuatro corredores territoriales de Bolivia (FRONTERA, NORTE, SUR y TRONCAL) con precedencia simétrica para pares origen-destino."
status: "draft"
tags:
  - "TLP:CLEAR"
  - "clasificacion"
  - "corredores"
  - "territorio"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
sources:
  - id: "red-corredores"
    title: "Clasificación territorial de corredores interdepartamentales de Pasajes y Vuelos"
    resource: "/classifications/nodos_transporte.md"
x-odkn:
  labels:
    pref_label:
      es: "Corredores de transporte interdepartamental"
      en: "Interdepartmental Transport Corridors"
  metadata:
    - standard: "datapackage/2.0"
      path: "/classifications/datapackage.yaml"
      sha256: "bb2ba2bd85181f8a263fddc34b765d0490a050a404965af5f2553fc05522c4b5"
  contracts:
    - standard: "tableschema/2.0"
      path: "/classifications/corredores_transporte.schema.json"
      sha256: "6280544ff33eacae2e393733d2250777f15518a3687c01f0124f611b50537e48"
  distributions:
    - media_type: "text/csv"
      format: "csv"
      path: "/classifications/data/corredores_transporte.csv"
      sha256: "fd1a3ac7b9904500e7d0dc60b1b39e09fc3b9bf4a9d590b1653be169aca25b4d"
  relations:
    - predicate: "skos:related"
      path: "/classifications/nodos_transporte.md"
    - predicate: "skos:related"
      path: "/datasets/vuelos_pasajes.md"
---

# Corredores de transporte interdepartamental

Agrupación territorial mutuamente excluyente asignada a cada nodo de [nodos de transporte](nodos_transporte.md)[^red-corredores]. Para una ruta entre dos nodos nacionales se aplica precedencia simétrica (`FRONTERA` > `NORTE` > `SUR` > `TRONCAL`), garantizando que la dirección de ida y vuelta pertenezca siempre al mismo corredor.

Los valores válidos y prioridades residen en `data/corredores_transporte.csv` y `corredores_transporte.schema.json`.
