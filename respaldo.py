"""
respaldo.py — Respaldo completo del sistema, ordenado en carpetas (solo admin)

Arma un .zip con TODO lo que hay en la base, para guardarlo fuera de la nube
(por ejemplo, en una PC de la oficina, una vez por semana):

  LEEME.txt
  coches/<interno>/historial.csv      todo lo que pasó con ese coche, por fecha
  coches/<interno>/ficha.txt          los datos del coche
  coches/<interno>/<módulo>.csv       el detalle de cada módulo (OT, combustible, neumáticos…)
  coches/<interno>/fotos/…            las fotos y comprobantes de ese coche (si se piden)
  asignaciones/corporativos/AAAA-MM/AAAA-MM-DD.csv   la asignación de cada día
  asignaciones/trafico/AAAA-MM/AAAA-MM-DD.csv        la planilla de tráfico de cada día
  corporativos/rendiciones/AAAA-MM.csv               lo que rindió cada chofer, por mes
  base_completa/<tabla>.csv           cada tabla entera, tal cual (para restaurar)
  base_completa/archivos/…            fotos y archivos que no son de un coche (si se piden)

Las tablas se leen de la base en el momento: si mañana se agrega un módulo, ya
entra en el respaldo. Las contraseñas y claves no se copian nunca.

El .zip se arma en segundo plano (puede tardar) y se baja cuando está listo.
Con contraseña, el .zip va cifrado (AES-256): se abre con 7-Zip o WinRAR.

  POST /api/respaldo/generar     {fotos: bool, clave: str}
  GET  /api/respaldo/estado
  GET  /api/respaldo/descargar
"""

import base64
import csv
import io
import os
import re
import tempfile
import threading
import time
import zipfile

from flask import Blueprint, jsonify, request, send_file, session

from db_compat import get_connection, USE_POSTGRES
from hora_local import ahora_iso

bp_respaldo = Blueprint("respaldo", __name__)

# Columnas que nunca salen del sistema
SECRETAS = re.compile(r"(password|passwd|hash$|huella|token|secret|p256dh|^auth$|endpoint|api_?key)", re.I)
SECRETAS_POR_TABLA = {"api_claves": {"config"}, "integ_envios": {"config", "clave"}}
# Columnas con fotos o archivos guardados adentro de la base (base64)
ARCHIVOS = {"datos", "foto", "archivo"}
# Columnas que dicen de qué coche es la fila
COL_ID_COCHE = re.compile(r"^vehiculo_id(_\d)?$")
COL_TXT_COCHE = re.compile(r"^(coche(_interno)?(_\d)?|bus_interno|coche_antes|coche_nuevo|reserva_(ida|regreso)_coche|n_interno)$")
# La fecha de cada fila, en orden de preferencia
FECHAS = ["fecha", "fecha_servicio", "fecha_apertura", "fecha_instalacion", "fecha_desde", "fecha_emision",
          "fecha_asignacion", "fecha_salida", "fecha_creacion", "fecha_mantenimiento", "fecha_uso",
          "creado_el", "cargado_el", "registrado_el", "subida_el", "subido_el", "fecha_registro"]
# Qué columnas resumen la fila en el historial del coche
RESUMEN = ["tipo", "descripcion", "cliente", "tramo", "lado", "estado", "destino", "hora", "km", "odometro", "km_inicial",
           "km_final", "kilometraje", "litros", "monto", "costo", "costo_total", "total", "chofer_nombre", "conductor", "chofer", "trip1", "tecnico", "estacion",
           "proveedor", "motivo", "detalle", "observaciones", "observacion", "nota", "nombre"]
