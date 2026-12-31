---
type: "Dataset"
title: "Ofertas de pasajes aéreos y terrestres"
description: "Snapshot reconciliado de frecuencias y tarifas publicadas para vuelos nacionales y buses interdepartamentales de Bolivia extraídas desde TodoPasaje."
status: "draft"
tags:
  - "TLP:CLEAR"
  - "transporte-aereo"
  - "transporte-terrestre"
  - "tarifas"
  - "bolivia"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
sources:
  - id: "todopasaje"
    title: "Portal público de pasajes aéreos y terrestres TodoPasaje"
    resource: "https://tsag.transclicksolutions.com/"
x-odkn:
  labels:
    pref_label:
      es: "Ofertas de pasajes aéreos y terrestres"
      en: "Air and Bus Ticket Offers in Bolivia"
    alt_label:
      es:
        - "Frecuencias y tarifas de pasajes TodoPasaje"
        - "Oferta interdepartamental de vuelos y flotas"
  coverage:
    spatial_bbox: [-69.64, -22.9, -57.45, -9.67]
    temporal:
      start: "2026-12-26"
      end: "2027-01-02"
      accrual_periodicity: "PT12H"
  metadata:
    - standard: "datapackage/2.0"
      path: "/datasets/datapackage.yaml"
      sha256: "20554b153ce79745b06b34ac037ba885f750cfa193484d5d25f5813ca28065bb"
  contracts:
    - standard: "tableschema/2.0"
      path: "/datasets/vuelos_pasajes.schema.json"
      sha256: "4f5dd1363ab7b2b2e1c9584dd7e7f0497f8212e8d9156ec498e05e2d7bd1b7da"
  distributions:
    - media_type: "text/csv"
      format: "csv"
      path: "/datasets/data/vuelos_pasajes.csv"
      sha256: "bb04f8eaac5d45be2be38e790bf5e5aab69452345442eaf8e08bf7a5da552536"
  lineage:
    - relation: "prov:used"
      path: "/classifications/nodos_transporte.md"
    - relation: "prov:used"
      path: "/classifications/modos_transporte.md"
    - relation: "prov:used"
      path: "/classifications/categorias_cabina.md"
    - relation: "prov:used"
      path: "/classifications/corredores_transporte.md"
    - relation: "prov:used"
      path: "/crosswalks/toponimos_transporte_a_ine_dpa.md"
  relations:
    - predicate: "dct:spatial"
      ref: "ine-dpa:departamentos"
    - predicate: "skos:related"
      path: "/datasets/tarifas_referencia_aereas.md"
    - predicate: "skos:related"
      path: "/datasets/bandas_tarifarias_terrestres.md"
    - predicate: "skos:related"
      path: "/rules/regla_tarifas_y_bandas_att.md"
---

# Ofertas de pasajes aéreos y terrestres

Este conjunto de datos consolida las salidas observadas y las tarifas publicadas en bolivianos (BOB) para transporte aéreo comercial (`AEREO`) y terrestre interdepartamental (`TERRESTRE`) consultadas en TodoPasaje[^todopasaje].

## Alcance y criterios de calidad

- **Métricas directamente observadas**: registra exclusivamente frecuencias publicadas, tarifas ofertadas, escalas y operadores visibles en la consulta, sin estimaciones heurísticas de pasajeros ni consumo económico.
- **Ausencia de tarifa publicada**: las salidas con `precio_bob <= 0` se conservan para el conteo de frecuencias pero se etiquetan con `sin_tarifa_publicada = true` para ser excluidas de medianas, promedios y evaluaciones de brecha según la [regla de tarifas y bandas ATT](../rules/regla_tarifas_y_bandas_att.md).
- **Normalización de clasificaciones**: unifica `modo_transporte`, `categoria_normalizada`, `corredor` y códigos departamentales `codigo_ine_origen`/`codigo_ine_destino` en formato texto de dos dígitos (`01`–`09`).
- **Contrato técnico**: la especificación formal de columnas y tipos reside en el contrato Plane 0 `vuelos_pasajes.schema.json`.
