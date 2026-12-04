"""Punto de entrada para reproducir la evaluación temporal."""

import argparse
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
import json
from pathlib import Path
from platform import python_version

import pandas as pd

from .artefactos import guardar_tabla_e_informe
from .evaluacion import evaluar_serie


ARCHIVO_PREDICCIONES = "predicciones_modelos.csv"
ARCHIVO_METRICAS = "metricas_modelos.json"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compara pronósticos mensuales con una evaluación cronológica a un mes."
    )
    parser.add_argument("--serie", type=Path, default=Path("data/serie_mensual.csv"))
    parser.add_argument("--calidad", type=Path, help="Informe de calidad junto a la serie por defecto.")
    parser.add_argument("--salida", type=Path, default=Path("data"))
    args = parser.parse_args()

    try:
        contenido = args.serie.read_bytes()
        huella = sha256(contenido).hexdigest()
        ruta_calidad = args.calidad or args.serie.with_name("calidad.json")
        calidad = json.loads(ruta_calidad.read_bytes())
        if not isinstance(calidad, dict) or calidad.get("sha256_serie_mensual") != huella:
            raise ValueError("La serie y el informe de calidad no coinciden. Ejecuta preparar-datos.")
        for clave in ("fecha_corte", "sha256_csv"):
            if not isinstance(calidad.get(clave), str) or not calidad[clave]:
                raise ValueError(f"Falta {clave} en el informe de calidad. Ejecuta preparar-datos.")
        informe, predicciones = evaluar_serie(pd.read_csv(BytesIO(contenido)))
        csv_predicciones = predicciones.to_csv(index=False, lineterminator="\n").encode("utf-8")
        informe["trazabilidad"] = {
            "fecha_corte": calidad["fecha_corte"],
            "sha256_csv_origen": calidad["sha256_csv"],
            "sha256_serie_mensual": huella,
            "sha256_predicciones": sha256(csv_predicciones).hexdigest(),
            "python": python_version(),
            "pandas": pd.__version__,
            "scikit_learn": version("scikit-learn"),
        }
        guardar_tabla_e_informe(
            args.salida, ARCHIVO_PREDICCIONES, csv_predicciones, ARCHIVO_METRICAS, informe
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"Error de evaluación: {error}\n")

    seleccionado = informe["seleccion"]["modelo_ganador_validacion"]
    recomendado = informe["seleccion"]["modelo_recomendado"]
    print(f"Menor MAE en validación: {seleccionado}. Pronóstico recomendado: {recomendado}.")
    print(f"Métricas y predicciones: {args.salida}")


if __name__ == "__main__":
    main()
