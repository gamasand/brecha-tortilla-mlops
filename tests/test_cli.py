from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ENCABEZADO = "State,City,Year,Month,Day,Store type,Price per kilogram\n"
FILAS_VALIDAS = (
    "Sonora,Hermosillo,2026,1,1,Mom and Pop Store,16\n"
    "Sonora,Hermosillo,2026,1,1,Big Retail Store,10\n"
)


class ComandoTest(unittest.TestCase):
    def setUp(self):
        temporal = TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.entrada = Path(temporal.name) / "fuente.csv"
        self.salida = Path(temporal.name) / "data"

    def ejecutar(self, *argumentos):
        return subprocess.run(
            [
                sys.executable, "-X", "utf8", "-m", "brecha_tortilla_mlops.cli",
                "--csv", str(self.entrada), "--corte", "2026-01-31",
                *argumentos,
            ],
            cwd=self.salida.parent,
            capture_output=True,
            encoding="utf-8",
        )

    def test_huella_y_publicacion_repetible(self):
        contenido = (ENCABEZADO + FILAS_VALIDAS).encode("utf-8")
        self.entrada.write_bytes(contenido)
        huella = sha256(contenido).hexdigest()

        rechazo = self.ejecutar("--sha256-esperado", "0" * 64)
        self.assertEqual(rechazo.returncode, 1, rechazo.stderr)
        self.assertFalse(self.salida.exists())

        for _ in range(2):
            ejecucion = self.ejecutar("--sha256-esperado", huella)
            self.assertEqual(ejecucion.returncode, 0, ejecucion.stderr)

        informe = json.loads((self.salida / "calidad.json").read_text(encoding="utf-8"))
        serie = (self.salida / "serie_mensual.csv").read_bytes()
        self.assertEqual(informe["sha256_csv"], huella)
        self.assertEqual(informe["sha256_serie_mensual"], sha256(serie).hexdigest())
        self.assertEqual(informe["pares_validos"], 1)
        self.assertEqual(sorted(archivo.name for archivo in self.salida.iterdir()), ["calidad.json", "serie_mensual.csv"])

    def test_rechaza_filas_cortas_y_booleanos(self):
        casos_invalidos = (
            FILAS_VALIDAS + "Sonora,Hermosillo,2026,1,2,Big Retail Store\n",
            FILAS_VALIDAS.replace(",1,1,", ",1,True,"),
            FILAS_VALIDAS.replace(",16", ",True").replace(",10", ",False"),
        )
        for filas in casos_invalidos:
            with self.subTest(filas=filas):
                self.entrada.write_bytes((ENCABEZADO + filas).encode("utf-8"))
                rechazo = self.ejecutar()
                self.assertEqual(rechazo.returncode, 1, rechazo.stderr)
                self.assertFalse(self.salida.exists())
