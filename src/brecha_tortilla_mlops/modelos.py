"""Modelos de pronóstico a un mes y sus variables históricas."""

from dataclasses import dataclass
from math import cos, nan, sin, tau

import pandas as pd
from sklearn.base import RegressorMixin
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression, Ridge
from sklearn.pipeline import Pipeline, make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits


REZAGOS_LINEAL = ("rezago_1", "rezago_12")
REZAGOS_DIFERENCIAS = (1, 2, 3, 12)
VENTANAS_TENDENCIA = (3, 6, 12)
VARIABLES_DIFERENCIAS = (
    *(f"cambio_rezago_{meses}" for meses in REZAGOS_DIFERENCIAS),
    *(f"tendencia_media_{meses}" for meses in VENTANAS_TENDENCIA),
    "seno_mes",
    "coseno_mes",
)
CAMBIOS_MINIMOS = 6
EJEMPLOS_MINIMOS = 24
MEDIANAS = {"mediana_12_025": 0.25, "mediana_12": 0.50, "mediana_12_075": 0.75}
PARAMETROS_RIDGE = {"alpha": 10.0}
PARAMETROS_BOOSTING = {
    "max_iter": 100,
    "max_leaf_nodes": 5,
    "min_samples_leaf": 12,
    "learning_rate": 0.05,
    "l2_regularization": 1.0,
    "random_state": 42,
}
CONFIGURACIONES_MODELOS = {
    "persistencia": {"metodo": "Última brecha observada", "variables": ["rezago_1"]},
    "lineal_original": {
        "metodo": "Regresión lineal de la libreta",
        "objetivo": "nivel de la brecha",
        "variables": list(REZAGOS_LINEAL),
        "ejemplos_minimos": EJEMPLOS_MINIMOS,
    },
    **{
        nombre: {
            "metodo": "Mediana amortiguada de los cambios mensuales previos",
            "ventana_meses": 12,
            "cambios_minimos": CAMBIOS_MINIMOS,
            "amortiguacion": factor,
        }
        for nombre, factor in MEDIANAS.items()
    },
    "ridge_diferencias": {
        "metodo": "Regresión Ridge del cambio mensual",
        "objetivo": "cambio respecto al mes anterior",
        "variables": list(VARIABLES_DIFERENCIAS),
        "imputacion": "mediana del entrenamiento",
        "escalamiento": "media y desviación estándar del entrenamiento",
        "ejemplos_minimos": EJEMPLOS_MINIMOS,
        **PARAMETROS_RIDGE,
    },
    "hist_gradient_diferencias": {
        "metodo": "Gradient boosting por histogramas del cambio mensual",
        "objetivo": "cambio respecto al mes anterior",
        "variables": list(VARIABLES_DIFERENCIAS),
        "imputacion": "manejo nativo de faltantes",
        "ejemplos_minimos": EJEMPLOS_MINIMOS,
        **PARAMETROS_BOOSTING,
    },
}


@dataclass(frozen=True)
class Modelo:
    estimador: RegressorMixin | Pipeline | None = None
    columnas: tuple[str, ...] = ()
    predice_cambio: bool = False
    amortiguacion: float | None = None

    def predecir(self, fila: pd.Series) -> float:
        anterior = fila["rezago_1"]
        if pd.isna(anterior):
            return nan
        if self.amortiguacion is not None:
            mediana = fila["deriva_mediana_12"]
            if pd.isna(mediana):
                return nan
            return float(anterior + self.amortiguacion * mediana)
        if self.estimador is None:
            return float(anterior)

        variables = fila[list(self.columnas)].to_frame().T
        if not self.predice_cambio and variables.isna().any(axis=None):
            return nan
        prediccion = self.estimador.predict(variables)[0]
        if self.predice_cambio:
            prediccion += anterior
        return float(prediccion)


def construir_variables(serie: pd.Series) -> pd.DataFrame:
    """Obtiene los predictores disponibles antes de cada mes objetivo."""
    serie = serie.asfreq("MS")
    cambio = serie.diff()
    rezago_1 = serie.shift(1)
    variables = pd.DataFrame(
        {
            "rezago_1": rezago_1,
            "rezago_12": serie.shift(12),
            "deriva_mediana_12": cambio.shift(1).rolling(12, min_periods=CAMBIOS_MINIMOS).median(),
        }
    )
    for meses in REZAGOS_DIFERENCIAS:
        variables[f"cambio_rezago_{meses}"] = cambio.shift(meses)
    for meses in VENTANAS_TENDENCIA:
        variables[f"tendencia_media_{meses}"] = (rezago_1 - serie.shift(meses + 1)) / meses
    angulo = serie.index.month * tau / 12
    variables["seno_mes"] = angulo.map(sin)
    variables["coseno_mes"] = angulo.map(cos)
    return variables


def _entrenar(
    estimador: RegressorMixin | Pipeline,
    meta: pd.Series,
    variables: pd.DataFrame,
    columnas: tuple[str, ...],
    *,
    predice_cambio: bool = False,
) -> Modelo | None:
    x = variables.loc[:, list(columnas)]
    disponibles = meta.notna()
    if not predice_cambio:
        disponibles &= x.notna().all(axis=1)
    if disponibles.sum() < EJEMPLOS_MINIMOS:
        return None
    estimador.fit(x.loc[disponibles], meta.loc[disponibles])
    return Modelo(estimador, columnas, predice_cambio)


def ajustar_modelos(serie: pd.Series, variables: pd.DataFrame) -> dict[str, Modelo | None]:
    """Ajusta los modelos usando únicamente los meses de la serie de entrenamiento."""
    serie = serie.asfreq("MS")
    variables = variables.reindex(serie.index)
    cambio = serie.diff()
    ridge = make_pipeline(
        SimpleImputer(strategy="median", keep_empty_features=True),
        StandardScaler(),
        Ridge(**PARAMETROS_RIDGE),
    )
    with threadpool_limits(limits=1):
        return {
            "persistencia": Modelo(),
            "lineal_original": _entrenar(LinearRegression(), serie, variables, REZAGOS_LINEAL),
            **{nombre: Modelo(amortiguacion=factor) for nombre, factor in MEDIANAS.items()},
            "ridge_diferencias": _entrenar(
                ridge, cambio, variables, VARIABLES_DIFERENCIAS, predice_cambio=True
            ),
            "hist_gradient_diferencias": _entrenar(
                HistGradientBoostingRegressor(**PARAMETROS_BOOSTING),
                cambio,
                variables,
                VARIABLES_DIFERENCIAS,
                predice_cambio=True,
            ),
        }


def pronosticar(modelos: dict[str, Modelo | None], fila: pd.Series) -> dict[str, float]:
    """Emite un pronóstico para cada método disponible o un faltante explícito."""
    with threadpool_limits(limits=1):
        return {
            nombre: modelo.predecir(fila) if modelo is not None else nan
            for nombre, modelo in modelos.items()
        }
