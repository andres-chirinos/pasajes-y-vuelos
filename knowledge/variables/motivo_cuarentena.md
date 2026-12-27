---
type: "Variable"
title: "Motivo de cuarentena"
description: "Clasificación explícita de la causa por la cual un registro quedó en cuarentena 1:0 sin código departamental INE-DPA asignado en alguno de sus extremos."
status: "draft"
resource: "/datasets/datapackage.yaml#vuelos_fids/motivo_cuarentena"
tags:
  - "TLP:CLEAR"
  - "variable"
  - "cuarentena"
  - "auditoria"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
x-odkn:
  labels:
    pref_label:
      es: "Motivo de cuarentena"
      en: "1:0 Quarantine Reason"
  relations:
    - predicate: "skos:related"
      path: "/rules/cuarentena_destinos_internacionales.md"
    - predicate: "skos:related"
      path: "/rules/cuarentena_registros_no_mapeados.md"
    - predicate: "skos:related"
      path: "/crosswalks/toponimos_transporte_a_ine_dpa.md"
---

# Motivo de cuarentena

Etiqueta auditable presente en todas las filas con `es_cuarentena = true` (vacía en filas completamente mapeadas). Permite distinguir con trazabilidad total entre destinos internacionales (`destino_internacional`, `ruta_internacional`), rutas vacías (`ruta_vacia`, `origen_o_destino_vacio`), operaciones dummy (`dummy_operacion`), pistas privadas (`pista_privada_no_catalogada`), itinerarios multitramo (`ruta_multitramo`) y códigos fuera de catálogo, según [cuarentena de destinos internacionales](../rules/cuarentena_destinos_internacionales.md) y [cuarentena de registros no mapeados](../rules/cuarentena_registros_no_mapeados.md).
