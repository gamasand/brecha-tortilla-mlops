# Pronóstico de la brecha de precios de la tortilla en México

Al cerrar un mes, ¿cuál será la brecha mediana entre el precio de la tortilla en tortillerías y en autoservicios el mes siguiente, en pesos por kilo, entre las localidades del país?

Este proyecto adapta el análisis de [`proyectortillas.ipynb`](nb/proyectortillas.ipynb) a un flujo reproducible. La estructura sigue Cookiecutter Data Science con el paquete bajo `src/`, como en el curso. [Cookiecutter Data Science](https://cookiecutter-data-science.drivendata.org/).

El artículo [¿Dónde compras tus tortillas?](https://medium.com/@GamaSand/d%C3%B3nde-compras-tus-tortillas-291e5b8f47fd) reúne los resultados del análisis y muestra cómo reproducir el pronóstico y el tablero.

## 1. Definición del problema y diseño

El usuario previsto es un analista de un observatorio o programa de seguimiento de precios. Al cierre de cada mes, consulta la brecha esperada para el siguiente, identifica cuántas localidades y pares de precios respaldan el dato y revisa el error cuando llega el mes observado. Puede elegir una ventana histórica para estudiar cómo funcionan ambos métodos en periodos con cambios distintos. La brecha representa a las localidades cubiertas por la fuente en cada mes.

El sistema separa la evaluación histórica, la emisión del pronóstico y la comparación posterior con la observación. La preparación y el modelado usan un entorno fijado con `uv.lock`. Docker Compose ejecuta la publicación por lotes y sirve el tablero local.

```mermaid
flowchart LR
    Fuente["CSV de precios y corte"] --> Datos["Validación, pares y serie mensual"]
    Datos --> Evaluacion["Evaluación temporal"]
    Datos --> Lote["Pronóstico por lotes"]
    Evaluacion --> Evidencia["Métricas y pronósticos históricos"]
    Lote --> Version["Pronóstico versionado"]
    Version --> Tablero["Tablero Dash"]
    Datos --> Tablero
    Datos --> Monitoreo["Observación posterior y errores"]
    Version --> Monitoreo
    Monitoreo --> Revision["Revisión del candidato"]
    Revision --> Evaluacion
```

### Estructura del proyecto

```text
brecha-tortilla-mlops/
├── README.md
├── pyproject.toml
├── uv.lock
├── Dockerfile
├── compose.yaml
├── .github/workflows/ci.yml         # Pruebas y arranque automatizados
├── data/                            # Datos y resultados locales excluidos de Git
│   ├── tortilla_prices.csv
│   ├── iter_00_cpv2020_csv.zip      # Localidades de INEGI para la libreta
│   ├── serie_mensual.csv
│   ├── calidad.json
│   ├── metricas_modelos.json
│   └── predicciones_modelos.csv
├── models/                          # Versiones e historial locales
│   ├── actual.json
│   ├── <id_version>.json
│   ├── fallos.jsonl
│   └── monitoreo.json
├── nb/
│   └── proyectortillas.ipynb
├── src/brecha_tortilla_mlops/        # Preparación, modelos, servicio y seguimiento
└── tests/
```

<a id="1-preparar-los-datos"></a>

## 2. Preparación de datos e ingeniería de características

1. En la raíz del proyecto, instala el entorno con Python 3.14 y `uv`. El entorno se verificó con Python 3.14.10 y `uv` 0.13.6. Los comandos siguientes están escritos para Git Bash.

   ```bash
   uv sync --locked
   ```

2. Usa `data/tortilla_prices.csv`. Si partes de un clon nuevo, descarga el archivo desde la ficha del conjunto y guárdalo directamente en `data/`. La instantánea del cotejo histórico tiene 313 230 filas y observaciones del **2007-01-10 al 2026-04-17**. La huella identifica la copia local y el número de revisión en Kaggle queda por confirmar. [Conjunto de Rick Chavelas en Kaggle](https://www.kaggle.com/datasets/richave/tortilla-prices-in-mexico/data) · [Origen de los precios en SNIIM](https://www.economia-sniim.gob.mx/tortilla.asp).

3. Ejecuta la preparación con el corte inclusivo y la huella de la instantánea original.

   ```bash
   uv run --locked python -m brecha_tortilla_mlops.cli --csv data/tortilla_prices.csv --corte 2026-04-17 --sha256-esperado a172a7197ced61e265259e22c1e0af35d21c2b33ec1421d4a6646e9a0c7d6843
   ```

El comando imprime el total de pares y guarda ambos resultados directamente en `data/`. Para otra instantánea, usa su huella o deja que el comando la registre. Con `--salida` puedes dirigir una corrida a otra carpeta.

| Archivo | Contenido |
| --- | --- |
| `serie_mensual.csv` | Mes, brecha mediana en MXN/kg, localidades y combinaciones observadas, localidades con pares, pares válidos y cierre de calendario. |
| `calidad.json` | Huellas del CSV y de la serie, corte, rango observado, filas incluidas y excluidas, faltantes, precios no positivos y totales de cobertura. |

La preparación valida las siete columnas de origen, fechas, canales y unicidad por lugar, día y canal después de normalizar los nombres. Cuenta como válido un par con precio positivo en ambos canales. Calcula tortillería menos autoservicio, toma la mediana de esas diferencias diarias dentro de cada localidad y mes y luego la mediana entre localidades. Cada localidad con pares pesa igual en la segunda mediana.

[`modelos.py`](src/brecha_tortilla_mlops/modelos.py) construye las variables sobre un calendario mensual continuo. Incluye las brechas de hace uno y doce meses, la mediana de los cambios de los doce meses anteriores, rezagos del cambio, tendencias y términos estacionales. La evaluación, el pronóstico publicado y la simulación reutilizan las mismas definiciones para las variables de cada método. El mes con información insuficiente conserva su posición en el calendario y su brecha se trata como faltante al modelar.

### Libreta de referencia

```bash
uv run --locked --group notebook jupyter lab
```

Abre [`nb/proyectortillas.ipynb`](nb/proyectortillas.ipynb). La libreta lee el CSV de precios y `iter_00_cpv2020_csv.zip` directamente de `data/`. Coloca ahí el ZIP tal como se descarga para generar los mapas. [Censo de Población y Vivienda 2020 del INEGI](https://www.inegi.org.mx/programas/ccpv/2020/#Microdatos).

<a id="2-evaluar-los-modelos"></a>

## 3. Experimentación y entrenamiento

### Glosario

| Término | Qué significa en el tablero |
| --- | --- |
| Brecha de precios | Precio en tortillería menos precio en autoservicio, en MXN por kilo. Se toma la mediana por localidad y luego la mediana entre localidades. |
| Persistencia | Pronostica que la brecha del mes siguiente será igual a la del último mes cerrado. Si marzo cerró en 10.90 MXN/kg, pronostica 10.90 para abril. |
| Mediana amortiguada | A la última brecha le suma una fracción de la mediana de los cambios mensuales de los últimos doce meses. Con una mediana de cambios de 0.055 MXN/kg y factor 0.50, suma 0.0275 al 10.90 de marzo y pronostica 10.9275 para abril. |
| Error absoluto | Distancia entre el pronóstico y la brecha observada del mismo mes. En el tablero se calcula cuando hay un cierre con datos suficientes. |

Se comparó la persistencia con la regresión lineal de la libreta, tres factores de amortiguación para la mediana de cambios mensuales, Ridge y gradient boosting por histogramas. Ridge y boosting estiman cuánto cambia la brecha respecto al mes anterior. Los factores de amortiguación comparados fueron 0.25, 0.50 y 0.75. Los parámetros de Ridge y boosting están fijados en [`modelos.py`](src/brecha_tortilla_mlops/modelos.py).

Con la serie y el informe de calidad generados, ejecuta la evaluación desde la raíz del proyecto.

```bash
uv run --locked python -m brecha_tortilla_mlops.cli_evaluacion
```

El comando coteja la huella de la serie con `calidad.json`. Guarda en `data/metricas_modelos.json` las fechas, los parámetros, el MAE sin redondear y la procedencia de los datos. `data/predicciones_modelos.csv` conserva el mes, el método, el pronóstico, la observación y el error de cada comparación. La corrida operativa añade las huellas del código y del entorno a la versión que se publica.

## 4. Validación y pruebas

Cada pronóstico usa información disponible hasta el mes anterior. Las fechas de validación avanzan cronológicamente con una ventana de entrenamiento creciente. La imputación y el escalamiento de Ridge se ajustan dentro de cada ventana, con los datos de entrenamiento.

| Periodo | Diseño |
| --- | --- |
| 2016–2023 | 93 pronósticos a un mes. Se amplía la ventana, se vuelven a ajustar los modelos y se elige al candidato mediante el MAE. |
| 2024–2025 | 24 meses comunes, con parámetros congelados en diciembre de 2023 y rezagos que se habrían observado al emitir cada pronóstico. La regresión original se ajusta con 189 meses. El periodo ya se había explorado en la libreta. |
| Enero–marzo de 2026 | Ensayo retrospectivo de tres meses con los mismos ajustes congelados. Abril sigue abierto al corte de la fuente. |

Junio de 2020 se trata como faltante al modelar debido a su cobertura de 2 localidades y 26 pares. El calendario se conserva y la comparación común excluye los meses cuyo rezago de uno o doce meses depende de ese dato. La cobertura cambia entre meses y puede alterar la composición de las localidades que entran en la mediana.

| Método | MAE 2016–2023 | MAE 2024–2025 |
| --- | ---: | ---: |
| Persistencia | 0.1257 | **0.1739** |
| Regresión lineal original | 0.1394 | 0.2047 |
| Mediana amortiguada de 12 cambios, factor 0.50 | **0.1223** | 0.1830 |
| Ridge sobre cambios mensuales | 0.1288 | 0.1853 |
| Gradient boosting sobre cambios mensuales | 0.1487 | 0.1870 |

El error se mide en MXN/kg. La mediana con factor 0.50 obtuvo un MAE 2.7 % menor que la persistencia en la validación y 5.3 % mayor en 2024–2025. Por eso la persistencia sigue como método principal y la mediana queda como candidata. Los pronósticos registrados antes de los meses objetivo darán una comparación prospectiva para decidir si se cambia la configuración.

<a id="verificar-la-etapa"></a>

### Pruebas automatizadas

```bash
uv run --locked --group app python -m unittest discover -s tests -v
```

Los casos sintéticos verifican datos y cortes inválidos, integridad de los artefactos, pronósticos con los mismos meses, invariancia ante cambios posteriores, publicación repetible, conservación de la versión vigente ante fallos, respuestas del tablero y seguimiento de observaciones incompletas. Para cotejar también la instantánea histórica y las 232 medianas de la libreta, ejecuta las pruebas con su CSV.

```bash
BRECHA_TORTILLA_CSV=data/tortilla_prices.csv uv run --locked --group app python -m unittest discover -s tests -v
```

| Comprobación con el CSV original | Resultado |
| --- | ---: |
| Filas | 313 230 |
| Localidades observadas | 56 |
| Precios faltantes y ceros | 6 574 y 1 |
| Pares válidos | 152 613 |
| Combinaciones de lugar y día sin par válido | 4 688 |
| Medianas mensuales reproducidas | 232 de 232 |
| Junio de 2020 | 2 localidades y 26 pares válidos |
| Marzo de 2026 | 54 localidades y 648 pares válidos |
| Abril de 2026 hasta el día 17 | 54 localidades y 327 pares válidos |

<a id="4-ejecutar-el-tablero-con-docker-compose"></a>

## 5. Empaquetado y despliegue (CI/CD/CT)

El [Dockerfile](Dockerfile) fija las imágenes base y usa las dependencias de `uv.lock`. [Docker Compose](compose.yaml) ejecuta dos servicios con la misma imagen. `pronosticar` prepara los datos y publica el resultado por lotes en un volumen. En la misma corrida prepara la serie y su informe de calidad para el corte de observación y los guarda en el volumen compartido. Al terminar correctamente, Compose inicia `dashboard`, que sirve Dash y expone su disponibilidad en `/healthz`. La carpeta local `data/` se monta en modo de lectura.

| Práctica | Implementación |
| --- | --- |
| CI, integración continua | GitHub Actions construye la imagen y ejecuta las pruebas y una comprobación de arranque con datos sintéticos en cada push y pull request. |
| CD, entrega continua | El flujo de etiquetas `v*` publica una imagen en GHCR después de que pasen las pruebas y la comprobación de arranque. Compose permite reproducir la entrega local con la configuración del repositorio. |
| CT, entrenamiento y revisión continuos | Cuando llega una nueva instantánea o empeora el desempeño, la evaluación cronológica y la revisión prospectiva se pueden repetir con los comandos del proyecto. El dictamen guía una decisión explícita sobre qué publicar. |

<a id="3-generar-y-versionar-el-pronóstico"></a>

### Generar y versionar el pronóstico

Para reproducir la emisión retrospectiva al cierre de marzo de 2026, ejecuta el siguiente comando. Prepara la serie del corte en memoria y conserva los resultados previos de preparación y evaluación en `data/`.

```bash
uv run --locked python -m brecha_tortilla_mlops.cli_pronostico --corte 2026-03-31 --sha256-esperado a172a7197ced61e265259e22c1e0af35d21c2b33ec1421d4a6646e9a0c7d6843
```

El mes objetivo es **abril de 2026**. El resultado esperado es **10.9000 MXN/kg** con persistencia y **10.9275 MXN/kg** con la mediana amortiguada. El corte de marzo incluye 54 localidades y 648 pares, con últimas observaciones el día 30. Las 756 filas de abril quedan fuera del cálculo.

Cada corrida válida guarda los dos pronósticos y sus parámetros en `models/<id_version>.json` y actualiza `models/actual.json`. La versión registra corte, mes objetivo, estado de los modelos, cobertura, huellas de datos y código, commit y estado de Git cuando están disponibles, y fecha del primer registro UTC. Repetir una corrida con la misma entrada, código y entorno conserva el identificador y los bytes. Ante un fallo, la versión vigente sigue disponible y el error se registra en `models/fallos.jsonl`. Con el CSV de referencia, el corte del 30 de abril falla porque la fuente termina el día 17, fuera de la ventana de siete días que se exige al cerrar el mes base.

### Arrancar y usar el tablero

Con Docker Desktop abierto y `data/tortilla_prices.csv` disponible, ejecuta estos comandos desde la raíz.

```bash
docker compose up --build --detach --wait
docker compose ps --all
```

Abre el [tablero de la brecha de precios](http://127.0.0.1:8050). El corte predeterminado del pronóstico es el 31 de marzo de 2026 y el de observación es el 17 de abril. El tablero muestra el corte y la cobertura del mes base junto con los dos métodos.

En **Simular un periodo**, elige el primer y el último mes de la ventana y pulsa **Calcular pronóstico**. La ventana incluye ambos extremos y el objetivo siempre es el siguiente mes calendario. El candidato necesita al menos seis cambios válidos entre meses consecutivos dentro de los últimos doce meses. Con el último mes fijo, la persistencia repite ese valor. El inicio altera el cálculo de la candidata si recorta alguno de los doce cambios recientes. Los meses previos a esa ventana amplían el contexto visible en la gráfica. El tablero calcula los errores con la observación si el mes objetivo cumple el cierre y tiene una brecha válida. Los meses incompletos quedan pendientes. La simulación usa `serie_mensual.csv` y su `calidad.json`. Compose los prepara a partir del CSV original al arrancar. La simulación se consulta aparte de la versión publicada.

Para cambiar el puerto en Git Bash, usa `PUERTO_TABLERO=8052 docker compose up --build --detach --wait`. Las variables `CORTE` y `CORTE_OBSERVACION` reciben fechas `AAAA-MM-DD`.

En **Pronóstico publicado**, `CORTE` determina la emisión que se publica y `CORTE_OBSERVACION` hasta qué fecha buscar su resultado. Con los cortes predeterminados, el objetivo es abril de 2026 y el CSV solo aporta datos hasta el 17 de abril. Por eso sigue pendiente. Mover la fecha de observación al 30 de abril requiere una instantánea con registros suficientes para confirmar el cierre. Los selectores de **Simular un periodo** se aplican a la simulación.

Para ver una emisión publicada con su resultado, arranca Compose con febrero como corte del pronóstico y marzo como corte de observación. Al recargar el tablero, marzo muestra 10.90 MXN/kg junto con ambos errores.

```bash
CORTE=2026-02-28 CORTE_OBSERVACION=2026-03-31 docker compose up --build --detach --wait
```

```bash
docker compose logs pronosticar dashboard
docker compose down
```

El volumen conserva las versiones de Docker al detener los servicios.

<a id="5-monitorear-un-pronóstico-publicado"></a>

## 6. Monitoreo y observabilidad

El servicio expone su disponibilidad en `/healthz`. `/metricas` devuelve un JSON con solicitudes y respuestas 4xx/5xx por ruta monitoreada, y los percentiles p50 y p95 de latencia de sus 256 solicitudes más recientes. Los contadores se guardan en memoria durante la ejecución. Los registros de Compose ayudan a identificar fallos de arranque o publicación.

```bash
curl --fail http://127.0.0.1:8050/healthz
curl --fail http://127.0.0.1:8050/metricas
docker compose logs pronosticar dashboard
```

El seguimiento de los pronósticos compara la versión archivada con las observaciones posteriores. Para reproducir marzo de 2026, el primer comando guarda una emisión al cierre de febrero. El segundo registra el estado pendiente y el tercero incorpora la observación de marzo.

```bash
uv run --locked python -m brecha_tortilla_mlops.cli_pronostico --corte 2026-02-28 --salida models/demo-marzo
uv run --locked python -m brecha_tortilla_mlops.cli_monitoreo --pronostico models/demo-marzo/actual.json --corte 2026-02-28
uv run --locked python -m brecha_tortilla_mlops.cli_monitoreo --pronostico models/demo-marzo/actual.json --corte 2026-03-31
```

Marzo cerró con **10.9000 MXN/kg** en 54 localidades y 648 pares.

| Modelo | Pronóstico (MXN/kg) | Error absoluto (MXN/kg) |
| --- | ---: | ---: |
| Persistencia | 10.8300 | 0.0700 |
| Mediana amortiguada | 10.8581 | 0.0419 |

Para consultar abril con el pronóstico vigente del cierre de marzo, ejecuta el comando siguiente. Sus 327 pares siguen registrados como cobertura parcial porque la fuente llega al día 17.

```bash
uv run --locked python -m brecha_tortilla_mlops.cli_monitoreo --corte 2026-04-17
```

`models/monitoreo.json` guarda los cortes, las versiones, las huellas, las observaciones y los errores. Repetir el mismo pronóstico con la misma observación evita duplicar el registro. El monitoreo de entradas vigila última fecha disponible, localidades, pares válidos, combinaciones sin par y precios faltantes. El aviso de cobertura señala una caída por debajo del 75 % de la mediana de los meses cerrados recientes comparables.

La señal de **deriva de datos** compara la mediana de los últimos tres cambios mensuales válidos con la de los doce anteriores. Avisa al alcanzar dos unidades de escala robusta, calculada con la desviación absoluta mediana y un mínimo de 0.05 MXN/kg. El informe de revisión señala una **posible deriva de concepto** si el MAE de los últimos tres meses prospectivos supera al de los seis anteriores por al menos el mayor de estos umbrales, 50 % del MAE previo y 0.05 MXN/kg. Para interpretar ese aviso se revisan la cobertura y los cambios de los datos. Una ventana corta se reporta como evidencia insuficiente.

## 7. Retroalimentación y reentrenamiento

Con una nueva instantánea, primero se incorpora la observación del mes objetivo al historial de la versión ya emitida. Con tres meses prospectivos puntuados se calcula el MAE reciente. Los ejercicios retrospectivos quedan identificados aparte. Para recomendar que la candidata sustituya a la persistencia, la revisión exige 12 meses prospectivos de la misma candidata, cobertura satisfactoria y al menos 5 % de reducción en el MAE sobre los mismos meses.

```mermaid
flowchart LR
    Nueva["Nueva observación mensual"] --> Historial["Puntuar la versión archivada"]
    Historial --> Revision["Revisar cobertura y MAE prospectivo"]
    Revision --> Decidir{"¿Hay evidencia para proponer un cambio?"}
    Decidir -->|Todavía no| Vigente["Conservar versión y continuar el monitoreo"]
    Decidir -->|Sí| Ajuste["Reevaluar parámetros y modelos"]
    Ajuste --> Pruebas["Repetir validación y pruebas"]
    Pruebas --> Publicar["Revisar y publicar una versión"]
    Publicar --> Historial
    Vigente --> Historial
```

Vuelve a evaluar los factores de amortiguación con la instantánea disponible.

```bash
uv run --locked python -m brecha_tortilla_mlops.cli_revision --corte 2026-04-17
```

El comando usa 24 cortes cronológicos elegibles para seleccionar el factor de la mediana y los 12 siguientes para comprobarlo en retrospectiva. Guarda la configuración evaluada, los resultados y el dictamen prospectivo en `models/revision.json`. La persistencia sigue como principal. Para registrar una configuración candidata en una carpeta separada, usa el identificador que propone la revisión en el argumento `--candidato`.

```bash
uv run --locked python -m brecha_tortilla_mlops.cli_pronostico --corte 2026-03-31 --candidato mediana_12_025 --salida models/candidatos
```

El dictamen guía una decisión explícita. Si se propone un cambio, se repiten la evaluación cronológica y las pruebas con el nuevo corte antes de publicar. En persistencia, la actualización mensual incorpora una nueva brecha base. En los modelos ajustados, el reentrenamiento vuelve a estimar los parámetros con la ventana aprobada.
