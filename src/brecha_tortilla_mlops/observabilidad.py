"""Contadores HTTP y latencias del proceso que sirve Dash."""

from collections import deque
from math import ceil
from threading import Lock
from time import perf_counter

from flask import g, jsonify, request


RUTAS = ("/", "/_dash-layout", "/_dash-update-component", "/healthz")
MUESTRAS_LATENCIA = 256


def _percentil(muestras: list[float], fraccion: float) -> float | None:
    if not muestras:
        return None
    return round(muestras[ceil(len(muestras) * fraccion) - 1], 3)


def instrumentar_http(servidor) -> None:
    """Registra metadatos agregados de cada ruta de servicio, sin guardar solicitudes."""
    lock = Lock()
    rutas = {
        ruta: {"solicitudes": 0, "errores_4xx": 0, "errores_5xx": 0,
               "latencias": deque(maxlen=MUESTRAS_LATENCIA)}
        for ruta in RUTAS
    }

    @servidor.before_request
    def iniciar_medicion():
        if request.path in rutas:
            g.inicio_brecha = perf_counter()

    @servidor.after_request
    def registrar_respuesta(respuesta):
        inicio = g.get("inicio_brecha")
        if inicio is not None:
            duracion = (perf_counter() - inicio) * 1000
            with lock:
                datos = rutas[request.path]
                datos["solicitudes"] += 1
                datos["errores_4xx"] += 400 <= respuesta.status_code < 500
                datos["errores_5xx"] += respuesta.status_code >= 500
                datos["latencias"].append(duracion)
            respuesta.headers["Server-Timing"] = f"total;dur={duracion:.3f}"
        return respuesta

    @servidor.get("/metricas")
    def metricas():
        with lock:
            resumen = {}
            for ruta, datos in rutas.items():
                latencias = sorted(datos["latencias"])
                resumen[ruta] = {
                    "solicitudes": datos["solicitudes"],
                    "errores_4xx": datos["errores_4xx"],
                    "errores_5xx": datos["errores_5xx"],
                    "p50_ms": _percentil(latencias, 0.50),
                    "p95_ms": _percentil(latencias, 0.95),
                }
        return jsonify({"ventana_latencia_solicitudes": MUESTRAS_LATENCIA, "rutas": resumen})
