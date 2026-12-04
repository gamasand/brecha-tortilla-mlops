"""Lectura del CSV y preparación compartida por los comandos."""

import argparse
import csv
from datetime import date
from hashlib import sha256
from io import BytesIO, TextIOWrapper
from pathlib import Path
import re

import pandas as pd

from .datos import COLUMNAS_ORIGEN, ErrorDatos, preparar_datos


def fecha_iso(valor: str) -> date:
    try:
        fecha = date.fromisoformat(valor)
    except ValueError as error:
        raise argparse.ArgumentTypeError("Usa una fecha válida con formato AAAA-MM-DD.") from error
    if fecha.isoformat() != valor:
        raise argparse.ArgumentTypeError("Usa el formato AAAA-MM-DD.")
    return fecha


def huella_hex(valor: str) -> str:
    if not re.fullmatch(r"[0-9a-fA-F]{64}", valor):
        raise argparse.ArgumentTypeError("La huella SHA-256 debe tener 64 caracteres hexadecimales.")
    return valor.lower()


def _leer_csv(contenido: bytes) -> pd.DataFrame:
    try:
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
    except (csv.Error, pd.errors.ParserError, UnicodeError) as error:
        raise ErrorDatos(f"El CSV no se pudo leer. {error}") from error


def cargar_serie(
    ruta: Path, corte: date, sha256_esperado: str | None = None
) -> tuple[pd.DataFrame, bytes, dict]:
    """Devuelve la serie, sus bytes para publicación y el informe de calidad."""
    contenido = ruta.read_bytes()
    huella = sha256(contenido).hexdigest()
    if sha256_esperado is not None and huella != sha256_esperado:
        raise ErrorDatos(f"El SHA-256 del CSV es {huella}. Se esperaba {sha256_esperado}.")
    mensual, calidad = preparar_datos(_leer_csv(contenido), corte)
    serie_csv = mensual.to_csv(index=False, lineterminator="\n").encode("utf-8")
    calidad["sha256_csv"] = huella
    calidad["sha256_serie_mensual"] = sha256(serie_csv).hexdigest()
    return mensual, serie_csv, calidad
