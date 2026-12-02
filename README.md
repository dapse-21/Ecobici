# Análisis de la demanda y el balance del sistema Ecobici

Primer prototipo del pipeline de datos descrito en el reporte de diseño: identifica cuándo y
dónde se concentra la demanda de Ecobici y qué cicloestaciones tienen un desbalance recurrente
entre retiros y arribos. Procesa los viajes con **PySpark en modo local**, separa los datos en
capas (raw, clean, quarantine y curated) y produce los indicadores K1–K3 y las gráficas G1–G3.

> Mientras no se tengan los datos reales (el portal de Ecobici está en mantenimiento), el
> prototipo incluye un generador de **datos sintéticos** con la misma estructura y con errores
> sembrados a propósito. Las cifras que produce sirven sólo para probar el pipeline.

## Cómo correrlo

Desde la raíz del proyecto (en Codespaces, en la terminal):

```bash
./run.sh
```

No hay que instalar nada antes ni configurar `JAVA_HOME`. La primera vez (unos 3 minutos)
`run.sh` prepara dentro del proyecto todo lo que necesita y no toca el sistema:

- **Python 3.11 propio** en `.venv/`, creado con [uv](https://docs.astral.sh/uv/). Si el equipo
  no tiene Python 3.11, uv lo descarga en `.herramientas/`. Da igual qué Python esté instalado.
- **Java 17 propio**, instalado como dependencia de Python (paquete `jdk4py`). Spark usa siempre
  ese Java; un `JAVA_HOME` de otra versión o que apunte a una carpeta inexistente se ignora.
- Las bibliotecas de `requirements.txt` (se reinstalan sólo si ese archivo cambia).

Las siguientes veces arranca directo. Si `data/raw/viajes/` no tiene CSV, usa datos sintéticos.

| Comando | Qué hace |
|---|---|
| `./run.sh` | Corre todo el pipeline |
| `./run.sh --sinteticos` | Regenera los datos sintéticos y corre todo |
| `./run.sh --desde 3` | Corre a partir del paso 3 (útil tras cambiar una regla de limpieza) |
| `./run.sh --verificar` | Sólo prepara el entorno y muestra las versiones de Python y Java |
| `./run.sh pruebas` | Corre las pruebas |

Si algo del entorno se dañó, borra `.venv/` y `.herramientas/` y vuelve a ejecutar `./run.sh`.

El resultado principal es `data/curated/figuras/tablero.html` (indicadores y gráficas
interactivas, sin conexión). Las versiones PNG para el artículo quedan en la misma carpeta.

### Datos reales

Coloca los CSV mensuales de Ecobici en `data/raw/viajes/` y el GeoJSON del SIEG en
`data/raw/estaciones/`, revisa `config/params.yaml` (ver *Parámetros*) y ejecuta `./run.sh`.

### Pasos individuales

Cada paso también se puede correr solo con el Python del proyecto, por ejemplo
`.venv/bin/python src/03_limpieza.py`. Los pasos, en orden: `00_datos_sinteticos` (opcional),
`01_descarga`, `02_calidad`, `03_limpieza`, `04_estaciones`, `05_integracion`, `06_analitica` y
`07_visualizacion`. Los que usan Spark comprueban al iniciar que Python sea 3.11 o 3.12 y que
haya un Java compatible, y si no, se detienen con un mensaje que lo explica.

## Flujo de datos

```
raw/viajes/*.csv ──┐                                    ┌─> clean/viajes ──┐
raw/estaciones/    │ 01 manifiesto (SHA-256)            │                   │
  *.geojson ───────┤ 02 diagnóstico de calidad  03 ─────┤                   ├─ 05 broadcast join ─> clean/viajes_integrados
                   │                                    └─> quarantine/     │                          │
                   └─ 04 lectura NoSQL ─> clean/estaciones ────────────────┘                          │
                                                                                                       v
                          07 tablero + G1–G3  <──  curated/ (Parquet, kpis.json, estaciones.jsonl)  <── 06 R1, R2, R3
```

| Paso | Qué hace |
|---|---|
| `01_descarga` | Descarga las fuentes configuradas y registra origen, fecha, tamaño y hash SHA-256 de cada archivo en `data/raw/manifiesto.json`. La capa raw nunca se modifica. |
| `02_calidad` | Mide completitud, validez, unicidad, consistencia e integridad temporal (Tabla 3) y lo guarda en `reportes/calidad.json`. |
| `03_limpieza` | Las 8 etapas de la Tabla 5: lectura con esquema declarado, unificación de nombres de columna, tipado de fechas, derivación, validación con `motivo_rechazo`, deduplicación, separación y escritura en Parquet particionado por año y mes. Ningún registro se elimina: los rechazados van a la cuarentena. |
| `04_estaciones` | Lee el GeoJSON con esquema en lectura (`multiLine`, `PERMISSIVE`), lo aplana con `explode(features)` y aplica las reglas del catálogo: id único, geometría no nula y coordenadas dentro de la CDMX. |
| `05_integracion` | Normaliza ids, mide la integridad referencial con un *left anti join* y enlaza cada viaje con su estación de retiro y de arribo mediante *broadcast join*. Verifica que la unión no cambie el número de viajes. |
| `06_analitica` | Con Spark SQL: R1 (matriz 7 × 24), R2 (IDB diario y desbalance recurrente), R3 (laborables contra fines de semana), K1–K3 y un documento JSON Lines por estación. |
| `07_visualizacion` | Tablero HTML con K1–K3, G1 (mapa de calor), G2 (desbalance por estación, escala azul–naranja) y G3 (perfiles horarios), en Plotly y Matplotlib. |

## Parámetros

Todo lo que condiciona los resultados está en `config/params.yaml`: periodo, umbrales de duración
(1 a 180 min) y edad (16 a 90 años), umbral del IDB (0.2), movimientos mínimos por día (10),
proporción de días para considerar un desbalance recurrente (0.5), días festivos, límites de la
CDMX, nombres de los atributos del GeoJSON y cifras oficiales de referencia.

Antes de usar los datos reales hay que revisar en `params.yaml`:

- `estaciones.campo_id` y `estaciones.campo_nombre`: los nombres de los atributos de la capa del
  SIEG (el prototipo supone `num_cicloe` y `nombre`). `reportes/esquema_estaciones.json` muestra
  el esquema inferido; puede fijarse con `estaciones.esquema_fijo`.
- `referencia_oficial`: la cifra oficial de viajes de 2024 (anual o por mes) para la verificación
  de integridad temporal (diferencia máxima de 5 %).
- Si algún mes trae un encabezado nuevo, se agrega su equivalencia en `SINONIMOS`
  (`src/ecobici/limpieza.py`); el paso 3 se detiene con un mensaje claro si falta una columna.

## Estructura

```
├── README.md
├── .devcontainer/             Configuración opcional de Codespaces
├── requirements.txt
├── run.sh                     Prepara el entorno y ejecuta todo (punto de entrada)
├── run_pipeline.py            Ejecuta los pasos 01 a 07 en orden
├── config/params.yaml         Periodo, umbrales y rutas
├── src/
│   ├── 00_datos_sinteticos.py … 07_visualizacion.py   Puntos de entrada de cada paso
│   └── ecobici/               Implementación (un módulo por paso)
├── tests/                     Pruebas con pytest
├── docs/diccionario_datos.md  Columnas de cada capa y salida
└── data/                      raw, clean, quarantine, curated (no se versiona)
```

## Alcance del prototipo

Fuera de alcance por ahora: streaming, bases de datos o servicios en la nube, modelos
predictivos, notebooks y la validación por trimestre. Los criterios de decisión siguen el
reporte de diseño; las decisiones propias del prototipo son:

- Las copias de un registro duplicado se marcan como `duplicado` en la cuarentena en lugar de
  descartarse (equivale a `dropDuplicates()`, pero queda auditable).
- Si dos documentos del catálogo comparten id, ambos van a la cuarentena, porque no se puede
  saber cuál es el correcto.
- K3 se calcula sobre las estaciones con al menos un día de 10 o más movimientos.
- G2 dibuja las estaciones en un plano de longitud y latitud, sin mapa base, para que el tablero
  funcione sin conexión.
