"""Detección de cambios en los insumos de la serie mensual."""

from datetime import date, timedelta

import pandas as pd

from .evaluacion import _preparar_serie
from .pronostico import TOLERANCIA_CIERRE_DIAS


def brechas_cerradas(serie: pd.DataFrame, calidad: dict) -> pd.Series:
    brecha, _ = _preparar_serie(serie)
    corte = date.fromisoformat(calidad["fecha_corte"])
    ultima = date.fromisoformat(calidad["fecha_maxima"])
    if ultima > corte:
        raise ValueError("La última fecha observada debe preceder al corte o coincidir con él.")
    limite = min(corte, ultima + timedelta(days=TOLERANCIA_CIERRE_DIAS))
    return brecha.where((brecha.index + pd.offsets.MonthEnd()).date <= limite)


def diagnosticar_deriva(brecha: pd.Series) -> dict:
    """Contrasta cambios mensuales cerrados en dos ventanas consecutivas."""
    cambios = brecha.diff().dropna()
    recientes = cambios.tail(3)
    referencia = cambios.iloc[-15:-3]
    resultado = {
        "variable": "cambio_mensual_mxn_kg",
        "meses_recientes": recientes.index.strftime("%Y-%m").tolist(),
        "meses_referencia": referencia.index.strftime("%Y-%m").tolist(),
        "umbral_escalas": 2.0,
        "escala_minima_mxn_kg": 0.05,
        "estado": "evidencia_insuficiente",
    }
    if len(recientes) < 3 or len(referencia) < 12:
        return resultado
    centro = float(referencia.median())
    nueva_mediana = float(recientes.median())
    mad = float((referencia - centro).abs().median())
    escala = max(0.05, 1.4826 * mad)
    distancia = abs(nueva_mediana - centro) / escala
    return {
        **resultado,
        "mediana_reciente_mxn_kg": nueva_mediana,
        "mediana_referencia_mxn_kg": centro,
        "distancia_escalas_robustas": distancia,
        "estado": "revisar" if distancia >= 2.0 else "sin_alerta",
    }
