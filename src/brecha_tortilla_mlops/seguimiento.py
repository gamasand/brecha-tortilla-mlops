"""Registro atómico de observaciones y errores de los pronósticos archivados."""

from datetime import date, datetime
import json
from math import isfinite
from pathlib import Path
from re import fullmatch
from tempfile import TemporaryDirectory


VERSION_ESQUEMA = 1
VENTANA_MAE = 3
MESES_MINIMOS_REVISION = 12
ROLES = ("principal", "candidato")


def _serializar(datos: dict) -> bytes:
    try:
        texto = json.dumps(datos, ensure_ascii=False, allow_nan=False, indent=2)
    except (TypeError, ValueError) as error:
        raise ValueError("El monitoreo requiere valores JSON finitos y serializables.") from error
    return (texto + "\n").encode("utf-8")


def _validar_registro(registro: dict) -> tuple[str, str, str, str]:
    try:
        version = registro["id_version"]
        mes = registro["mes_objetivo"]
        corte_pronostico = registro["fecha_corte_pronostico"]
        corte_observacion = registro["fecha_corte_observacion"]
        huella = registro["datos_observacion"]["sha256_serie_mensual"]
        huella_csv = registro["datos_observacion"]["sha256_csv"]
        emitido = datetime.fromisoformat(registro["registrado_utc_pronostico"])
        modalidad = registro["modalidad"]
        estado = registro["estado"]
        errores = [registro["modelos"][rol]["error_absoluto_mxn_kg"] for rol in ROLES]
        if not all(fullmatch(r"[a-f0-9]{64}", valor) for valor in (version, huella, huella_csv)):
            raise ValueError("La versión, el CSV y la serie deben tener una huella SHA-256.")
        if date.fromisoformat(f"{mes}-01").isoformat() != f"{mes}-01":
            raise ValueError("El mes objetivo requiere formato AAAA-MM.")
        if any(
            date.fromisoformat(fecha).isoformat() != fecha
            for fecha in (corte_pronostico, corte_observacion)
        ):
            raise ValueError("Las fechas de corte requieren formato AAAA-MM-DD.")
        if emitido.utcoffset() is None:
            raise ValueError("El registro del pronóstico requiere zona horaria.")
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"Registro de monitoreo inválido: {error}") from error

    if modalidad not in ("prospectiva", "retrospectiva") or estado not in ("observado", "pendiente"):
        raise ValueError("El registro contiene una modalidad o un estado desconocido.")
    if estado == "observado" and not all(
        type(error) in (int, float) and isfinite(error) and error >= 0 for error in errores
    ):
        raise ValueError("Una observación puntuada requiere dos errores absolutos finitos.")
    if estado == "pendiente" and any(error is not None for error in errores):
        raise ValueError("Los pronósticos pendientes se registran con errores vacíos.")
    return version, corte_observacion, huella, huella_csv


def prospectivos_por_mes(registros: list[dict], candidato: str | None = None) -> dict[str, dict]:
    """Usa la primera emisión prospectiva puntuada y su última observación válida por mes."""
    prospectivos = {}
    for indice, registro in enumerate(registros):
        if registro["estado"] != "observado" or registro["modalidad"] != "prospectiva":
            continue
        if candidato is not None and registro["modelos"]["candidato"]["id"] != candidato:
            continue
        mes = registro["mes_objetivo"]
        emision = (
            datetime.fromisoformat(registro["registrado_utc_pronostico"]),
            registro["fecha_corte_pronostico"],
            registro["id_version"],
        )
        revision = (registro["fecha_corte_observacion"], indice)
        anterior = prospectivos.get(mes)
        if anterior is None or emision < anterior[0] or (emision == anterior[0] and revision > anterior[1]):
            prospectivos[mes] = (emision, revision, registro)
    return {mes: seleccion[2] for mes, seleccion in prospectivos.items()}


def _resumir(registros: list[dict]) -> dict:
    prospectivos = prospectivos_por_mes(registros)
    retrospectivos = {
        registro["mes_objetivo"] for registro in registros
        if registro["estado"] == "observado" and registro["modalidad"] == "retrospectiva"
    }

    recientes = sorted(prospectivos)[-VENTANA_MAE:]
    mae = None
    if len(recientes) == VENTANA_MAE:
        mae = {
            rol: sum(
                prospectivos[mes]["modelos"][rol]["error_absoluto_mxn_kg"] for mes in recientes
            ) / VENTANA_MAE
            for rol in ROLES
        }
    return {
        "prospectivo": {
            "meses_puntuados": len(prospectivos),
            "meses_ultimos_3": recientes,
            "mae_ultimos_3_mxn_kg": mae,
            "meses_minimos_revision": MESES_MINIMOS_REVISION,
            "evidencia_minima_alcanzada": len(prospectivos) >= MESES_MINIMOS_REVISION,
        },
        "retrospectivo": {"meses_puntuados": len(retrospectivos)},
    }


def actualizar_monitoreo(ruta: Path, registro: dict) -> dict:
    """Agrega una observación o revisión y conserva el archivo si falla la escritura."""
    clave = _validar_registro(registro)
    nuevo = json.loads(_serializar(registro))
    ruta.parent.mkdir(parents=True, exist_ok=True)
    candado = ruta.with_name(f".{ruta.name}.lock")
    try:
        candado.mkdir()
    except FileExistsError as error:
        raise OSError(f"Ya hay una actualización de monitoreo en curso: {ruta}.") from error

    try:
        try:
            libro = json.loads(ruta.read_bytes())
        except FileNotFoundError:
            libro = {"version_esquema": VERSION_ESQUEMA, "registros": []}
        if (
            not isinstance(libro, dict)
            or type(libro.get("version_esquema")) is not int
            or libro["version_esquema"] != VERSION_ESQUEMA
            or not isinstance(libro.get("registros"), list)
        ):
            raise ValueError("El archivo de monitoreo tiene un esquema desconocido.")

        registros = libro["registros"]
        claves = {_validar_registro(anterior) for anterior in registros}
        if len(claves) != len(registros):
            raise ValueError("El archivo de monitoreo contiene observaciones duplicadas.")
        if clave in claves:
            previo = next(anterior for anterior in registros if _validar_registro(anterior) == clave)
            if "deriva_datos" in previo or "deriva_datos" not in nuevo:
                return libro
            previo["deriva_datos"] = nuevo["deriva_datos"]
        else:
            registros.append(nuevo)
        libro["resumen"] = _resumir(registros)
        contenido = _serializar(libro)
        with TemporaryDirectory(dir=candado) as temporal:
            pendiente = Path(temporal) / "monitoreo.json"
            pendiente.write_bytes(contenido)
            pendiente.replace(ruta)
        return libro
    finally:
        candado.rmdir()
