"""Tablero de lectura para un pronóstico de brecha publicado."""

import argparse
from calendar import monthrange
import csv
from datetime import date
from hashlib import sha256
from io import StringIO
import json
from math import isfinite
import os
from pathlib import Path
import re

from dash import Dash, dcc, html
import plotly.graph_objects as go

from .pronostico import TOLERANCIA_CIERRE_DIAS


MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
ROLES = ("principal", "candidato")
NOMBRES = {"persistencia": "Persistencia", "mediana_12": "Mediana amortiguada"}
DETALLES = {"persistencia": "Último mes cerrado", "mediana_12": "Mediana de los cambios recientes"}
COLORES = {"principal": "#006b59", "candidato": "#a34b16"}


def _numero(valor) -> float:
    if isinstance(valor, bool):
        raise ValueError("Se esperaba un número.")
    numero = float(valor)
    if not isfinite(numero):
        raise ValueError("Se esperaba un número finito.")
    return numero


def _mes_valido(texto: str) -> date:
    mes = date.fromisoformat(f"{texto}-01")
    if mes.isoformat()[:7] != texto:
        raise ValueError("Mes inválido.")
    return mes


def _leer_pronostico(ruta: Path) -> dict | None:
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        if type(datos["version_esquema"]) is not int or datos["version_esquema"] != 1 or datos["unidad"] != "MXN/kg":
            return None
        if not re.fullmatch(r"[0-9a-f]{64}", datos["id_version"]):
            return None
        base = _mes_valido(datos["mes_base"])
        objetivo = _mes_valido(datos["mes_objetivo"])
        corte = date.fromisoformat(datos["fecha_corte"])
        if 12 * (objetivo.year - base.year) + objetivo.month - base.month != 1 or corte < base:
            return None
        if not all(isinstance(datos.get(campo, {}), dict) for campo in ("datos", "cobertura_mes_base", "estado_modelos")):
            return None
        for rol in ROLES:
            modelo = datos["modelos"][rol]
            if not isinstance(modelo["id"], str) or not modelo["id"]:
                return None
            modelo["pronostico_mxn_kg"] = _numero(modelo["pronostico_mxn_kg"])
    except (OSError, KeyError, TypeError, ValueError, OverflowError):
        return None
    return datos


