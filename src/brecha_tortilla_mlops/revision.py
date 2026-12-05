"""Recalibración cronológica y criterios de revisión de un candidato."""

from statistics import mean

import pandas as pd

from .modelos import MEDIANAS, construir_variables
from .monitoreo import INDICADORES_COBERTURA, UMBRAL_COBERTURA
from .pronostico import CANDIDATO
from .seguimiento import MESES_MINIMOS_REVISION, ROLES, prospectivos_por_mes


MEJORA_MINIMA = 0.05


def recalibrar(brecha: pd.Series) -> dict:
    """Ajusta el factor en 24 orígenes y coteja en los 12 siguientes."""
    variables = construir_variables(brecha)
    base = variables["rezago_1"]
    mediana = variables["deriva_mediana_12"]
    elegibles = (brecha.notna() & base.notna() & mediana.notna())
    meses = brecha.index[elegibles][-36:]
    if len(meses) != 36:
        return {"estado": "evidencia_insuficiente", "meses_elegibles": len(meses), "candidato": None}

    errores = pd.DataFrame({"persistencia": (brecha - base).abs()})
    for variante, factor in MEDIANAS.items():
        errores[variante] = (brecha - (base + factor * mediana)).abs()
    ajuste, prueba = meses[:24], meses[24:]
    mae_ajuste = errores.loc[ajuste].mean().to_dict()
    elegido = min(MEDIANAS, key=lambda variante: (mae_ajuste[variante], variante != CANDIDATO))
    mae_prueba = errores.loc[prueba, ["persistencia", elegido]].mean().to_dict()
    return {
        "estado": "evaluada",
        "candidato": elegido,
        "factor": MEDIANAS[elegido],
        "meses_ajuste": ajuste.strftime("%Y-%m").tolist(),
        "meses_prueba": prueba.strftime("%Y-%m").tolist(),
        "mae_ajuste_mxn_kg": mae_ajuste,
        "mae_prueba_mxn_kg": mae_prueba,
    }


def _mae(eventos: list[dict], rol: str) -> float:
    return mean(evento["modelos"][rol]["error_absoluto_mxn_kg"] for evento in eventos)


def _cobertura_suficiente(evento: dict) -> bool:
    reciente = evento.get("cobertura", {}).get("referencia_reciente", {})
    for indicador in INDICADORES_COBERTURA:
        fraccion = reciente.get(f"fraccion_{indicador}")
        if fraccion is None or fraccion < UMBRAL_COBERTURA:
            return False
    return True


def comparar_prospectivos(registros: list[dict], candidato: str) -> dict:
    """Evalúa evidencia por variante y mes, con revisión humana de la publicación."""
    por_mes = prospectivos_por_mes(registros, candidato)
    meses = sorted(por_mes)[-MESES_MINIMOS_REVISION:]
    eventos = [por_mes[mes] for mes in meses]
    senales = {}
    if len(eventos) >= 9:
        for rol in ROLES:
            reciente = _mae(eventos[-3:], rol)
            previo = _mae(eventos[-9:-3], rol)
            umbral = max(previo * 0.50, 0.05)
            senales[rol] = {
                "mae_ultimos_3_mxn_kg": reciente, "mae_6_anteriores_mxn_kg": previo,
                "alerta_degradacion": reciente - previo >= umbral,
            }

    suficiente = len(eventos) == MESES_MINIMOS_REVISION
    misma_persistencia = all(evento["modelos"]["principal"]["id"] == "persistencia" for evento in eventos)
    cobertura = suficiente and all(_cobertura_suficiente(evento) for evento in eventos)
    mae = {rol: _mae(eventos, rol) for rol in ROLES} if suficiente and misma_persistencia else None
    mejora = (mae["principal"] - mae["candidato"]) / mae["principal"] if mae and mae["principal"] else None
    pasa = cobertura and mejora is not None and mejora >= MEJORA_MINIMA
    return {
        "candidato": candidato,
        "meses_puntuados": len(por_mes),
        "meses_minimos": MESES_MINIMOS_REVISION,
        "meses_revision": meses,
        "mae_pareado_mxn_kg": mae,
        "mejora_relativa": mejora,
        "mejora_minima": MEJORA_MINIMA,
        "cobertura_suficiente": cobertura,
        "senales_degradacion": senales,
        "decision": "revision_humana" if pasa else "mantener_persistencia",
    }
