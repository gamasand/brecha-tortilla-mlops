"""Cotejo opcional con la instantánea que usó la libreta original."""

from datetime import date
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import unittest

import pandas as pd

from brecha_tortilla_mlops.datos import preparar_datos


CSV_REFERENCIA = os.environ.get("BRECHA_TORTILLA_CSV")
HUELLA_CSV = "a172a7197ced61e265259e22c1e0af35d21c2b33ec1421d4a6646e9a0c7d6843"
# SHA-256 de la serie producida por la sección 2.2 de proyectortillas.ipynb.
HUELLA_LIBRETA = "2555663d5f3444dd63b34172b76838a1597bb66af83f43eed2670d8702bef38f"


@unittest.skipUnless(CSV_REFERENCIA, "Indica el CSV original con BRECHA_TORTILLA_CSV.")
class ReferenciaTest(unittest.TestCase):
    def test_reproduce_serie_y_cobertura_originales(self):
        contenido = Path(CSV_REFERENCIA).read_bytes()
        self.assertEqual(sha256(contenido).hexdigest(), HUELLA_CSV)
        mensual, calidad = preparar_datos(pd.read_csv(BytesIO(contenido)), date(2026, 4, 17))
        self.assertEqual(calidad["pares_validos"], 152613)
        self.assertEqual(calidad["combinaciones_sin_par"], 4688)
        self.assertEqual(calidad["meses_con_brecha"], 232)

        serie = mensual.set_index("mes")["brecha_mediana_mxn_kg"].rename("brecha")
        serie.index = pd.to_datetime(serie.index, format="%Y-%m").rename("fecha")
        csv = serie.to_csv(float_format="%.12f", lineterminator="\n")
        self.assertEqual(sha256(csv.encode("utf-8")).hexdigest(), HUELLA_LIBRETA)

        por_mes = mensual.set_index("mes")
        columnas = ["lugares_con_pares", "pares_validos", "mes_cerrado_al_corte"]
        self.assertEqual(por_mes.loc["2020-06", columnas].tolist(), [2, 26, True])
        self.assertEqual(por_mes.loc["2026-03", columnas].tolist(), [54, 648, True])
        self.assertEqual(por_mes.loc["2026-04", columnas].tolist(), [54, 327, False])
