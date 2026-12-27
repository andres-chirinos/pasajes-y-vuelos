---
type: "Rule"
title: "Normalización de topónimos y variantes NAABOL"
description: "Regla determinista para homogeneizar variantes ortográficas, errores de consulta de NAABOL, nombres oficiales de aeropuertos y códigos IATA hacia los departamentos INE-DPA (01-09)."
status: "draft"
tags:
  - "TLP:CLEAR"
  - "normalizacion"
  - "naabol"
  - "ine-dpa"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
sources:
  - id: "naabol-red"
    title: "Red nacional de aeropuertos administrados por NAABOL"
    resource: "https://fids.naabol.gob.bo/"
x-odkn:
  labels:
    pref_label:
      es: "Normalización de topónimos y variantes NAABOL"
      en: "NAABOL Toponym and Typo Normalization Rule"
  relations:
    - predicate: "skos:related"
      path: "/crosswalks/toponimos_transporte_a_ine_dpa.md"
    - predicate: "skos:related"
      path: "/classifications/nodos_transporte.md"
    - predicate: "skos:related"
      path: "/classifications/departamentos_ine_dpa.md"
---

# Normalización de topónimos y variantes NAABOL

El servicio FIDS de NAABOL y el portal TodoPasaje emplean variantes mixtas de capitalización, omisión de tildes y errores tipográficos persistentes en sus parámetros de consulta y respuestas JSON[^naabol-red]. Esta regla garantiza su mapeo reproducible `N:1` sin alterar los valores crudos originales.

## Reglas de resolución

1. **Limpieza previa a búsqueda**: antes de consultar [la correspondencia XKOS](../crosswalks/toponimos_transporte_a_ine_dpa.md), el pipeline recorta espacios en extremos y colapsa espacios múltiples internos (`"PANAMA  -  TOCUMEN"` → `"PANAMA - TOCUMEN"`).
2. **Corrección explícita de variantes NAABOL**: se reconocen de forma explícita las variantes observadas en API y respuestas:
   - `"El ALTo"`, `"El Alto"`, `"EL ALTO"`, `"La Paz"`, `"LA PAZ"`, `"LPB"` → `02` (La Paz).
   - `"Guayamerin"`, `"GUAYAMERIN"`, `"Guayaramerín"`, `"GUAYARAMERIN"`, `"GYA"` → `08` (Beni).
   - `"Potosi"`, `"POTOSI"`, `"Potosí"`, `"POI"` → `05` (Potosí).
   - `"Viru Viru"`, `"Jorge Wilstermann"`, `"Alcantarí"`, `"Juan Mendoza"`, `"Joya Andina"` y los nombres oficiales completos de los 15 aeropuertos → su departamento INE-DPA en [nodos de transporte](../classifications/nodos_transporte.md).
3. **Preservación de ceros a la izquierda**: los códigos departamentales destino (`"01"` a `"09"`) se almacenan y consultan siempre como texto (`VARCHAR` / `string`), nunca como enteros.
