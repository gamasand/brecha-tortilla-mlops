"""Verificaciones HTTP del tablero y de la observación opcional."""

from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from brecha_tortilla_mlops.dashboard import create_app


class DashboardTest(unittest.TestCase):
    def setUp(self):
        temporal = TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.pronostico = Path(temporal.name) / "actual.json"
        self.serie = Path(temporal.name) / "serie_mensual.csv"
        self.version = {
            "version_esquema": 1,
            "id_version": "a" * 64,
            "unidad": "MXN/kg",
            "fecha_corte": "2026-03-31",
            "registrado_utc": "2026-12-04T07:12:03+00:00",
            "mes_base": "2026-03",
            "mes_objetivo": "2026-04",
            "cobertura_mes_base": {"lugares_con_pares": 54, "pares_validos": 648},
            "datos": {"fecha_maxima": "2026-03-30", "sha256_csv": "b" * 64},
            "modelos": {
                "principal": {"id": "persistencia", "pronostico_mxn_kg": 10.90},
                "candidato": {"id": "mediana_12", "pronostico_mxn_kg": 10.9275},
            },
        }

    def publicar(self):
        self.pronostico.write_text(json.dumps(self.version), encoding="utf-8")

    def cliente(self):
        return create_app(self.pronostico, self.serie).server.test_client()

    def contenido(self, cliente):
        respuesta = cliente.get("/_dash-layout")
        self.assertEqual(respuesta.status_code, 200)
        return json.dumps(respuesta.get_json(), ensure_ascii=False)

    def escribir_serie(self, cerrado: bool, brecha: str = "11.0", pares: int = 610):
        self.serie.write_text(
            "mes,brecha_mediana_mxn_kg,mes_cerrado_al_corte,pares_validos\n"
            "2026-03,10.9,True,648\n"
            f"2026-04,{brecha},{cerrado},{pares}\n",
            encoding="utf-8",
        )

    def test_rutas_de_inicio_salud_y_estilos(self):
        self.publicar()
        cliente = self.cliente()
        self.assertEqual(cliente.get("/").status_code, 200)
        self.assertIn('<html lang="es">', cliente.get("/").get_data(as_text=True))
        with cliente.get("/assets/dashboard.css") as recurso:
            self.assertEqual(recurso.status_code, 200)
        self.assertEqual(cliente.get("/healthz").get_json(), {"estado": "ok"})
        contenido = self.contenido(cliente)
        for texto in ("Persistencia", "Mediana amortiguada", "Abr 2026", "31 mar 2026",
                      "$10.90", "$10.93", "Demostración histórica", "Pendiente", "a" * 64):
            with self.subTest(texto=texto):
                self.assertIn(texto, contenido)
        self.assertNotIn("Error absoluto", contenido)

    def test_salud_revalida_el_pronostico_al_leerlo(self):
        cliente = self.cliente()
        self.assertEqual(cliente.get("/healthz").status_code, 503)
        self.assertIn("Pronóstico no disponible", self.contenido(cliente))
        self.publicar()
        self.assertEqual(cliente.get("/healthz").status_code, 200)
        self.version["modelos"]["candidato"]["pronostico_mxn_kg"] = float("inf")
        self.publicar()
        self.assertEqual(cliente.get("/healthz").status_code, 503)

    def test_muestra_error_solo_con_observacion_cerrada_y_valida(self):
        self.publicar()
        cliente = self.cliente()
        for cerrado, brecha, pares in ((False, "11.0", 600), (True, "", 0), (True, "11.0", 0)):
            with self.subTest(cerrado=cerrado, brecha=brecha, pares=pares):
                self.escribir_serie(cerrado, brecha, pares)
                contenido = self.contenido(cliente)
                self.assertIn("Pendiente", contenido)
                self.assertNotIn("Error absoluto", contenido)
        self.escribir_serie(True)
        contenido = self.contenido(cliente)
        self.assertIn("$11.00", contenido)
        self.assertIn("Error absoluto · $0.10 MXN/kg", contenido)
        self.assertIn("Error absoluto · $0.07 MXN/kg", contenido)
        self.assertNotIn("Pendiente", contenido)

    def test_lee_rutas_opcionales_desde_el_entorno(self):
        self.publicar()
        self.escribir_serie(True)
        with patch.dict("os.environ", {"BRECHA_PRONOSTICO": str(self.pronostico), "BRECHA_SERIE": str(self.serie)}):
            cliente = create_app().server.test_client()
        self.assertEqual(cliente.get("/healthz").status_code, 200)
        self.assertIn("$11.00", self.contenido(cliente))

    def test_calidad_impide_confundir_un_mes_parcial_con_un_cierre(self):
        self.publicar()
        self.escribir_serie(True)
        calidad = self.serie.with_name("calidad.json")
        huella = sha256(self.serie.read_bytes()).hexdigest()
        cliente = self.cliente()

        for ultima, digest, esperado in (("2026-04-17", huella, "Pendiente"),
                                         ("2026-04-29", "c" * 64, "Pendiente"),
                                         ("2026-04-29", huella, "Error absoluto")):
            with self.subTest(ultima=ultima, digest=digest):
                calidad.write_text(json.dumps({
                    "fecha_corte": "2026-04-30",
                    "fecha_maxima": ultima,
                    "sha256_serie_mensual": digest,
                }), encoding="utf-8")
                self.assertIn(esperado, self.contenido(cliente))
                self.assertEqual(cliente.get("/healthz").status_code, 200)
