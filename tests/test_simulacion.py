import unittest

import pandas as pd

from brecha_tortilla_mlops.evaluacion import COLUMNA_BRECHA, COLUMNA_CIERRE
from brecha_tortilla_mlops.simulacion import simular_corte


def _serie(inicio: str, fin: str) -> pd.DataFrame:
    meses = pd.period_range(inicio, fin, freq="M").astype(str)
    return pd.DataFrame({
        "mes": meses,
        COLUMNA_BRECHA: [5.0 + indice / 2 for indice in range(len(meses))],
        "lugares_con_pares": 50,
        "pares_validos": 600,
        "lugares_observados": 52,
        "combinaciones_observadas": 620,
        COLUMNA_CIERRE: True,
    })


def _calidad(corte: str, ultima_fecha: str) -> dict:
    return {
        "fecha_corte": corte,
        "fecha_maxima": ultima_fecha,
        "sha256_csv": "a" * 64,
        "sha256_serie_mensual": "b" * 64,
    }


class SimulacionTest(unittest.TestCase):
    def test_el_objetivo_solo_afecta_errores_y_los_meses_posteriores_no_afectan_el_resultado(self):
        serie = _serie("2024-10", "2026-03")
        copia = serie.copy(deep=True)
        calidad = _calidad("2026-03-31", "2026-03-30")
        esperado = simular_corte(serie, calidad, "2025-01", "2025-10")
        pd.testing.assert_frame_equal(serie, copia)
        self.assertEqual(esperado["mes_objetivo"], "2025-11")
        self.assertEqual(esperado["estado"], "observado")

        posterior = serie.copy()
        posterior.loc[posterior["mes"] > "2025-11", COLUMNA_BRECHA] += 1000
        self.assertEqual(simular_corte(posterior, calidad, "2025-01", "2025-10"), esperado)

        posterior.loc[posterior["mes"] == "2025-11", COLUMNA_BRECHA] += 10
        puntuado = simular_corte(posterior, calidad, "2025-01", "2025-10")
        self.assertEqual(puntuado["observado_mxn_kg"], esperado["observado_mxn_kg"] + 10)
        for rol in ("principal", "candidato"):
            with self.subTest(rol=rol):
                anterior = esperado["modelos"][rol]
                nuevo = puntuado["modelos"][rol]
                self.assertEqual(nuevo["pronostico_mxn_kg"], anterior["pronostico_mxn_kg"])
                self.assertEqual(nuevo["error_absoluto_mxn_kg"], anterior["error_absoluto_mxn_kg"] + 10)

    def test_rechaza_historia_con_un_hueco_si_quedan_menos_de_seis_cambios(self):
        serie = _serie("2024-10", "2026-03")
        sin_abril = serie.loc[serie["mes"] != "2025-04"]
        calidad = _calidad("2026-03-31", "2026-03-30")
        with self.assertRaisesRegex(ValueError, "requiere 6 cambios"):
            simular_corte(sin_abril, calidad, "2025-01", "2025-08")

    def test_mes_inicial_cambia_la_mediana_del_historial_incluido(self):
        serie = _serie("2025-01", "2025-11")
        serie.loc[serie["mes"] < "2025-11", COLUMNA_BRECHA] = [5, 0, -5, -10, -9, -7, -4, 0, 5, 11]
        calidad = _calidad("2025-11-30", "2025-11-30")
        extensa = simular_corte(serie, calidad, "2025-01", "2025-10")
        breve = simular_corte(serie, calidad, "2025-04", "2025-10")
        self.assertEqual(extensa["modelos"]["principal"], breve["modelos"]["principal"])
        self.assertEqual(extensa["modelos"]["candidato"]["pronostico_mxn_kg"], 12)
        self.assertEqual(breve["modelos"]["candidato"]["pronostico_mxn_kg"], 12.75)

    def test_abril_parcial_sigue_pendiente_aunque_se_mueva_el_corte(self):
        serie = _serie("2025-01", "2026-04")
        serie.loc[serie["mes"] == "2026-04", COLUMNA_CIERRE] = False
        calidad = _calidad("2026-04-17", "2026-04-17")
        parcial = simular_corte(serie, calidad, "2025-01", "2026-03")
        self.assertEqual(parcial["mes_objetivo"], "2026-04")
        self.assertEqual(parcial["estado"], "pendiente")
        self.assertIsNone(parcial["observado_mxn_kg"])
        self.assertTrue(all(modelo["error_absoluto_mxn_kg"] is None for modelo in parcial["modelos"].values()))

        serie.loc[serie["mes"] == "2026-04", COLUMNA_CIERRE] = True
        calidad["fecha_corte"] = "2026-04-30"
        sin_mas_datos = simular_corte(serie, calidad, "2025-01", "2026-03")
        self.assertEqual(sin_mas_datos["estado"], "pendiente")
        with self.assertRaisesRegex(ValueError, "La fuente llega"):
            simular_corte(serie, calidad, "2025-01", "2026-04")

    def test_junio_de_2020_no_aporta_una_observacion_puntuable(self):
        serie = _serie("2019-05", "2020-07")
        calidad = _calidad("2020-07-31", "2020-07-31")
        simulado = simular_corte(serie, calidad, "2019-06", "2020-05")
        self.assertEqual(simulado["mes_objetivo"], "2020-06")
        self.assertEqual(simulado["estado"], "pendiente")
        self.assertIsNone(simulado["observado_mxn_kg"])
