"""Genera y publica el pronóstico operativo a un mes."""

import argparse
from datetime import date
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from platform import python_version
import subprocess

from .entrada import cargar_serie, fecha_iso, huella_hex
from .modelos import MEDIANAS
from .pronostico import CANDIDATO, pronosticar_mes
from .publicacion import publicar_pronostico, registrar_fallo


def _version_codigo() -> dict:
    carpeta = Path(__file__).resolve().parent
    raiz = carpeta.parents[1]
    archivos = sorted(carpeta.glob("*.py"))
    fuentes = "".join(f"{archivo.name} {sha256(archivo.read_bytes()).hexdigest()}\n" for archivo in archivos)
    bloqueo = raiz / "uv.lock"
    codigo = {
        "commit_git": None,
        "arbol_git_limpio": None,
        "sha256_fuentes_python": sha256(fuentes.encode("utf-8")).hexdigest(),
        "sha256_uv_lock": sha256(bloqueo.read_bytes()).hexdigest() if bloqueo.is_file() else None,
        "version_paquete": version("brecha-tortilla-mlops"),
        "python": python_version(),
        "pandas": version("pandas"),
        "scikit_learn": version("scikit-learn"),
    }
    if (raiz / ".git").exists():
        git = ["git", "-C", str(raiz)]
        try:
            commit = subprocess.run(
                [*git, "rev-parse", "--verify", "HEAD"],
                check=True, capture_output=True, text=True, timeout=5,
            )
            codigo["commit_git"] = commit.stdout.strip()
            estado = subprocess.run(
                [*git, "status", "--porcelain", "--untracked-files=normal"],
                check=True, capture_output=True, text=True, timeout=5,
            )
            codigo["arbol_git_limpio"] = not estado.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return codigo


def main() -> None:
    parser = argparse.ArgumentParser(description="Publica dos pronósticos de la brecha del próximo mes.")
    parser.add_argument("--csv", type=Path, default=Path("data/tortilla_prices.csv"))
    parser.add_argument("--corte", type=fecha_iso, required=True, help="Último día de datos incluido.")
    parser.add_argument("--sha256-esperado", type=huella_hex, help="Huella esperada del CSV de entrada.")
    parser.add_argument("--candidato", choices=MEDIANAS, default=CANDIDATO, help="Variante de mediana amortiguada.")
    parser.add_argument("--salida", type=Path, default=Path("models"), help="Carpeta de versiones.")
    args = parser.parse_args()

    reservados = {(args.salida / nombre).resolve() for nombre in ("actual.json", "fallos.jsonl")}
    if args.csv.resolve() in reservados:
        parser.error("El CSV de entrada debe ser distinto de los archivos de publicación.")

    try:
        serie, _, calidad = cargar_serie(args.csv, args.corte, args.sha256_esperado)
        resultado = pronosticar_mes(
            serie, args.corte, date.fromisoformat(calidad["fecha_maxima"]), candidato=args.candidato
        )
        contenido = {
            "version_esquema": 1,
            "fecha_corte": args.corte.isoformat(),
            "unidad": "MXN/kg",
            **resultado,
            "datos": calidad,
            "codigo": _version_codigo(),
        }
        registrado = publicar_pronostico(args.salida, contenido)
    except (OSError, ValueError) as error:
        try:
            registrar_fallo(args.salida, args.corte, error)
        except OSError as error_registro:
            parser.exit(1, f"Error de pronóstico: {error}\nError del registro: {error_registro}\n")
        parser.exit(1, f"Error de pronóstico: {error}\n")

    print(f"Pronóstico para {registrado['mes_objetivo']} en MXN/kg.")
    for rol, modelo in registrado["modelos"].items():
        print(f"{rol.capitalize()} ({modelo['id']}): {modelo['pronostico_mxn_kg']:.4f}")
    print(f"Versión {registrado['id_version']} publicada en {args.salida / 'actual.json'}.")


if __name__ == "__main__":
    main()
