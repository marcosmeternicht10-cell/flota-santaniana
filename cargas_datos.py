"""
cargas_datos.py — Cargas de datos que se aplican una sola vez (La Santaniana)

Cuando llega un documento con datos para pasar al sistema (la póliza del
seguro, por ejemplo), se anota acá y el sistema lo aplica al arrancar, UNA
sola vez. Cada carga tiene una clave; la tabla `cargas_datos` guarda cuáles ya
se aplicaron y qué hizo cada una, así no se repite aunque el sistema reinicie
ni se pisa si dos procesos arrancan a la vez.

Cargas:

  poliza_rc_2026   Póliza de responsabilidad civil N° 1.0501.262140.0
                   (El Comercio Paraguayo), vigencia 05/11/2026 al 05/11/2027.
                   51 certificados, uno por coche. A cada coche le renueva su
                   seguro de responsabilidad civil en Documentos: el anterior
                   pasa al historial y queda el nuevo como vigente.

Enganche en app.py:
    from cargas_datos import init_cargas_datos
    init_cargas_datos()
"""

import json
import re

from db_compat import get_connection
from hora_local import ahora_iso

# ─── Póliza de responsabilidad civil 2026-2027 ──────────────────────────────
POLIZA_RC_2026 = {
    "clave": "poliza_rc_2026",
    "poliza": "1.0501.262140.0",
    "aseguradora": "El Comercio Paraguayo",
    "desde": "2026-11-05",
    "hasta": "2027-11-05",
    "nombre": "Responsabilidad Civil (RC)",
    "cobertura": ("Responsabilidad civil (cobertura básica 3): hasta Gs. 80.000.000 por una persona, "
                  "Gs. 160.000.000 por dos o más y Gs. 70.000.000 por daños a cosas de terceros. Sin franquicia."),
    # (certificado, coche, chapa, chasis), tal como figuran en la póliza
    "certificados": [
        (1, "21160", "BEZ 381", "9BSK6X200B3663756"), (2, "21170", "BEZ 429", "9BSK6X200B3663765"),
        (3, "21180", "BEZ 394", "9BSK6X200B3663768"), (4, "21200", "BHD 665", "9BSK6X200C3686985"),
        (5, "21260", "BGZ 759", "9BSK6X200C3688141"), (6, "21280", "KAJ 704", "9BSK6X200C3686988"),
        (7, "21300", "BHY 132", "9BSK6X200C3804640"), (8, "21330", "KAN 774", "9BSK6X200D3806407"),
        (9, "21350", "KAN 750", "9BSK6X200D3806391"), (10, "21600", "BVN 270", "9BM634061GB016368"),
        (11, "21610", "BVL 131", "9BM634061GB016404"), (12, "21640", "BVN 811", "9BM634061GB016338"),
        (13, "21650", "BVL 895", "9BM634061GB016475"), (14, "21700", "BZL 158", "9BSK6X200H3891405"),
        (15, "21800", "BZJ 936", "9BVT2T420HE386688"), (16, "21810", "BZJ 935", "9BVT2T422HE386689"),
        (17, "21820", "BZJ 949", "9BVT2T429HE386690"), (18, "21830", "HBC 062", "9BSK8X200G3883685"),
        (19, "21840", "HBC 060", "9BSK8X200G3882999"), (20, "21850", "HBC 058", "9BSK8X200H3896589"),
        (21, "21220", "KAJ 707", "9BSK6X200C3687007"), (22, "22330", "AAEY 641", "9BSK8X200M3973675"),
        (23, "22310", "AAEY 580", "9BSK8X200M3974438"), (24, "24000", "AAOI 991", "9BSK8X200R4044580"),
        (25, "24100", "AAOI 981", "9BSK8X200R4044114"), (26, "24200", "AAOI 999", "9BSK8X200R4044107"),
        (27, "21680", "BYH 570", "9BVT2T425FE384979"), (28, "2613", "BBF 168", "9BSK4X2B083607724"),
        (29, "21027", "BFA 266", "9BSK4X200B3662828"), (30, "21030", "GAD 110", "9BSK4X200A3672539"),
        (31, "21034", "BKP 690", "9BSK4X200D3821820"), (32, "21038", "BKO 660", "9BSK4X200D3821833"),
        (33, "21660", "BVL 138", "9BM634061GB015920"), (34, "21760", "BYR 992", "9BSK4X200H3889959"),
        (35, "21860", "HDE 728", "9BSK4X200H3890273"), (36, "21865", "HFB 251", "9BSK4X200G3876139"),
        (37, "21870", "HFB 255", "9BSK4X200G3876144"), (38, "21875", "HFB 254", "9BSK4X200G3884288"),
        (39, "21880", "HFB 249", "9BSK4X200G3884290"), (40, "26000", "AAXU 515", "9BSK8X200T4104877"),
        (41, "26100", "AAXU 509", "9BSK8X200T4103148"), (42, "26200", "AAXU 512", "9BSK8X200T4103157"),
        (43, "26300", "AAXU 520", "9BSK8X200T4100072"), (44, "26400", "AAXU 506", "9BSK8X200T4100051"),
        (45, "21016", "BDG 576", "9BSK4X200A3648088"), (46, "26500", "ABAD 455", "9BSK8X200T4110283"),
        (47, "26600", "ABAD 457", "9BSK8X200T4108843"), (48, "26700", "ABAD 459", "9BSK8X200T4106731"),
        (49, "26800", "ABAD 458", "9BSK8X200T4106695"), (50, "26900", "ABAD 340", "9BSK8X200T4107093"),
        (51, "21250", "KAJ 711", "9BSK6X200C3686990"),
    ],
}

