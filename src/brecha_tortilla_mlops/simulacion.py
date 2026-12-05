"""Pronóstico retrospectivo con el historial elegido en el tablero."""

from math import isfinite

import pandas as pd

from .evaluacion import _preparar_serie
from .monitoreo import (
    _fin_mes,
    _inicio_mes,
    _metadatos_observacion,
    _resumir_cobertura,
    _tabla_cobertura,
)
from .pronostico import TOLERANCIA_CIERRE_DIAS, pronosticar_mes


def simular_corte(
    serie_mensual: pd.DataFrame, calidad: dict, inicio: str, fin: str
) -> dict:
    """Pronostica el mes siguiente a fin, con datos del intervalo inclusivo."""
    if not isinstance(serie_mensual, pd.DataFrame):
        raise ValueError("Se requiere una tabla con la serie mensual de observación.")
    inicio_historia = _inicio_mes(inicio)
    corte_simulado = _fin_mes(_inicio_mes(fin))
    if inicio_historia > corte_simulado:
        raise ValueError("El mes inicial debe ser igual o anterior al mes de corte.")

    corte_observacion, ultima_observada, _ = _metadatos_observacion(calidad)
    if corte_simulado > corte_observacion:
        raise ValueError("El mes de corte simulado aún no estaba cerrado en la instantánea de observación.")
    objetivo, meses_abiertos = _preparar_serie(serie_mensual)
    if inicio_historia < objetivo.index[0].date():
        raise ValueError("El mes inicial es anterior a la serie de observación.")

    meses = serie_mensual["mes"].astype("string")
    historia = serie_mensual.loc[meses.between(inicio, fin)]
    if historia.empty:
        raise ValueError("El intervalo elegido no contiene meses con datos.")
    # La instantánea confirma hasta dónde llega la fuente. Limitamos esa fecha
    # al corte simulado antes de calcular los predictores del mes siguiente.
    simulado = pronosticar_mes(historia, corte_simulado, min(ultima_observada, corte_simulado))

    mes_objetivo = simulado["mes_objetivo"]
    fecha_objetivo = _inicio_mes(mes_objetivo)
    fin_objetivo = _fin_mes(fecha_objetivo)
    dias_sin_registros = max(0, (fin_objetivo - ultima_observada).days)
    cobertura = _resumir_cobertura(_tabla_cobertura(serie_mensual), objetivo, mes_objetivo, dias_sin_registros)
    brecha = objetivo.get(pd.Timestamp(fecha_objetivo))

    observado = None
    if corte_observacion < fin_objetivo:
        motivo = "El mes objetivo aún no ha terminado al corte de observación."
    elif mes_objetivo in meses_abiertos or dias_sin_registros > TOLERANCIA_CIERRE_DIAS:
        motivo = "La instantánea aún no confirma el cierre del mes objetivo."
    elif pd.isna(brecha) or not cobertura["pares_validos"] or not cobertura["lugares_con_pares"]:
        motivo = "La serie no tiene una brecha válida con cobertura para el mes objetivo."
    else:
        observado = float(brecha)
        motivo = None

    for modelo in simulado["modelos"].values():
        error = None if observado is None else abs(observado - modelo["pronostico_mxn_kg"])
        if error is not None and not isfinite(error):
            raise ValueError("El error observado está fuera del rango numérico.")
        modelo["error_absoluto_mxn_kg"] = error

    return {
        **simulado,
        "mes_inicio": inicio,
        "mes_fin": fin,
        "fecha_corte_simulacion": corte_simulado.isoformat(),
        "fecha_corte_observacion": corte_observacion.isoformat(),
        "estado": "pendiente" if observado is None else "observado",
        "motivo": motivo,
        "observado_mxn_kg": observado,
        "cobertura": cobertura,
    }
