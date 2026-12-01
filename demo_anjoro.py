"""Demo para ANJORO — temporal, hasta que tengan su hosting.

Todo esto usa datos INVENTADOS guardados en demos/anjoro/datos.json. No lee ni
escribe nada de la base de La Santaniana.

  /demo/anjoro                     la demo (solo admin, con sesión)
  /demo/anjoro/clave               la clave para Power BI (solo admin)
  /demo/anjoro/datos?clave=...     lista de tablas disponibles
  /demo/anjoro/datos/<tabla>.csv?clave=...[&desde=AAAA-MM-DD&hasta=AAAA-MM-DD]
  /demo/anjoro/datos/<tabla>.json  lo mismo en JSON

Las rutas /demo/anjoro/datos* no piden sesión (Power BI no tiene login): piden la
clave en la URL. Va en la URL y no en una cabecera porque así lo acepta el
refresco programado del servicio de Power BI sin gateway.
"""
import csv
import hashlib
import hmac
import io
import json
import os
from datetime import date, timedelta

from flask import Blueprint, Response, current_app, jsonify, redirect, request, send_file, session

bp_demo_anjoro = Blueprint("demo_anjoro", __name__)

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "demos", "anjoro")
_cache = {"mtime": None, "datos": None}


def _clave():
    secreto = (current_app.secret_key or "sin-clave")
    if isinstance(secreto, str):
        secreto = secreto.encode()
    return hmac.new(secreto, b"anjoro-demo-powerbi-v1", hashlib.sha256).hexdigest()[:32]


def _clave_ok():
    dada = request.args.get("clave", "")
    return bool(dada) and hmac.compare_digest(dada, _clave())


# Lo que se importa o carga en la demo queda en memoria (no en la base de La
# Santaniana). Se borra si el servidor se reinicia o se vuelve a publicar.
_IMPORT = {"operacion": {}, "conductores": {}}
_MAX_IMPORT = 60000


def _base():
    ruta = os.path.join(_DIR, "datos.json")
    m = os.path.getmtime(ruta)
    if _cache["mtime"] != m:
        with open(ruta, encoding="utf-8") as f:
            _cache["datos"] = json.load(f)
        _cache["mtime"] = m
    return _cache["datos"]


def _datos():
    """Los datos de ejemplo + lo importado, juntos, como los ve Power BI."""
    d = _base()
    if not _IMPORT["operacion"]:
        return d
    uni = {u["interno"]: u for u in d["unidades"]}
    extra = []
    for r in _IMPORT["operacion"].values():
        u = uni[r["interno"]]
        extra.append({**r, "pais": u["pais"], "base": u["base"]})
    fechas = sorted(set(d["fechas"]) | {r["f"] for r in extra})
    desde = date.fromisoformat(fechas[0])
    fechas = [(desde + timedelta(days=i)).isoformat()
              for i in range((date.fromisoformat(fechas[-1]) - desde).days + 1)]
    return {**d, "fechas": fechas, "reg": d["reg"] + extra,
            "conductores": d["conductores"] + list(_IMPORT["conductores"].values())}


# ── Tablas en forma de "modelo estrella": dimensiones + hechos ────────────────
_PAIS = {"PY": "Paraguay", "AR": "Argentina"}
_PRECIO_GASOIL_USD = {"PY": 1.12, "AR": 1.05}      # demo


def _t_unidades(d, desde, hasta):
    cols = ["interno", "pais", "base", "tipo", "modelo", "anio", "odometro_km",
            "km_desde_ultimo_service", "rendimiento_referencia_km_l"]
    filas = [[u["interno"], u["pais"], u["base"], u.get("tipo", ""), u["modelo"], u["anio"], u["odo"],
              u["kmServ"], u["rendRef"]] for u in d["unidades"]]
    return cols, filas


def _t_conductores(d, desde, hasta):
    cols = ["conductor_id", "nombre", "pais", "base"]
    return cols, [[c["id"], c["nombre"], c["pais"], c["base"]] for c in d["conductores"]]