# Un documento de seguro es el de responsabilidad civil si su nombre lo dice
_ES_RC = re.compile(r"responsab|civil|\brc\b|r\.\s*c\.", re.I)


def _limpio(s):
    return re.sub(r"[^A-Z0-9]", "", str(s or "").upper())


def _buscar_coche(vehiculos, coche, chapa, chasis):
    """El coche del sistema que corresponde al certificado. Se busca por número
    de coche, chapa y chasis, y gana el que coincide en más datos: así un error
    de tipeo en uno de los tres no deja al coche afuera ni lo confunde con otro."""
    votos = {}
    for campo, valor in (("n_interno", coche), ("patente", chapa), ("chasis", chasis)):
        v = _limpio(valor)
        if not v:
            continue
        for x in vehiculos:
            if _limpio(x[campo]) == v:
                votos[x["id"]] = votos.get(x["id"], 0) + 1
    if not votos:
        return None, 0
    vid = max(votos, key=votos.get)
    if sum(1 for n in votos.values() if n == votos[vid]) > 1:
        return None, 0                       # empate entre dos coches: no se adivina
    return vid, votos[vid]


def _aplicar_poliza_rc(conn, p):
    """Devuelve el resumen de lo que hizo."""
    vehiculos = [dict(r) for r in conn.execute("SELECT id, n_interno, patente, chasis FROM vehiculos").fetchall()]
    res = {"renovados": 0, "nuevos": 0, "ya_estaban": 0, "sin_coche": [], "datos_distintos": []}
    for cert, coche, chapa, chasis in p["certificados"]:
        vid, coincidencias = _buscar_coche(vehiculos, coche, chapa, chasis)
        if not vid:
            res["sin_coche"].append(f"certificado {cert}: coche {coche} ({chapa})")
            continue
        if coincidencias < 3:
            v = next(x for x in vehiculos if x["id"] == vid)
            res["datos_distintos"].append(
                f"coche {coche}: póliza {chapa} / {chasis} · sistema {v['patente']} / {v['chasis']}")
        obs = f"Póliza N° {p['poliza']}, certificado N° {cert}. {p['cobertura']}"
        vigentes = [dict(r) for r in conn.execute(
            """SELECT id, nombre, fecha_vencimiento, observaciones FROM documentos
               WHERE vehiculo_id=? AND tipo='Seguro' AND reemplazado_por IS NULL""", (vid,)).fetchall()]
        if any(p["poliza"] in (d["observaciones"] or "") for d in vigentes):
            res["ya_estaban"] += 1
            continue
        de_rc = [d for d in vigentes if _ES_RC.search(d["nombre"] or "")]
        # Si alguien ya lo renovó a mano con esta misma vigencia, se completa ese
        ya = next((d for d in de_rc if (d["fecha_vencimiento"] or "")[:10] == p["hasta"]), None)
        if ya:
            conn.execute("""UPDATE documentos SET proveedor=?, fecha_emision=COALESCE(NULLIF(fecha_emision, ''), ?),
                                   observaciones=? WHERE id=?""",
                         (p["aseguradora"], p["desde"],
                          (obs + (" " + ya["observaciones"] if ya["observaciones"] else "")).strip(), ya["id"]))
            res["ya_estaban"] += 1
            continue
        cur = conn.execute("""
            INSERT INTO documentos (vehiculo_id, tipo, nombre, fecha_emision, fecha_vencimiento,
                                    proveedor, costo, observaciones)
            VALUES (?,?,?,?,?,?,?,?)""",
            (vid, "Seguro", p["nombre"], p["desde"], p["hasta"], p["aseguradora"], 0, obs))
        nuevo = cur.lastrowid
        for d in de_rc:                      # el anterior pasa al historial, como al renovar
            conn.execute("UPDATE documentos SET reemplazado_por=?, fecha_renovacion=? WHERE id=?",
                         (nuevo, p["hasta"], d["id"]))
        res["renovados" if de_rc else "nuevos"] += 1
    return res


