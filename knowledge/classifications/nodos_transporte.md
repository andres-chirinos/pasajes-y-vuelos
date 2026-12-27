---
type: "Classification"
title: "Nodos de transporte aéreo y terrestre"
description: "Catálogo georreferenciado de los 22 nodos de transporte nacional de Bolivia (15 aeropuertos NAABOL/DGAC y 7 terminales terrestres) vinculados a departamentos INE-DPA y corredores."
status: "draft"
tags:
  - "TLP:CLEAR"
  - "clasificacion"
  - "nodos"
  - "aeropuertos"
  - "terminales"
generated:
  by: "antigravity/pasajes-y-vuelos-odkn"
  at: "2026-12-27T01:45:00Z"
sources:
  - id: "naabol-nodos"
    title: "Red nacional de aeropuertos NAABOL y terminales terrestres interdepartamentales"
    resource: "https://fids.naabol.gob.bo/"
x-odkn:
  labels:
    pref_label:
      es: "Nodos de transporte aéreo y terrestre"
      en: "Bolivia Air and Bus Transport Nodes"
  metadata:
    - standard: "datapackage/2.0"
      path: "/classifications/datapackage.yaml"
      sha256: "bb2ba2bd85181f8a263fddc34b765d0490a050a404965af5f2553fc05522c4b5"
  contracts:
    - standard: "tableschema/2.0"
      path: "/classifications/nodos_transporte.schema.json"
      sha256: "cb515ed09b88ae91ca9a7713d2624161df4fc29929c10f4a323a0faa0181207b"
  distributions:
    - media_type: "text/csv"
      format: "csv"
      path: "/classifications/data/nodos_transporte.csv"
      sha256: "15560ee6e77dc0606e53ca2524c1ab671826c3e434b139a81695e06bf65b1193"
  lineage:
    - relation: "prov:used"
      path: "/classifications/departamentos_ine_dpa.md"
    - relation: "prov:used"
      path: "/classifications/corredores_transporte.md"
  relations:
    - predicate: "dct:spatial"
      ref: "ine-dpa:departamentos"
    - predicate: "skos:related"
      path: "/classifications/departamentos_ine_dpa.md"
    - predicate: "skos:related"
      path: "/crosswalks/toponimos_transporte_a_ine_dpa.md"
---

# Nodos de transporte aéreo y terrestre

Catálogo maestro de los 22 nodos georreferenciados en WGS84 empleados en el ecosistema de transporte nacional[^naabol-nodos]: 15 nodos con infraestructura aeroportuaria (`tipo_nodo = aeropuerto`, código IATA único) y 7 nodos exclusivamente terrestres (`tipo_nodo = terminal`, incluyendo El Alto, Villazón, Camargo, Desaguadero, Llallagua, Puerto Quijarro y San Ignacio de Velasco).

## Enlace territorial

- Cada nodo se vincula exactamente a un departamento en [departamentos INE-DPA](departamentos_ine_dpa.md) (`codigo_ine_departamento`) y a un corredor mutuamente excluyente en [corredores de transporte](corredores_transporte.md).
- Los registros tabulares residen en `data/nodos_transporte.csv` bajo el contrato `nodos_transporte.schema.json`.
