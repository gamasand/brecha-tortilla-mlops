"""Publicación de tablas y sus informes asociados."""

import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory


def guardar_tabla_e_informe(
    destino: Path, nombre_tabla: str, contenido: bytes, nombre_informe: str, informe: dict
) -> None:
    """Publica el informe tras la tabla y restaura la tabla si falla el informe."""
    destino.mkdir(parents=True, exist_ok=True)
    candado = destino / ".publicando"
    try:
        candado.mkdir()
    except FileExistsError as error:
        raise OSError(f"Ya hay una publicación en curso en {destino}.") from error

    try:
        with TemporaryDirectory(dir=candado) as temporal:
            carpeta = Path(temporal)
            nueva_tabla = carpeta / nombre_tabla
            nuevo_informe = carpeta / nombre_informe
            nueva_tabla.write_bytes(contenido)
            texto_informe = json.dumps(informe, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
            nuevo_informe.write_text(texto_informe, encoding="utf-8", newline="\n")

            tabla = destino / nombre_tabla
            respaldo = carpeta / "tabla_anterior"
            if tabla.exists():
                copyfile(tabla, respaldo)
            nueva_tabla.replace(tabla)
            try:
                nuevo_informe.replace(destino / nombre_informe)
            except OSError:
                if respaldo.exists():
                    respaldo.replace(tabla)
                else:
                    tabla.unlink()
                raise
    finally:
        candado.rmdir()