def _choferes_corp_nov2026(conn):
    """Les crea la cuenta a los choferes de corporativos que se sumaron en
    noviembre 2026 (usuario = primer nombre; contraseña inicial = el usuario)."""
    from corporativos import seed_choferes_corp
    return seed_choferes_corp(["MARTINEZ, CANDIDO", "VELAZQUEZ, ALEJANDRO", "DAVALOS, RICARDO", "MERCADO, MARCOS"])


def _unir_choferes_corp_nov2026(conn, nombres=("MARTINEZ, CANDIDO", "VELAZQUEZ, ALEJANDRO", "DAVALOS, RICARDO", "MERCADO, MARCOS")):
    """Si alguno de los choferes nuevos de corporativos ya entraba a la app con
    un usuario de línea, ese usuario pasa a corporativo (sigue entrando igual)
    y se borra la cuenta corporativa nueva que nunca usó. Solo si la nueva no
    se usó nunca: si no, queda para unir a mano desde Usuarios."""
    from choferes_app import duplicados, unir
    from nombres import clave_persona
    nuevos = {clave_persona(n) for n in nombres}
    hechos = []
    for p in duplicados(conn):
        corp = p["queda"] if p["queda"]["rol"] == "chofer_corp" else p["sale"]
        otro = p["sale"] if corp is p["queda"] else p["queda"]
        if clave_persona(corp["nombre"]) not in nuevos or corp["ultimo_acceso"] or corp["confirmado"]:
            continue
        if not (otro["ultimo_acceso"] or otro["confirmado"]):
            continue
        r, err = unir(corp["id"], otro["id"], "sistema")
        if r:
            hechos.append(f"{r['queda']['nombre']} sigue con el usuario {r['queda']['usuario']}")
    return {"hechos": hechos}


def _habilitar_chofer_corp(conn, nombre):
    """Habilita a un chofer en corporativos. Si ya tenía cuenta de corporativos
    (escrita de cualquier forma) y estaba desactivada, la reactiva; si no tenía,
    se la crea (usuario = primer nombre; contraseña inicial = el usuario)."""
    from corporativos import seed_choferes_corp
    from nombres import clave_persona
    clave = clave_persona(nombre)
    propias = [dict(f) for f in conn.execute(
        "SELECT id, usuario, nombre, activo FROM usuarios WHERE rol='chofer_corp'").fetchall()
        if clave_persona(f["nombre"]) == clave]
    if propias:
        reactivados = []
        for f in propias:
            if not f["activo"]:
                conn.execute("UPDATE usuarios SET activo=1 WHERE id=?", (f["id"],))
                reactivados.append(f["usuario"])
        return {"usuarios": {f["usuario"]: f["nombre"] for f in propias}, "reactivados": reactivados}
    res = seed_choferes_corp([nombre])
    res["reactivados"] = []
    return res