def _t_bases(d, desde, hasta):
    vistos = {}
    for u in d["unidades"]:
        vistos[u["base"]] = u["pais"]
    cols = ["base", "pais", "pais_nombre"]
    return cols, [[b, p, _PAIS[p]] for b, p in sorted(vistos.items())]


def _t_calendario(d, desde, hasta):
    meses = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
             "septiembre", "octubre", "noviembre", "diciembre"]
    dias = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
    cols = ["fecha", "anio", "mes", "mes_nombre", "anio_mes", "semana_iso", "dia_semana", "es_domingo"]
    filas = []
    for f in d["fechas"]:
        if (desde and f < desde) or (hasta and f > hasta):
            continue
        x = date.fromisoformat(f)
        filas.append([f, x.year, x.month, meses[x.month - 1], f[:7], x.isocalendar()[1],
                      dias[x.weekday()], int(x.weekday() == 6)])
    return cols, filas


def _t_operacion(d, desde, hasta):
    cols = ["fecha", "interno", "conductor_id", "pais", "base", "km", "litros", "rendimiento_km_l",
            "costo_combustible_usd", "horas_manejo", "jornada_excedida", "velocidad_maxima_kmh",
            "excesos_velocidad"]
    filas = []
    for r in d["reg"]:
        if (desde and r["f"] < desde) or (hasta and r["f"] > hasta):
            continue
        filas.append([r["f"], r["interno"], r["cond"], r["pais"], r["base"], r["km"], r["litros"],
                      round(r["km"] / r["litros"], 3) if r["litros"] else None,
                      round(r["litros"] * _PRECIO_GASOIL_USD[r["pais"]], 2),
                      r["horas"], None if r["horas"] is None else int(r["horas"] > 9),
                      r["vmax"], r["excesos"]])
    filas.sort(key=lambda x: (x[0], x[1]))
    return cols, filas


def _t_ots(d, desde, hasta):
    cols = ["ot", "fecha", "interno", "pais", "base", "tipo", "trabajo", "dias_parada", "costo_usd"]
    filas = [[o["n"], o["f"], o["interno"], o["pais"], o["base"], o["tipo"], o["tarea"], o["dias"], o["costo"]]
             for o in d["ots"] if not ((desde and o["f"] < desde) or (hasta and o["f"] > hasta))]
    filas.sort(key=lambda x: (x[1], x[0]))
    return cols, filas


TABLAS = {
    "unidades": ("Dimensión", "Un registro por camión", _t_unidades),
    "conductores": ("Dimensión", "Un registro por conductor", _t_conductores),
    "bases": ("Dimensión", "Bases operativas y país", _t_bases),
    "calendario": ("Dimensión", "Un registro por día, para filtrar por mes y semana", _t_calendario),
    "operacion_diaria": ("Hechos", "Un registro por camión y día: km, litros, horas, velocidad", _t_operacion),
    "ordenes_trabajo": ("Hechos", "Órdenes de trabajo del taller", _t_ots),
}


def _fecha_param(nombre):
    v = request.args.get(nombre, "").strip()
    if not v:
        return None
    try:
        return date.fromisoformat(v[:10]).isoformat()
    except ValueError:
        return "error"


# ── Rutas ────────────────────────────────────────────────────────────────────
@bp_demo_anjoro.route("/demo/anjoro")
@bp_demo_anjoro.route("/demo/anjoro/")
def demo_anjoro():
    if session.get("rol") != "admin":
        return redirect("/")
    ruta = os.path.join(_DIR, "index.html")
    if not os.path.isfile(ruta):
        return "No encontrado", 404
    r = send_file(ruta, mimetype="text/html")
    r.headers["Cache-Control"] = "no-cache"
    r.headers["X-Robots-Tag"] = "noindex, nofollow"
    return r


