import unittest
from datetime import date

import pandas as pd

from brecha_tortilla_mlops.datos import ErrorDatos, preparar_datos


COLUMNAS = ["State", "City", "Year", "Month", "Day", "Store type", "Price per kilogram"]
TORTILLERIA = "Mom and Pop Store"
AUTOSERVICIO = "Big Retail Store"


class PrepararDatosTest(unittest.TestCase):
    def test_brecha_mensual_cobertura_y_corte_inclusivo(self):
        datos = pd.DataFrame(
            [
                (" D.F. ", "D.F.", 2020, 1, 1, TORTILLERIA, 12),
                ("Ciudad de México", "Ciudad  de México", 2020, 1, 1, AUTOSERVICIO, 10),
                ("D.F.", "D.F.", 2020, 1, 2, TORTILLERIA, 14),
                ("D.F.", "D.F.", 2020, 1, 2, AUTOSERVICIO, 10),
                ("D.F.", "D.F.", 2020, 1, 3, TORTILLERIA, 16),
                ("D.F.", "D.F.", 2020, 1, 3, AUTOSERVICIO, 10),
                ("Sonora", "Hermosillo", 2020, 1, 4, TORTILLERIA, 30),
                ("Sonora", "Hermosillo", 2020, 1, 4, AUTOSERVICIO, 10),
                ("D.F.", "D.F.", 2020, 3, 12, TORTILLERIA, None),
                ("D.F.", "D.F.", 2020, 3, 12, AUTOSERVICIO, 12),
                ("Sonora", "Hermosillo", 2020, 3, 13, TORTILLERIA, 0),
                ("Sonora", "Hermosillo", 2020, 3, 13, AUTOSERVICIO, 12),
                ("Sonora", "Hermosillo", 2020, 3, 14, TORTILLERIA, -1),
                ("Sonora", "Hermosillo", 2020, 3, 14, AUTOSERVICIO, 12),
                ("D.F.", "D.F.", 2020, 3, 15, TORTILLERIA, 30),
                ("D.F.", "D.F.", 2020, 3, 15, AUTOSERVICIO, 20),
                ("D.F.", "D.F.", 2020, 3, 16, TORTILLERIA, 100),
                ("D.F.", "D.F.", 2020, 3, 16, AUTOSERVICIO, 20),
            ],
            columns=COLUMNAS,
        )

        mensual, calidad = preparar_datos(datos, date(2020, 3, 15))

        self.assertEqual(
            mensual.columns.tolist(),
            [
                "mes",
                "brecha_mediana_mxn_kg",
                "lugares_con_pares",
                "pares_validos",
                "lugares_observados",
                "combinaciones_observadas",
                "mes_cerrado_al_corte",
            ],
        )
        self.assertEqual(mensual["mes"].tolist(), ["2020-01", "2020-02", "2020-03"])
        # Las medianas de los dos lugares en enero son 4 y 20, aunque aportan 3 y 1 pares.
        self.assertEqual(mensual.loc[0, "brecha_mediana_mxn_kg"], 12)
        self.assertTrue(pd.isna(mensual.loc[1, "brecha_mediana_mxn_kg"]))
        self.assertEqual(mensual.loc[2, "brecha_mediana_mxn_kg"], 10)
        self.assertEqual(mensual["lugares_con_pares"].tolist(), [2, 0, 1])
        self.assertEqual(mensual["pares_validos"].tolist(), [4, 0, 1])
        self.assertEqual(mensual["lugares_observados"].tolist(), [2, 0, 2])
        self.assertEqual(mensual["combinaciones_observadas"].tolist(), [4, 0, 4])
        self.assertEqual(mensual["mes_cerrado_al_corte"].tolist(), [True, True, False])

        esperado = {
            "fecha_corte": "2020-03-15",
            "filas_leidas": 18,
            "filas_al_corte": 16,
            "filas_fuera_de_corte": 2,
            "fecha_minima": "2020-01-01",
            "fecha_maxima": "2020-03-15",
            "lugares_observados": 2,
            "precios_faltantes": 1,
            "precios_cero": 1,
            "precios_negativos": 1,
            "pares_validos": 5,
            "combinaciones_sin_par": 3,
            "meses": 3,
            "meses_con_brecha": 2,
        }
        self.assertEqual({clave: calidad[clave] for clave in esperado}, esperado)

    def test_rechaza_columna_requerida_ausente(self):
        datos = pd.DataFrame(columns=COLUMNAS[:-1])

        with self.assertRaises(ErrorDatos):
            preparar_datos(datos, date(2020, 1, 31))

    def test_rechaza_fecha_invalida_aunque_el_mes_sea_posterior_al_corte(self):
        datos = pd.DataFrame(
            [
                ("Sonora", "Hermosillo", 2020, 1, 1, TORTILLERIA, 12),
                ("Sonora", "Hermosillo", 2020, 1, 1, AUTOSERVICIO, 10),
                ("Sonora", "Hermosillo", 2020, 2, 30, TORTILLERIA, 12),
            ],
            columns=COLUMNAS,
        )

        with self.assertRaises(ErrorDatos):
            preparar_datos(datos, date(2020, 1, 31))

    def test_rechaza_canal_desconocido(self):
        datos = pd.DataFrame(
            [
                ("Sonora", "Hermosillo", 2020, 1, 1, AUTOSERVICIO, 10),
                ("Sonora", "Hermosillo", 2020, 1, 1, "Otro canal", 12),
            ],
            columns=COLUMNAS,
        )

        with self.assertRaises(ErrorDatos):
            preparar_datos(datos, date(2020, 1, 31))

    def test_rechaza_precios_invalidos(self):
        for precio in ("doce", float("inf"), float("-inf")):
            with self.subTest(precio=precio):
                datos = pd.DataFrame(
                    [
                        ("Sonora", "Hermosillo", 2020, 1, 1, TORTILLERIA, precio),
                        ("Sonora", "Hermosillo", 2020, 1, 1, AUTOSERVICIO, 10),
                    ],
                    columns=COLUMNAS,
                )

                with self.assertRaises(ErrorDatos):
                    preparar_datos(datos, date(2020, 1, 31))

    def test_rechaza_duplicados_despues_de_normalizar(self):
        datos = pd.DataFrame(
            [
                ("D.F.", "D.F.", 2020, 1, 1, TORTILLERIA, 12),
                ("Ciudad de México", "Ciudad  de México", 2020, 1, 1, TORTILLERIA, 13),
                ("Ciudad de México", "Ciudad de México", 2020, 1, 1, AUTOSERVICIO, 10),
            ],
            columns=COLUMNAS,
        )

        with self.assertRaises(ErrorDatos):
            preparar_datos(datos, date(2020, 1, 31))