def _leer_observaciones(ruta: Path) -> dict[str, float]:
    observaciones = {}
    vistos = set()
    requeridas = {"mes", "mes_cerrado_al_corte", "brecha_mediana_mxn_kg"}
    try:
        contenido = ruta.read_bytes()
        try:
            calidad = json.loads(ruta.with_name("calidad.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            corte = ultima = None
        else:
            corte = date.fromisoformat(calidad["fecha_corte"])
            ultima = date.fromisoformat(calidad["fecha_maxima"])
            if ultima > corte or calidad["sha256_serie_mensual"] != sha256(contenido).hexdigest():
                return {}
        filas = csv.DictReader(StringIO(contenido.decode("utf-8-sig"), newline=""), strict=True)
        columnas = filas.fieldnames or []
        if not requeridas.issubset(columnas) or len(columnas) != len(set(columnas)):
            return {}
        for fila in filas:
            mes = fila["mes"]
            if mes in vistos:
                observaciones.pop(mes, None)
                continue
            vistos.add(mes)
            if fila["mes_cerrado_al_corte"] != "True" or None in fila:
                continue
            try:
                inicio = _mes_valido(mes)
                fin = inicio.replace(day=monthrange(inicio.year, inicio.month)[1])
                if corte is not None and (fin > corte or (fin - ultima).days > TOLERANCIA_CIERRE_DIAS):
                    continue
                if "pares_validos" in fila and int(fila["pares_validos"]) <= 0:
                    continue
                observaciones[mes] = _numero(fila["brecha_mediana_mxn_kg"])
            except (TypeError, ValueError, OverflowError):
                continue
    except (OSError, KeyError, TypeError, ValueError, csv.Error):
        return {}
    return observaciones


def _etiqueta_mes(mes: str) -> str:
    fecha = _mes_valido(mes)
    return f"{MESES[fecha.month - 1].capitalize()} {fecha.year}"


def _etiqueta_fecha(texto: str | None) -> str:
    try:
        fecha = date.fromisoformat(texto)
    except (TypeError, ValueError):
        return "Sin registro"
    return f"{fecha.day} {MESES[fecha.month - 1]} {fecha.year}"


def _importe(valor: float) -> html.Div:
    return html.Div([html.Strong(f"${valor:,.2f}"), html.Span("MXN/kg")], className="importe")


def _grafica(datos: dict, observaciones: dict[str, float]) -> go.Figure:
    base, objetivo = datos["mes_base"], datos["mes_objetivo"]
    historia = {mes: observaciones[mes] for mes in sorted(observaciones) if mes <= base}
    estado = datos.get("estado_modelos", {})
    principal = datos["modelos"]["principal"]
    brecha_base = estado.get("brecha_mes_base_mxn_kg")
    if brecha_base is None and principal["id"] == "persistencia":
        brecha_base = principal["pronostico_mxn_kg"]
    try:
        historia[base] = _numero(brecha_base)
    except (TypeError, ValueError, OverflowError):
        pass
    historia = dict(sorted(historia.items())[-18:])
    figura = go.Figure(go.Scatter(
        x=[f"{mes}-01" for mes in historia], y=list(historia.values()), name="Observaciones",
        mode="lines+markers", line={"color": "#467a72", "width": 2.5}, marker={"size": 5},
        hovertemplate="%{y:.4f} MXN/kg<extra>Observado</extra>",
    ))
    for rol in ROLES:
        modelo = datos["modelos"][rol]
        nombre = NOMBRES.get(modelo["id"], modelo["id"])
        figura.add_trace(go.Scatter(
            x=[f"{objetivo}-01"], y=[modelo["pronostico_mxn_kg"]],
            name=nombre, mode="markers", cliponaxis=False,
            marker={"size": 13 if rol == "principal" else 16, "color": COLORES[rol],
                    "symbol": "circle" if rol == "principal" else "diamond-open"},
            hovertemplate=f"%{{y:.4f}} MXN/kg<extra>{nombre}</extra>",
        ))
    if objetivo in observaciones:
        figura.add_trace(go.Scatter(
            x=[f"{objetivo}-01"], y=[observaciones[objetivo]], name="Observado al cierre",
            mode="markers", cliponaxis=False,
            marker={"color": "#705197", "size": 20, "symbol": "square-open"},
            hovertemplate="%{y:.4f} MXN/kg<extra>Observado al cierre</extra>",
        ))
    marcas = list(dict.fromkeys([*list(historia)[::4], base, objetivo]))
    figura.update_layout(
        template="none", height=328, margin={"l": 46, "r": 22, "t": 19, "b": 38},
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font={"family": "system-ui, sans-serif", "color": "#29403b", "size": 12},
        xaxis={"type": "date", "tickmode": "array", "tickvals": [f"{mes}-01" for mes in marcas],
               "ticktext": [_etiqueta_mes(mes) for mes in marcas], "showgrid": False},
        yaxis={"title": "MXN/kg", "gridcolor": "#dce6df", "zeroline": False},
        legend={"orientation": "h", "y": -0.2, "x": 0}, hovermode="x", showlegend=True,
    )
    return figura


def _tarjetas(datos: dict, observado: float | None) -> list:
    tarjetas = []
    for rol in ROLES:
        modelo = datos["modelos"][rol]
        nombre = NOMBRES.get(modelo["id"], modelo["id"])
        prediccion = modelo["pronostico_mxn_kg"]
        if observado is None:
            detalle = DETALLES.get(modelo["id"])
        else:
            detalle = f"Error absoluto · ${abs(prediccion - observado):,.2f} MXN/kg"
        tarjetas.append(html.Article([
            html.P("Pronóstico principal" if rol == "principal" else "Modelo candidato", className="rotulo"),
            html.H2(nombre), _importe(prediccion), html.P(detalle, className="detalle"),
        ], className=f"tarjeta {rol}"))
    estado = html.Div([
        html.Strong("Pendiente"), html.P("Aún no hay una brecha válida para el mes cerrado."),
    ], className="pendiente")
    if observado is not None:
        estado = html.Div([_importe(observado), html.P("Serie mensual preparada", className="detalle")])
    tarjetas.append(html.Article([
        html.P("Resultado", className="rotulo"), html.H2("Brecha observada"), estado,
    ], className="tarjeta observada"))
    return tarjetas


def _ficha(datos: dict) -> html.Aside:
    cobertura = datos.get("cobertura_mes_base") or {}
    procedencia = datos.get("datos") or {}
    campos = (
        ("Mes base", _etiqueta_mes(datos["mes_base"])),
        ("Último registro", _etiqueta_fecha(procedencia.get("fecha_maxima"))),
        ("Lugares con pares", cobertura.get("lugares_con_pares", "—")),
        ("Pares válidos", cobertura.get("pares_validos", "—")),
    )
    return html.Aside([
        html.H2("Datos del pronóstico"),
        html.Dl([html.Div([html.Dt(campo), html.Dd(str(valor))]) for campo, valor in campos]),
        html.P("Versión publicada", className="rotulo"),
        html.Code(datos["id_version"], className="huella"),
        html.P("Huella SHA-256 del CSV", className="rotulo"),
        html.Code(str(procedencia.get("sha256_csv") or "Sin registro"), className="huella"),
    ], className="panel ficha")


def _contenido(datos: dict | None, observaciones: dict[str, float]) -> html.Main:
    titulo = [
        html.H1("Brecha de precios de la tortilla"),
        html.P("Diferencia por kilogramo entre tortillerías y autoservicios."),
    ]
    if datos is None:
        return html.Main([
            html.Header(titulo, className="encabezado"),
            html.Section([
                html.H2("Pronóstico no disponible"),
                html.P("El tablero podrá mostrarlo cuando haya una versión publicada y legible."),
            ], className="panel aviso"),
        ], className="tablero")

    mes = datos["mes_objetivo"]
    contexto = [
        html.Span(f"Pronóstico para {_etiqueta_mes(mes)}"),
        html.Span(f"Corte al {_etiqueta_fecha(datos['fecha_corte'])}"),
    ]
    registrado = datos.get("registrado_utc")
    if isinstance(registrado, str) and registrado[:7] > mes:
        contexto.insert(0, html.Span("Demostración histórica", className="contexto"))
    titulo.append(html.Div(contexto, className="contexto-linea"))
    return html.Main([
        html.Header(titulo, className="encabezado"),
        html.Section(_tarjetas(datos, observaciones.get(mes)), className="tarjetas", **{"aria-label": "Resultados"}),
        html.Section([
            html.Section([
                html.H2("Serie mensual y pronóstico"),
                dcc.Graph(figure=_grafica(datos, observaciones), config={"displayModeBar": False, "responsive": True},
                          className="grafica"),
            ], className="panel serie"),
            _ficha(datos),
        ], className="paneles"),
        html.Footer([
            html.Span("Fuente de precios"),
            html.A("SNIIM", href="https://www.economia-sniim.gob.mx/tortilla.asp"),
            html.A("Conjunto en Kaggle", href="https://www.kaggle.com/datasets/richave/tortilla-prices-in-mexico/data"),
        ]),
    ], className="tablero")


def create_app(pronostico: str | Path | None = None, serie: str | Path | None = None) -> Dash:
    """Crea la aplicación con rutas reemplazables para los artefactos de lectura."""
    ruta_pronostico = Path(pronostico or os.environ.get("BRECHA_PRONOSTICO", "models/actual.json"))
    ruta_serie = Path(serie or os.environ.get("BRECHA_SERIE", "data/serie_mensual.csv"))
    app = Dash(__name__, title="Brecha de precios de la tortilla",
               assets_folder=str(Path(__file__).with_name("assets")))
    app.index_string = app.index_string.replace("<html>", '<html lang="es">', 1)

    def layout():
        datos = _leer_pronostico(ruta_pronostico)
        return _contenido(datos, _leer_observaciones(ruta_serie) if datos is not None else {})

    app.layout = layout

    @app.server.get("/healthz")
    def salud():
        if _leer_pronostico(ruta_pronostico) is None:
            return {"estado": "pronostico_no_disponible"}, 503
        return {"estado": "ok"}, 200

    return app


def main() -> None:
    from waitress import serve

    parser = argparse.ArgumentParser(description="Sirve el tablero del pronóstico mensual.")
    parser.add_argument("--host", default=os.environ.get("BRECHA_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=os.environ.get("BRECHA_PORT", "8050"))
    parser.add_argument("--pronostico", type=Path, help="Archivo JSON del pronóstico publicado.")
    parser.add_argument("--serie", type=Path, help="CSV mensual para consultar observaciones al cierre.")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port debe estar entre 1 y 65535.")
    app = create_app(args.pronostico, args.serie)
    serve(app.server, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
