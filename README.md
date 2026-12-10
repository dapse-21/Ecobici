# Análisis de la demanda y el balance del sistema Ecobici

Ecobici, el sistema de bicicletas compartidas de la Ciudad de México, registró más de 22 millones
de viajes en 2024. Su demanda no se reparte de manera uniforme: según la hora, la zona y el tipo de
día, algunas cicloestaciones se quedan sin bicicletas cuando alguien quiere retirar una y otras se
saturan cuando alguien quiere devolverla. Este desbalance entre retiros y arribos afecta
directamente la calidad del servicio y su detección exige procesar decenas de millones de registros.

El proyecto responde tres preguntas:

- **Principal:** ¿cuándo y dónde se concentra la demanda?
- **Secundaria 1:** ¿qué cicloestaciones presentan un desbalance recurrente entre retiros y arribos?
- **Secundaria 2:** ¿cómo cambia el uso entre días laborables y fines de semana?

Para ello, el pipeline integra los viajes de Ecobici (CSV mensuales) con el catálogo de
cicloestaciones del SIEG (GeoJSON) y los procesa con **PySpark** en capas raw, clean, quarantine y
curated:

1. **Descarga** de las fuentes con registro de origen y hash SHA-256 de cada archivo.
2. **Diagnóstico de calidad**: completitud, validez, unicidad, consistencia e integridad temporal.
3. **Limpieza** en ocho etapas; los registros rechazados se conservan en cuarentena con su motivo.
4. **Lectura del catálogo** con esquema en lectura y reglas propias (id único, geometría, límites
   de la CDMX).
5. **Integración** de viajes y estaciones mediante *broadcast join*, con medición de la integridad
   referencial.
6. **Analítica con Spark SQL**: demanda por día y hora (R1), índice de desbalance
   IDB = (R − A) / (R + A) por estación y día (R2) y comparación por tipo de día (R3), con los
   indicadores K1 a K3.
7. **Base documental MongoDB**: carga de un documento por cicloestación (actividad, perfil horario y
   desbalance) y tres consultas: estaciones prioritarias para redistribución, estaciones con más
   retiros en una hora dada y una agregación que clasifica las estaciones por su IDB.
8. **Visualización**: tablero HTML con los indicadores y las gráficas G1 (mapa de calor día × hora),
   G2 (desbalance por cicloestación) y G3 (perfiles horarios), además de sus versiones PNG.

## Cómo correrlo

### Requisitos

- Linux o macOS (en Windows, usar GitHub Codespaces o WSL).
- `git` y conexión a internet la primera vez, para descargar dependencias.
- No hace falta instalar Python, Java, Spark ni MongoDB: `run.sh` prepara todo dentro de la
  carpeta del proyecto.

### Pasos

1. Abrir el proyecto:
   - **Opción A, GitHub Codespaces (recomendada):** en la página del repositorio, *Code* →
     *Codespaces* → *Create codespace on main*, y esperar a que abra la terminal.
   - **Opción B, equipo local:**
     ```bash
     git clone https://github.com/dapse-21/Ecobici.git
     cd Ecobici
     ```
2. Ejecutar el pipeline desde la raíz del proyecto:
   ```bash
   ./run.sh
   ```
   Si aparece `Permission denied`, dar permiso de ejecución una vez con `chmod +x run.sh`.
3. Esperar a que termine. La primera ejecución tarda unos minutos porque crea el entorno
   (`.venv/` y `.herramientas/`) e instala las dependencias; las siguientes arrancan directo. En la
   terminal se ve cada paso, del `01_descarga` al `08_visualizacion`, y al final un resumen con los
   indicadores K1, K2 y K3.
4. Revisar los resultados:

   | Archivo | Contenido |
   |---|---|
   | `data/curated/figuras/tablero.html` | Tablero con indicadores, gráficas G1–G3 y consulta C1 (abrir en el navegador) |
   | `data/curated/figuras/*.png` | Gráficas G1–G3 en imagen |
   | `data/curated/reportes/kpis.json` | Indicadores K1–K3 y verificaciones |
   | `data/curated/reportes/consultas_nosql.json` | Carga en MongoDB y resultados de C1, C2 y C3 |
   | `data/curated/reportes/calidad.json` | Diagnóstico de calidad |

   En Codespaces, para ver el tablero: clic derecho sobre `tablero.html` → *Download*, y abrirlo en
   el navegador.

### Otras opciones

| Comando | Qué hace |
|---|---|
| `./run.sh pruebas` | Corre las pruebas automáticas |
| `./run.sh --desde 3` | Vuelve a correr a partir del paso 3 (por ejemplo, tras cambiar una regla de limpieza) |
| `./run.sh --verificar` | Sólo prepara el entorno y muestra las versiones de Python y Java |
| `MONGO_URI=mongodb://host:27017 ./run.sh` | Usa un servidor de MongoDB existente en lugar del local |

Si el entorno se daña, borrar las carpetas `.venv/` y `.herramientas/` y volver a ejecutar
`./run.sh`.

## Parámetros

Todo lo que condiciona los resultados está en `config/params.yaml`: periodo, umbrales de duración
(1 a 180 min) y edad (16 a 90 años), umbral del IDB (0.2), movimientos mínimos por día (10),
proporción de días para considerar un desbalance recurrente (0.5), días festivos, límites de la
CDMX, nombres de los atributos del GeoJSON, cifras oficiales de referencia y la conexión a MongoDB.

- `fuentes`: direcciones de descarga de los CSV de viajes y del GeoJSON de estaciones.
- `estaciones.campo_id` y `estaciones.campo_nombre`: nombres de los atributos de la capa del SIEG.
  `reportes/esquema_estaciones.json` muestra el esquema inferido; puede fijarse con
  `estaciones.esquema_fijo`.
- `referencia_oficial`: cifra oficial de viajes de 2024 (anual o por mes) para la verificación de
  integridad temporal (diferencia máxima de 5 %).
- `nosql`: base de datos, puerto del servidor local, versión de MongoDB, hora que usa la consulta C2
  y número de estaciones por consulta. Con `uri` (o la variable `MONGO_URI`) se usa un servidor
  existente; si no, se inicia uno local con los datos en `data/nosql/`.
- Si algún mes trae un encabezado nuevo, se agrega su equivalencia en `SINONIMOS`
  (`src/ecobici/limpieza.py`).

## Estructura

```
├── README.md
├── .devcontainer/             Configuración de Codespaces
├── requirements.txt           Dependencias con versiones fijas
├── run.sh                     Prepara el entorno y ejecuta todo (punto de entrada)
├── run_pipeline.py            Ejecuta los pasos 01 a 08 en orden
├── config/params.yaml         Periodo, umbrales, rutas y conexión a MongoDB
├── src/
│   ├── 01_descarga.py         Descarga, registro de origen y hash
│   ├── 02_calidad.py          Diagnóstico de calidad
│   ├── 03_limpieza.py         Limpieza y cuarentena
│   ├── 04_estaciones.py       Lectura del GeoJSON de cicloestaciones
│   ├── 05_integracion.py      Unión de viajes y cicloestaciones
│   ├── 06_analitica.py        Resultados R1, R2, R3 e indicadores K1–K3
│   ├── 07_nosql.py            Carga en MongoDB y consultas C1–C3
│   ├── 08_visualizacion.py    Tablero y gráficas G1–G3
│   └── ecobici/               Implementación (un módulo por paso)
├── tests/                     Pruebas con pytest
├── docs/diccionario_datos.md  Columnas de cada capa, colecciones y salidas
└── data/                      raw, clean, quarantine, curated y nosql (no se versiona)
```