@bp_demo_anjoro.route("/demo/anjoro/clave")
def demo_anjoro_clave():
    if session.get("rol") != "admin":
        return jsonify({"error": "Sin permiso"}), 403
    base = request.host_url.rstrip("/")
    if base.startswith("http://") and "localhost" not in base and "127.0.0.1" not in base:
        base = "https://" + base[len("http://"):]      # Render atiende por https
    return jsonify({"clave": _clave(), "base": base + "/demo/anjoro/datos", "odata": _raiz_odata(_clave()),
                    "filas": {k: len(v[2](_datos(), None, None)[1]) for k, v in TABLAS.items()},
                    "tablas": {k: {"tipo": v[0], "desc": v[1]} for k, v in TABLAS.items()}})


@bp_demo_anjoro.route("/demo/anjoro/datos")
def demo_anjoro_catalogo():
    if not _clave_ok():
        return jsonify({"error": "Falta la clave o no es válida"}), 401
    d = _datos()
    return jsonify({"empresa": "ANJORO (demo)", "datos_hasta": d["fechas"][-1],
                    "datos_desde": d["fechas"][0],
                    "tablas": [{"nombre": k, "tipo": v[0], "descripcion": v[1],
                                "csv": f"/demo/anjoro/datos/{k}.csv", "json": f"/demo/anjoro/datos/{k}.json"}
                               for k, v in TABLAS.items()]})


@bp_demo_anjoro.route("/demo/anjoro/datos/<tabla>.<fmt>")
def demo_anjoro_tabla(tabla, fmt):
    if not _clave_ok():
        return jsonify({"error": "Falta la clave o no es válida"}), 401
    if tabla not in TABLAS or fmt not in ("csv", "json"):
        return jsonify({"error": "Tabla o formato desconocido", "tablas": list(TABLAS)}), 404
    desde, hasta = _fecha_param("desde"), _fecha_param("hasta")
    if "error" in (desde, hasta):
        return jsonify({"error": "Fecha inválida: usá AAAA-MM-DD"}), 400
    cols, filas = TABLAS[tabla][2](_datos(), desde, hasta)
    if fmt == "json":
        r = jsonify([dict(zip(cols, f)) for f in filas])
    else:
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(cols)
        w.writerows(filas)
        r = Response("﻿" + buf.getvalue(), mimetype="text/csv; charset=utf-8")
        r.headers["Content-Disposition"] = f'inline; filename="{tabla}.csv"'
    r.headers["Cache-Control"] = "no-store"
    r.headers["X-Robots-Tag"] = "noindex, nofollow"
    r.headers["X-Filas"] = str(len(filas))
    return r


def _num(v, lo, hi, opcional=False):
    if v is None and opcional:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not (lo <= v <= hi):
        raise ValueError
    return v


@bp_demo_anjoro.route("/demo/anjoro/importar", methods=["GET", "POST", "DELETE"])
def demo_anjoro_importar():
    """Recibe filas ya limpias por el importador de la demo (solo admin)."""
    if session.get("rol") != "admin":
        return jsonify({"error": "Sin permiso"}), 403
    if request.method == "GET":
        return jsonify({"operacion": list(_IMPORT["operacion"].values()),
                        "conductores": list(_IMPORT["conductores"].values())})
    if request.method == "DELETE":
        _IMPORT["operacion"].clear(); _IMPORT["conductores"].clear()
        return jsonify({"ok": True})
    j = request.get_json(silent=True) or {}
    filas, conds = j.get("operacion") or [], j.get("conductores") or []
    if not isinstance(filas, list) or not isinstance(conds, list):
        return jsonify({"error": "Formato inválido"}), 400
    if len(_IMPORT["operacion"]) + len(filas) > _MAX_IMPORT:
        return jsonify({"error": f"La demo admite hasta {_MAX_IMPORT} filas importadas"}), 413
    d = _base()
    internos = {u["interno"] for u in d["unidades"]}
    base_keys = {(r["f"], r["interno"]) for r in d["reg"]}
    for c in conds:
        if isinstance(c, dict) and isinstance(c.get("id"), str) and isinstance(c.get("nombre"), str):
            _IMPORT["conductores"][c["id"]] = {"id": c["id"][:20], "nombre": c["nombre"][:80],
                                              "pais": str(c.get("pais", ""))[:2], "base": str(c.get("base", ""))[:40]}
    nuevas = rechazadas = 0
    for r in filas:
        try:
            f = date.fromisoformat(str(r["f"])[:10]).isoformat()
            interno = str(r["interno"])
            if interno not in internos or (f, interno) in base_keys:
                raise ValueError
            fila = {"f": f, "interno": interno, "cond": str(r.get("cond") or "")[:20],
                    "km": _num(r.get("km"), 0.1, 1500), "litros": _num(r.get("litros"), 0.1, 900),
                    "horas": _num(r.get("horas"), 0, 24, True), "vmax": _num(r.get("vmax"), 0, 180, True),
                    "excesos": int(_num(r.get("excesos") or 0, 0, 100))}
        except (KeyError, TypeError, ValueError):
            rechazadas += 1
            continue
        _IMPORT["operacion"][(f, interno)] = fila
        nuevas += 1
    return jsonify({"ok": True, "guardadas": nuevas, "rechazadas": rechazadas,
                    "total_importado": len(_IMPORT["operacion"])})


