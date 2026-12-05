"""Tablero de pronóstico publicado y simulación retrospectiva."""

import argparse
from calendar import monthrange
import csv
from datetime import date
from hashlib import sha256
from io import BytesIO, StringIO
import json
from math import isfinite
import os
from pathlib import Path
import re

from dash import Dash, Input, Output, State, dcc, html
import pandas as pd
import plotly.graph_objects as go

from .observabilidad import instrumentar_http
from .pronostico import TOLERANCIA_CIERRE_DIAS
from .simulacion import simular_corte


MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
ROLES = ("principal", "candidato")
NOMBRES = {"persistencia": "Persistencia", "mediana_12": "Mediana amortiguada"}
DETALLES = {"persistencia": "Último mes cerrado", "mediana_12": "Mediana de los cambios recientes"}
COLORES = {"principal": "#94670d", "candidato": "#00734f", "observada": "#225f87"}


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


def _leer_serie(ruta: Path) -> tuple[dict[str, float], pd.DataFrame | None, dict | None]:
    observaciones = {}
    vistos = set()
    requeridas = {"mes", "mes_cerrado_al_corte", "brecha_mediana_mxn_kg"}
    try:
        contenido = ruta.read_bytes()
        try:
            calidad = json.loads(ruta.with_name("calidad.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            calidad = None
            corte = ultima = None
        else:
            corte = date.fromisoformat(calidad["fecha_corte"])
            ultima = date.fromisoformat(calidad["fecha_maxima"])
            if ultima > corte or calidad["sha256_serie_mensual"] != sha256(contenido).hexdigest():
                return {}, None, None
        filas = csv.DictReader(StringIO(contenido.decode("utf-8-sig"), newline=""), strict=True)
        columnas = filas.fieldnames or []
        if not requeridas.issubset(columnas) or len(columnas) != len(set(columnas)):
            return {}, None, None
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
        mensual = pd.read_csv(BytesIO(contenido), float_precision="round_trip") if calidad is not None else None
    except (OSError, KeyError, TypeError, ValueError, csv.Error):
        return {}, None, None
    return observaciones, mensual, calidad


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


def _grafica(datos: dict, observaciones: dict[str, float], inicio: str) -> go.Figure:
    base, objetivo = datos["mes_base"], datos["mes_objetivo"]
    meses = pd.period_range(inicio, base, freq="M").astype(str)
    historia = {mes: observaciones.get(mes) for mes in meses}
    estado = datos.get("estado_modelos", {})
    principal = datos["modelos"]["principal"]
    brecha_base = estado.get("brecha_mes_base_mxn_kg")
    if brecha_base is None and principal["id"] == "persistencia":
        brecha_base = principal["pronostico_mxn_kg"]
    try:
        historia[base] = _numero(brecha_base)
    except (TypeError, ValueError, OverflowError):
        pass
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
    if datos["observado_mxn_kg"] is not None:
        figura.add_trace(go.Scatter(
            x=[f"{objetivo}-01"], y=[datos["observado_mxn_kg"]], name="Observado al cierre",
            mode="markers", cliponaxis=False,
            marker={"color": COLORES["observada"], "size": 20, "symbol": "square-open"},
            hovertemplate="%{y:.4f} MXN/kg<extra>Observado al cierre</extra>",
        ))
    salto = max(1, (len(historia) + 3) // 4)
    marcas = list(dict.fromkeys([*list(historia)[::salto], objetivo]))
    figura.update_layout(
        template="none", height=322, margin={"l": 53, "r": 25, "t": 12, "b": 48},
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font={"family": "system-ui, sans-serif", "color": "#29403b", "size": 12},
        xaxis={"type": "date", "tickmode": "array", "tickvals": [f"{mes}-01" for mes in marcas],
               "ticktext": [_etiqueta_mes(mes) for mes in marcas], "showgrid": False},
        yaxis={"title": "MXN/kg", "gridcolor": "#dce6df", "zeroline": False},
        legend={"orientation": "h", "y": -0.21, "x": 0}, hovermode="x", showlegend=True,
    )
    return figura


def _metricas(datos: dict, observado: float | None) -> list:
    metricas = []
    for rol in ROLES:
        modelo = datos["modelos"][rol]
        nombre = NOMBRES.get(modelo["id"], modelo["id"])
        prediccion = modelo["pronostico_mxn_kg"]
        error = modelo.get("error_absoluto_mxn_kg")
        if error is None and observado is not None:
            error = abs(prediccion - observado)
        if error is None:
            detalle = DETALLES.get(modelo["id"])
        else:
            detalle = f"Error absoluto · ${error:,.2f} MXN/kg"
        metricas.append(html.Article([
            html.Div(_importe(prediccion), className="disco"),
            html.P("Pronóstico principal" if rol == "principal" else "Modelo candidato", className="rotulo"),
            html.H3(nombre), html.P(detalle, className="detalle"),
        ], className=f"metrica {rol}"))
    estado = html.Strong("Pendiente", className="pendiente")
    aviso_observado = datos.get("motivo") or "Aún no hay una brecha válida para el mes cerrado."
    if observado is not None:
        estado = _importe(observado)
        aviso_observado = "Serie mensual preparada"
    metricas.append(html.Article([
        html.Div(estado, className="disco"), html.P("Resultado al cierre", className="rotulo"),
        html.H3("Brecha observada"), html.P(aviso_observado, className="detalle"),
    ], className="metrica observada"))
    return metricas


def _ficha(datos: dict) -> html.Div:
    cobertura = datos.get("cobertura_mes_base") or {}
    procedencia = datos.get("datos") or {}
    campos = (
        ("Mes base", _etiqueta_mes(datos["mes_base"])),
        ("Último registro", _etiqueta_fecha(procedencia.get("fecha_maxima"))),
        ("Lugares con pares", cobertura.get("lugares_con_pares", "—")),
        ("Pares válidos", cobertura.get("pares_validos", "—")),
    )
    huellas = (
        ("Versión publicada", datos["id_version"]),
        ("SHA-256 del CSV", str(procedencia.get("sha256_csv") or "Sin registro")),
    )
    return html.Div([
        html.Dl([html.Div([html.Dt(campo), html.Dd(str(valor))]) for campo, valor in campos]),
        html.Details([
            html.Summary("Ver huellas completas"),
            html.Dl([
                html.Div([html.Dt(campo), html.Dd(html.Code(valor, className="huella"))])
                for campo, valor in huellas
            ]),
        ]),
    ], className="ficha")


def _resultado_simulacion(
    mensual: pd.DataFrame | None,
    calidad: dict | None,
    observaciones: dict[str, float],
    inicio: str | None,
    fin: str | None,
) -> html.Div:
    if mensual is None or calidad is None or not observaciones:
        return html.Div("La simulación requiere la serie mensual y su informe de calidad.", className="aviso")
    if not isinstance(inicio, str) or not isinstance(fin, str):
        return html.Div("Selecciona el primer y el último mes.", className="aviso", role="alert")
    try:
        datos = simular_corte(mensual, calidad, inicio, fin)
    except ValueError as error:
        return html.Div(str(error), className="aviso", role="alert")

    mes = datos["mes_objetivo"]
    contexto = [html.Span(f"{_etiqueta_mes(inicio)} – {_etiqueta_mes(fin)} · periodo elegido")]
    pares = datos.get("cobertura", {}).get("pares_validos")
    if pares is not None:
        contexto.append(html.Span(f"{pares:,} pares registrados en el mes objetivo"))
    return html.Div([
        html.Div([
            html.H3(f"Pronóstico para {_etiqueta_mes(mes)}"),
            html.Div(contexto, className="contexto-linea"),
        ], className="objetivo"),
        html.Div(_metricas(datos, datos["observado_mxn_kg"]), className="metricas"),
        html.Div([
            html.H3("Serie en el periodo elegido"),
            dcc.Graph(
                figure=_grafica(datos, observaciones, inicio),
                config={"displayModeBar": False, "responsive": True},
                className="grafica",
            ),
        ], className="serie"),
    ])


def _seccion_simulacion(
    observaciones: dict[str, float], mensual: pd.DataFrame | None, calidad: dict | None,
) -> html.Section:
    habilitado = mensual is not None and calidad is not None and bool(observaciones)
    meses = sorted(observaciones) if habilitado else []
    opciones = [{"label": _etiqueta_mes(mes), "value": mes} for mes in meses]
    fin = meses[-2 if len(meses) >= 8 else -1] if meses else None
    inicio = None
    if fin is not None:
        sugerido = str(pd.Period(fin, freq="M") - 12)
        inicio = next(mes for mes in meses if mes >= sugerido)

    def selector(titulo: str, identificador: str, valor: str | None) -> html.Div:
        return html.Div([
            html.Label(titulo, htmlFor=identificador),
            dcc.Dropdown(
                opciones, valor, id=identificador, clearable=False, disabled=not habilitado,
                placeholder="Sin meses disponibles", maxHeight=260,
            ),
        ], className="control-mes", role="group", **{"aria-label": titulo})

    return html.Section([
        html.H2("Simular un periodo"),
        html.P("Elige un rango de meses cerrados para pronosticar el mes siguiente y comparar con el dato observado."),
        html.Div([
            selector("Primer mes", "simulacion-inicio", inicio),
            selector("Último mes", "simulacion-fin", fin),
            html.Button("Calcular pronóstico", id="simulacion-calcular", disabled=not habilitado, n_clicks=0),
        ], className="controles"),
        dcc.Loading(
            html.Div(
                _resultado_simulacion(mensual, calidad, observaciones, inicio, fin),
                id="simulacion-resultado", **{"aria-live": "polite"},
            ),
            color="#006b59", delay_show=180,
        ),
    ], id="simulacion", className="panel simulador")


def _motivo_publicado(mes: str, calidad: dict | None) -> str | None:
    if calidad is None:
        return None
    inicio = _mes_valido(mes)
    fin = inicio.replace(day=monthrange(inicio.year, inicio.month)[1])
    ultima = date.fromisoformat(calidad["fecha_maxima"])
    corte = date.fromisoformat(calidad["fecha_corte"])
    if (fin - ultima).days > TOLERANCIA_CIERRE_DIAS:
        return f"La fuente llega al {_etiqueta_fecha(calidad['fecha_maxima'])}. Falta confirmar el cierre."
    if corte < fin:
        return f"El corte del {_etiqueta_fecha(calidad['fecha_corte'])} es anterior al cierre del mes."
    return None


def _seccion_publicada(
    datos: dict | None, observaciones: dict[str, float], calidad: dict | None,
) -> html.Section:
    titulo = html.H2("Pronóstico publicado")
    if datos is None:
        return html.Section([
            titulo, html.P("Pronóstico no disponible. Se mostrará cuando haya una versión publicada y legible."),
        ], id="publicado", className="panel publicado")
    mes = datos["mes_objetivo"]
    contexto = [
        html.Span(f"Pronóstico para {_etiqueta_mes(mes)}"),
        html.Span(f"Corte al {_etiqueta_fecha(datos['fecha_corte'])}"),
    ]
    registrado = datos.get("registrado_utc")
    if isinstance(registrado, str) and registrado[:7] > mes:
        contexto.insert(0, html.Span("Demostración histórica", className="contexto"))
    observado = observaciones.get(mes)
    if observado is None:
        datos = {**datos, "motivo": _motivo_publicado(mes, calidad)}
    return html.Section([
        titulo,
        html.Div(contexto, className="contexto-linea"),
        html.Div(_metricas(datos, observado), className="metricas"),
        _ficha(datos),
    ], id="publicado", className="panel publicado")


def _contenido(
    datos: dict | None, observaciones: dict[str, float], mensual: pd.DataFrame | None, calidad: dict | None,
) -> html.Main:
    return html.Main([
        html.Header([
            html.H1("Brecha de precios de la tortilla"),
            html.P("Diferencia por kilogramo entre tortillerías y autoservicios."),
            html.Nav([
                html.A("Simular un periodo", href="#simulacion"),
                html.A("Pronóstico publicado", href="#publicado"),
            ], **{"aria-label": "Contenido del tablero"}),
        ], className="encabezado"),
        _seccion_simulacion(observaciones, mensual, calidad),
        _seccion_publicada(datos, observaciones, calidad),
        html.Footer([
            html.Div([
                html.Span("Fuente de precios"),
                html.A("SNIIM", href="https://www.economia-sniim.gob.mx/tortilla.asp"),
                html.A("Conjunto en Kaggle", href="https://www.kaggle.com/datasets/richave/tortilla-prices-in-mexico/data"),
            ], className="fuentes"),
            html.P("Elaborado por Oscar Gamaliel Sandoval Robles", className="autor"),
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
        observaciones, mensual, calidad = _leer_serie(ruta_serie)
        return _contenido(datos, observaciones, mensual, calidad)

    app.layout = layout

    @app.server.get("/healthz")
    def salud():
        if _leer_pronostico(ruta_pronostico) is None:
            return {"estado": "pronostico_no_disponible"}, 503
        return {"estado": "ok"}, 200

    @app.callback(
        Output("simulacion-resultado", "children"),
        Input("simulacion-calcular", "n_clicks"),
        State("simulacion-inicio", "value"),
        State("simulacion-fin", "value"),
        prevent_initial_call=True,
        running=[(Output("simulacion-calcular", "disabled"), True, False)],
    )
    def calcular(_, inicio, fin):
        observaciones, mensual, calidad = _leer_serie(ruta_serie)
        return _resultado_simulacion(mensual, calidad, observaciones, inicio, fin)

    instrumentar_http(app.server)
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
