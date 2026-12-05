"""Compara un pronóstico archivado con una observación posterior."""

import argparse
from pathlib import Path

from .deriva import brechas_cerradas, diagnosticar_deriva
from .entrada import cargar_serie, fecha_iso, huella_hex
from .monitoreo import evaluar_pronostico
from .publicacion import leer_pronostico_versionado
from .seguimiento import actualizar_monitoreo


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Registra la cobertura y los errores de un pronóstico mensual archivado."
    )
    parser.add_argument(
        "--pronostico", type=Path, default=Path("models/actual.json"),
        help="Pronóstico versionado que se va a evaluar.",
    )
    parser.add_argument("--csv", type=Path, default=Path("data/tortilla_prices.csv"))
    parser.add_argument("--corte", type=fecha_iso, required=True, help="Corte de los datos de observación.")
    parser.add_argument("--sha256-esperado", type=huella_hex, help="Huella esperada del CSV.")
    parser.add_argument(
        "--salida", type=Path, default=Path("models/monitoreo.json"), help="Historial de monitoreo.",
    )
    args = parser.parse_args()

    try:
        if args.salida.resolve() in {args.csv.resolve(), args.pronostico.resolve()}:
            raise ValueError("El historial debe escribirse en un archivo distinto de las entradas.")
        pronostico, huella_pronostico = leer_pronostico_versionado(args.pronostico)
        serie, _, calidad = cargar_serie(args.csv, args.corte, args.sha256_esperado)
        registro = evaluar_pronostico(pronostico, serie, calidad)
        registro["sha256_archivo_pronostico"] = huella_pronostico
        registro["deriva_datos"] = diagnosticar_deriva(brechas_cerradas(serie, calidad))
        actualizar_monitoreo(args.salida, registro)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Error de monitoreo: {error}\n")

    print(f"{registro['mes_objetivo']} · {registro['estado']} · {registro['modalidad']}")
    if registro["estado"] == "observado":
        print(f"Brecha observada: {registro['observado_mxn_kg']:.4f} MXN/kg")
        for rol in ("principal", "candidato"):
            modelo = registro["modelos"][rol]
            print(f"{modelo['id']}: error absoluto de {modelo['error_absoluto_mxn_kg']:.4f} MXN/kg")
    else:
        print(registro["motivo"])
    print(f"Historial: {args.salida}")


if __name__ == "__main__":
    main()
