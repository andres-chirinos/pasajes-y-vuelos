---
type: "Variable"
title: "Código IATA de aeropuerto"
description: "Código alfabético oficial de tres letras en mayúsculas que identifica a cada aeropuerto comercial boliviano."
status: "draft"
resource: "/datasets/datapackage.yaml#vuelos_fids/aeropuerto_iata"
tags:
  - "TLP:CLEAR"
  - "variable"
  - "iata"
  - "aeropuertos"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
x-odkn:
  labels:
    pref_label:
      es: "Código IATA de aeropuerto"
      en: "Airport IATA Code"
  relations:
    - predicate: "dct:conformsTo"
      path: "/classifications/nodos_transporte.md"
    - predicate: "skos:exactMatch"
      path: "/classifications/nodos_transporte.md"
---

# Código IATA de aeropuerto

Código de tres letras en mayúsculas (`^[A-Z]{3}$`) que identifica de forma unívoca a los 15 aeropuertos nacionales del catálogo [nodos de transporte](../classifications/nodos_transporte.md) y permite el cruce exacto entre ofertas aéreas (`vuelos_pasajes`), tableros NAABOL (`vuelos_fids`) y tarifas de referencia (`tarifas_referencia_aereas`).