def _cuenta_unica_corp(conn, nombre):
    """Deja al chofer con una sola cuenta que tenga línea y corporativos.
    Si además de la cuenta corporativa nueva tenía su usuario de la app (de
    línea o de reportes), ese usuario de siempre pasa a corporativo —conserva
    su usuario, su contraseña y sus avisos— y la cuenta corporativa nueva, que
    nunca se usó, se borra. Si la corporativa ya se usó, no se toca nada."""
    from nombres import clave_persona
    from choferes_app import _tiene_rendiciones
    clave = clave_persona(nombre)
    filas = [dict(r) for r in conn.execute(
        """SELECT id, usuario, nombre, rol, COALESCE(alias_planilla,'') AS alias, ultimo_acceso,
                  COALESCE(app_confirmado_el,'') AS conf
           FROM usuarios WHERE rol IN ('tripulante','chofer','chofer_corp')""").fetchall()]
    suyas = [u for u in filas if clave_persona(u["nombre"]) == clave
             or any(clave_persona(a) == clave for a in u["alias"].split(";") if a.strip())]
    corp = [u for u in suyas if u["rol"] == "chofer_corp"]
    otras = [u for u in suyas if u["rol"] != "chofer_corp"]
    if not otras:
        return {"hecho": "ya tenía una sola cuenta"}
    if any(c["ultimo_acceso"] or c["conf"] or _tiene_rendiciones(conn, c["usuario"]) for c in corp):
        return {"hecho": "no se tocó: la cuenta de corporativos ya está en uso"}
    queda = sorted(otras, key=lambda u: (bool(u["conf"]), u["ultimo_acceso"] or "", -u["id"]), reverse=True)[0]
    alias = [a.strip() for a in queda["alias"].split(";") if a.strip()]
    viejo = (queda["nombre"] or "").strip().upper()
    if viejo and viejo != nombre and viejo not in alias:
        alias.append(viejo)                      # «también figura como»: el nombre que tenía
    conn.execute("UPDATE usuarios SET rol='chofer_corp', activo=1, nombre=?, alias_planilla=? WHERE id=?",
                 (nombre, "; ".join(alias)[:500], queda["id"]))
    from db_compat import columnas_de_tabla
    hay = {t: bool(columnas_de_tabla(conn, t)) for t in ("corp_asig", "corp_asig_acuses", "push_subs")}
    for c in corp:
        for tabla in ("corp_asig", "corp_asig_acuses"):
            if hay[tabla]:
                conn.execute(f"UPDATE {tabla} SET chofer_usuario=? WHERE LOWER(chofer_usuario)=?",
                             (queda["usuario"], c["usuario"].lower()))
        if hay["push_subs"]:
            conn.execute("UPDATE push_subs SET usuario_id=? WHERE usuario_id=?", (queda["id"], c["id"]))
        conn.execute("DELETE FROM usuarios WHERE id=?", (c["id"],))
    return {"hecho": f"{nombre} sigue con su usuario {queda['usuario']}, ahora con corporativos"
                     + (f"; se borró la cuenta nueva {', '.join(c['usuario'] for c in corp)}" if corp else "")}


def _detalle_habilitacion(r):
    partes = [f"{n} (usuario {u})" for u, n in r["usuarios"].items()]
    if r.get("reactivados"):
        partes.append("cuenta reactivada")
    return ", ".join(partes) or "sin cambios"


