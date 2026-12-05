"""Registro de versiones de pronóstico y publicación del resultado vigente."""

from datetime import UTC, date, datetime
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory


def _serializar(contenido: dict) -> bytes:
    texto = json.dumps(contenido, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
    return (texto + "\n").encode("utf-8")


def _validar_version(artefacto: bytes) -> dict:
    registrado = json.loads(artefacto)
    if not isinstance(registrado, dict):
        raise ValueError("El pronóstico archivado debe ser un objeto JSON.")
    try:
        fecha_registro = datetime.fromisoformat(registrado["registrado_utc"])
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("Falta una fecha de registro válida en el pronóstico.") from error
    if fecha_registro.utcoffset() is None:
        raise ValueError("La fecha de registro del pronóstico requiere una zona horaria.")
    original = {
        clave: valor for clave, valor in registrado.items()
        if clave not in {"id_version", "registrado_utc"}
    }
    if registrado.get("id_version") != sha256(_serializar(original)).hexdigest():
        raise ValueError("La huella de la versión no coincide con el pronóstico archivado.")
    return registrado


def leer_pronostico_versionado(ruta: Path) -> tuple[dict, str]:
    """Lee una versión verificable y la huella del archivo completo."""
    artefacto = ruta.read_bytes()
    return _validar_version(artefacto), sha256(artefacto).hexdigest()


def publicar_pronostico(destino: Path, contenido: dict) -> dict:
    """Conserva una versión por contenido y actualiza actual.json al final."""
    if {"id_version", "registrado_utc"}.intersection(contenido):
        raise ValueError("El contenido ya tiene campos reservados del registro de versiones.")
    identificador = sha256(_serializar(contenido)).hexdigest()
    destino.mkdir(parents=True, exist_ok=True)
    candado = destino / ".publicando"
    try:
        candado.mkdir()
    except FileExistsError as error:
        raise OSError(f"Ya hay una publicación en curso en {destino}.") from error

    try:
        with TemporaryDirectory(dir=candado) as temporal:
            carpeta = Path(temporal)
            archivo = destino / f"{identificador}.json"
            nueva_version = not archivo.exists()
            if not nueva_version:
                artefacto = archivo.read_bytes()
                registrado = _validar_version(artefacto)
                if registrado["id_version"] != identificador:
                    raise ValueError(f"La versión archivada {identificador} está dañada.")
            else:
                registrado = {
                    **contenido,
                    "id_version": identificador,
                    "registrado_utc": datetime.now(UTC).isoformat(timespec="seconds"),
                }
                artefacto = _serializar(registrado)

            vigente = carpeta / "actual.json"
            vigente.write_bytes(artefacto)
            if nueva_version:
                pendiente = carpeta / "version.json"
                pendiente.write_bytes(artefacto)
                pendiente.replace(archivo)
            try:
                vigente.replace(destino / "actual.json")
            except OSError:
                if nueva_version:
                    archivo.unlink()
                raise
    finally:
        candado.rmdir()
    return registrado


def registrar_fallo(destino: Path, corte: date, error: Exception) -> None:
    destino.mkdir(parents=True, exist_ok=True)
    entrada = {
        "registrado_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "fecha_corte": corte.isoformat(),
        "error": str(error),
    }
    with (destino / "fallos.jsonl").open("a", encoding="utf-8", newline="\n") as archivo:
        archivo.write(json.dumps(entrada, ensure_ascii=False) + "\n")
