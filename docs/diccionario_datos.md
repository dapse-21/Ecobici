# Diccionario de datos

## Capa clean: `data/clean/viajes/` (Parquet, particionado por `anio` y `mes`)

| Columna | Tipo | Descripción |
|---|---|---|
| `genero` | texto | Género del usuario en mayúsculas; `sin dato` si viene vacío |
| `edad` | entero | Edad del usuario; nulo si viene vacía o fuera de 16 a 90 años |
| `bici` | texto | Identificador de la bicicleta |
| `estacion_retiro`, `estacion_arribo` | texto | Identificador de la cicloestación, sin espacios ni ceros a la izquierda |
| `ts_retiro`, `ts_arribo` | timestamp | Fecha y hora completas de retiro y arribo (hora de la Ciudad de México) |
| `duracion_min` | doble | Minutos entre retiro y arribo |
| `fecha` | fecha | Día del retiro |
| `hora` | entero | Hora del retiro (0 a 23) |
| `dia_semana` | entero | 1 = lunes … 7 = domingo |
| `tipo_dia` | texto | `laborable`, `fin_de_semana` o `festivo` (descanso obligatorio entre semana, art. 74 LFT) |
| `archivo_origen` | texto | Archivo CSV de la capa raw del que proviene el registro (linaje) |
| `anio`, `mes` | entero | Periodo del archivo de origen (columnas de partición) |

`data/clean/viajes_integrados/` agrega `nombre_*`, `lon_*` y `lat_*` de las estaciones de retiro
y arribo, y `enlazado` (verdadero si ambas existen en el catálogo del SIEG).

## Cuarentena: `data/quarantine/viajes/`

Las mismas columnas más `huella` (SHA-256 de los campos originales) y `motivo_rechazo`, con el
primer criterio incumplido: `sin_estacion_retiro`, `sin_estacion_arribo`,
`fecha_hora_retiro_invalida`, `fecha_hora_arribo_invalida`, `fuera_de_periodo`,
`duracion_menor_al_minimo`, `duracion_mayor_al_maximo` o `duplicado`.

## Estaciones: `data/clean/estaciones/` y `data/quarantine/estaciones/`

| Columna | Descripción |
|---|---|
| `estacion_id` | Identificador normalizado (atributo `campo_id` de `params.yaml`) |
| `nombre` | Nombre de la cicloestación (atributo `campo_nombre`) |
| `lon`, `lat` | Coordenadas, en el orden del RFC 7946 |
| `atributos` | Todos los atributos de `properties`, como JSON |
| `motivo_rechazo` | Sólo en cuarentena: `sin_identificador`, `identificador_repetido`, `sin_geometria` o `fuera_de_cdmx` |

## Capa curated: `data/curated/`

| Salida | Contenido |
|---|---|
| `r1_demanda_dia_hora/` | R1. Matriz 7 × 24: `viajes`, `n_dias` y `promedio_viajes` por día y hora |
| `actividad/` | Retiros, arribos y actividad total por estación |
| `idb_diario/` | R2. Retiros, arribos e IDB por estación y día |
| `desbalance/` | R2. Días evaluados, días con desbalance, IDB promedio y `recurrente` por estación |
| `r3_tipo_dia/` | R3. Viajes, días, promedio por día y duración mediana por tipo de día |
| `r3_perfil_horario/` | R3. Porcentaje de los viajes del día en cada hora, por tipo de día |
| `estaciones.jsonl` | Un documento por estación: ubicación, actividad, perfil horario y desbalance |
| `reportes/calidad.json` | Diagnóstico de las seis dimensiones de la Tabla 3 |
| `reportes/estaciones.json` | Resultado de las reglas del catálogo |
| `reportes/esquema_estaciones.json` | Esquema inferido del GeoJSON (para fijarlo en `params.yaml`) |
| `reportes/integracion.json` | Integridad referencial y verificación de conteos |
| `reportes/kpis.json` | Indicadores K1, K2 y K3 y verificaciones de validez |
| `reportes/consultas_nosql.json` | Carga en MongoDB y resultados de las consultas C1, C2 y C3 |
| `figuras/` | `tablero.html` (Plotly) y G1–G3 en HTML y PNG |

## Base documental: MongoDB, base `ecobici`

| Colección | Documento |
|---|---|
| `estaciones` | Uno por cicloestación (`_id` = `estacion_id`): `nombre`, `ubicacion` (GeoJSON Point), `actividad` {`retiros`, `arribos`, `total`}, `perfil_horario` (arreglo de {`hora`, `retiros`, `arribos`}) y `desbalance` {`idb_promedio`, `dias_evaluados`, `dias_desbalance`, `recurrente`} |
| `indicadores` | Documento `ultima_ejecucion` con K1, K2, K3 y sus verificaciones |

Índices: (`desbalance.recurrente`, `actividad.total`), `perfil_horario.hora` y `ubicacion` (2dsphere).
Resultados de las consultas C1–C3 y de la verificación de carga: `reportes/consultas_nosql.json`.
