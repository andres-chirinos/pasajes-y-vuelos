---
type: "Rule"
title: "Cuarentena de destinos internacionales"
description: "Regla que preserva explícitamente como correspondencias 1:0 todas las rutas, ciudades y códigos IATA internacionales sin asignarles un código departamental INE-DPA de Bolivia."
status: "draft"
tags:
  - "TLP:CLEAR"
  - "calidad-datos"
  - "cuarentena"
  - "ine-dpa"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
sources:
  - id: "naabol-fids-int"
    title: "Tableros internacionales publicados en NAABOL FIDS"
    resource: "https://fids.naabol.gob.bo/"
x-odkn:
  labels:
    pref_label:
      es: "Cuarentena de destinos internacionales"
      en: "International Destination 1:0 Quarantine Rule"
  relations:
    - predicate: "skos:related"
      path: "/crosswalks/toponimos_transporte_a_ine_dpa.md"
    - predicate: "skos:related"
      path: "/datasets/vuelos_fids.md"
    - predicate: "skos:related"
      path: "/datasets/vuelos_pasajes.md"
---

# Cuarentena de destinos internacionales

Toda operación aérea o de pasajes cuyo extremo de origen o destino corresponda a una ciudad o aeropuerto fuera del Estado Plurinacional de Bolivia no pertenece al dominio de la División Político-Administrativa (`datos-bo/ine-dpa`) y debe conservarse mediante cuarentena explícita `1:0`.

## Criterios operativos

1. **Prioridad sobre multitramo**: los topónimos de hubs internacionales que contienen guion en su denominación oficial —como `PANAMA - TOCUMEN`, `SAO PAULO - GUARULHOS`, `BUENOS AIRES - EZEIZA`, `BOGOTA - EL DORADO` o `SANTIAGO - ARTURO MERINO BENITEZ`— se clasifican como `destino_internacional` antes de evaluar la regla de cadenas multitramo[^naabol-fids-int].
2. **Cobertura de códigos**: abarca los 28 nombres internacionales observados en NAABOL FIDS y los 20 códigos IATA internacionales registrados en el historial de TodoPasaje (`AEP`, `ASU`, `BOG`, `CGB`, `COR`, `CUN`, `CUZ`, `EZE`, `GIG`, `GRU`, `IQQ`, `LIM`, `MAD`, `MDZ`, `MEX`, `MIA`, `MVD`, `PDP`, `PTY`, `SCL`).
3. **Preservación en auditoría**: el registro permanece íntegro en los conjuntos de datos con `es_cuarentena = true`, `motivo_cuarentena = "destino_internacional"` (o `"ruta_internacional"` en pasajes) y `target_code` vacío en [la correspondencia XKOS](../crosswalks/toponimos_transporte_a_ine_dpa.md), sin descartes silenciosos.