NOMBRES = {
    "ordenes_trabajo": "Orden de trabajo", "ot_items": "Trabajo de una OT", "ot_materiales": "Material de una OT",
    "ot_horas": "Horas de taller", "ot_fotos": "Foto de OT", "ot_facturas": "Factura de OT",
    "ot_pedidos": "Pedido al taller", "ot_pedido_reportes": "Reporte de falla", "ot_fusiones": "OT unidas",
    "combustible": "Carga de combustible", "comb_sobres": "Sobre de combustible",
    "mantenimientos_realizados": "Mantenimiento", "correctivos": "Correctivo", "documentos": "Documento",
    "fuera_servicio": "Fuera de servicio", "historial_eventos": "Evento", "costos": "Costo",
    "instalaciones_neumaticos": "Neumático", "config_neumaticos_vehiculo": "Neumáticos (configuración)",
    "rendiciones_corp": "Servicio corporativo", "corp_asig": "Asignación corporativa",
    "trafico_salidas": "Salida de tráfico", "trafico_bloques": "Bloque de tráfico",
    "turismo_rendiciones": "Viaje de turismo", "agenda_turismo": "Turismo (agenda)",
    "presupuestos_turismo": "Presupuesto de turismo", "servicios": "Servicio", "taller_turnos": "Turno de taller",
    "alpha_servicios": "Servicio Alpha", "alpha_transbordos": "Transbordo Alpha", "truckies": "Truckie",
    "prev_intervalos": "Preventivo (intervalos)", "vehiculo_plan": "Plan de mantenimiento", "compras_evidencia": "Evidencia de compra",
}

_estado = {"estado": "libre"}
_lock = threading.Lock()


# ─── Lectura de la base ──────────────────────────────────────────────────────
def _tablas(conn):
    if USE_POSTGRES:
        q = """SELECT table_name AS t FROM information_schema.tables
               WHERE table_schema='public' AND table_type='BASE TABLE' ORDER BY table_name"""
    else:
        q = "SELECT name AS t FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    return [r["t"] for r in conn.execute(q).fetchall()]


def _columnas(conn, t):
    if USE_POSTGRES:
        return [r["c"] for r in conn.execute(
            """SELECT column_name AS c FROM information_schema.columns
               WHERE table_schema='public' AND table_name=? ORDER BY ordinal_position""", (t,)).fetchall()]
    return [r[1] for r in conn.execute(f'PRAGMA table_info("{t}")').fetchall()]


def _filas(conn, t, cols, lote=300):
    """Recorre la tabla de a pedazos (las que tienen fotos pueden ser enormes)."""
    sel = ", ".join(f'"{c}"' for c in cols)
    if "id" in cols:
        ultimo = None
        while True:
            if ultimo is None:
                filas = conn.execute(f'SELECT {sel} FROM "{t}" ORDER BY id LIMIT {lote}').fetchall()
            else:
                filas = conn.execute(f'SELECT {sel} FROM "{t}" WHERE id > ? ORDER BY id LIMIT {lote}', (ultimo,)).fetchall()
            if not filas:
                return
            for f in filas:
                yield {c: f[c] for c in cols}
            ultimo = filas[-1]["id"]
    else:
        for f in conn.execute(f'SELECT {sel} FROM "{t}"').fetchall():
            yield {c: f[c] for c in cols}


def _norm_coche(v):
    s = re.sub(r"[^0-9A-Za-z]", "", str(v or "")).upper()
    return s.lstrip("0") or s


