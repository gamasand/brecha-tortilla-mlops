"""Evaluación mensual a un paso frente a la persistencia."""

from math import isfinite

import pandas as pd

from .modelos import (
    CONFIGURACIONES_MODELOS,
    ajustar_modelos,
    construir_variables,
    pronosticar,
)


PERSISTENCIA = "persistencia"
PERIODO_VALIDACION = "validacion_2016_2023"
FIN_ENTRENAMIENTO = "2023-12"
BAJA_COBERTURA = ("2020-06",)
COLUMNA_BRECHA = "brecha_mediana_mxn_kg"
COLUMNA_CIERRE = "mes_cerrado_al_corte"
REZAGOS_COMUNES = ["rezago_1", "rezago_12"]
VENTANAS = {
    PERIODO_VALIDACION: ("2016-01", "2023-12", "Selección retrospectiva"),
    "referencia_2024_2025": ("2024-01", "2025-12", "Reproducción histórica ya revisada"),
    "ensayo_2026": ("2026-01", "2026-03", "Ensayo con meses ya observados"),
}
COLUMNAS_PREDICCIONES = [
    "periodo", "mes", "modelo", "observado", "pronostico", "error_absoluto",
]


def _preparar_serie(serie: pd.DataFrame) -> tuple[pd.Series, list[str]]:
    requeridas = {"mes", COLUMNA_BRECHA, COLUMNA_CIERRE}
    if not serie.columns.is_unique or not requeridas.issubset(serie.columns):
        raise ValueError("Se requiere una sola columna para mes, brecha y cierre mensual.")
    if serie.empty:
        raise ValueError("La serie mensual está vacía.")

    meses = serie["mes"].astype("string")
    if not meses.str.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", na=False).all():
        raise ValueError("Todos los meses deben tener formato AAAA-MM.")
    if meses.duplicated().any():
        raise ValueError("La serie contiene meses duplicados.")
    try:
        fechas = pd.DatetimeIndex(pd.to_datetime(meses, format="%Y-%m"), name="mes")
    except (ValueError, OverflowError) as error:
        raise ValueError("La serie contiene meses fuera del calendario admitido.") from error

    origen = serie[COLUMNA_BRECHA]
    brechas = pd.to_numeric(origen, errors="coerce")
    invalidos = (origen.notna() & brechas.isna()) | origen.map(pd.api.types.is_bool)
    if invalidos.any() or pd.api.types.is_complex_dtype(brechas):
        raise ValueError("Las brechas observadas deben ser numéricas y finitas.")
    if not brechas.dropna().map(isfinite).all():
        raise ValueError("Las brechas observadas deben ser numéricas y finitas.")

    etiquetas_cierre = serie[COLUMNA_CIERRE].astype("string")
    if not etiquetas_cierre.isin(["True", "False"]).all():
        raise ValueError("El cierre mensual debe ser un valor booleano True o False.")

    ordenada = pd.DataFrame(
        {
            "brecha": brechas.to_numpy(dtype=float, na_value=float("nan")),
            "cerrado": etiquetas_cierre.eq("True").to_numpy(dtype=bool),
        },
        index=fechas,
    ).sort_index()
    abiertos = ~ordenada["cerrado"]
    if (ordenada["cerrado"] & abiertos.cummax()).any():
        raise ValueError("Un mes cerrado no puede aparecer después de un mes abierto al corte.")

    calendario = pd.date_range(ordenada.index.min(), ordenada.index.max(), freq="MS", name="mes")
    objetivo = ordenada["brecha"].where(ordenada["cerrado"]).reindex(calendario)
    objetivo = objetivo.mask(objetivo.index.strftime("%Y-%m").isin(BAJA_COBERTURA))
    return objetivo, ordenada.index[abiertos].strftime("%Y-%m").tolist()


def _resumir_periodo(
    predicciones: pd.DataFrame,
    meses_programados: list[str],
    nombres_modelos: tuple[str, ...],
    meses_fallback: dict[str, list[str]],
) -> dict:
    evaluados = predicciones["mes"].drop_duplicates().tolist()
    mae = predicciones.groupby("modelo")["error_absoluto"].mean().to_dict()
    excluidos = sorted(set(meses_programados) - set(evaluados))
    metricas = {}
    for nombre in nombres_modelos:
        error = mae.get(nombre)
        metricas[nombre] = {
            "mae_mxn_kg": error,
            "delta_mae_vs_persistencia_mxn_kg": (
                None if error is None else error - mae[PERSISTENCIA]
            ),
            "n_fallback_persistencia": len(meses_fallback[nombre]),
            "meses_fallback_persistencia": meses_fallback[nombre],
        }
    return {
        "n_meses": len(evaluados),
        "meses_evaluados": evaluados,
        "meses_excluidos": excluidos,
        "modelos": metricas,
    }


