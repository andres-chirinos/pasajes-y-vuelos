---
type: "Variable"
title: "Código INE de departamento"
description: "Código oficial de dos dígitos (01-09) de la División Político-Administrativa de Bolivia conservado siempre como cadena de texto."
status: "draft"
resource: "/datasets/datapackage.yaml#vuelos_pasajes/codigo_ine_origen"
tags:
  - "TLP:CLEAR"
  - "variable"
  - "ine-dpa"
  - "territorio"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
x-odkn:
  labels:
    pref_label:
      es: "Código INE de departamento"
      en: "INE-DPA Department Code"
  relations:
    - predicate: "dct:conformsTo"
      path: "/classifications/departamentos_ine_dpa.md"
    - predicate: "skos:exactMatch"
      path: "/classifications/departamentos_ine_dpa.md"
    - predicate: "dct:conformsTo"
      ref: "ine-dpa:departamentos"
---

# Código INE de departamento

Identificador territorial oficial de dos caracteres (`01` Chuquisaca a `09` Pando) aplicable a las columnas `codigo_ine_origen`, `codigo_ine_destino` y `codigo_ine_aeropuerto` de los conjuntos de datos del paquete.

## Notas de uso

- Cumple de forma exacta con [departamentos INE-DPA](../classifications/departamentos_ine_dpa.md) y `datos-bo/ine-dpa`.
- Debe leerse siempre como texto (`VARCHAR` / `all_varchar=true`) para preservar el cero inicial.
- Queda vacío en el extremo no mapeado de las filas en cuarentena `1:0`.