# (clave, qué hace, qué se anota en la auditoría, el detalle según el resultado)
CARGAS = [
    (POLIZA_RC_2026["clave"], lambda conn: _aplicar_poliza_rc(conn, POLIZA_RC_2026),
     "Cargó la póliza de responsabilidad civil 2026-2027", "documentos",
     lambda r: f"{r['renovados']} seguros renovados, {r['nuevos']} nuevos, {r['ya_estaban']} ya estaban"
               + (f", {len(r['sin_coche'])} sin coche en el sistema" if r["sin_coche"] else "")),
    ("choferes_corp_nov2026", _choferes_corp_nov2026,
     "Dio de alta a los choferes de corporativos de noviembre 2026", "Corporativos",
     lambda r: ", ".join(f"{n} (usuario {u})" for u, n in r["usuarios"].items()) or "ya tenían cuenta"),
    ("unir_choferes_corp_nov2026", _unir_choferes_corp_nov2026,
     "Pasó a corporativos el usuario de la app de los choferes nuevos", "Corporativos",
     lambda r: "; ".join(r["hechos"]) or "no hizo falta"),
    ("chofer_corp_jara_augusto", lambda conn: __import__("corporativos").seed_choferes_corp(["JARA, AUGUSTO"]),
     "Dio de alta a Augusto Jara en corporativos", "Corporativos",
     lambda r: ", ".join(f"{n} (usuario {u})" for u, n in r["usuarios"].items()) or "ya tenía cuenta"),
    ("unir_chofer_corp_jara_augusto", lambda conn: _unir_choferes_corp_nov2026(conn, ("JARA, AUGUSTO",)),
     "Pasó a corporativos el usuario de la app de Augusto Jara", "Corporativos",
     lambda r: "; ".join(r["hechos"]) or "no hizo falta"),
    ("chofer_corp_almiron_arturo", lambda conn: _habilitar_chofer_corp(conn, "ALMIRON, ARTURO"),
     "Habilitó a Arturo Almirón como chofer de corporativos", "Corporativos", _detalle_habilitacion),
    ("unir_chofer_corp_almiron_arturo", lambda conn: _unir_choferes_corp_nov2026(conn, ("ALMIRON, ARTURO",)),
     "Pasó a corporativos el usuario de la app de Arturo Almirón", "Corporativos",
     lambda r: "; ".join(r["hechos"]) or "no hizo falta"),
    ("cuenta_unica_almiron_arturo", lambda conn: _cuenta_unica_corp(conn, "ALMIRON, ARTURO"),
     "Dejó a Arturo Almirón con una sola cuenta, con línea y corporativos", "Corporativos",
     lambda r: r["hecho"]),
]


def init_cargas_datos():
    conn = get_connection()
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS cargas_datos (
                            clave        TEXT PRIMARY KEY,
                            aplicada_el  TEXT NOT NULL,
                            resumen      TEXT DEFAULT '')""")
        conn.commit()
    except Exception as e:
        print(f"[cargas_datos] no se pudo preparar la tabla: {e}")
        try: conn.rollback()
        except Exception: pass
        conn.close()
        return
    for clave, aplicar, accion, categoria, detalle in CARGAS:
        try:
            # Se anota primero: si otro proceso ya la tomó, esta no hace nada.
            # Todo va en una sola transacción: si algo falla, no queda a medias
            # y se vuelve a intentar en el próximo arranque.
            cur = conn.execute("""INSERT INTO cargas_datos (clave, aplicada_el, resumen) VALUES (?,?,'')
                                  ON CONFLICT (clave) DO NOTHING RETURNING 1 AS id""", (clave, ahora_iso()))
            if not cur.lastrowid:
                conn.rollback()
                continue
            res = aplicar(conn)
            conn.execute("UPDATE cargas_datos SET resumen=? WHERE clave=?", (json.dumps(res, ensure_ascii=False), clave))
            conn.execute("""INSERT INTO auditoria (fecha_hora, usuario, rol, accion, categoria, detalle, referencia)
                            VALUES (?,?,?,?,?,?,?)""",
                         (ahora_iso(), "sistema", "sistema", accion, categoria, detalle(res), f"carga:{clave}"))
            conn.commit()
            print(f"[cargas_datos] {clave}: {res}")
        except Exception as e:
            print(f"[cargas_datos] {clave} no se aplicó: {e}")
            try: conn.rollback()
            except Exception: pass
    conn.close()


def resumen_carga(clave):
    conn = get_connection()
    try:
        r = conn.execute("SELECT aplicada_el, resumen FROM cargas_datos WHERE clave=?", (clave,)).fetchone()
    finally:
        conn.close()
    if not r:
        return None
    try:
        return {"aplicada_el": r["aplicada_el"], **json.loads(r["resumen"] or "{}")}
    except Exception:
        return {"aplicada_el": r["aplicada_el"]}
