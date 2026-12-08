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
import secrets
import time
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
    "unidades": ("Dimensión", "Un registro por unidad", _t_unidades),
    "conductores": ("Dimensión", "Un registro por conductor", _t_conductores),
    "bases": ("Dimensión", "Bases operativas y país", _t_bases),
    "calendario": ("Dimensión", "Un registro por día, para filtrar por mes y semana", _t_calendario),
    "operacion_diaria": ("Hechos", "Un registro por unidad y día: kilometraje, litros, horas y velocidad", _t_operacion),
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
    if not _puede_ver():
        return redirect("/anjoro")
    ruta = os.path.join(_DIR, "index.html")
    if not os.path.isfile(ruta):
        return "No encontrado", 404
    r = send_file(ruta, mimetype="text/html")
    r.headers["Cache-Control"] = "no-cache"
    r.headers["X-Robots-Tag"] = "noindex, nofollow"
    return r


@bp_demo_anjoro.route("/demo/anjoro/ejemplo.xlsx")
def demo_anjoro_ejemplo():
    """El Excel de ejemplo (con todos sus problemas) para probar la demo con un clic."""
    if not _puede_ver():
        return jsonify({"error": "Acceso no autorizado"}), 403
    ruta = os.path.join(_DIR, "ejemplo.xlsx")
    if not os.path.isfile(ruta):
        return "No encontrado", 404
    r = send_file(ruta, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                  as_attachment=False, download_name="Control_flota_ANJORO_2026.xlsx")
    r.headers["Cache-Control"] = "no-cache"
    return r


@bp_demo_anjoro.route("/demo/anjoro/clave")
def demo_anjoro_clave():
    if not _puede_ver():
        return jsonify({"error": "Acceso no autorizado"}), 403
    base = request.host_url.rstrip("/")
    if base.startswith("http://") and "localhost" not in base and "127.0.0.1" not in base:
        base = "https://" + base[len("http://"):]      # Render atiende por https
    return jsonify({"clave": _clave(), "base": base + "/demo/anjoro/datos", "odata": _raiz_odata(_clave()),
                    "filas": {k: len(v[2](_datos(), None, None)[1]) for k, v in TABLAS.items()},
                    "tablas": {k: {"tipo": v[0], "desc": v[1]} for k, v in TABLAS.items()}})


@bp_demo_anjoro.route("/demo/anjoro/datos")
def demo_anjoro_catalogo():
    if not _clave_ok():
        return jsonify({"error": "Clave ausente o inválida"}), 401
    d = _datos()
    return jsonify({"empresa": "ANJORO (demo)", "datos_hasta": d["fechas"][-1],
                    "datos_desde": d["fechas"][0],
                    "tablas": [{"nombre": k, "tipo": v[0], "descripcion": v[1],
                                "csv": f"/demo/anjoro/datos/{k}.csv", "json": f"/demo/anjoro/datos/{k}.json"}
                               for k, v in TABLAS.items()]})


@bp_demo_anjoro.route("/demo/anjoro/datos/<tabla>.<fmt>")
def demo_anjoro_tabla(tabla, fmt):
    if not _clave_ok():
        return jsonify({"error": "Clave ausente o inválida"}), 401
    if tabla not in TABLAS or fmt not in ("csv", "json"):
        return jsonify({"error": "Tabla o formato desconocido", "tablas": list(TABLAS)}), 404
    desde, hasta = _fecha_param("desde"), _fecha_param("hasta")
    if "error" in (desde, hasta):
        return jsonify({"error": "Fecha inválida: utilice el formato AAAA-MM-DD"}), 400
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
    if not _puede_ver():
        return jsonify({"error": "Acceso no autorizado"}), 403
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
        return jsonify({"error": f"La demo admite hasta {_MAX_IMPORT:,} registros importados".replace(",", ".")}), 413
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
            return _odata_error("501", f"La demo no admite {no}: aplique el filtro en Power BI", 501)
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



# ── Acceso propio de ANJORO ───────────────────────────────────────────────────
# Link: /anjoro. Usuarios y contraseñas en la variable de entorno de Render
# ANJORO_USUARIOS ("usuario:clave,usuario:clave"): nunca en el código. Esa sesión NO tiene
# usuario_id, así que no abre nada de La Santaniana (ver proteger_rutas en app.py).
# Usuarios de fábrica (contraseñas cifradas, nunca en texto). Si en Render se
# carga ANJORO_USUARIOS, esa variable reemplaza a estos.
_USUARIOS_FABRICA = {
    "admin": "pbkdf2:sha256:600000$97FGiPdOOuaLNamC$116a29d30625ea8bc7c67b141b4eb306098faefd5bb2079f062fa5eed353c015",
    "celeste": "pbkdf2:sha256:600000$CgYSAoUjsRbixhOg$9f4fa89687931b31114d003dd17146c6cb8b5f7cb72422a9c46061fb28aee359",
}


