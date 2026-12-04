"""Preparación de los precios de la tortilla para el pronóstico mensual."""

from calendar import monthrange
from datetime import date

import pandas as pd


COLUMNA_PRECIO = "Price per kilogram"
COLUMNA_CANAL = "Store type"
COLUMNAS_FECHA = ["Year", "Month", "Day"]
COLUMNAS_ORIGEN = {"State", "City", *COLUMNAS_FECHA, COLUMNA_CANAL, COLUMNA_PRECIO}
CLAVE_LUGAR = ["estado", "ciudad"]
CANALES = {"Mom and Pop Store": "tortilleria", "Big Retail Store": "autoservicio"}
NOMBRES_ESTADOS = {"D.F.": "Ciudad de México", "Edo. México": "Estado de México"}
NOMBRES_CIUDADES = {
    "Cd. Juárez": "Ciudad Juárez",
    "Cd. Obregón": "Ciudad Obregón",
    "Cd. Victoria": "Ciudad Victoria",
    "D.F.": "Ciudad de México",
}
COLUMNAS_COBERTURA = [
    "lugares_con_pares",
    "pares_validos",
    "lugares_observados",
    "combinaciones_observadas",
]


class ErrorDatos(ValueError):
    """Los datos de entrada incumplen el contrato de preparación."""


def _convertir_numeros(columna: pd.Series) -> pd.Series:
    if pd.api.types.is_bool_dtype(columna) or not pd.api.types.is_numeric_dtype(columna):
        columna = columna.astype("string")
    return pd.to_numeric(columna, errors="coerce")


def _leer_fechas(datos: pd.DataFrame) -> pd.Series:
    partes = datos[COLUMNAS_FECHA].apply(_convertir_numeros)
    componentes_validos = (
        partes.eq(partes.round()).all(axis=1)
        & partes["Year"].between(1, 9999)
        & partes["Month"].between(1, 12)
        & partes["Day"].between(1, 31)
    ).fillna(False)

    # Usamos un valor provisional para convertir las filas con componentes inválidos.
    partes = partes.where(componentes_validos, 1).astype("int64").astype("string")
    texto = (
        partes["Year"].str.zfill(4)
        + "-"
        + partes["Month"].str.zfill(2)
        + "-"
        + partes["Day"].str.zfill(2)
    )
    fechas = pd.to_datetime(texto, format="%Y-%m-%d", errors="coerce")
    invalidas = int((~componentes_validos | fechas.isna()).sum())
    if invalidas:
        raise ErrorDatos(f"Se encontraron {invalidas} fechas faltantes o inválidas en el CSV.")
    return fechas


def _normalizar_nombres(columna: pd.Series, equivalencias: dict[str, str]) -> pd.Series:
    return (
        columna.astype("string")
        .str.replace(r"\s+", " ", regex=True)
        .str.strip()
        .replace(equivalencias)
    )


def _resumir_meses(pares: pd.DataFrame, corte: date) -> pd.DataFrame:
    por_lugar = pares.groupby(["mes", *CLAVE_LUGAR]).agg(
        brecha=("brecha", "median"),
        pares_validos=("brecha", "count"),
        combinaciones_observadas=("brecha", "size"),
    )
    mensual = por_lugar.groupby(level="mes").agg(
        brecha_mediana_mxn_kg=("brecha", "median"),
        lugares_con_pares=("brecha", "count"),
        pares_validos=("pares_validos", "sum"),
        lugares_observados=("brecha", "size"),
        combinaciones_observadas=("combinaciones_observadas", "sum"),
    )
    calendario = pd.period_range(pares["mes"].min(), pares["mes"].max(), freq="M")
    mensual = mensual.reindex(calendario)
    mensual[COLUMNAS_COBERTURA] = mensual[COLUMNAS_COBERTURA].fillna(0).astype("int64")
    mes_corte = pd.Period(corte, freq="M")
    termina_mes = corte.day == monthrange(corte.year, corte.month)[1]
    mensual["mes_cerrado_al_corte"] = (calendario < mes_corte) | (
        (calendario == mes_corte) & termina_mes
    )
    mensual.insert(0, "mes", calendario.astype(str).str.zfill(7))
    return mensual.reset_index(drop=True)


