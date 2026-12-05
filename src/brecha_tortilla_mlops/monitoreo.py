"""Contraste de una versión archivada con una observación mensual cerrada."""

from calendar import monthrange
from datetime import UTC, date, datetime, time, timedelta, timezone
from math import isfinite
import re

import pandas as pd

from .evaluacion import COLUMNA_BRECHA, _preparar_serie
from .pronostico import TOLERANCIA_CIERRE_DIAS


HORA_LOCAL = timezone(timedelta(hours=-7))
VENTANA_COBERTURA_MESES = 12
MINIMO_MESES_COBERTURA = 3
UMBRAL_COBERTURA = 0.75
INDICADORES_COBERTURA = ("lugares_con_pares", "pares_validos")
COLUMNAS_COBERTURA = (*INDICADORES_COBERTURA, "lugares_observados", "combinaciones_observadas")


def _fecha(valor: str, nombre: str) -> date:
    try:
        fecha = date.fromisoformat(valor)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{nombre} debe ser una fecha válida con formato AAAA-MM-DD.") from error
    if fecha.isoformat() != valor:
        raise ValueError(f"{nombre} debe tener formato AAAA-MM-DD.")
    return fecha


def _inicio_mes(mes: str) -> date:
    return _fecha(f"{mes}-01", "El mes")


def _fin_mes(inicio: date) -> date:
    return inicio.replace(day=monthrange(inicio.year, inicio.month)[1])


def _huella(valor: str, nombre: str) -> str:
    if not isinstance(valor, str) or re.fullmatch(r"[0-9a-f]{64}", valor) is None:
        raise ValueError(f"{nombre} debe ser una huella SHA-256 hexadecimal en minúsculas.")
    return valor


def _metadatos_pronostico(pronostico: dict) -> tuple[str, str, date, datetime, dict]:
    if not isinstance(pronostico, dict):
        raise ValueError("El pronóstico debe ser un objeto JSON.")
    if type(pronostico.get("version_esquema")) is not int or pronostico["version_esquema"] != 1:
        raise ValueError("Se requiere un pronóstico con versión de esquema 1.")
    if pronostico.get("unidad") != "MXN/kg":
        raise ValueError("La unidad del pronóstico debe ser MXN/kg.")

    version = _huella(pronostico.get("id_version"), "id_version")
    mes = pronostico.get("mes_objetivo")
    inicio = _inicio_mes(mes)
    base = _inicio_mes(pronostico.get("mes_base"))
    corte = _fecha(pronostico.get("fecha_corte"), "El corte del pronóstico")
    meses_entre = (inicio.year - base.year) * 12 + inicio.month - base.month
    if meses_entre != 1 or not _fin_mes(base) <= corte < _fin_mes(inicio):
        raise ValueError("El pronóstico debe corresponder al mes siguiente al mes base cerrado.")
    try:
        registrado = datetime.fromisoformat(pronostico["registrado_utc"])
        if registrado.utcoffset() is None:
            raise ValueError("Se necesita un desplazamiento horario.")
        registrado = registrado.astimezone(UTC)
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise ValueError("registrado_utc debe contener la fecha y hora con zona horaria.") from error

    publicados = pronostico.get("modelos")
    if not isinstance(publicados, dict):
        raise ValueError("Faltan los modelos publicados del pronóstico.")
    modelos = {}
    for rol in ("principal", "candidato"):
        modelo = publicados.get(rol)
        if not isinstance(modelo, dict) or not isinstance(modelo.get("id"), str) or not modelo["id"].strip():
            raise ValueError(f"Falta el identificador del modelo {rol}.")
        valor = modelo.get("pronostico_mxn_kg")
        try:
            if type(valor) not in (int, float) or not isfinite(valor):
                raise ValueError(f"El pronóstico del modelo {rol} debe ser numérico y finito.")
        except OverflowError as error:
            raise ValueError(f"El pronóstico del modelo {rol} está fuera del rango numérico.") from error
        modelos[rol] = {"id": modelo["id"], "pronostico_mxn_kg": float(valor), "error_absoluto_mxn_kg": None}
    return version, mes, corte, registrado, modelos


def _metadatos_observacion(calidad: dict) -> tuple[date, date, dict]:
    if not isinstance(calidad, dict):
        raise ValueError("El informe de calidad de la observación debe ser un objeto JSON.")
    corte = _fecha(calidad.get("fecha_corte"), "El corte de observación")
    ultima = _fecha(calidad.get("fecha_maxima"), "La última fecha observada")
    if ultima > corte:
        raise ValueError("La última fecha observada debe ser igual o anterior al corte de observación.")
    faltantes = calidad.get("precios_faltantes")
    if faltantes is not None and (type(faltantes) is not int or faltantes < 0):
        raise ValueError("precios_faltantes debe ser un conteo entero no negativo.")
    datos = {
        "fecha_maxima": ultima.isoformat(),
        "sha256_csv": _huella(calidad.get("sha256_csv"), "sha256_csv"),
        "sha256_serie_mensual": _huella(calidad.get("sha256_serie_mensual"), "sha256_serie_mensual"),
        "precios_faltantes": faltantes,
    }
    return corte, ultima, datos