def _usuarios_anjoro():
    """Usuarios del acceso de ANJORO, desde Render:
    ANJORO_USUARIOS = "admin:clave1,celeste:clave2"  (también acepta ; o saltos de línea)
    Sigue aceptando el formato viejo ANJORO_USUARIO + ANJORO_CLAVE."""
    us = {}
    crudo = os.environ.get("ANJORO_USUARIOS", "")
    for par in crudo.replace(";", ",").replace("\n", ",").split(","):
        if ":" in par:
            u, c = par.split(":", 1)
            if u.strip() and c:
                us[u.strip().lower()] = c.strip()
    u1, c1 = os.environ.get("ANJORO_USUARIO", "").strip(), os.environ.get("ANJORO_CLAVE", "")
    if u1 and c1:
        us.setdefault(u1.lower(), c1)
    return us or dict(_USUARIOS_FABRICA)


def _puede_ver():
    return session.get("rol") == "admin" or session.get("anjoro") is True


_INTENTOS = {}          # ip -> [cantidad, desde]
_MAX_INTENTOS, _VENTANA = 8, 15 * 60


def _ip():
    return (request.headers.get("X-Forwarded-For", "").split(",")[0].strip() or request.remote_addr or "?")


def _bloqueado(ip):
    n, t = _INTENTOS.get(ip, [0, time.time()])
    if time.time() - t > _VENTANA:
        _INTENTOS.pop(ip, None)
        return False
    return n >= _MAX_INTENTOS


def _fallo(ip):
    n, t = _INTENTOS.get(ip, [0, time.time()])
    if time.time() - t > _VENTANA:
        n, t = 0, time.time()
    _INTENTOS[ip] = [n + 1, t]


def _logo_b64():
    import base64
    try:
        with open(os.path.join(_DIR, "logo.png"), "rb") as f:
            return base64.b64encode(f.read()).decode()
    except OSError:
        return ""


def _pagina_login(error="", usuario=""):
    from html import escape
    token = secrets.token_urlsafe(24)
    session["anjoro_csrf"] = token
    configurado = bool(_usuarios_anjoro())
    logo = _logo_b64()
    aviso = (f'<div class="err">{escape(error)}</div>' if error else "")
    if not configurado:
        aviso = '<div class="err">El acceso aún no se encuentra habilitado.</div>'
    html = f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex, nofollow">
