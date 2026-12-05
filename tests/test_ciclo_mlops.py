from datetime import timedelta
import unittest

import pandas as pd
from flask import Flask

from brecha_tortilla_mlops.deriva import diagnosticar_deriva
from brecha_tortilla_mlops.observabilidad import instrumentar_http
from brecha_tortilla_mlops.revision import comparar_prospectivos, recalibrar


class ObservabilidadTest(unittest.TestCase):
    def test_cuenta_respuestas_incluidos_errores_y_mide_latencia(self):
        app = Flask(__name__)
        app.add_url_rule("/healthz", "salud", lambda: ("sin pronóstico", 503))
        app.add_url_rule("/_dash-layout", "layout", lambda: ("ok", 200))
        instrumentar_http(app)
        with app.test_client() as cliente:
            self.assertIn("Server-Timing", cliente.get("/_dash-layout").headers)
            cliente.get("/healthz")
            cliente.get("/_dash-update-component")
            rutas = cliente.get("/metricas").get_json()["rutas"]
        self.assertEqual(rutas["/healthz"]["errores_5xx"], 1)
        self.assertEqual(rutas["/_dash-update-component"]["errores_4xx"], 1)
        self.assertEqual(rutas["/_dash-layout"]["solicitudes"], 1)
        self.assertGreaterEqual(rutas["/_dash-layout"]["p95_ms"], 0)


class RevisionTest(unittest.TestCase):
    def test_recalibracion_reserva_doce_origenes_posteriores(self):
        fechas = pd.date_range("2021-01-01", periods=60, freq="MS")
        brecha = pd.Series([10 + i / 10 for i in range(len(fechas))], index=fechas)
        ajuste = recalibrar(brecha)
        futuro = brecha.copy()
        futuro.iloc[-12:] += 3
        modificado = recalibrar(futuro)
        self.assertEqual(ajuste["meses_ajuste"], modificado["meses_ajuste"])
        self.assertEqual(ajuste["mae_ajuste_mxn_kg"], modificado["mae_ajuste_mxn_kg"])
        self.assertEqual(ajuste["candidato"], modificado["candidato"])
        self.assertNotEqual(ajuste["mae_prueba_mxn_kg"], modificado["mae_prueba_mxn_kg"])

    def test_entrada_estable_y_cambio_de_distribucion(self):
        fechas = pd.date_range("2024-01-01", periods=16, freq="MS")
        estable = pd.Series(10.0, index=fechas)
        cambio = estable.copy()
        cambio.iloc[-3:] = [10.5, 11.0, 11.5]
        self.assertEqual(diagnosticar_deriva(estable)["estado"], "sin_alerta")
        self.assertEqual(diagnosticar_deriva(cambio)["estado"], "revisar")
        self.assertEqual(diagnosticar_deriva(estable.iloc[:6])["estado"], "evidencia_insuficiente")

    def test_revision_depende_de_meses_pareados_cobertura_y_mejora(self):
        eventos = []
        for indice, mes in enumerate(pd.date_range("2025-01-01", periods=12, freq="MS")):
            emision = mes.date() - timedelta(days=1)
            eventos.append({
                "mes_objetivo": mes.strftime("%Y-%m"), "fecha_corte_pronostico": emision.isoformat(),
                "fecha_corte_observacion": (mes + pd.offsets.MonthEnd()).date().isoformat(),
                "registrado_utc_pronostico": f"{emision.isoformat()}T23:00:00+00:00",
                "id_version": f"{indice:064x}", "estado": "observado", "modalidad": "prospectiva",
                "modelos": {
                    "principal": {"id": "persistencia", "error_absoluto_mxn_kg": 0.2 if indice < 9 else 0.4},
                    "candidato": {"id": "mediana_12", "error_absoluto_mxn_kg": 0.15},
                },
                "cobertura": {"referencia_reciente": {
                    "fraccion_lugares_con_pares": 1.0, "fraccion_pares_validos": 1.0,
                }},
            })
        self.assertEqual(comparar_prospectivos(eventos[:-1], "mediana_12")["decision"], "mantener_persistencia")
        valida = comparar_prospectivos(eventos, "mediana_12")
        self.assertEqual(valida["decision"], "revision_humana")
        self.assertTrue(valida["senales_degradacion"]["principal"]["alerta_degradacion"])
        self.assertEqual(comparar_prospectivos(eventos, "mediana_12_025")["meses_puntuados"], 0)
        eventos[-1]["cobertura"]["referencia_reciente"]["fraccion_pares_validos"] = 0.5
        self.assertEqual(comparar_prospectivos(eventos, "mediana_12")["decision"], "mantener_persistencia")
