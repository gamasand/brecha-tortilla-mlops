# Pronóstico de la brecha de precios de la tortilla en México

Al cerrar un mes, ¿cuál será la brecha mediana entre el precio de la tortilla en tortillerías y en autoservicios el mes siguiente, en pesos por kilo, entre las localidades del país?

Este proyecto adapta el análisis de [`proyectortillas.ipynb`](nb/proyectortillas.ipynb) a un flujo reproducible. La primera etapa convierte el CSV de precios en una serie mensual y un informe de calidad. La estructura sigue [Cookiecutter Data Science](https://cookiecutter-data-science.drivendata.org/) con el paquete bajo `src/`, como en el curso.

```text
brecha-tortilla-mlops/
├── README.md
├── pyproject.toml
├── uv.lock
├── Dockerfile
├── compose.yaml
├── .github/workflows/ci.yml            # Pruebas y arranque automatizados
├── data/                               # Archivos locales excluidos de Git
│   ├── tortilla_prices.csv             # Precios de origen
│   ├── iter_00_cpv2020_csv.zip          # Localidades de INEGI para los mapas
│   ├── serie_mensual.csv               # Serie generada por preparar-datos
│   ├── calidad.json                    # Informe generado por preparar-datos
│   ├── metricas_modelos.json           # Métricas, configuración y procedencia
│   └── predicciones_modelos.csv        # Pronóstico y error de cada modelo por mes
├── models/                             # Versiones locales de los pronósticos
│   ├── actual.json                     # Último pronóstico publicado
│   ├── <id_version>.json               # Archivo de cada versión
│   └── monitoreo.json                  # Historial de observaciones y errores
├── nb/
│   └── proyectortillas.ipynb           # Libreta del análisis original
├── src/brecha_tortilla_mlops/
│   ├── cli.py                          # Comando preparar-datos
│   ├── datos.py                        # Validación, emparejamiento y serie mensual
│   ├── modelos.py                      # Predictores y modelos a un mes
│   ├── evaluacion.py                   # Evaluación cronológica y selección
│   ├── pronostico.py                   # Pronóstico operativo a un mes
│   ├── dashboard.py                    # Tablero de Dash
│   └── monitoreo.py                    # Comparación con el mes observado
└── tests/                              # Casos sintéticos y cotejo con la libreta
```

## 1. Preparar los datos

1. En la raíz de este proyecto, instala el entorno con Python 3.14 y `uv`. El entorno se verificó con Python 3.14.10 y `uv` 0.13.6.

   ```bash
   uv sync --locked
   ```

2. Usa `data/tortilla_prices.csv`. Si partes de un clon nuevo, descarga el archivo desde la ficha del conjunto y guárdalo directamente en `data/`. Para el cotejo histórico, busca la instantánea con 313 230 filas y observaciones del **2007-01-10 al 2026-04-17**. La copia local quedó identificada por la huella del comando. El número de revisión en Kaggle está por confirmar. [Conjunto de Rick Chavelas en Kaggle](https://www.kaggle.com/datasets/richave/tortilla-prices-in-mexico/data) · [Origen de los precios en SNIIM](https://www.economia-sniim.gob.mx/tortilla.asp).

3. Ejecuta la preparación con el corte inclusivo y la huella de la instantánea original.

   ```bash
   uv run --locked python -m brecha_tortilla_mlops.cli --csv data/tortilla_prices.csv --corte 2026-04-17 --sha256-esperado a172a7197ced61e265259e22c1e0af35d21c2b33ec1421d4a6646e9a0c7d6843
   ```

   El comando imprime el total de pares y guarda ambos resultados directamente en `data/`. Para una instantánea distinta, usa su huella o deja que el comando la registre sin compararla. Con `--salida` puedes guardar otra corrida en la carpeta que elijas.

| Archivo | Contenido |
| --- | --- |
| `serie_mensual.csv` | Mes (`AAAA-MM`), brecha mediana en MXN/kg, lugares y combinaciones observados, lugares con pares, pares válidos y cierre según calendario. |
| `calidad.json` | Huellas del CSV de entrada y de la serie, fecha de corte, rango observado, filas incluidas y excluidas, faltantes, precios no positivos y totales de cobertura. |

La preparación exige las siete columnas de origen y fechas válidas. Dentro del corte valida los canales y la unicidad de cada lugar, fecha y canal después de normalizar los nombres. Un precio faltante, cero o negativo deja la combinación sin brecha cuando falta un canal. Se calcula primero la mediana de las diferencias diarias por lugar y mes. Después se toma la mediana entre lugares, con el mismo peso para cada lugar que aportó pares.

La serie conserva los meses intermedios sin pares con mediana vacía. `mes_cerrado_al_corte` solo describe el calendario. Para evaluar la cobertura se consultan también `fecha_maxima`, `lugares_con_pares` y `pares_validos`. Por ejemplo, marzo y abril de 2026 cubren los mismos 54 lugares, pero abril llega al día 17 y tiene cerca de la mitad de pares.

### Verificar la etapa

```bash
uv run --locked --group app python -m unittest discover -s tests -v
```

Las pruebas sintéticas se ejecutan sin el dataset. Para cotejar las 232 medianas con la serie de la sección 2.2 de la libreta, indica la ruta de la instantánea al correr las pruebas en Git Bash.

```bash
BRECHA_TORTILLA_CSV=data/tortilla_prices.csv uv run --locked --group app python -m unittest discover -s tests -v
```

| Comprobación con el CSV original | Resultado |
| --- | ---: |
| Filas | 313 230 |
| Lugares observados | 56 |
| Precios faltantes y ceros | 6 574 y 1 |
| Pares válidos | 152 613 |
| Combinaciones de lugar y día sin par válido | 4 688 |
| Medianas mensuales reproducidas | 232 de 232 |
| Junio de 2020 | 2 lugares y 26 pares válidos |
| Marzo de 2026 | 54 lugares y 648 pares válidos |
| Abril de 2026 hasta el día 17 | 54 lugares y 327 pares válidos |

## Libreta de referencia

Desde la raíz del proyecto, abre JupyterLab con las dependencias de la libreta.

```bash
uv run --locked --group notebook jupyter lab
```

Abre [`nb/proyectortillas.ipynb`](nb/proyectortillas.ipynb). La libreta lee el CSV de precios y el ZIP de localidades directamente de `data/`. Si partes de un clon nuevo, coloca también `iter_00_cpv2020_csv.zip` en esa carpeta. La libreta abre el ZIP tal como se descarga para generar los mapas. [Censo de Población y Vivienda 2020 del INEGI](https://www.inegi.org.mx/programas/ccpv/2020/#Microdatos).

## 2. Evaluar los modelos

Con la serie y el informe de calidad de la etapa 1, ejecuta el siguiente comando desde la raíz del proyecto.

```bash
uv run --locked python -m brecha_tortilla_mlops.cli_evaluacion
```

El comando coteja la huella de la serie con `calidad.json` y guarda en `data/` el MAE sin redondear, las fechas, la configuración de los candidatos y sus pronósticos por mes. Cada pronóstico usa la información disponible hasta el mes anterior.

| Periodo | Diseño |
| --- | --- |
| 2016–2023 | 93 pronósticos de validación a un mes. Al avanzar cada mes se amplía el entrenamiento y se vuelven a ajustar los modelos. Se elige el candidato por su MAE en este periodo. |
| 2024–2025 | Comparación histórica en los mismos 24 meses, con ajuste congelado a diciembre de 2023 y rezagos observados al pronosticar. La regresión original usa 189 meses de entrenamiento. Este periodo ya se había analizado en la libreta. |
| Enero–marzo de 2026 | Ensayo retrospectivo de tres meses, con los mismos ajustes congelados. Abril queda fuera por estar abierto al corte de la fuente. |

Junio de 2020 queda como dato faltante para modelar por sus 2 lugares y 26 pares válidos. El calendario se conserva al construir los rezagos. En la comparación común se excluyen los meses que requieren su brecha como rezago de uno o doce meses.

| Método | MAE 2016–2023 | MAE 2024–2025 |
| --- | ---: | ---: |
| Persistencia, repetir el último mes | 0.1257 | **0.1739** |
| Regresión lineal original | 0.1394 | 0.2047 |
| Mediana amortiguada de los últimos 12 cambios, factor 0.50 | **0.1223** | 0.1830 |
| Ridge sobre cambios mensuales | 0.1288 | 0.1853 |
| Gradient boosting sobre cambios mensuales | 0.1487 | 0.1870 |

El error se mide en MXN/kg. La mediana amortiguada se eligió entre los factores 0.25, 0.50 y 0.75 con la validación hasta 2023. El factor 0.50 redujo el MAE de validación un 2.7% respecto a la persistencia. Su MAE en 2024–2025 fue 5.3% mayor. La persistencia queda como pronóstico principal y la mediana se conserva como candidata para el monitoreo. La siguiente comparación usará pronósticos registrados antes de observar cada nuevo mes cerrado.

## 3. Generar y versionar el pronóstico

Ejecuta una simulación retrospectiva al cierre de marzo de 2026. El comando prepara en memoria la serie para ese corte y deja en su sitio los resultados de las etapas 1 y 2.

```bash
uv run --locked python -m brecha_tortilla_mlops.cli_pronostico --corte 2026-03-31 --sha256-esperado a172a7197ced61e265259e22c1e0af35d21c2b33ec1421d4a6646e9a0c7d6843
```

El mes objetivo es **abril de 2026**. El resultado esperado es **10.9000 MXN/kg** con persistencia y **10.9275 MXN/kg** con la mediana amortiguada. La serie del corte termina con observaciones del 30 de marzo y marzo aporta 54 lugares y 648 pares. Se excluyen las 756 filas de abril del cálculo.

Cada corrida válida guarda los dos pronósticos y sus parámetros en `models/<id_version>.json` y actualiza `models/actual.json`. El archivo registra corte, mes objetivo, estado de los modelos, cobertura, huellas de los datos y del código, commit y estado de Git cuando están disponibles, y fecha del primer registro en UTC. Repetir con la misma entrada, código y entorno conserva el identificador y los bytes publicados. Los fallos de la corrida se anotan en `models/fallos.jsonl` y la versión vigente permanece disponible.

La verificación de cierre exige una brecha válida para el mes base y que la fuente llegue a los últimos siete días del mes base o más allá. A modo de control, con la misma copia de datos el corte del **30 de abril** falla porque la fuente solo llega al **17 de abril**.

## 4. Ejecutar el tablero con Docker Compose

Con Docker Desktop abierto y `data/tortilla_prices.csv` disponible, ejecuta estos comandos desde la raíz del proyecto.

```bash
docker compose up --build --detach --wait
docker compose ps --all
```

Abre el [tablero de la brecha de precios](http://127.0.0.1:8050). El corte predeterminado es el 31 de marzo de 2026. El servicio `pronosticar` prepara los datos y publica el resultado en un volumen. Cuando termina con código 0, Compose inicia `dashboard`, que consulta la versión vigente y sirve su comprobación de disponibilidad en `/healthz`. La carpeta local `data/` se monta en modo de lectura.

El tablero muestra los dos pronósticos, el corte y la cobertura del mes base. Si `data/serie_mensual.csv` contiene el mes objetivo cerrado, puede mostrar la observación y los errores absolutos. En la simulación original, abril queda pendiente de cierre porque la fuente disponible llega al día 17.

Para cambiar el puerto en Git Bash, usa `PUERTO_TABLERO=8052 docker compose up --build --detach --wait`. Para cambiar el corte, establece `CORTE` con formato `AAAA-MM-DD`.

```bash
docker compose logs pronosticar dashboard
docker compose down
```

Las versiones de Docker se conservan en el volumen al detener los servicios. GitHub Actions construye la imagen, corre las pruebas y verifica el arranque con datos sintéticos en cada push y pull request.

## 5. Monitorear un pronóstico publicado

Reproduce una corrida histórica para marzo de 2026. El primer comando usa datos hasta febrero y guarda el pronóstico de la demostración. El segundo consulta ese pronóstico mientras marzo todavía está pendiente y el tercero incorpora la observación del mes cerrado.

```bash
uv run --locked python -m brecha_tortilla_mlops.cli_pronostico --corte 2026-02-28 --salida models/demo-marzo
uv run --locked python -m brecha_tortilla_mlops.cli_monitoreo --pronostico models/demo-marzo/actual.json --corte 2026-02-28
uv run --locked python -m brecha_tortilla_mlops.cli_monitoreo --pronostico models/demo-marzo/actual.json --corte 2026-03-31
```

Marzo cerró con **10.9000 MXN/kg** en 54 localidades y 648 pares. El seguimiento usa los pronósticos guardados.

| Modelo | Pronóstico (MXN/kg) | Error absoluto (MXN/kg) |
| --- | ---: | ---: |
| Persistencia | 10.8300 | 0.0700 |
| Mediana amortiguada | 10.8581 | 0.0419 |

Para consultar el estado de abril con el pronóstico vigente de la etapa 3, ejecuta el comando siguiente. La fuente llega al 17 de abril. El mes aún queda pendiente y sus 327 pares se registran como cobertura parcial.

```bash
uv run --locked python -m brecha_tortilla_mlops.cli_monitoreo --corte 2026-04-17
```

`models/monitoreo.json` conserva los cortes, las versiones, las huellas, los valores observados y los errores por método. Una consulta repetida con el mismo pronóstico y la misma observación conserva el registro original. El cierre requiere que la fuente alcance los últimos siete días del mes o una fecha posterior.

El aviso de cobertura señala una caída por debajo del 75 % de la mediana de los meses cerrados recientes comparables. El historial registra la última fecha de la fuente, las combinaciones sin par y los precios faltantes al corte. Con tres meses prospectivos puntuados calcula el MAE reciente. Tras 12 meses prospectivos corresponde revisar la cobertura y el MAE de ambos métodos antes de decidir si conviene cambiar la configuración. Esta reconstrucción de marzo queda identificada como retrospectiva.

## Etapas de la entrega

| Etapa | Evidencia |
| --- | --- |
| 1. Preparación | Serie, informe de calidad, pruebas y cotejo con la libreta. |
| 2. Entrenamiento y evaluación | Validación cronológica reproducible, pronósticos por mes y selección del candidato con una referencia histórica común. |
| 3. Versionado | Pronósticos archivados por versión, trazabilidad de la corrida y publicación del último resultado válido. |
| 4. Despliegue y automatización | Dash en Docker Compose, prueba de arranque desde un clon limpio y GitHub Actions. |
| 5. Monitoreo | Simulación de pronóstico pendiente y evaluado, junto con historial de cobertura y MAE prospectivo. |
| 6. Entrega | Repositorio accesible al docente, artículo en Medium y evidencia de reproducción y despliegue. |