# ── OData v4: una sola dirección con las 6 tablas, para abrir en Power BI ─────
# La clave va en la ruta (no en ?clave=) porque Power BI arma las direcciones de
# cada tabla a partir de la raíz del servicio y descarta la consulta.
_ODATA = {   # tabla: (tipo de entidad, claves, {columna: tipo Edm})
    "unidades": ("Unidad", ["interno"], {"interno": "String", "pais": "String", "base": "String", "tipo": "String",
                 "modelo": "String", "anio": "Int64", "odometro_km": "Int64", "km_desde_ultimo_service": "Int64",
                 "rendimiento_referencia_km_l": "Double"}),
    "conductores": ("Conductor", ["conductor_id"], {"conductor_id": "String", "nombre": "String", "pais": "String", "base": "String"}),
    "bases": ("Base", ["base"], {"base": "String", "pais": "String", "pais_nombre": "String"}),
    "calendario": ("Dia", ["fecha"], {"fecha": "Date", "anio": "Int64", "mes": "Int64", "mes_nombre": "String",
                   "anio_mes": "String", "semana_iso": "Int64", "dia_semana": "String", "es_domingo": "Int64"}),
    "operacion_diaria": ("Operacion", ["fecha", "interno"], {"fecha": "Date", "interno": "String", "conductor_id": "String",
                         "pais": "String", "base": "String", "km": "Double", "litros": "Double", "rendimiento_km_l": "Double",
                         "costo_combustible_usd": "Double", "horas_manejo": "Double", "jornada_excedida": "Int64",
                         "velocidad_maxima_kmh": "Double", "excesos_velocidad": "Int64"}),
    "ordenes_trabajo": ("OrdenTrabajo", ["ot"], {"ot": "Int64", "fecha": "Date", "interno": "String", "pais": "String",
                        "base": "String", "tipo": "String", "trabajo": "String", "dias_parada": "Int64", "costo_usd": "Double"}),
}
_NS = "Anjoro"


def _raiz_odata(clave):
    base = request.host_url.rstrip("/")
    if base.startswith("http://") and "localhost" not in base and "127.0.0.1" not in base:
        base = "https://" + base[len("http://"):]
    return f"{base}/demo/anjoro/odata/{clave}/"


def _odata_resp(cuerpo, mimetype="application/json;odata.metadata=minimal;charset=utf-8", status=200):
    r = Response(cuerpo, status=status, mimetype=mimetype)
    r.headers["OData-Version"] = "4.0"
    r.headers["Cache-Control"] = "no-store"
    r.headers["X-Robots-Tag"] = "noindex, nofollow"
    return r


def _odata_error(code, msg, status):
    return _odata_resp(json.dumps({"error": {"code": code, "message": msg}}, ensure_ascii=False), status=status)


def _clave_ruta_ok(clave):
    return bool(clave) and hmac.compare_digest(clave, _clave())


@bp_demo_anjoro.route("/demo/anjoro/odata/<clave>")
@bp_demo_anjoro.route("/demo/anjoro/odata/<clave>/")
def odata_servicio(clave):
    if not _clave_ruta_ok(clave):
        return _odata_error("401", "Clave inválida", 401)
    raiz = _raiz_odata(clave)
    return _odata_resp(json.dumps({"@odata.context": raiz + "$metadata",
                                   "value": [{"name": t, "kind": "EntitySet", "url": t} for t in _ODATA]}))


