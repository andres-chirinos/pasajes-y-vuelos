# Variables

Variables semánticas seleccionadas vinculadas de forma determinista a los campos de los contratos Plane 0 (`datapackage.yaml`).

- [Código INE de departamento](codigo_ine_departamento.md)
- [Código IATA de aeropuerto](aeropuerto_iata.md)
- [Ruta cruda NAABOL](ruta_raw_naabol.md)
- [Modo de transporte](modo_transporte.md)
- [Categoría de cabina o bus](categoria_cabina.md)
- [Identificador de corredor](corredor_id.md)
- [Estado operativo de vuelo](estado_vuelo.md)
- [Tarifa observada en bolivianos](tarifa_bob.md)
- [Tarifa máxima de referencia más DUA](tmr_dua_bob.md)
- [Piso de banda tarifaria ATT](banda_att_min_bob.md)
- [Techo de banda tarifaria ATT](banda_att_max_bob.md)
- [Motivo de cuarentena](motivo_cuarentena.md)

## Schema Index

| Resource | Column | Type | Local Variable | Relation |
| :--- | :--- | :--- | :--- | :--- |
| `bandas_tarifarias_terrestres` | `cama_max_bob` | `integer` | — | — |
| `bandas_tarifarias_terrestres` | `cama_min_bob` | `integer` | — | — |
| `bandas_tarifarias_terrestres` | `destino_ciudad` | `string` | — | — |
| `bandas_tarifarias_terrestres` | `detalle_ruta` | `string` | — | — |
| `bandas_tarifarias_terrestres` | `fuente_normativa` | `string` | — | — |
| `bandas_tarifarias_terrestres` | `normal_max_bob` | `integer` | [banda_att_max_bob.md](banda_att_max_bob.md) | — |
| `bandas_tarifarias_terrestres` | `normal_min_bob` | `integer` | [banda_att_min_bob.md](banda_att_min_bob.md) | — |
| `bandas_tarifarias_terrestres` | `origen_ciudad` | `string` | — | — |
| `bandas_tarifarias_terrestres` | `semicama_max_bob` | `integer` | — | — |
| `bandas_tarifarias_terrestres` | `semicama_min_bob` | `integer` | — | — |
| `categorias_cabina` | `codigo` | `string` | — | — |
| `categorias_cabina` | `descripcion` | `string` | — | — |
| `categorias_cabina` | `modo_aplicable` | `string` | — | — |
| `categorias_cabina` | `nombre` | `string` | — | — |
| `categorias_cabina` | `regulada_att` | `boolean` | — | — |
| `categorias_cabina` | `valid_from` | `string` | — | — |
| `categorias_cabina` | `valid_to` | `string` | — | — |
| `corredores_transporte` | `codigo` | `string` | — | — |
| `corredores_transporte` | `descripcion` | `string` | — | — |
| `corredores_transporte` | `nombre` | `string` | — | — |
| `corredores_transporte` | `prioridad_asignacion` | `integer` | — | — |
| `corredores_transporte` | `valid_from` | `string` | — | — |
| `corredores_transporte` | `valid_to` | `string` | — | — |
| `departamentos_ine_dpa` | `capital` | `string` | — | — |
| `departamentos_ine_dpa` | `codigo_ine` | `string` | — | — |
| `departamentos_ine_dpa` | `departamento` | `string` | — | — |
| `departamentos_ine_dpa` | `sigla` | `string` | — | — |
| `departamentos_ine_dpa` | `valid_from` | `string` | — | — |
| `departamentos_ine_dpa` | `valid_to` | `string` | — | — |
| `estados_vuelo_naabol` | `codigo` | `string` | — | — |
| `estados_vuelo_naabol` | `nombre` | `string` | — | — |
| `estados_vuelo_naabol` | `sinonimos_observados` | `string` | — | — |
| `estados_vuelo_naabol` | `tipo_estado` | `string` | — | — |
| `estados_vuelo_naabol` | `valid_from` | `string` | — | — |
| `estados_vuelo_naabol` | `valid_to` | `string` | — | — |
| `modos_transporte` | `codigo` | `string` | — | — |
| `modos_transporte` | `descripcion` | `string` | — | — |
| `modos_transporte` | `nombre` | `string` | — | — |
| `modos_transporte` | `valid_from` | `string` | — | — |
| `modos_transporte` | `valid_to` | `string` | — | — |
| `nodos_transporte` | `ciudad` | `string` | — | — |
| `nodos_transporte` | `codigo_ine_departamento` | `string` | — | — |
| `nodos_transporte` | `corredor` | `string` | — | — |
| `nodos_transporte` | `departamento` | `string` | — | — |
| `nodos_transporte` | `iata` | `string` | — | — |
| `nodos_transporte` | `latitud` | `number` | — | — |
| `nodos_transporte` | `longitud` | `number` | — | — |
| `nodos_transporte` | `nodo_id` | `string` | — | — |
| `nodos_transporte` | `nombre_canonico` | `string` | — | — |
| `nodos_transporte` | `tipo_nodo` | `string` | — | — |
| `tarifas_referencia_aereas` | `destino_ciudad` | `string` | — | — |
| `tarifas_referencia_aereas` | `destino_iata` | `string` | — | — |
| `tarifas_referencia_aereas` | `dua_bob` | `number` | — | — |
| `tarifas_referencia_aereas` | `fuente_normativa` | `string` | — | — |
| `tarifas_referencia_aereas` | `origen_ciudad` | `string` | — | — |
| `tarifas_referencia_aereas` | `origen_iata` | `string` | — | — |
| `tarifas_referencia_aereas` | `tmr_bob` | `number` | — | — |
| `tarifas_referencia_aereas` | `valor_billete_bob` | `number` | [tmr_dua_bob.md](tmr_dua_bob.md) | — |
| `toponimos_transporte_a_ine_dpa` | `cardinality` | `string` | — | — |
| `toponimos_transporte_a_ine_dpa` | `rule_ref` | `string` | — | — |
| `toponimos_transporte_a_ine_dpa` | `source_code` | `string` | — | — |
| `toponimos_transporte_a_ine_dpa` | `target_code` | `string` | — | — |
| `toponimos_transporte_a_ine_dpa` | `valid_from` | `string` | — | — |
| `toponimos_transporte_a_ine_dpa` | `valid_to` | `string` | — | — |
| `vuelos_fids` | `AEROPUERTO` | `string` | — | — |
| `vuelos_fids` | `COD_COMENTARIO` | `string` | — | — |
| `vuelos_fids` | `CORRELATIVO` | `string` | — | — |
| `vuelos_fids` | `FECHA` | `string` | — | — |
| `vuelos_fids` | `FECHA_HORA` | `string` | — | — |
| `vuelos_fids` | `FECHA_HORA_FORMAT` | `string` | — | — |
| `vuelos_fids` | `HORA_ESTIMADA` | `string` | — | — |
| `vuelos_fids` | `HORA_REAL` | `string` | — | — |
| `vuelos_fids` | `IDDW_ITINERARIO` | `string` | — | — |
| `vuelos_fids` | `ID_EMPRESA` | `string` | — | — |
| `vuelos_fids` | `ID_ITINERARIO` | `string` | — | — |
| `vuelos_fids` | `NOMBRE_AEROLINEA` | `string` | — | — |
| `vuelos_fids` | `NRO_PUERTA` | `string` | — | — |
| `vuelos_fids` | `NRO_VUELO` | `string` | — | — |
| `vuelos_fids` | `OBSERVACION` | `string` | — | — |
| `vuelos_fids` | `OBSERVACION_INGLES` | `string` | — | — |
| `vuelos_fids` | `RUTA0` | `string` | — | — |
| `vuelos_fids` | `TIPO_OPERACION` | `string` | — | — |
| `vuelos_fids` | `aerolinea_normalizada` | `string` | — | — |
| `vuelos_fids` | `aeropuerto_canonico` | `string` | — | — |
| `vuelos_fids` | `aeropuerto_iata` | `string` | [aeropuerto_iata.md](aeropuerto_iata.md) | `dct:conformsTo` -> `/classifications/nodos_transporte.md`; `skos:exactMatch` -> `/classifications/nodos_transporte.md` |
| `vuelos_fids` | `codigo_ine_aeropuerto` | `string` | — | — |
| `vuelos_fids` | `codigo_ine_destino` | `string` | — | — |
| `vuelos_fids` | `codigo_ine_origen` | `string` | — | — |
| `vuelos_fids` | `es_cuarentena` | `boolean` | — | — |
| `vuelos_fids` | `estado_normalizado` | `string` | [estado_vuelo.md](estado_vuelo.md) | `dct:conformsTo` -> `/classifications/estados_vuelo_naabol.md`; `skos:exactMatch` -> `/classifications/estados_vuelo_naabol.md` |
| `vuelos_fids` | `fecha_consulta` | `string` | — | — |
| `vuelos_fids` | `motivo_cuarentena` | `string` | [motivo_cuarentena.md](motivo_cuarentena.md) | — |
| `vuelos_fids` | `ruta_raw` | `string` | [ruta_raw_naabol.md](ruta_raw_naabol.md) | `skos:closeMatch` -> `/classifications/departamentos_ine_dpa.md` |
| `vuelos_pasajes` | `categoria_cabina` | `string` | — | — |
| `vuelos_pasajes` | `categoria_normalizada` | `string` | [categoria_cabina.md](categoria_cabina.md) | `dct:conformsTo` -> `/classifications/categorias_cabina.md`; `skos:exactMatch` -> `/classifications/categorias_cabina.md` |
| `vuelos_pasajes` | `codigo_empresa` | `string` | — | — |
| `vuelos_pasajes` | `codigo_ine_destino` | `string` | — | — |
| `vuelos_pasajes` | `codigo_ine_origen` | `string` | [codigo_ine_departamento.md](codigo_ine_departamento.md) | `dct:conformsTo` -> `/classifications/departamentos_ine_dpa.md`; `dct:conformsTo` -> `ine-dpa:departamentos`; `skos:exactMatch` -> `/classifications/departamentos_ine_dpa.md` |
| `vuelos_pasajes` | `corredor` | `string` | [corredor_id.md](corredor_id.md) | `dct:conformsTo` -> `/classifications/corredores_transporte.md`; `skos:exactMatch` -> `/classifications/corredores_transporte.md` |
| `vuelos_pasajes` | `destino_codigo` | `string` | — | — |
| `vuelos_pasajes` | `destino_nombre` | `string` | — | — |
| `vuelos_pasajes` | `detalles_vehiculo` | `string` | — | — |
| `vuelos_pasajes` | `empresa_aerolinea` | `string` | — | — |
| `vuelos_pasajes` | `es_cuarentena` | `boolean` | — | — |
| `vuelos_pasajes` | `es_escala` | `boolean` | — | — |
| `vuelos_pasajes` | `escalas_duracion` | `string` | — | — |
| `vuelos_pasajes` | `fecha_consulta` | `string` | — | — |
| `vuelos_pasajes` | `fecha_hora_llegada` | `string` | — | — |
| `vuelos_pasajes` | `fecha_hora_salida` | `string` | — | — |
| `vuelos_pasajes` | `fecha_salida` | `date` | — | — |
| `vuelos_pasajes` | `modo_transporte` | `string` | [modo_transporte.md](modo_transporte.md) | `dct:conformsTo` -> `/classifications/modos_transporte.md`; `skos:exactMatch` -> `/classifications/modos_transporte.md` |
| `vuelos_pasajes` | `motivo_cuarentena` | `string` | — | — |
| `vuelos_pasajes` | `numero_escalas` | `integer` | — | — |
| `vuelos_pasajes` | `numero_vuelo_bus` | `string` | — | — |
| `vuelos_pasajes` | `origen_codigo` | `string` | — | — |
| `vuelos_pasajes` | `origen_nombre` | `string` | — | — |
| `vuelos_pasajes` | `precio_bob` | `number` | [tarifa_bob.md](tarifa_bob.md) | — |
| `vuelos_pasajes` | `precio_max_bob` | `number` | — | — |
| `vuelos_pasajes` | `precio_minimo_bob` | `number` | — | — |
| `vuelos_pasajes` | `sin_tarifa_publicada` | `boolean` | — | — |
| `vuelos_pasajes` | `tipo_transporte` | `string` | — | — |