def evaluar_serie(serie: pd.DataFrame) -> tuple[dict, pd.DataFrame]:
    """Compara pronósticos a un mes con cortes cronológicos fijos y fechas comunes."""
    objetivo, meses_abiertos = _preparar_serie(serie)
    variables = construir_variables(objetivo)
    elegibles = objetivo.notna() & variables[REZAGOS_COMUNES].notna().all(axis=1)
    objetivo_referencia = objetivo.loc[:FIN_ENTRENAMIENTO]
    n_entrenamiento = int(elegibles.loc[:FIN_ENTRENAMIENTO].sum())
    if not n_entrenamiento:
        raise ValueError("El entrenamiento de referencia requiere observaciones y ambos rezagos hasta 2023-12.")

    modelos_referencia = ajustar_modelos(objetivo_referencia, variables.loc[objetivo_referencia.index])
    nombres = tuple(modelos_referencia)
    reportes = {}
    tablas = []
    for periodo, (inicio, fin, _) in VENTANAS.items():
        fechas_programadas = pd.date_range(f"{inicio}-01", f"{fin}-01", freq="MS")
        fechas_evaluables = fechas_programadas.intersection(elegibles.index[elegibles])
        meses_fallback = {nombre: [] for nombre in nombres}
        registros = []
        for fecha in fechas_evaluables:
            modelos = modelos_referencia
            if periodo == PERIODO_VALIDACION:
                pasado = objetivo.loc[objetivo.index < fecha]
                modelos = ajustar_modelos(pasado, variables.loc[pasado.index])

            fila = variables.loc[fecha]
            disponibles = pronosticar(modelos, fila)
            persistencia = float(fila["rezago_1"])
            observado = float(objetivo.loc[fecha])
            mes = fecha.strftime("%Y-%m")
            for nombre in nombres:
                prediccion = disponibles.get(nombre)
                if nombre == PERSISTENCIA:
                    prediccion = persistencia
                elif prediccion is None or not isfinite(prediccion):
                    prediccion = persistencia
                    meses_fallback[nombre].append(mes)

                error = abs(observado - prediccion)
                if not isfinite(error):
                    raise ValueError(f"El error de {nombre} en {mes} está fuera del rango numérico.")
                registros.append((periodo, mes, nombre, observado, prediccion, error))

        tabla = pd.DataFrame(registros, columns=COLUMNAS_PREDICCIONES)
        if not tabla.empty:
            tablas.append(tabla)
        reportes[periodo] = _resumir_periodo(
            tabla, fechas_programadas.strftime("%Y-%m").tolist(), nombres, meses_fallback,
        )

    comparables = {
        nombre: metricas["mae_mxn_kg"]
        for nombre, metricas in reportes[PERIODO_VALIDACION]["modelos"].items()
        if metricas["mae_mxn_kg"] is not None
    }
    ganador = min(
        comparables,
        key=lambda nombre: (comparables[nombre], nombre != PERSISTENCIA, nombre),
        default=None,
    )
    reporte = {
        "configuracion": {
            "horizonte_meses": 1,
            "fin_entrenamiento_referencia": FIN_ENTRENAMIENTO,
            "n_meses_entrenamiento_referencia": n_entrenamiento,
            "meses_excluidos_baja_cobertura": list(BAJA_COBERTURA),
            "meses_abiertos_excluidos": meses_abiertos,
            "rezagos_comunes_meses": [1, 12],
            "fallback_si_modelo_no_disponible": PERSISTENCIA,
            "modelos": CONFIGURACIONES_MODELOS,
            "ventanas": {
                periodo: {
                    "inicio": inicio,
                    "fin": fin,
                    "ajuste": "expansivo" if periodo == PERIODO_VALIDACION else "fijo",
                    "uso": uso,
                }
                for periodo, (inicio, fin, uso) in VENTANAS.items()
            },
        },
        "seleccion": {
            "periodo": PERIODO_VALIDACION,
            "metrica": "mae_mxn_kg",
            "modelo_ganador_validacion": ganador,
            "modelo_recomendado": PERSISTENCIA,
            "criterio_recomendacion": "Mantener la persistencia hasta contar con evidencia prospectiva.",
        },
        "periodos": reportes,
    }
    predicciones = pd.concat(tablas, ignore_index=True) if tablas else pd.DataFrame(columns=COLUMNAS_PREDICCIONES)
    return reporte, predicciones
