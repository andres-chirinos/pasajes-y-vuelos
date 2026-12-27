---
type: "Rule"
title: "Cuarentena de registros no mapeados, vacíos, dummy y multitramo"
description: "Regla que regula la cuarentena explícita 1:0 para rutas vacías, operaciones dummy (000), pistas privadas no catalogadas (TOLDOS) e itinerarios multitramo en NAABOL y TodoPasaje."
status: "draft"
tags:
  - "TLP:CLEAR"
  - "calidad-datos"
  - "cuarentena"
  - "auditoria"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
sources:
  - id: "naabol-fids-anom"
    title: "Registro de anomalías observadas en el tablero FIDS de NAABOL"
    resource: "https://fids.naabol.gob.bo/"
x-odkn:
  labels:
    pref_label:
      es: "Cuarentena de registros no mapeados, vacíos, dummy y multitramo"
      en: "Unmapped, Empty, Dummy, and Multi-leg 1:0 Quarantine Rule"
  relations:
    - predicate: "skos:related"
      path: "/crosswalks/toponimos_transporte_a_ine_dpa.md"
    - predicate: "skos:related"
      path: "/datasets/vuelos_fids.md"
    - predicate: "skos:related"
      path: "/datasets/vuelos_pasajes.md"
---

# Cuarentena de registros no mapeados, vacíos, dummy y multitramo

Ningún registro proveniente de las fuentes públicas puede eliminarse silenciosamente durante la reconciliación (`input_rows == mapped_rows + quarantined_rows`). Cuando un campo de ruta no permite determinar de forma unívoca un único departamento INE-DPA de Bolivia, la fila se preserva con `es_cuarentena = true` y su motivo explícito[^naabol-fids-anom].

## Casos cubiertos

1. **Rutas vacías (`ruta_vacia` / `origen_o_destino_vacio`)**: registros FIDS donde `RUTA0` llega vacío (habitual en aeropuertos regionales como Guayaramerín y Yacuiba). Al ser cadena vacía, no se inserta una fila con `source_code` vacío en la tabla CSV de correspondencia XKOS; se resuelve mediante `LEFT JOIN` preservando el registro íntegro.
2. **Operaciones dummy (`dummy_operacion`)**: marcador literal `"000"` emitido por el tablero de Trinidad; se consigna explícitamente como fila `1:0` en [la correspondencia XKOS](../crosswalks/toponimos_transporte_a_ine_dpa.md).
3. **Pistas privadas no catalogadas (`pista_privada_no_catalogada`)**: aeródromos privados fuera de la red comercial NAABOL (por ejemplo `"TOLDOS"`), registrados como `1:0`.
4. **Cadenas multitramo (`ruta_multitramo`)**: itinerarios compuestos separados por guion (`"SANTA CRUZ - LIMA - MADRID"`, `"TRINIDAD - COCHABAMBA"`, `"COCHABAMBA - SUCRE - TARIJA"`, etc.) que no pueden descomponerse sin ambigüedad en un único destino departamental; nunca se aplica un reparto heurístico y se preservan como `1:0`.
5. **Otros códigos no catalogados**: cualquier guion suelto o topónimo desconocido se normaliza antes de la consulta (evitando celdas con prefijo de fórmula en CSV) y se etiqueta como `ruta_no_catalogada` o `ciudad_no_catalogada`.