def _tabla_cobertura(serie: pd.DataFrame) -> pd.DataFrame:
    if not set(COLUMNAS_COBERTURA).issubset(serie.columns):
        raise ValueError("Faltan columnas de cobertura en la serie mensual de la observación.")
    cobertura = pd.DataFrame(index=pd.Index(serie["mes"].astype("string"), name="mes"))
    for columna in COLUMNAS_COBERTURA:
        origen = serie[columna]
        valores = pd.to_numeric(origen, errors="coerce")
        if (
            origen.map(pd.api.types.is_bool).any() or pd.api.types.is_complex_dtype(valores)
            or valores.isna().any() or not valores.map(isfinite).all()
            or not valores.ge(0).all() or not valores.mod(1).eq(0).all()
        ):
            raise ValueError(f"{columna} debe contener conteos enteros no negativos.")
        cobertura[columna] = valores.to_numpy()
    if (
        cobertura["pares_validos"].gt(cobertura["combinaciones_observadas"]).any()
        or cobertura["lugares_con_pares"].gt(cobertura["lugares_observados"]).any()
    ):
        raise ValueError("Los conteos de cobertura mensual son incompatibles entre sí.")
    return cobertura


def _resumir_cobertura(
    cobertura: pd.DataFrame, objetivo: pd.Series, mes: str, dias_sin_registros: int
) -> dict:
    actual = {columna: None for columna in COLUMNAS_COBERTURA}
    if mes in cobertura.index:
        actual = {columna: int(cobertura.at[mes, columna]) for columna in COLUMNAS_COBERTURA}
    combinaciones_sin_par = None
    if actual["pares_validos"] is not None:
        combinaciones_sin_par = actual["combinaciones_observadas"] - actual["pares_validos"]

    meses_validos = [fecha.date().isoformat()[:7] for fecha in objetivo.dropna().index]
    desde = str(pd.Period(mes, freq="M") - VENTANA_COBERTURA_MESES)
    recientes = cobertura.loc[
        cobertura.index.isin(meses_validos) & (cobertura.index >= desde) & (cobertura.index < mes)
        & cobertura["pares_validos"].gt(0) & cobertura["lugares_con_pares"].gt(0),
        list(INDICADORES_COBERTURA),
    ]
    referencia = {
        "ventana_meses": VENTANA_COBERTURA_MESES,
        "minimo_meses": MINIMO_MESES_COBERTURA,
        "n_meses": len(recientes),
        "umbral_fraccion": UMBRAL_COBERTURA,
    }
    alertas = []
    for indicador in INDICADORES_COBERTURA:
        mediana = float(recientes[indicador].median()) if len(recientes) >= MINIMO_MESES_COBERTURA else None
        fraccion = actual[indicador] / mediana if actual[indicador] is not None and mediana else None
        referencia[f"mediana_{indicador}"] = mediana
        referencia[f"fraccion_{indicador}"] = fraccion
        if fraccion is not None and fraccion < UMBRAL_COBERTURA:
            alertas.append(f"{indicador}_bajo_umbral")

    return {
        **actual,
        "combinaciones_sin_par": combinaciones_sin_par,
        "dias_sin_registros_al_fin_del_mes_objetivo": dias_sin_registros,
        "tolerancia_dias_sin_registros_al_fin_del_mes_objetivo": TOLERANCIA_CIERRE_DIAS,
        "referencia_reciente": referencia,
        "alertas": alertas,
    }


def evaluar_pronostico(pronostico: dict, serie: pd.DataFrame, calidad: dict) -> dict:
    """Registra errores solo cuando se pueda observar el mes objetivo cerrado."""
    version, mes, corte_pronostico, registrado, modelos = _metadatos_pronostico(pronostico)
    corte_observacion, ultima, datos = _metadatos_observacion(calidad)
    if corte_observacion < corte_pronostico:
        raise ValueError("El corte de observación debe ser igual o posterior al corte del pronóstico.")
    if not isinstance(serie, pd.DataFrame):
        raise ValueError("Se requiere una tabla con la serie mensual de la observación.")
    objetivo, meses_abiertos = _preparar_serie(serie)
    tabla_cobertura = _tabla_cobertura(serie)

    inicio = _inicio_mes(mes)
    fin = _fin_mes(inicio)
    inicio_local = datetime.combine(inicio, time.min, HORA_LOCAL)
    prospectivo = corte_pronostico < inicio and registrado < inicio_local
    dias_sin_registros = max(0, (fin - ultima).days)
    cobertura = _resumir_cobertura(tabla_cobertura, objetivo, mes, dias_sin_registros)
    brechas = serie.set_index(serie["mes"].astype("string"))[COLUMNA_BRECHA]
    brecha = brechas.get(mes)
    observado = None
    if corte_observacion < fin:
        motivo = "El mes objetivo aún no ha terminado al corte de observación."
    elif mes not in tabla_cobertura.index:
        motivo = "La serie de observación no contiene el mes objetivo."
    elif dias_sin_registros > TOLERANCIA_CIERRE_DIAS:
        motivo = "La última fecha observada no alcanza la cobertura requerida para el cierre."
    elif mes in meses_abiertos:
        motivo = "La serie de observación marca el mes objetivo como abierto."
    elif not cobertura["pares_validos"] or not cobertura["lugares_con_pares"] or pd.isna(brecha):
        motivo = "El mes objetivo no tiene una brecha válida con pares observados."
    else:
        motivo = None
        observado = float(brecha)
        for modelo in modelos.values():
            error = abs(observado - modelo["pronostico_mxn_kg"])
            if not isfinite(error):
                raise ValueError("El error observado está fuera del rango numérico.")
            modelo["error_absoluto_mxn_kg"] = error

    return {
        "id_version": version,
        "mes_objetivo": mes,
        "fecha_corte_pronostico": corte_pronostico.isoformat(),
        "registrado_utc_pronostico": registrado.isoformat(),
        "fecha_corte_observacion": corte_observacion.isoformat(),
        "modalidad": "prospectiva" if prospectivo else "retrospectiva",
        "estado": "pendiente" if observado is None else "observado",
        "motivo": motivo,
        "observado_mxn_kg": observado,
        "modelos": modelos,
        "cobertura": cobertura,
        "datos_observacion": datos,
    }