def _txt(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _csv(filas, cols):
    """CSV con ; y BOM: se abre bien en Excel en español."""
    b = io.StringIO()
    w = csv.writer(b, delimiter=";", quoting=csv.QUOTE_MINIMAL)
    w.writerow(cols)
    for f in filas:
        w.writerow([_txt(f.get(c)) for c in cols])
    return "﻿" + b.getvalue()


def _archivo_de(valor, nombre_base):
    """Decodifica una foto o archivo guardado en base64 (con o sin 'data:…')."""
    s = str(valor or "")
    if not s:
        return None, None
    ext = "bin"
    m = re.match(r"data:([\w/+.-]+);base64,", s)
    if m:
        ext = {"image/jpeg": "jpg", "image/jpg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif",
               "application/pdf": "pdf"}.get(m.group(1), m.group(1).split("/")[-1][:5])
        s = s[m.end():]
    try:
        datos = base64.b64decode(s, validate=False)
    except Exception:
        return None, None
    if ext == "bin":
        if datos[:3] == b"\xff\xd8\xff":
            ext = "jpg"
        elif datos[:8] == b"\x89PNG\r\n\x1a\n":
            ext = "png"
        elif datos[:4] == b"%PDF":
            ext = "pdf"
    limpio = re.sub(r"[^\w.-]+", "_", str(nombre_base))[:60].strip("_") or "archivo"
    if not limpio.lower().endswith("." + ext):
        limpio += "." + ext
    return limpio, datos


def _carpeta(interno):
    return "coches/" + (re.sub(r"[^\w-]+", "_", str(interno)).strip("_") or "sin_numero")


# ─── Armado ──────────────────────────────────────────────────────────────────
def _paso(texto, pct):
    _estado.update(paso=texto, pct=round(pct, 1))


# Columnas que dicen cuándo se creó o se tocó una fila (para «solo lo nuevo»)
COL_CUANDO = re.compile(r"(fecha|_el$|actualizado|cargado|modificado|editado|ultimo|ultima|_en$|^dia$)", re.I)


def generar(ruta, con_fotos=False, clave="", desde=None):
    cifrado = False
    if clave:
        try:
            import pyzipper
            z = pyzipper.AESZipFile(ruta, "w", compression=zipfile.ZIP_DEFLATED, encryption=pyzipper.WZ_AES)
            z.setpassword(clave.encode("utf-8"))
            cifrado = True
        except ImportError:
            z = zipfile.ZipFile(ruta, "w", zipfile.ZIP_DEFLATED, allowZip64=True)
    else:
        z = zipfile.ZipFile(ruta, "w", zipfile.ZIP_DEFLATED, allowZip64=True)
    conteos, fotos_n = {}, 0
    conn = get_connection()
    try:
        tablas = _tablas(conn)
        cols_de = {t: _columnas(conn, t) for t in tablas}

        # Coches: id → interno, y número normalizado → interno
        coches, por_num = {}, {}
        if "vehiculos" in cols_de:
            for v in _filas(conn, "vehiculos", cols_de["vehiculos"]):
                interno = v.get("n_interno") or v.get("patente") or f"id{v['id']}"
                coches[v["id"]] = {"interno": str(interno), "ficha": v}
                por_num[_norm_coche(interno)] = str(interno)
        # OT → coche, ítem de OT → coche, reporte → coche, sobre → coche (para las tablas hijas)
        padre = {}
        for t, col in (("ordenes_trabajo", "ot_id"), ("ot_items", "item_id"), ("ot_pedido_reportes", "reporte_id"),
                       ("comb_sobres", "sobre_id")):
            if t in cols_de:
                padre[col] = {}
                cs = [c for c in ("id", "vehiculo_id", "ot_id") if c in cols_de[t]]
                for f in conn.execute(f'SELECT {", ".join(cs)} FROM "{t}"').fetchall():
                    padre[col][f["id"]] = f
        def coche_de_ot(ot_id):
            o = padre.get("ot_id", {}).get(ot_id)
            return coches.get(o["vehiculo_id"], {}).get("interno") if o and o["vehiculo_id"] else None
        # Días de las asignaciones (dia_id → fecha)
        dias = {}
        for t in ("corp_asig_dias", "trafico_dias"):
            if t in cols_de:
                dias[t] = {f["id"]: str(f["fecha"])[:10] for f in conn.execute(f'SELECT id, fecha FROM "{t}"').fetchall()}

        historial = {}                     # interno → [filas del historial]
        por_coche = {}                     # interno → {tabla: [filas]}
        asig_corp, asig_traf, rend_mes = {}, {}, {}

        for i, t in enumerate(tablas):
            _paso(f"Copiando {t}", 5 + 80 * i / max(1, len(tablas)))
            cols = cols_de[t]
            fuera = {c for c in cols if SECRETAS.search(c)} | SECRETAS_POR_TABLA.get(t, set())
            cols_ok = [c for c in cols if c not in fuera]
            blobs = [c for c in cols_ok if c in ARCHIVOS]
            col_ids = [c for c in cols_ok if COL_ID_COCHE.match(c)]
            col_txts = [c for c in cols_ok if COL_TXT_COCHE.match(c)] if t != "vehiculos" else []
            col_fecha = next((c for c in FECHAS if c in cols_ok), None)
            # «Solo lo nuevo»: entra la fila si se creó o se tocó desde esa fecha.
            # Las tablas sin ninguna fecha (configuración, catálogos) entran enteras.
            cols_cuando = [c for c in cols_ok if COL_CUANDO.search(c) and c not in blobs] if desde else []
            filas = []
            for f in _filas(conn, t, cols_ok):
                # Fecha de la fila (si cuelga de un día de asignación, la de ese día)
                fecha = str(f.get(col_fecha) or "")[:10] if col_fecha else ""
                if not fecha and f.get("dia_id"):
                    fecha = dias.get("corp_asig_dias" if t.startswith("corp_") else "trafico_dias", {}).get(f["dia_id"], "")
                if desde and (cols_cuando or fecha) and not (
                        fecha >= desde or any(str(f.get(c) or "")[:10] >= desde for c in cols_cuando)):
                    continue
                # ¿De qué coche(s) es?
                internos = set()
                for c in col_ids:
                    if f.get(c) in coches:
                        internos.add(coches[f[c]]["interno"])
                for c in col_txts:
                    n = _norm_coche(f.get(c))
                    if n and n in por_num:
                        internos.add(por_num[n])
                if not internos and "ot_id" in f and f.get("ot_id"):
                    x = coche_de_ot(f["ot_id"])
                    if x:
                        internos.add(x)
                if not internos and f.get("item_id") and f["item_id"] in padre.get("item_id", {}):
                    x = coche_de_ot(padre["item_id"][f["item_id"]]["ot_id"])
                    if x:
                        internos.add(x)
                if not internos and f.get("reporte_id") in padre.get("reporte_id", {}):
                    vid = padre["reporte_id"][f["reporte_id"]]["vehiculo_id"]
                    if vid in coches:
                        internos.add(coches[vid]["interno"])
                if not internos and f.get("sobre_id") in padre.get("sobre_id", {}):
                    vid = padre["sobre_id"][f["sobre_id"]]["vehiculo_id"]
                    if vid in coches:
                        internos.add(coches[vid]["interno"])
                # Fotos y archivos: al .zip como archivo; en la tabla, dónde quedó
                for c in blobs:
                    if not f.get(c):
                        continue
                    if not con_fotos:
                        f[c] = "(archivo no incluido en este respaldo)"
                        continue
                    nombre, datos = _archivo_de(f[c], f"{t}_{f.get('id', '')}_{f.get('nombre') or f.get('archivo_nombre') or c}")
                    if not datos:
                        f[c] = "(archivo ilegible)"
                        continue
                    destino = (f"{_carpeta(sorted(internos)[0])}/fotos/{nombre}" if internos
                               else f"base_completa/archivos/{t}/{nombre}")
                    z.writestr(destino, datos)
                    fotos_n += 1
                    f[c] = destino
                filas.append(f)
                for interno in internos:
                    por_coche.setdefault(interno, {}).setdefault(t, []).append(f)
                    resumen = " · ".join(f"{c}: {_txt(f[c])}"[:120] for c in RESUMEN
                                         if c in f and f[c] not in (None, "") and c not in blobs)[:400]
                    historial.setdefault(interno, []).append(
                        {"fecha": fecha, "modulo": NOMBRES.get(t, t), "detalle": resumen, "tabla": t, "id": f.get("id", "")})
                # Asignaciones y rendiciones, ordenadas por día / mes
                if t == "corp_asig" and fecha:
                    asig_corp.setdefault(fecha, []).append(f)
                elif t == "trafico_salidas" and fecha:
                    asig_traf.setdefault(fecha, []).append(f)
                elif t == "rendiciones_corp" and fecha:
                    rend_mes.setdefault(fecha[:7], []).append(f)
            z.writestr(f"base_completa/{t}.csv", _csv(filas, cols_ok))
            conteos[t] = len(filas)
            filas = None

        # Carpeta de cada coche
        _paso("Armando la carpeta de cada coche", 88)
        for cid, c in coches.items():
            interno = c["interno"]
            if desde and interno not in por_coche:
                continue                   # «solo lo nuevo»: coches sin novedades no van
            base = _carpeta(interno)
            ficha = "\n".join(f"{k}: {_txt(v)}" for k, v in c["ficha"].items())
            z.writestr(f"{base}/ficha.txt", f"COCHE {interno}\n{'=' * 40}\n{ficha}\n")
            h = sorted(historial.get(interno, []), key=lambda x: (x["fecha"] or "0000", x["modulo"]), reverse=True)
            z.writestr(f"{base}/historial.csv", _csv(h, ["fecha", "modulo", "detalle", "tabla", "id"]))
            for t, filas in (por_coche.get(interno) or {}).items():
                cols = [c for c in cols_de[t] if c in filas[0]]
                z.writestr(f"{base}/{t}.csv", _csv(filas, cols))

        # Asignaciones por día y rendiciones por mes
        _paso("Ordenando asignaciones y rendiciones", 94)
        for nombre, datos, tabla in (("corporativos", asig_corp, "corp_asig"), ("trafico", asig_traf, "trafico_salidas")):
            for fecha, filas in datos.items():
                cols = [c for c in cols_de[tabla] if c in filas[0] and c not in ("id", "dia_id")]
                z.writestr(f"asignaciones/{nombre}/{fecha[:7]}/{fecha}.csv",
                           _csv([{**x, "fecha": fecha} for x in filas], ["fecha"] + cols))
        for mes, filas in rend_mes.items():
            cols = [c for c in cols_de["rendiciones_corp"] if c in filas[0]]
            filas.sort(key=lambda x: (str(x.get("fecha_servicio")), str(x.get("chofer_nombre"))))
            z.writestr(f"corporativos/rendiciones/{mes}.csv", _csv(filas, cols))

        resumen = (f"RESPALDO COMPLETO — La Santaniana\n{'=' * 50}\n"
                   f"Generado: {ahora_iso().replace('T', ' ')}\n"
                   f"Por: {_estado.get('quien', '')}\n"
                   f"Qué incluye: {'SOLO LO NUEVO desde el ' + desde + ' (lo que se cargó o se modificó desde ese día)' if desde else 'TODO'}\n"
                   f"Fotos y archivos: {'sí (' + str(fotos_n) + ')' if con_fotos else 'no'}\n"
                   f"Cifrado con contraseña: {'sí (AES-256, se abre con 7-Zip o WinRAR)' if cifrado else 'no'}\n\n"
                   "QUÉ HAY ACÁ\n"
                   "  coches/<número>/historial.csv   todo lo que pasó con ese coche, del más nuevo al más viejo\n"
                   "  coches/<número>/ficha.txt       los datos del coche\n"
                   "  coches/<número>/<módulo>.csv    el detalle de cada módulo (OT, combustible, neumáticos…)\n"
                   "  coches/<número>/fotos/          fotos y comprobantes del coche (si se incluyeron)\n"
                   "  asignaciones/corporativos/      la asignación de cada día, una planilla por día\n"
                   "  asignaciones/trafico/           la planilla de tráfico de cada día\n"
                   "  corporativos/rendiciones/       lo que rindió cada chofer, una planilla por mes\n"
                   "  base_completa/                  cada tabla entera, para restaurar el sistema\n\n"
                   "Las planillas (.csv) se abren con Excel. Las contraseñas y claves del sistema no se copian.\n\n"
                   f"TABLAS ({len(conteos)}, {sum(conteos.values())} filas)\n" +
                   "\n".join(f"  {t}: {n}" for t, n in conteos.items()) + "\n")
        z.writestr("LEEME.txt", resumen)
    finally:
        conn.close()
        z.close()
    return {"tablas": len(conteos), "filas": sum(conteos.values()),
            "coches": len(por_coche) if desde else len(coches), "fotos": fotos_n, "cifrado": cifrado, "desde": desde or ""}


def _trabajo(con_fotos, clave, quien, desde=None):
    nombre = (f"respaldo_santaniana_{ahora_iso()[:16].replace('T', '_').replace(':', '')}"
              f"{'_desde_' + desde if desde else '_completo'}.zip")
    ruta = os.path.join(tempfile.gettempdir(), nombre)
    t0 = time.time()
    try:
        r = generar(ruta, con_fotos, clave, desde)
        _estado.update(estado="listo", pct=100, paso="Listo", ruta=ruta, nombre=nombre,
                       tam=os.path.getsize(ruta), segundos=round(time.time() - t0), **r)
        try:
            from database import registrar_auditoria
            registrar_auditoria(usuario=quien or "?", rol="admin", accion="Generó un respaldo completo", categoria="Sistema", detalle=(
                    f"{'Solo lo nuevo desde ' + desde + ': ' if desde else 'Todo: '}{r['tablas']} tablas, {r['filas']} filas, {r['coches']} coches, "
                    f"{'con ' + str(r['fotos']) + ' fotos' if con_fotos else 'sin fotos'}"
                    f"{', cifrado' if r['cifrado'] else ''} · {os.path.getsize(ruta) // 1024} KB"))
        except Exception:
            pass
    except Exception as e:
        import traceback
        traceback.print_exc()
        _estado.update(estado="error", error=str(e)[:300])
        try:
            os.remove(ruta)
        except OSError:
            pass


# ─── Rutas (solo admin) ──────────────────────────────────────────────────────
def _es_admin():
    return session.get("rol") == "admin"


@bp_respaldo.route("/api/respaldo/generar", methods=["POST"])
def api_generar():
    if not _es_admin():
        return jsonify({"error": "Solo el administrador"}), 403
    d = request.get_json(silent=True) or {}
    with _lock:
        if _estado.get("estado") == "armando":
            return jsonify({"error": "Ya se está armando un respaldo"}), 409
        viejo = _estado.get("ruta")
        if viejo and os.path.exists(viejo):
            try:
                os.remove(viejo)
            except OSError:
                pass
        _estado.clear()
        _estado.update(estado="armando", pct=0, paso="Empezando", quien=session.get("nombre") or session.get("usuario"),
                       inicio=ahora_iso())
    desde = (d.get("desde") or "").strip()[:10] or None
    if desde and not re.match(r"^\d{4}-\d{2}-\d{2}$", desde):
        _estado.update(estado="libre")
        return jsonify({"error": "Fecha inválida"}), 400
    threading.Thread(target=_trabajo, args=(bool(d.get("fotos")), (d.get("clave") or "").strip(),
                                            session.get("nombre"), desde), daemon=True).start()
    return jsonify({"ok": True})


@bp_respaldo.route("/api/respaldo/estado", methods=["GET"])
def api_estado():
    if not _es_admin():
        return jsonify({"error": "Solo el administrador"}), 403
    e = {k: v for k, v in _estado.items() if k != "ruta"}
    try:
        conn = get_connection()
        try:
            e["historial"] = [dict(r) for r in conn.execute(
                """SELECT fecha_hora, usuario, accion, detalle FROM auditoria WHERE accion IN
                   ('Generó un respaldo completo', 'Descargó un respaldo completo') ORDER BY id DESC LIMIT 12""").fetchall()]
        finally:
            conn.close()
    except Exception:
        e["historial"] = []
    return jsonify(e)


@bp_respaldo.route("/api/respaldo/descargar", methods=["GET"])
def api_descargar():
    if not _es_admin():
        return jsonify({"error": "Solo el administrador"}), 403
    ruta = _estado.get("ruta")
    if _estado.get("estado") != "listo" or not ruta or not os.path.exists(ruta):
        return jsonify({"error": "No hay un respaldo listo: generalo de nuevo"}), 404
    try:
        from app import auditar
        auditar("Descargó un respaldo completo", "Sistema", f"{_estado.get('nombre')} · {_estado.get('tam', 0) // 1024} KB")
    except Exception:
        pass
    return send_file(ruta, as_attachment=True, download_name=_estado.get("nombre"), mimetype="application/zip")
