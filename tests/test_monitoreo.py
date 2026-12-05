"""Pruebas de puntuación y registro de pronósticos mensuales."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pandas as pd

from brecha_tortilla_mlops.monitoreo import evaluar_pronostico
from brecha_tortilla_mlops.seguimiento import actualizar_monitoreo


def pronostico_archivado(mes, principal, candidato, hora_utc="02:00:00"):
    objetivo = pd.Period(mes, freq="M")
    base = objetivo - 1
    registrado = f"{objetivo.start_time.date().isoformat()}T{hora_utc}+00:00"
    return {
        "version_esquema": 1,
        "id_version": sha256(f"{registrado}/{principal}/{candidato}".encode()).hexdigest(),
        "fecha_corte": base.end_time.date().isoformat(),
        "registrado_utc": registrado,
        "mes_base": str(base),
        "mes_objetivo": mes,
        "unidad": "MXN/kg",
        "modelos": {
            "principal": {"id": "persistencia", "pronostico_mxn_kg": float(principal)},
            "candidato": {"id": "mediana_12", "pronostico_mxn_kg": float(candidato)},
        },
    }


def datos_observados(mes, brecha, corte, ultima_fecha=None, *, cerrado=True, pares=648):
    objetivo = pd.Period(mes, freq="M")
    meses = pd.period_range(objetivo - 3, objetivo, freq="M").astype(str)
    serie = pd.DataFrame(
        {
            "mes": meses,
            "brecha_mediana_mxn_kg": [9.8, 10.1, 90.0, float(brecha)],
            "mes_cerrado_al_corte": [True, True, True, cerrado],
            "lugares_con_pares": 54,
            "lugares_observados": 54,
            "pares_validos": [648, 648, 648, pares],
            "combinaciones_observadas": [660, 660, 660, pares + 12],
        }
    )
    maxima = ultima_fecha or corte
    calidad = {
        "fecha_corte": corte,
        "fecha_maxima": maxima,
        "sha256_csv": sha256(f"{maxima}/{brecha}".encode()).hexdigest(),
        "sha256_serie_mensual": sha256(f"{mes}/{brecha}/{cerrado}".encode()).hexdigest(),
        "precios_faltantes": 6,
    }
    return serie, calidad


def registro_observado(pronostico, brecha, corte=None):
    mes = pronostico["mes_objetivo"]
    cierre = pd.Period(mes, freq="M").end_time.date().isoformat()
    serie, calidad = datos_observados(mes, brecha, corte or cierre, cierre)
    return evaluar_pronostico(pronostico, serie, calidad)


class MonitoreoTest(unittest.TestCase):
    def test_puntua_con_los_valores_archivados_en_marzo(self):
        pronostico = pronostico_archivado("2026-04", 10.9, 10.9275, "07:00:00")
        resultado = registro_observado(pronostico, 11.2)

        self.assertEqual(resultado["id_version"], pronostico["id_version"])
        self.assertEqual(resultado["fecha_corte_pronostico"], "2026-03-31")
        self.assertEqual(resultado["estado"], "observado")
        self.assertEqual(resultado["modalidad"], "retrospectiva")
        self.assertEqual(resultado["observado_mxn_kg"], 11.2)
        self.assertEqual(resultado["modelos"]["principal"]["pronostico_mxn_kg"], 10.9)
        self.assertEqual(resultado["modelos"]["candidato"]["pronostico_mxn_kg"], 10.9275)
        self.assertAlmostEqual(
            resultado["modelos"]["principal"]["error_absoluto_mxn_kg"], 0.3
        )
        self.assertAlmostEqual(
            resultado["modelos"]["candidato"]["error_absoluto_mxn_kg"], 0.2725
        )

    def test_abril_parcial_permanece_pendiente_al_mover_el_corte(self):
        pronostico = pronostico_archivado("2026-04", 10.9, 10.9275)
        for corte, cerrado in (("2026-04-17", False), ("2026-04-30", True)):
            with self.subTest(corte=corte):
                serie, calidad = datos_observados(
                    "2026-04", 11.2, corte, "2026-04-17", cerrado=cerrado, pares=327
                )
                resultado = evaluar_pronostico(pronostico, serie, calidad)

                self.assertEqual(resultado["estado"], "pendiente")
                self.assertIsNone(resultado["observado_mxn_kg"])
                self.assertTrue(resultado["motivo"])
                for modelo in resultado["modelos"].values():
                    self.assertIsNone(modelo["error_absoluto_mxn_kg"])


class SeguimientoTest(unittest.TestCase):
    def setUp(self):
        temporal = TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.ruta = Path(temporal.name) / "monitoreo.json"

    def test_repetir_la_misma_observacion_no_modifica_el_registro(self):
        pronostico = pronostico_archivado("2026-04", 10, 11)
        evento = registro_observado(pronostico, 11)
        primero = actualizar_monitoreo(self.ruta, evento)
        original = self.ruta.read_bytes()

        segundo = actualizar_monitoreo(self.ruta, evento)

        self.assertEqual(segundo, primero)
        self.assertEqual(self.ruta.read_bytes(), original)
        self.assertEqual(len(segundo["registros"]), 1)

    def test_mae_usa_un_pronostico_prospectivo_por_mes(self):
        temprano = pronostico_archivado("2026-04", 10, 11, "02:00:00")
        tarde = pronostico_archivado("2026-04", 5, 6, "06:00:00")
        retrospectivo = pronostico_archivado("2026-04", 0, 0, "08:00:00")
        eventos = (
            registro_observado(tarde, 11),
            registro_observado(pronostico_archivado("2026-05", 12, 11), 14),
            registro_observado(temprano, 11),
            registro_observado(pronostico_archivado("2026-06", 11, 10), 15),
            registro_observado(temprano, 12, "2026-05-02"),
            registro_observado(retrospectivo, 11),
        )
        for evento in eventos:
            seguimiento = actualizar_monitoreo(self.ruta, evento)

        self.assertEqual(len(seguimiento["registros"]), len(eventos))
        prospectivo = seguimiento["resumen"]["prospectivo"]
        self.assertEqual(prospectivo["meses_puntuados"], 3)
        self.assertEqual(prospectivo["meses_ultimos_3"], ["2026-04", "2026-05", "2026-06"])
        self.assertEqual(seguimiento["resumen"]["retrospectivo"]["meses_puntuados"], 1)
        mae = prospectivo["mae_ultimos_3_mxn_kg"]
        self.assertAlmostEqual(mae["principal"], (2.0 + 2.0 + 4.0) / 3.0)
        self.assertAlmostEqual(mae["candidato"], (1.0 + 3.0 + 5.0) / 3.0)


if __name__ == "__main__":
    unittest.main()
