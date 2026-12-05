"""Pronóstico reproducible a partir del último mes cerrado al corte."""

from calendar import monthrange
from copy import deepcopy
from datetime import date
from math import isfinite

import pandas as pd

from .evaluacion import PERSISTENCIA, _preparar_serie
from .modelos import CONFIGURACIONES_MODELOS, MEDIANAS, Modelo, construir_variables, pronosticar


CANDIDATO = "mediana_12"
TOLERANCIA_CIERRE_DIAS = 7


def pronosticar_mes(
    serie: pd.DataFrame, corte: date, ultima_fecha_observada: date, *, candidato: str = CANDIDATO
) -> dict:
    """Pronostica el próximo cierre sin usar valores del mes objetivo."""
    if candidato not in MEDIANAS:
        raise ValueError("La variante candidata debe ser una de las medianas amortiguadas configuradas.")
    if ultima_fecha_observada > corte:
        raise ValueError("La última fecha observada debe ser igual o anterior al corte.")

    mes_corte = pd.Period(corte, freq="M")
    al_fin_de_mes = corte.day == monthrange(corte.year, corte.month)[1]
    mes_base = mes_corte if al_fin_de_mes else mes_corte - 1
    mes_objetivo = mes_base + 1
    etiqueta_base = f"{mes_base.year:04d}-{mes_base.month:02d}"
    fin_base = date(mes_base.year, mes_base.month, mes_base.days_in_month)
    dias_sin_registros = max(0, (fin_base - ultima_fecha_observada).days)
    if dias_sin_registros > TOLERANCIA_CIERRE_DIAS:
        raise ValueError(
            f"La fuente llega al {ultima_fecha_observada.isoformat()} y el mes base "
            f"{etiqueta_base} requiere un registro a no más de {TOLERANCIA_CIERRE_DIAS} días "
            "de su fin o posterior. Actualiza la fuente para confirmar su cobertura."
        )

    objetivo, _ = _preparar_serie(serie)
    fecha_base = pd.Timestamp(year=mes_base.year, month=mes_base.month, day=1)
    if fecha_base not in objetivo.index or not isfinite(objetivo.at[fecha_base]):
        raise ValueError(f"Falta una brecha válida para el mes base cerrado {etiqueta_base}.")

    fecha_objetivo = pd.Timestamp(year=mes_objetivo.year, month=mes_objetivo.month, day=1)
    calendario = pd.date_range(objetivo.index[0], fecha_objetivo, freq="MS")
    historia = objetivo.loc[:fecha_base].reindex(calendario)
    variables = construir_variables(historia).loc[fecha_objetivo]
    seleccionados = {
        PERSISTENCIA: Modelo(),
        candidato: Modelo(amortiguacion=MEDIANAS[candidato]),
    }
    predicciones = pronosticar(seleccionados, variables)
    if not isfinite(predicciones[candidato]):
        minimo = CONFIGURACIONES_MODELOS[candidato]["cambios_minimos"]
        raise ValueError(
            f"El candidato requiere {minimo} cambios mensuales válidos dentro de los últimos 12 meses "
            "y un pronóstico finito. Revisa la cobertura de la serie."
        )
    if not isfinite(predicciones[PERSISTENCIA]):
        raise ValueError("El pronóstico de persistencia debe ser finito.")

    fila_base = serie.loc[serie["mes"].astype("string").eq(etiqueta_base)].iloc[0]
    cobertura = {}
    for columna in ("lugares_con_pares", "pares_validos"):
        if columna in fila_base:
            cantidad = pd.to_numeric(fila_base[columna], errors="coerce")
            if pd.isna(cantidad) or not isfinite(cantidad) or cantidad < 1 or cantidad % 1:
                raise ValueError(f"El mes base {etiqueta_base} debe tener cobertura válida en {columna}.")
            cobertura[columna] = int(cantidad)

    return {
        "mes_base": etiqueta_base,
        "mes_objetivo": f"{mes_objetivo.year:04d}-{mes_objetivo.month:02d}",
        "regla_cierre": {
            "tolerancia_dias_sin_registros_al_fin_del_mes_base": TOLERANCIA_CIERRE_DIAS,
            "dias_sin_registros_al_fin_del_mes_base": dias_sin_registros,
        },
        "estado_modelos": {
            "brecha_mes_base_mxn_kg": float(variables["rezago_1"]),
            "mediana_cambios_12_mxn_kg": float(variables["deriva_mediana_12"]),
        },
        "cobertura_mes_base": cobertura,
        "modelos": {
            rol: {
                "id": modelo,
                "pronostico_mxn_kg": predicciones[modelo],
                "configuracion": deepcopy(CONFIGURACIONES_MODELOS[modelo]),
            }
            for rol, modelo in (("principal", PERSISTENCIA), ("candidato", candidato))
        },
    }
