"""Comando de preparación y publicación de la serie mensual."""

import argparse
from pathlib import Path

from .artefactos import guardar_tabla_e_informe
from .datos import ErrorDatos
from .entrada import cargar_serie, fecha_iso, huella_hex


ARCHIVO_SERIE = "serie_mensual.csv"
ARCHIVO_CALIDAD = "calidad.json"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Calcula la brecha mensual de precios entre tortillerías y autoservicios."
    )
    parser.add_argument("--csv", type=Path, required=True, help="Archivo de precios en formato CSV.")
    parser.add_argument(
        "--corte", type=fecha_iso, required=True, help="Último día incluido (AAAA-MM-DD)."
    )
    parser.add_argument(
        "--sha256-esperado", type=huella_hex, help="Huella para verificar la versión del CSV."
    )
    parser.add_argument(
        "--salida", type=Path, default=Path("data"), help="Carpeta de resultados (data por defecto)."
    )
    args = parser.parse_args()

    try:
        destino = args.salida
        if args.csv.resolve() in {(destino / nombre).resolve() for nombre in (ARCHIVO_SERIE, ARCHIVO_CALIDAD)}:
            raise ErrorDatos("El archivo de entrada debe tener un nombre distinto de los resultados.")
        _, serie_csv, calidad = cargar_serie(args.csv, args.corte, args.sha256_esperado)
        guardar_tabla_e_informe(destino, ARCHIVO_SERIE, serie_csv, ARCHIVO_CALIDAD, calidad)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Error de preparación: {error}\n")

    print(f"Pares válidos: {calidad['pares_validos']}. Meses: {calidad['meses']}.")
    print(f"Serie y resumen de calidad: {destino}")


if __name__ == "__main__":
    main()
