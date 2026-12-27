---
okf_version: "0.3"
title: "Pasajes y Vuelos de Bolivia"
description: "Paquete de conocimiento abierto ODKN sobre frecuencias, tarifas aéreas y terrestres, bandas regulatorias ATT/DGAC y operaciones FIDS de NAABOL en Bolivia."
license: "CC-BY-4.0"
status: "draft"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
x-odkn:
  base_uri: "https://andres-chirinos.github.io/pasajes-y-vuelos/knowledge/"
  tlp_ceiling: "TLP:CLEAR"
  trust_policy: "gradual"
  type_map:
    Classification: "data"
    Crosswalk: "data"
  prefixes:
    dct: "http://purl.org/dc/terms/"
    dcat: "http://www.w3.org/ns/dcat#"
    skos: "http://www.w3.org/2004/02/skos/core#"
    prov: "http://www.w3.org/ns/prov#"
    schema: "https://schema.org/"
    wd: "http://www.wikidata.org/entity/"
    ine-dpa: "https://datos.bo/bundles/ine-dpa/"
    pasajes: "https://andres-chirinos.github.io/pasajes-y-vuelos/knowledge/"
---

# Pasajes y Vuelos de Bolivia

Paquete de conocimiento abierto bajo el formato **OKF v0.3 / ODKN v0.4** que integra información pública observada sobre transporte aéreo y terrestre interdepartamental en el Estado Plurinacional de Bolivia, enlazada con la División Político-Administrativa del INE (`datos-bo/ine-dpa`) y los marcos tarifarios oficiales de la DGAC/NAABOL y la ATT.

## Secciones del paquete

- [Conjuntos de datos](datasets/index.md): tableros FIDS de NAABOL, ofertas de pasajes aéreos y terrestres de TodoPasaje, tarifas de referencia aéreas (TMR+DUA) y bandas tarifarias terrestres ATT.
- [Clasificaciones](classifications/index.md): departamentos INE-DPA, nodos de transporte aéreo y terrestre, modos de transporte, categorías de cabina, corredores territoriales y estados operativos NAABOL.
- [Correspondencias XKOS](crosswalks/index.md): normalización direccional de topónimos, variantes ortográficas y códigos IATA hacia `datos-bo/ine-dpa` con preservación explícita de filas en cuarentena `1:0`.
- [Variables](variables/index.md): variables semánticas vinculadas mediante contratos Table Schema v2 e índice automático de columnas.
- [Reglas de calidad y normativa](rules/index.md): criterios de cuarentena internacional, registros no mapeados, normalización de topónimos NAABOL y evaluación tarifaria DGAC/ATT.
- [Cómputos atestiguados](computations/index.md): consultas DuckDB reproducibles sobre métricas directamente observadas de frecuencias, cobertura territorial, brechas tarifarias y puntualidad operativa.
- [Registro de cambios](log.md): historial cronológico del paquete.