<title>ANJORO · Acceso</title>
<style>
*{{box-sizing:border-box}}html,body{{margin:0;height:100%;background:#0c0d0f;color:#f3f3f4;font-family:"Inter",system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif}}
.wrap{{min-height:100%;display:grid;grid-template-columns:1.1fr 1fr}}
.lado{{position:relative;overflow:hidden;padding:56px;display:flex;align-items:center;justify-content:center;background:radial-gradient(120% 90% at 0% 100%,rgba(215,137,47,.22),transparent 60%),#111215;border-right:1px solid #24262c}}
.lado img{{width:min(340px,70%);height:auto}}
.lado h1{{font-size:clamp(30px,3.4vw,46px);font-weight:600;letter-spacing:-.035em;line-height:1.1;margin:0 0 14px;max-width:520px}}
.lado p{{color:#a3a7b0;font-size:16px;line-height:1.6;max-width:460px;margin:0}}
.lado small{{color:#6c717c;font-size:12px}}
.gota{{position:absolute;right:-60px;top:18%;width:260px;height:260px;border-radius:50% 50% 50% 0;transform:rotate(-45deg);background:linear-gradient(135deg,rgba(215,137,47,.25),rgba(215,137,47,0));filter:blur(2px)}}
.form{{display:flex;align-items:center;justify-content:center;padding:40px}}
form{{width:100%;max-width:360px}}
form h2{{font-size:24px;font-weight:600;letter-spacing:-.02em;margin:0 0 6px}}
form .sub{{color:#8a8f99;font-size:14px;margin:0 0 28px}}
label{{display:block;font-size:12.5px;color:#a3a7b0;margin:0 0 7px}}
input{{width:100%;padding:13px 14px;border-radius:10px;border:1px solid #2a2c33;background:#16171b;color:#f3f3f4;font:inherit;font-size:15px;margin-bottom:16px;outline:none;transition:border-color .15s}}
input:focus{{border-color:#d7892f}}
button{{width:100%;padding:14px;border:0;border-radius:999px;background:#d7892f;color:#fff;font:inherit;font-weight:600;font-size:15px;cursor:pointer;margin-top:6px}}
button:hover{{filter:brightness(1.07)}}
.err{{background:rgba(255,90,82,.1);color:#ff8a83;border:1px solid rgba(255,90,82,.3);padding:10px 12px;border-radius:10px;font-size:13.5px;margin-bottom:18px}}
.pie{{margin-top:26px;color:#6c717c;font-size:12px;text-align:center}}
@media (max-width:820px){{.wrap{{grid-template-columns:1fr}}.lado{{padding:40px 32px;min-height:180px;border-right:0;border-bottom:1px solid #24262c}}.lado img{{width:min(240px,70%)}}}}
</style></head><body><div class="wrap">
<section class="lado">{f'<img src="data:image/png;base64,{logo}" alt="ANJORO">' if logo else '<b>ANJORO</b>'}</section>
<section class="form"><form method="post" action="/anjoro" autocomplete="on">
<h2>Iniciar sesión</h2><p class="sub">Ingrese con las credenciales asignadas.</p>{aviso}
<input type="hidden" name="csrf" value="{token}">
<label for="u">Usuario</label><input id="u" name="usuario" value="{escape(usuario)}" autocomplete="username" required autofocus>
<label for="c">Contraseña</label><input id="c" name="clave" type="password" autocomplete="current-password" required>
<button type="submit">Ingresar</button>
<div class="pie">ANJORO · Energía en movimiento</div></form></section></div></body></html>"""
    r = Response(html, mimetype="text/html")
    r.headers["Cache-Control"] = "no-store"
    r.headers["X-Robots-Tag"] = "noindex, nofollow"
    r.headers["X-Frame-Options"] = "DENY"
    return r


@bp_demo_anjoro.route("/anjoro", methods=["GET", "POST"])
@bp_demo_anjoro.route("/anjoro/", methods=["GET", "POST"])
def anjoro_login():
    if request.method == "GET":
        if _puede_ver():
            return redirect("/demo/anjoro")
        return _pagina_login()
    ip = _ip()
    if _bloqueado(ip):
        return _pagina_login("Se superó la cantidad de intentos permitidos. Intente nuevamente en unos minutos.")
    if not hmac.compare_digest(request.form.get("csrf", ""), session.pop("anjoro_csrf", "") or "x"):
        return _pagina_login("La sesión expiró. Vuelva a intentarlo.")
    usuarios = _usuarios_anjoro()
    usuario = request.form.get("usuario", "").strip()
    clave = request.form.get("clave", "")
    if not usuarios:
        return _pagina_login()
    esperada = usuarios.get(usuario.lower(), "")
    if esperada.startswith(("pbkdf2:", "scrypt:")):
        from werkzeug.security import check_password_hash
        bien = check_password_hash(esperada, clave)
    else:
        # se compara siempre (aunque el usuario no exista) para no delatar cuáles existen
        bien = hmac.compare_digest(clave.encode(), (esperada or secrets.token_hex(16)).encode()) and bool(esperada)
    if not bien:
        _fallo(ip)
        return _pagina_login("Usuario o contraseña incorrectos.", usuario)
    _INTENTOS.pop(ip, None)
    session["anjoro"] = True
    session["anjoro_usuario"] = usuario.lower()[:40]
    session.permanent = True
    try:
        from database import registrar_auditoria
        registrar_auditoria(usuario="anjoro:" + usuario[:40], rol="anjoro", accion="Ingreso a la demo de ANJORO",
                            categoria="demo", detalle="ip " + ip)
    except Exception:
        pass
    return redirect("/demo/anjoro")


@bp_demo_anjoro.route("/anjoro/salir")
def anjoro_salir():
    session.pop("anjoro", None)
    session.pop("anjoro_usuario", None)
    if "usuario_id" not in session:
        session.clear()
    return redirect("/anjoro")


@bp_demo_anjoro.route("/demo/anjoro/yo")
def anjoro_yo():
    if not _puede_ver():
        return jsonify({"error": "Acceso no autorizado"}), 403
    es_anjoro = session.get("anjoro") is True and "usuario_id" not in session
    return jsonify({"anjoro": es_anjoro,
                    "usuario": session.get("anjoro_usuario") if es_anjoro else (session.get("nombre") or session.get("usuario")),
                    "admin": session.get("rol") == "admin"})
