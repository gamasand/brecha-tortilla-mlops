"""Pruebas de evaluación temporal para la serie mensual de la brecha."""

import unittest

import pandas as pd

from brecha_tortilla_mlops.evaluacion import evaluar_serie


COLUMNA_BRECHA = "brecha_mediana_mxn_kg"
PERIODO_VALIDACION = "validacion_2016_2023"
PERIODO_REFERENCIA = "referencia_2024_2025"
PERIODO_ENSAYO = "ensayo_2026"


def serie_sintetica():
    meses = pd.period_range("2007-01", "2026-04", freq="M").astype(str)
    serie = pd.DataFrame(
        {
            "mes": meses,
            COLUMNA_BRECHA: [
                4 + 0.025 * i + 0.08 * (i % 12) + 0.025 * ((i * 7) % 13)
                for i in range(len(meses))
            ],
            "mes_cerrado_al_corte": meses != "2026-04",
        }
    )
    serie.loc[serie["mes"].isin(["2020-06", "2026-04"]), COLUMNA_BRECHA] = 10_000
    return serie


class EvaluacionTemporalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.serie = serie_sintetica()
        cls.informe, cls.predicciones = evaluar_serie(cls.serie)

    def test_compara_los_modelos_sobre_los_mismos_meses(self):
        validacion = pd.period_range("2016-01", "2023-12", freq="M").astype(str)
        referencia = pd.period_range("2024-01", "2025-12", freq="M").astype(str)
        esperados = {
            PERIODO_VALIDACION: [
                mes for mes in validacion if mes not in {"2020-06", "2020-07", "2021-06"}
            ],
            PERIODO_REFERENCIA: referencia.tolist(),
            PERIODO_ENSAYO: ["2026-01", "2026-02", "2026-03"],
        }

        self.assertFalse(self.predicciones.duplicated(["periodo", "mes", "modelo"]).any())
        self.assertEqual(set(self.predicciones["periodo"]), set(esperados))
        self.assertNotIn("2020-06", self.predicciones["mes"].tolist())
        self.assertNotIn("2026-04", self.predicciones["mes"].tolist())
        self.assertNotIn(10_000, self.predicciones["observado"].tolist())

        for periodo, meses in esperados.items():
            with self.subTest(periodo=periodo):
                informe_periodo = self.informe["periodos"][periodo]
                self.assertEqual(informe_periodo["n_meses"], len(meses))
                self.assertEqual(informe_periodo["meses_evaluados"], meses)
                predicciones = self.predicciones.loc[self.predicciones["periodo"].eq(periodo)]
                self.assertTrue({"persistencia", "lineal_original"}.issubset(predicciones["modelo"]))
                for modelo, filas in predicciones.groupby("modelo"):
                    self.assertEqual(sorted(filas["mes"]), meses)
                    errores = (filas["observado"] - filas["pronostico"]).abs()
                    pd.testing.assert_series_equal(
                        errores, filas["error_absoluto"], check_names=False
                    )
                    self.assertAlmostEqual(
                        informe_periodo["modelos"][modelo]["mae_mxn_kg"], errores.mean()
                    )

    def test_cambiar_el_futuro_no_afecta_pronosticos_anteriores_ni_seleccion(self):
        alterada = self.serie.copy()
        alterada.loc[alterada["mes"].isin(["2020-06", "2026-04"]), COLUMNA_BRECHA] = -10_000
        alterada.loc[alterada["mes"].eq("2025-12"), COLUMNA_BRECHA] = 99.0
        informe, predicciones = evaluar_serie(alterada)

        self.assertEqual(
            informe["seleccion"]["modelo_ganador_validacion"],
            self.informe["seleccion"]["modelo_ganador_validacion"],
        )
        columnas = ["periodo", "mes", "modelo", "pronostico"]
        anteriores = self.predicciones.loc[self.predicciones["mes"].le("2025-12"), columnas]
        otros_anteriores = predicciones.loc[predicciones["mes"].le("2025-12"), columnas]
        pd.testing.assert_frame_equal(
            anteriores.sort_values(columnas[:-1]).reset_index(drop=True),
            otros_anteriores.sort_values(columnas[:-1]).reset_index(drop=True),
        )

        enero = predicciones.loc[
            predicciones["mes"].eq("2026-01") & predicciones["modelo"].eq("persistencia"),
            "pronostico",
        ]
        self.assertEqual(enero.tolist(), [99.0])


if __name__ == "__main__":
    unittest.main()