def preparar_datos(datos: pd.DataFrame, corte: date) -> tuple[pd.DataFrame, dict]:
    """Devuelve la serie mensual y el resumen de calidad al corte inclusivo."""
    faltantes = COLUMNAS_ORIGEN.difference(datos.columns)
    adicionales = set(datos.columns).difference(COLUMNAS_ORIGEN)
    if faltantes or adicionales or datos.columns.has_duplicates:
        raise ErrorDatos(
            "El CSV debe tener las siete columnas de origen sin repeticiones. "
            f"Faltantes {sorted(faltantes)}. Adicionales {sorted(map(str, adicionales))}."
        )

    datos = datos.reset_index(drop=True)
    fechas = _leer_fechas(datos)
    incluidas = fechas.le(pd.Timestamp(corte))
    if not incluidas.any():
        raise ErrorDatos(f"No hay observaciones hasta el corte {corte.isoformat()}.")

    al_corte = datos.loc[incluidas].copy()
    al_corte["fecha"] = fechas.loc[incluidas]
    al_corte["estado"] = _normalizar_nombres(al_corte["State"], NOMBRES_ESTADOS)
    al_corte["ciudad"] = _normalizar_nombres(al_corte["City"], NOMBRES_CIUDADES)
    sin_lugar = al_corte[CLAVE_LUGAR].eq("").fillna(True).any(axis=1)
    if sin_lugar.any():
        raise ErrorDatos(f"Hay {int(sin_lugar.sum())} filas al corte sin estado o localidad.")

    canal_invalido = ~al_corte[COLUMNA_CANAL].isin(CANALES)
    if canal_invalido.any():
        raise ErrorDatos(
            f"Hay {int(canal_invalido.sum())} filas al corte con un canal desconocido o vacío."
        )

    repetidas = al_corte.duplicated([*CLAVE_LUGAR, "fecha", COLUMNA_CANAL], keep=False)
    if repetidas.any():
        raise ErrorDatos(
            f"Hay {int(repetidas.sum())} filas con clave duplicada al corte después de normalizar "
            "estado y localidad. Cada lugar, fecha y canal debe aparecer una sola vez."
        )

    precios = al_corte[COLUMNA_PRECIO]
    numericos = _convertir_numeros(precios)
    malformados = precios.notna() & numericos.isna()
    invalidos = malformados | numericos.isin([float("inf"), float("-inf")])
    if invalidos.any():
        raise ErrorDatos(f"Hay {int(invalidos.sum())} precios al corte no numéricos o no finitos.")

    al_corte[COLUMNA_PRECIO] = numericos.where(numericos.gt(0))
    pares = (
        al_corte.pivot(index=[*CLAVE_LUGAR, "fecha"], columns=COLUMNA_CANAL, values=COLUMNA_PRECIO)
        .reindex(columns=list(CANALES))
        .rename(columns=CANALES)
        .rename_axis(columns=None)
        .reset_index()
    )
    pares["brecha"] = pares["tortilleria"] - pares["autoservicio"]
    pares["mes"] = pares["fecha"].dt.to_period("M")
    mensual = _resumir_meses(pares, corte)

    resumen = {
        "fecha_corte": corte.isoformat(),
        "filas_leidas": len(datos),
        "filas_al_corte": len(al_corte),
        "filas_fuera_de_corte": len(datos) - len(al_corte),
        "fecha_minima": al_corte["fecha"].min().date().isoformat(),
        "fecha_maxima": al_corte["fecha"].max().date().isoformat(),
        "lugares_observados": len(pares[CLAVE_LUGAR].drop_duplicates()),
        "precios_faltantes": int(precios.isna().sum()),
        "precios_cero": int(numericos.eq(0).sum()),
        "precios_negativos": int(numericos.lt(0).sum()),
        "pares_validos": int(pares["brecha"].notna().sum()),
        "combinaciones_sin_par": int(pares["brecha"].isna().sum()),
        "meses": len(mensual),
        "meses_con_brecha": int(mensual["brecha_mediana_mxn_kg"].notna().sum()),
    }
    return mensual, resumen
