"""Comando de preparación y publicación de la serie mensual."""

import argparse
import csv
from datetime import date
from hashlib import sha256
from io import BytesIO, TextIOWrapper
from pathlib import Path
import re

import pandas as pd

from .artefactos import guardar_tabla_e_informe
from .datos import COLUMNAS_ORIGEN, ErrorDatos, preparar_datos


ARCHIVO_SERIE = "serie_mensual.csv"
ARCHIVO_CALIDAD = "calidad.json"


def _fecha_iso(valor: str) -> date:
    try:
        fecha = date.fromisoformat(valor)
    except ValueError as error:
        raise argparse.ArgumentTypeError("Usa una fecha válida con formato AAAA-MM-DD.") from error
    if fecha.isoformat() != valor:
        raise argparse.ArgumentTypeError("Usa el formato AAAA-MM-DD.")
    return fecha


def _huella_hex(valor: str) -> str:
    if not re.fullmatch(r"[0-9a-fA-F]{64}", valor):
        raise argparse.ArgumentTypeError("La huella SHA-256 debe tener 64 caracteres hexadecimales.")
    return valor.lower()


def _leer_csv(contenido: bytes) -> pd.DataFrame:
    with TextIOWrapper(BytesIO(contenido), encoding="utf-8-sig", newline="") as archivo:
        filas = csv.reader(archivo, strict=True)
        encabezado = next(filas, [])
        if len(encabezado) != len(COLUMNAS_ORIGEN) or set(encabezado) != COLUMNAS_ORIGEN:
            raise ErrorDatos("El encabezado debe contener las siete columnas de origen una sola vez.")
        for fila in filas:
            if fila and len(fila) != len(encabezado):
                raise ErrorDatos(f"La línea {filas.line_num} del CSV debe tener siete campos.")
        archivo.seek(0)
        return pd.read_csv(archivo)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Calcula la brecha mensual de precios entre tortillerías y autoservicios."
    )
    parser.add_argument("--csv", type=Path, required=True, help="Archivo de precios en formato CSV.")
    parser.add_argument(
        "--corte", type=_fecha_iso, required=True, help="Último día incluido (AAAA-MM-DD)."
    )
    parser.add_argument(
        "--sha256-esperado", type=_huella_hex, help="Huella para verificar la versión del CSV."
    )
    parser.add_argument(
        "--salida", type=Path, default=Path("data"), help="Carpeta de resultados (data por defecto)."
    )
    args = parser.parse_args()

    try:
        destino = args.salida
        if args.csv.resolve() in {(destino / nombre).resolve() for nombre in (ARCHIVO_SERIE, ARCHIVO_CALIDAD)}:
            raise ErrorDatos("El archivo de entrada debe tener un nombre distinto de los resultados.")
        contenido = args.csv.read_bytes()
        huella = sha256(contenido).hexdigest()
        if args.sha256_esperado is not None and huella != args.sha256_esperado:
            raise ErrorDatos(f"El SHA-256 del CSV es {huella}. Se esperaba {args.sha256_esperado}.")
        mensual, calidad = preparar_datos(_leer_csv(contenido), args.corte)
        serie_csv = mensual.to_csv(index=False, lineterminator="\n").encode("utf-8")
        calidad["sha256_csv"] = huella
        calidad["sha256_serie_mensual"] = sha256(serie_csv).hexdigest()
        guardar_tabla_e_informe(destino, ARCHIVO_SERIE, serie_csv, ARCHIVO_CALIDAD, calidad)
    except (ErrorDatos, OSError, UnicodeError, csv.Error, pd.errors.ParserError) as error:
        parser.exit(1, f"Error de preparación: {error}\n")

    print(f"Pares válidos: {calidad['pares_validos']}. Meses: {calidad['meses']}.")
    print(f"Serie y resumen de calidad: {destino}")


if __name__ == "__main__":
    main()