@bp_demo_anjoro.route("/demo/anjoro/odata/<clave>/$metadata")
def odata_metadata(clave):
    if not _clave_ruta_ok(clave):
        return _odata_error("401", "Clave inválida", 401)
    tipos, conjuntos = [], []
    for t, (ent, claves, cols) in _ODATA.items():
        props = "".join(f'<Property Name="{c}" Type="Edm.{ty}"{" Nullable=\"false\"" if c in claves else ""}/>'
                        for c, ty in cols.items())
        keys = "".join(f'<PropertyRef Name="{k}"/>' for k in claves)
        tipos.append(f'<EntityType Name="{ent}"><Key>{keys}</Key>{props}</EntityType>')
        conjuntos.append(f'<EntitySet Name="{t}" EntityType="{_NS}.{ent}"/>')
    xml = ('<?xml version="1.0" encoding="utf-8"?>'
           '<edmx:Edmx Version="4.0" xmlns:edmx="http://docs.oasis-open.org/odata/ns/edmx">'
           '<edmx:DataServices>'
           f'<Schema Namespace="{_NS}" xmlns="http://docs.oasis-open.org/odata/ns/edm">'
           + "".join(tipos) +
           f'<EntityContainer Name="ANJORO">{"".join(conjuntos)}</EntityContainer>'
           '</Schema></edmx:DataServices></edmx:Edmx>')
    return _odata_resp(xml, mimetype="application/xml;charset=utf-8")


@bp_demo_anjoro.route("/demo/anjoro/odata/<clave>/<tabla>")
def odata_tabla(clave, tabla):
    if not _clave_ruta_ok(clave):
        return _odata_error("401", "Clave inválida", 401)
    if tabla not in _ODATA:
        return _odata_error("404", "No existe la tabla " + tabla, 404)
    for no in ("$filter", "$orderby", "$expand", "$apply", "$search"):
        if request.args.get(no):
            return _odata_error("501", f"La demo no admite {no}: filtrá en Power BI", 501)
    _ent, _k, tipos = _ODATA[tabla]
    cols, filas = TABLAS[tabla][2](_datos(), None, None)
    sel = [c.strip() for c in request.args.get("$select", "").split(",") if c.strip()]
    if sel and any(c not in tipos for c in sel):
        return _odata_error("400", "Columna desconocida en $select", 400)
    usar = sel or cols
    idx = [cols.index(c) for c in usar]
    total = len(filas)
    try:
        skip = max(0, int(request.args.get("$skip", 0)))
        top = request.args.get("$top")
        filas = filas[skip:] if top is None else filas[skip:skip + max(0, int(top))]
    except ValueError:
        return _odata_error("400", "$top o $skip inválido", 400)
    filas_json = []
    for f in filas:
        o = {}
        for c, i in zip(usar, idx):
            v = f[i]
            if v is not None and tipos[c] == "Double":
                v = float(v)
            elif v is not None and tipos[c] == "Int64":
                v = int(v)
            elif v is not None and tipos[c] == "String":
                v = str(v)
            o[c] = v
        filas_json.append(o)
    cuerpo = {"@odata.context": _raiz_odata(clave) + "$metadata#" + tabla + ("(" + ",".join(sel) + ")" if sel else "")}
    if request.args.get("$count", "").lower() == "true":
        cuerpo["@odata.count"] = total
    cuerpo["value"] = filas_json
    return _odata_resp(json.dumps(cuerpo, ensure_ascii=False))


@bp_demo_anjoro.route("/demo/anjoro/odata/<clave>/<tabla>/$count")
def odata_count(clave, tabla):
    if not _clave_ruta_ok(clave) or tabla not in _ODATA:
        return _odata_error("404", "No encontrado", 404)
    return _odata_resp(str(len(TABLAS[tabla][2](_datos(), None, None)[1])), mimetype="text/plain")
