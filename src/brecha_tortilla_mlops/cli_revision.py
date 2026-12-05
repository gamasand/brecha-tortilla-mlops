"""Recalibra la candidata y documenta la decisión de revisión."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .deriva import brechas_cerradas, diagnosticar_deriva
from .entrada import cargar_serie, fecha_iso, huella_hex
from .pronostico import CANDIDATO
from .revision import comparar_prospectivos, recalibrar


def main() -> None:
    parser = argparse.ArgumentParser(description="Recalibra la candidata y verifica la evidencia para revisarla.")
    parser.add_argument("--csv", type=Path, default=Path("data/tortilla_prices.csv"))
    parser.add_argument("--corte", type=fecha_iso, required=True)
    parser.add_argument("--sha256-esperado", type=huella_hex)
    parser.add_argument("--monitoreo", type=Path, default=Path("models/monitoreo.json"))
    parser.add_argument("--salida", type=Path, default=Path("models/revision.json"))
    args = parser.parse_args()

    try:
        if args.salida.resolve() in {args.csv.resolve(), args.monitoreo.resolve()}:
            raise ValueError("El archivo de revisión debe ser distinto de sus entradas.")
        try:
            libro = json.loads(args.monitoreo.read_bytes())
        except FileNotFoundError:
            libro = {"version_esquema": 1, "registros": []}
        if (
            not isinstance(libro, dict) or libro.get("version_esquema") != 1
            or not isinstance(libro.get("registros"), list)
        ):
            raise ValueError("El historial de monitoreo tiene un esquema desconocido.")
        registros = [
            evento for evento in libro["registros"]
            if fecha_iso(evento["fecha_corte_observacion"]) <= args.corte
        ]
        serie, _, calidad = cargar_serie(args.csv, args.corte, args.sha256_esperado)
        brecha = brechas_cerradas(serie, calidad)
        ajuste = recalibrar(brecha)
        decision = comparar_prospectivos(registros, ajuste["candidato"] or CANDIDATO)
        informe = {
            "fecha_corte": args.corte.isoformat(), "datos": calidad,
            "deriva_datos": diagnosticar_deriva(brecha),
            "recalibracion": ajuste, "evidencia_prospectiva": decision,
        }
        args.salida.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=args.salida.parent) as temporal:
            pendiente = Path(temporal) / "revision.json"
            contenido = json.dumps(informe, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
            pendiente.write_text(contenido, encoding="utf-8", newline="\n")
            pendiente.replace(args.salida)
    except (OSError, ValueError, KeyError, TypeError, argparse.ArgumentTypeError) as error:
        parser.exit(1, f"Error de revisión: {error}\n")

    print(f"Candidata recalibrada: {ajuste['candidato'] or 'evidencia insuficiente'}.")
    print(f"Decisión: {decision['decision']}. Informe: {args.salida}")


if __name__ == "__main__":
    main()
