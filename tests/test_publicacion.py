"""Pruebas del pronóstico mensual y de la publicación de versiones."""

from datetime import UTC, date, datetime, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pandas as pd

from brecha_tortilla_mlops.pronostico import pronosticar_mes
from brecha_tortilla_mlops.publicacion import publicar_pronostico


def contenido_pronostico(corte="2026-03-31"):
    return {
        "configuracion": {"fecha_corte": corte, "version": 1},
        "modelos": {
            "principal": {"id": "persistencia", "pronostico_mxn_kg": 10.9},
            "candidato": {"id": "mediana_12", "pronostico_mxn_kg": 10.9275},
        },
    }


class PublicacionTest(unittest.TestCase):
    def setUp(self):
        temporal = TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.destino = Path(temporal.name) / "models"
        self.actual = self.destino / "actual.json"

    def test_repetir_version_conserva_huella_y_registro(self):
        contenido = contenido_pronostico()
        with patch("brecha_tortilla_mlops.publicacion.datetime") as reloj:
            reloj.now.return_value = datetime(2026, 4, 1, tzinfo=UTC)
            primera = publicar_pronostico(self.destino, contenido)
        version = self.destino / f"{primera['id_version']}.json"
        publicado = version.read_bytes()

        with patch("brecha_tortilla_mlops.publicacion.datetime") as reloj:
            reloj.now.return_value = datetime(2026, 4, 2, tzinfo=UTC)
            segunda = publicar_pronostico(self.destino, contenido_pronostico())
        self.assertEqual(primera, segunda)
        self.assertEqual(version.read_bytes(), publicado)
        self.assertEqual(self.actual.read_bytes(), publicado)
        self.assertEqual(json.loads(publicado), primera)
        registrado = datetime.fromisoformat(primera["registrado_utc"])
        self.assertEqual(registrado, datetime(2026, 4, 1, tzinfo=UTC))
        self.assertEqual(registrado.utcoffset(), timedelta(0))
        self.assertEqual(set(self.destino.glob("*.json")), {version, self.actual})

    def test_nueva_version_conserva_archivo_anterior(self):
        anterior = publicar_pronostico(self.destino, contenido_pronostico())
        archivo_anterior = self.destino / f"{anterior['id_version']}.json"
        contenido_anterior = archivo_anterior.read_bytes()

        nueva = publicar_pronostico(self.destino, contenido_pronostico("2026-04-30"))
        archivo_nuevo = self.destino / f"{nueva['id_version']}.json"

        self.assertNotEqual(anterior["id_version"], nueva["id_version"])
        self.assertEqual(archivo_anterior.read_bytes(), contenido_anterior)
        self.assertEqual(self.actual.read_bytes(), archivo_nuevo.read_bytes())
        self.assertEqual(json.loads(self.actual.read_bytes()), nueva)

    def test_dato_no_finito_conserva_version_vigente(self):
        vigente = publicar_pronostico(self.destino, contenido_pronostico())
        publicada = self.actual.read_bytes()
        invalida = contenido_pronostico("2026-04-30")
        invalida["modelos"]["candidato"]["pronostico_mxn_kg"] = float("inf")

        with self.assertRaises(ValueError):
            publicar_pronostico(self.destino, invalida)

        self.assertEqual(self.actual.read_bytes(), publicada)
        self.assertEqual(
            set(self.destino.glob("*.json")),
            {self.destino / f"{vigente['id_version']}.json", self.actual},
        )


    def test_fallo_al_reemplazar_actual_conserva_vigente_y_permite_reintento(self):
        vigente = publicar_pronostico(self.destino, contenido_pronostico())
        publicada = self.actual.read_bytes()
        nueva = contenido_pronostico("2026-04-30")
        reemplazar = Path.replace

        def simular_fallo(origen, destino):
            if Path(destino) == self.actual:
                raise OSError("Fallo controlado al reemplazar actual.json")
            return reemplazar(origen, destino)

        with patch.object(Path, "replace", autospec=True, side_effect=simular_fallo):
            with self.assertRaisesRegex(OSError, "Fallo controlado"):
                publicar_pronostico(self.destino, nueva)

        self.assertEqual(self.actual.read_bytes(), publicada)
        reintento = publicar_pronostico(self.destino, nueva)
        self.assertNotEqual(vigente["id_version"], reintento["id_version"])
        self.assertEqual(json.loads(self.actual.read_bytes()), reintento)


class PronosticoTest(unittest.TestCase):
    def setUp(self):
        meses = pd.period_range("2025-02", "2026-04", freq="M").astype(str)
        self.serie = pd.DataFrame(
            {
                "mes": meses,
                "brecha_mediana_mxn_kg": [7 + i / 4 for i in range(len(meses))],
                "mes_cerrado_al_corte": meses != "2026-04",
                "lugares_con_pares": 54,
                "pares_validos": 648,
            }
        )
        self.serie.loc[self.serie["mes"].eq("2026-04"), "brecha_mediana_mxn_kg"] = 10_000

    def test_excluye_el_valor_del_mes_objetivo_abierto(self):
        salida = pronosticar_mes(self.serie, date(2026, 4, 17), date(2026, 4, 17))

        self.assertEqual(salida["mes_base"], "2026-03")
        self.assertEqual(salida["mes_objetivo"], "2026-04")
        self.assertEqual(salida["modelos"]["principal"]["pronostico_mxn_kg"], 10.25)
        self.assertEqual(salida["modelos"]["candidato"]["pronostico_mxn_kg"], 10.375)
        self.assertEqual(
            salida["cobertura_mes_base"], {"lugares_con_pares": 54, "pares_validos": 648}
        )

    def test_corte_al_fin_de_mes_no_compensa_datos_incompletos(self):
        with self.assertRaisesRegex(ValueError, "Actualiza la fuente"):
            pronosticar_mes(self.serie, date(2026, 4, 30), date(2026, 4, 17))


if __name__ == "__main__":
    unittest.main()
