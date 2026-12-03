from hora_local import ahora, ahora_iso, hoy
"""
database.py — Gestión de la base de datos (SQLite local / PostgreSQL nube)
Sistema de Gestión de Flota - La Santaniana

Usa db_compat para funcionar con ambos motores automáticamente.
"""

import os
from db_compat import (get_connection, USE_POSTGRES, motor_actual,
                       IntegrityError, OperationalError, columnas_de_tabla)

# Tipo de columna autoincremental según motor
PK = "SERIAL PRIMARY KEY" if USE_POSTGRES else "INTEGER PRIMARY KEY AUTOINCREMENT"


def inicializar_db():
    conn = get_connection()
    c = conn.cursor()

    c.execute("""
        CREATE TABLE IF NOT EXISTS vehiculos (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            patente        TEXT NOT NULL UNIQUE,
            marca          TEXT DEFAULT '',
            modelo         TEXT DEFAULT '',
            año            INTEGER,
            chasis         TEXT DEFAULT '',
            n_interno      TEXT DEFAULT '',
            asientos       INTEGER DEFAULT 0,
            ejes           INTEGER DEFAULT 0,
            tipo           TEXT DEFAULT '',
            activo         INTEGER DEFAULT 1,
            fecha_registro TEXT DEFAULT (date('now'))
        )
    """)

    # Migración: si la tabla existía antes (sin estas columnas), agregarlas
    columnas_existentes = columnas_de_tabla(conn, "vehiculos")
    for col, ddl in [
        ("chasis",    "TEXT DEFAULT ''"),
        ("n_interno", "TEXT DEFAULT ''"),
        ("asientos",  "INTEGER DEFAULT 0"),
        ("ejes",      "INTEGER DEFAULT 0"),
        ("tipo",      "TEXT DEFAULT ''"),
        ("meta_km_mensual", "INTEGER DEFAULT 0"),
        ("km_manual", "REAL DEFAULT 0"),   # corrección manual del odómetro (si > 0, tiene prioridad como piso)
        ("horario_salida", "TEXT DEFAULT ''"),   # hora fija de salida del coche (ej: '06:00')
        ("consumo_km_litro", "REAL DEFAULT 0"),  # rendimiento de combustible (km por litro) para turismo
        # Consumo esperado propio de ESTE coche, en litros cada 100 km. Si es
        # mayor a cero manda sobre el de su modelo: un coche puede andar
        # distinto que sus hermanos por la ruta que hace, los años o el estado.
        # Va aparte del de Turismo para no mover los presupuestos sin querer.
        ("consumo_referencia_propia", "REAL DEFAULT 0"),
        # Kilometraje verificado en una OT: el taller mira el tablero al abrir
        # la orden y lo confirma o corrige. Desde ahí esa lectura manda (ver
        # km_actual_vehiculo). km_manual guarda la lectura; estos, dónde y quién.
        ("km_verif_ot",    "INTEGER DEFAULT 0"),
        ("km_verif_fecha", "TEXT DEFAULT ''"),
        ("km_verif_por",   "TEXT DEFAULT ''"),
    ]:
        if col not in columnas_existentes:
            try:
                c.execute(f"ALTER TABLE vehiculos ADD COLUMN {col} {ddl}")
            except OperationalError:
                pass

    # Un servicio = UN viaje/recorrido de un coche en una fecha concreta
    c.execute("""
        CREATE TABLE IF NOT EXISTS servicios (
            id                 INTEGER PRIMARY KEY AUTOINCREMENT,
            vehiculo_id        INTEGER NOT NULL,
            fecha              TEXT NOT NULL,          -- YYYY-MM-DD
            km                 REAL DEFAULT 0.0,
            horas              REAL DEFAULT 0.0,
            ingreso            REAL DEFAULT 0.0,       -- ₲ cobrado en ese servicio
            descripcion        TEXT DEFAULT '',
            FOREIGN KEY (vehiculo_id) REFERENCES vehiculos(id)
        )
    """)

    # Costos: también por coche y mes (año-mes como texto "2024-06")
    c.execute("""
        CREATE TABLE IF NOT EXISTS costos (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            vehiculo_id INTEGER NOT NULL,
            mes         TEXT NOT NULL,   -- "2024-06"
            tipo        TEXT NOT NULL,   -- 'variable' | 'fijo_directo' | 'fijo_indirecto'
            concepto    TEXT NOT NULL,
            monto       REAL NOT NULL DEFAULT 0.0,
            FOREIGN KEY (vehiculo_id) REFERENCES vehiculos(id)
        )
    """)

    # ─── MANTENIMIENTO ──────────────────────────────────────────────────────

    # Planes de mantenimiento (biblioteca reutilizable: K380, K420, etc.)
    c.execute("""
        CREATE TABLE IF NOT EXISTS planes_mantenimiento (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            nombre      TEXT NOT NULL UNIQUE,    -- ej: 'Scania K380 / DC12 380'
            descripcion TEXT DEFAULT ''
        )
    """)

    # Tareas de cada plan
    c.execute("""
        CREATE TABLE IF NOT EXISTS tareas_plan (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            plan_id         INTEGER NOT NULL,
            tarea           TEXT NOT NULL,          -- ej: 'Aceite de motor'
            intervalo_km    INTEGER NOT NULL,       -- ej: 15000
            categoria       TEXT DEFAULT '',        -- ej: 'Lubricación'
            FOREIGN KEY (plan_id) REFERENCES planes_mantenimiento(id) ON DELETE CASCADE
        )
    """)

    # Asignación de plan a vehículo + odómetro inicial
    c.execute("""
        CREATE TABLE IF NOT EXISTS vehiculo_plan (
            vehiculo_id     INTEGER PRIMARY KEY,
            plan_id         INTEGER NOT NULL,
            km_inicial      REAL DEFAULT 0,         -- km del odómetro cuando se cargó
            FOREIGN KEY (vehiculo_id) REFERENCES vehiculos(id),
            FOREIGN KEY (plan_id) REFERENCES planes_mantenimiento(id)
        )
    """)

    # Mantenimientos realizados en el taller (registro histórico)
    c.execute("""
        CREATE TABLE IF NOT EXISTS mantenimientos_realizados (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            vehiculo_id     INTEGER NOT NULL,
            tarea_plan_id   INTEGER NOT NULL,
            fecha           TEXT NOT NULL,
            km              REAL NOT NULL,          -- km del coche en el momento del servicio
            costo           REAL DEFAULT 0,
            observaciones   TEXT DEFAULT '',
            FOREIGN KEY (vehiculo_id) REFERENCES vehiculos(id),
            FOREIGN KEY (tarea_plan_id) REFERENCES tareas_plan(id)
        )
    """)

    # Mantenimientos correctivos (averías / reparaciones no planificadas)
    c.execute("""
        CREATE TABLE IF NOT EXISTS correctivos (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            vehiculo_id     INTEGER NOT NULL,
            fecha           TEXT NOT NULL,
            km              REAL DEFAULT 0,
            tipo_falla      TEXT NOT NULL,
            descripcion     TEXT NOT NULL,
            reparacion      TEXT DEFAULT '',
            costo           REAL DEFAULT 0,
            taller          TEXT DEFAULT '',
            estado          TEXT DEFAULT 'pendiente',
            observaciones   TEXT DEFAULT '',
            FOREIGN KEY (vehiculo_id) REFERENCES vehiculos(id)
        )
    """)
    # Migración correctivos
    cols_corr = columnas_de_tabla(conn, "correctivos")
    if "observaciones" not in cols_corr:
        try:
            c.execute("ALTER TABLE correctivos ADD COLUMN observaciones TEXT DEFAULT ''")
        except OperationalError:
            pass

    # Documentos del vehículo con vencimiento (VTV, seguro, habilitación)
    c.execute("""
        CREATE TABLE IF NOT EXISTS documentos (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            vehiculo_id     INTEGER NOT NULL,
            tipo            TEXT NOT NULL,          -- 'VTV', 'Seguro', 'Habilitación', 'Cédula', 'Otro'
            nombre          TEXT DEFAULT '',
            fecha_emision   TEXT,
            fecha_vencimiento TEXT NOT NULL,
            proveedor       TEXT DEFAULT '',
            costo           REAL DEFAULT 0,
            observaciones   TEXT DEFAULT '',
            FOREIGN KEY (vehiculo_id) REFERENCES vehiculos(id)
        )
    """)

    # ─── NEUMÁTICOS ─────────────────────────────────────────────────────────

    # Configuración de neumáticos por modelo de chasis
    # (asociada al plan de mantenimiento - misma lógica que motor)
    c.execute("""
        CREATE TABLE IF NOT EXISTS config_neumaticos (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            plan_id         INTEGER NOT NULL,        -- vinculado al plan del motor
            configuracion   TEXT NOT NULL,           -- '4x2', '6x2', '8x2'
            cant_posiciones INTEGER NOT NULL,        -- total de ruedas
            medida          TEXT DEFAULT '',         -- '295/80 R22.5'
            presion_dir     REAL DEFAULT 0,          -- presión dirección (psi)
            presion_trac    REAL DEFAULT 0,          -- presión tracción (psi)
            vida_util_km    INTEGER DEFAULT 100000,  -- km estimados
            FOREIGN KEY (plan_id) REFERENCES planes_mantenimiento(id) ON DELETE CASCADE
        )
    """)

    # Configuración de neumáticos POR VEHÍCULO (tiene prioridad sobre la del plan).
    # Permite que cada unidad tenga su mapeo real, aunque compartan motor/plan.
    c.execute(f"""
        CREATE TABLE IF NOT EXISTS config_neumaticos_vehiculo (
            id              {PK},
            vehiculo_id     INTEGER NOT NULL UNIQUE,
            configuracion   TEXT NOT NULL,
            verificado      INTEGER DEFAULT 0,       -- 0 = asignada automática (avisar), 1 = confirmada
            FOREIGN KEY (vehiculo_id) REFERENCES vehiculos(id) ON DELETE CASCADE
        )
    """)

    # Períodos en que un vehículo estuvo fuera de servicio (para el OEE)
    c.execute(f"""
        CREATE TABLE IF NOT EXISTS fuera_servicio (
            id            {PK},
            vehiculo_id   INTEGER NOT NULL,
            fecha_desde   TEXT NOT NULL,
            fecha_hasta   TEXT,                  -- NULL = sigue fuera de servicio
            motivo        TEXT DEFAULT '',
            FOREIGN KEY (vehiculo_id) REFERENCES vehiculos(id) ON DELETE CASCADE
        )
    """)

    # Configuración global para presupuestos de turismo (una sola fila, id=1)
    c.execute(f"""
        CREATE TABLE IF NOT EXISTS config_turismo (
            id                  INTEGER PRIMARY KEY,
            precio_gasoil       REAL DEFAULT 0,     -- precio por litro de gasoil
            jornal_chofer       REAL DEFAULT 0,     -- sueldo del chofer por día
            viatico_dia         REAL DEFAULT 0,     -- viático por día
            comida_dia          REAL DEFAULT 0,     -- comida del chofer por día
            hospedaje_noche     REAL DEFAULT 0,     -- hospedaje del chofer por noche
            cpk_cubiertas       REAL DEFAULT 0,     -- costo por km de cubiertas
            costo_mant_km       REAL DEFAULT 0,     -- costo de mantenimiento por km
            margen_sugerido     REAL DEFAULT 30,    -- porcentaje de ganancia sugerido
            iva_porcentaje      REAL DEFAULT 10,    -- porcentaje de IVA
            consumo_defecto     REAL DEFAULT 2.5    -- km/litro por defecto si el bus no lo tiene
        )
    """)
    # Asegurar que exista la fila de config (id=1)
    existe_cfg = c.execute("SELECT id FROM config_turismo WHERE id=1").fetchone()
    if not existe_cfg:
        c.execute("INSERT INTO config_turismo (id) VALUES (1)")

    # Presupuestos de turismo guardados
    c.execute(f"""
        CREATE TABLE IF NOT EXISTS presupuestos_turismo (
            id              {PK},
            fecha_creacion  TEXT NOT NULL,
            destino         TEXT NOT NULL,
            descripcion     TEXT DEFAULT '',
            cliente         TEXT DEFAULT '',
            vehiculo_id     INTEGER,
            patente         TEXT DEFAULT '',
            km_total        REAL DEFAULT 0,
            dias            INTEGER DEFAULT 1,
            noches          INTEGER DEFAULT 0,
            pasajeros       INTEGER DEFAULT 0,
            datos_json      TEXT DEFAULT '',
            precio_final    REAL DEFAULT 0,
            FOREIGN KEY (vehiculo_id) REFERENCES vehiculos(id) ON DELETE SET NULL
        )
    """)

    # Historial de auditoria: registra todas las acciones importantes del sistema.
    # Solo lo ve el admin. Guarda quien, que hizo, cuando y el detalle.
    c.execute(f"""
        CREATE TABLE IF NOT EXISTS auditoria (
            id          {PK},
            fecha_hora  TEXT NOT NULL,
            usuario     TEXT DEFAULT '',
            rol         TEXT DEFAULT '',
            accion      TEXT DEFAULT '',
            categoria   TEXT DEFAULT '',
            detalle     TEXT DEFAULT '',
            referencia  TEXT DEFAULT ''
        )
    """)
    # Migración: si la tabla auditoría ya existía sin la columna 'referencia', agregarla
    cols_aud = columnas_de_tabla(conn, "auditoria")
    if "referencia" not in cols_aud:
        try:
            c.execute("ALTER TABLE auditoria ADD COLUMN referencia TEXT DEFAULT ''")
        except OperationalError:
            pass

    # Cargas de combustible: cada vez que se carga gasoil a un vehículo.
    # Sirve para calcular el rendimiento real (km/litro) entre cargas.
    c.execute(f"""
        CREATE TABLE IF NOT EXISTS combustible (
            id            {PK},
            vehiculo_id   INTEGER NOT NULL,
            fecha         TEXT NOT NULL,
            odometro      REAL DEFAULT 0,         -- km del tablero al momento de cargar
            litros        REAL DEFAULT 0,
            precio_litro  REAL DEFAULT 0,         -- precio por litro
            costo_total   REAL DEFAULT 0,         -- litros x precio (o cargado directo)
            estacion      TEXT DEFAULT '',        -- surtidor / estación
            chofer        TEXT DEFAULT '',
            tanque_lleno  INTEGER DEFAULT 1,      -- 1 = llenó el tanque (para cálculo exacto)
            observaciones TEXT DEFAULT '',
            registrado_por TEXT DEFAULT '',
            origen        TEXT DEFAULT 'taller',   -- 'taller' | 'corporativo'
            cliente       TEXT DEFAULT '',         -- para qué empresa cargó (si es corp)
            FOREIGN KEY (vehiculo_id) REFERENCES vehiculos(id) ON DELETE CASCADE
        )
    """)

    # Catálogo de neumáticos (stock de la empresa)
    # Cada cubierta es una entidad ÚNICA con número de serie
    c.execute("""
        CREATE TABLE IF NOT EXISTS neumaticos (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            codigo          TEXT NOT NULL UNIQUE,    -- código interno: NEU-001, NEU-002
            marca           TEXT DEFAULT '',         -- Michelin, Bridgestone, etc.
            modelo          TEXT DEFAULT '',         -- ej: X Multi D
            medida          TEXT DEFAULT '',         -- ej: 295/80 R22.5
            dot             TEXT DEFAULT '',         -- número DOT del neumático
            fecha_compra    TEXT,
            costo_compra    REAL DEFAULT 0,
            estado          TEXT DEFAULT 'disponible', -- 'disponible', 'instalado', 'reencauche', 'baja'
            km_acumulados   REAL DEFAULT 0,          -- km totales del neumático
            km_actuales_pos REAL DEFAULT 0,          -- km en la posición actual
            reencauches     INTEGER DEFAULT 0,       -- veces que fue reencauchado
            profundidad_mm  REAL DEFAULT 0,          -- profundidad banda rodadura (mm)
            observaciones   TEXT DEFAULT ''
        )
    """)

    # Instalación: qué neumático está en qué posición de qué vehículo
    c.execute("""
        CREATE TABLE IF NOT EXISTS instalaciones_neumaticos (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            neumatico_id    INTEGER NOT NULL,
            vehiculo_id     INTEGER NOT NULL,
            posicion        TEXT NOT NULL,           -- 'DI', 'DD', 'TI-Ext', 'TI-Int', 'TD-Ext', 'TD-Int', 'AI', 'AD'
            fecha_instalacion TEXT NOT NULL,
            km_instalacion  REAL DEFAULT 0,
            fecha_retiro    TEXT,                    -- NULL si está instalado actualmente
            km_retiro       REAL,
            motivo_retiro   TEXT DEFAULT '',         -- 'rotación', 'desgaste', 'pinchazo', 'reencauche', 'baja'
            FOREIGN KEY (neumatico_id) REFERENCES neumaticos(id),
            FOREIGN KEY (vehiculo_id) REFERENCES vehiculos(id)
        )
    """)

    # ─── ÓRDENES DE TRABAJO (OT) ──────────────────────────────────────────
    # Cuando un coche entra al taller, se abre una OT con varios items.
    # Se basa en los reportes que mandan los choferes por WhatsApp.

    c.execute("""
        CREATE TABLE IF NOT EXISTS ordenes_trabajo (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            vehiculo_id     INTEGER NOT NULL,
            fecha_apertura  TEXT NOT NULL,
            fecha_cierre    TEXT,
            km              REAL DEFAULT 0,
            conductor       TEXT DEFAULT '',
            procedencia     TEXT DEFAULT '',           -- ej: "Loreto", "Pedro Juan"
            estado          TEXT DEFAULT 'abierta',    -- 'abierta', 'en_proceso', 'cerrada'
            observaciones   TEXT DEFAULT '',
            FOREIGN KEY (vehiculo_id) REFERENCES vehiculos(id)
        )
    """)

    # Items de cada OT (las líneas individuales del reporte)
    c.execute("""
        CREATE TABLE IF NOT EXISTS ot_items (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            ot_id           INTEGER NOT NULL,
            descripcion     TEXT NOT NULL,
            tipo            TEXT DEFAULT 'control',    -- 'preventivo','correctivo','neumaticos','control','otro'
            estado          TEXT DEFAULT 'pendiente',  -- 'pendiente','en_proceso','completado'
            costo           REAL DEFAULT 0,
            fecha_completado TEXT,
            tecnico         TEXT DEFAULT '',           -- quién hizo el trabajo
            observaciones   TEXT DEFAULT '',
            FOREIGN KEY (ot_id) REFERENCES ordenes_trabajo(id) ON DELETE CASCADE
        )
    """)

    # Fotos adjuntas a una OT (las que sube el chofer).
    # Se guardan comprimidas y se BORRAN cuando la OT se cierra.
    c.execute(f"""
        CREATE TABLE IF NOT EXISTS ot_fotos (
            id        {PK},
            ot_id     INTEGER NOT NULL,
            datos     TEXT NOT NULL,             -- imagen comprimida en base64
            nombre    TEXT DEFAULT '',
            fecha     TEXT DEFAULT '',
            FOREIGN KEY (ot_id) REFERENCES ordenes_trabajo(id) ON DELETE CASCADE
        )
    """)
    # Migración: agregar columna tecnico si no existe
    cols_items = columnas_de_tabla(conn, "ot_items")
    if "tecnico" not in cols_items:
        try:
            c.execute("ALTER TABLE ot_items ADD COLUMN tecnico TEXT DEFAULT ''")
        except OperationalError:
            pass
    # Flujo de Compras: material pedido (lo que escribe el taller) + precio (lo pone compras)
    for col, ddl in [
        ("material_pedido", "TEXT DEFAULT ''"),   # qué se necesita (WD40, repuesto X)
        ("precio_compras",  "REAL DEFAULT 0"),    # precio que carga Compras
        # Estado PRESUPUESTARIO del ítem — independiente del estado del trabajo.
        # '' (sin presupuestar) | 'habilitado' (tesorería cubre) | 'espera' (falta plata)
        ("estado_pago",     "TEXT DEFAULT ''"),
        ("fecha_espera",    "TEXT"),              # desde cuándo espera fondos
        ("fecha_habilitado","TEXT"),              # cuándo tesorería lo liberó
    ]:
        if col not in cols_items:
            try:
                c.execute(f"ALTER TABLE ot_items ADD COLUMN {col} {ddl}")
            except OperationalError:
                pass

    # Flujo de Compras en la OT: estado del circuito + datos del presupuesto/entrega
    cols_ot = columnas_de_tabla(conn, "ordenes_trabajo")
    for col, ddl in [
        # estado_compras: '' (no enviado), 'en_espera', 'presupuestado', 'entregado'
        ("estado_compras",   "TEXT DEFAULT ''"),
        ("fecha_envio_compras", "TEXT"),       # cuándo el taller la mandó a compras
        ("fecha_presupuesto",   "TEXT"),       # cuándo compras cargó el presupuesto
        ("fecha_en_camino",     "TEXT"),       # cuándo compras fue a buscar los repuestos
        ("fecha_entrega",       "TEXT"),       # cuándo compras entregó
        ("nota_compras",        "TEXT DEFAULT ''"),
        ("taller_entrega",      "TEXT DEFAULT ''"),  # dónde se entregó: 'Taller propio' o taller externo
        ("recibido_por",        "TEXT DEFAULT ''"),  # quién recibió el material (transfiere responsabilidad)
        ("proveedor_compras",   "TEXT DEFAULT ''"),  # proveedor elegido para esta compra
    ]:
        if col not in cols_ot:
            try:
                c.execute(f"ALTER TABLE ordenes_trabajo ADD COLUMN {col} {ddl}")
            except OperationalError:
                pass

    # Foto de evidencia de ENTREGA de Compras (obligatoria para cerrar el circuito)
    c.execute(f"""
        CREATE TABLE IF NOT EXISTS compras_evidencia (
            id        {PK},
            ot_id     INTEGER NOT NULL,
            datos     TEXT NOT NULL,             -- foto comprimida en base64
            nombre    TEXT DEFAULT '',
            fecha     TEXT DEFAULT '',
            FOREIGN KEY (ot_id) REFERENCES ordenes_trabajo(id) ON DELETE CASCADE
        )
    """)

    # Cubiertas auxiliares (trucky) que lleva cada coche
    # Esta tabla registra qué cubiertas están a bordo COMO REPUESTO,
    # no instaladas. Cuando se rota una, se mueve al inventario o a una posición.
    c.execute("""
        CREATE TABLE IF NOT EXISTS truckies (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            vehiculo_id     INTEGER NOT NULL,
            neumatico_id    INTEGER NOT NULL,
            fecha_asignacion TEXT NOT NULL,
            km_asignacion   REAL DEFAULT 0,
            fecha_uso       TEXT,                       -- NULL si todavía está a bordo
            km_uso          REAL,
            motivo_uso      TEXT DEFAULT '',            -- ej: 'pinchazo en ruta'
            observaciones   TEXT DEFAULT '',
            FOREIGN KEY (vehiculo_id) REFERENCES vehiculos(id),
            FOREIGN KEY (neumatico_id) REFERENCES neumaticos(id)
        )
    """)

    # ─── USUARIOS (login multiusuario) ─────────────────────────────────────
    c.execute("""
        CREATE TABLE IF NOT EXISTS usuarios (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario         TEXT NOT NULL UNIQUE,
            nombre          TEXT DEFAULT '',
            password_hash   TEXT NOT NULL,
            rol             TEXT DEFAULT 'taller',
            activo          INTEGER DEFAULT 1,
            fecha_creacion  TEXT DEFAULT (date('now')),
            ultimo_acceso   TEXT
        )
    """)
    # Secciones a las que tiene acceso, separadas por coma. Vacío = todas:
    # así los usuarios que ya existían siguen viendo lo mismo de siempre.
    try:
        if "secciones" not in columnas_de_tabla(conn, "usuarios"):
            conn.execute("ALTER TABLE usuarios ADD COLUMN secciones TEXT DEFAULT ''")
    except Exception:
        pass
    # Usuarios de agencia (venden pasajes en Alpha): a qué agencia pertenecen
    try:
        if "agencia_id" not in columnas_de_tabla(conn, "usuarios"):
            conn.execute("ALTER TABLE usuarios ADD COLUMN agencia_id INTEGER")
    except Exception:
        pass
    # Quién puede eliminar órdenes de trabajo además de administración. La
    # primera vez que aparece la columna se le habilita a Celeste, que fue
    # quien lo pidió; después se maneja desde el panel de Usuarios.
    try:
        if "borra_ots" not in columnas_de_tabla(conn, "usuarios"):
            conn.execute("ALTER TABLE usuarios ADD COLUMN borra_ots INTEGER DEFAULT 0")
            conn.execute("""UPDATE usuarios SET borra_ots=1
                            WHERE LOWER(COALESCE(nombre,'')) LIKE ? OR LOWER(usuario) LIKE ?""",
                         ("%celeste%", "%celeste%"))
    except Exception:
        pass
    # Quién puede corregir el kilometraje (el "Verificar km" de la OT) además
    # de administración y taller. La primera vez se le habilita a Gayoso, que
    # fue para quien se pidió; después se maneja desde el panel de Usuarios.
    try:
        if "edita_km" not in columnas_de_tabla(conn, "usuarios"):
            conn.execute("ALTER TABLE usuarios ADD COLUMN edita_km INTEGER DEFAULT 0")
            conn.execute("""UPDATE usuarios SET edita_km=1
                            WHERE LOWER(COALESCE(nombre,'')) LIKE ? OR LOWER(usuario) LIKE ?""",
                         ("%gayoso%", "%gayoso%"))
    except Exception:
        pass

    conn.commit()

    # Renovación de documentos: columnas nuevas y ordenamiento de lo ya cargado
    _migrar_documentos(conn)
    # Cargas de combustible hechas por los choferes de corporativos
    _migrar_combustible(conn)
    # Consumo esperado por modelo y motor
    _migrar_referencias_consumo(conn)

    conn.close()


# ── Vehículos ─────────────────────────────────────────────────────────────────

def agregar_vehiculo(patente, marca="", modelo="", año=None,
                      chasis="", n_interno="", asientos=0, ejes=0, tipo=""):
    conn = get_connection()
    try:
        conn.execute(
            """INSERT INTO vehiculos
               (patente, marca, modelo, año, chasis, n_interno, asientos, ejes, tipo)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (patente.upper().strip(), marca.strip(), modelo.strip(), año,
             chasis.strip().upper(), str(n_interno).strip(),
             int(asientos or 0), int(ejes or 0), tipo.strip())
        )
        conn.commit()
        return True, "Vehículo agregado."
    except IntegrityError:
        return False, f"La patente '{patente.upper()}' ya existe."
    finally:
        conn.close()


def actualizar_vehiculo(vid, **kwargs):
    """Actualiza campos específicos de un vehículo."""
    if not kwargs:
        return
    # Normalizar valores de texto
    for k in ['patente', 'chasis']:
        if k in kwargs and kwargs[k]:
            kwargs[k] = str(kwargs[k]).upper().strip()
    campos = ", ".join(f"{k}=?" for k in kwargs.keys())
    valores = list(kwargs.values()) + [vid]
    conn = get_connection()
    conn.execute(f"UPDATE vehiculos SET {campos} WHERE id=?", valores)
    conn.commit()
    conn.close()


def obtener_vehiculos(solo_activos=True):
    conn = get_connection()
    q = "SELECT * FROM vehiculos WHERE activo=1 ORDER BY patente" if solo_activos \
        else "SELECT * FROM vehiculos ORDER BY patente"
    rows = conn.execute(q).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def eliminar_vehiculo(vid):
    conn = get_connection()
    conn.execute("UPDATE vehiculos SET activo=0 WHERE id=?", (vid,))
    conn.commit()
    conn.close()


# ── Servicios ─────────────────────────────────────────────────────────────────

def agregar_servicio(vehiculo_id, fecha, km, horas, ingreso, descripcion=""):
    conn = get_connection()
    conn.execute(
        "INSERT INTO servicios (vehiculo_id, fecha, km, horas, ingreso, descripcion) VALUES (?,?,?,?,?,?)",
        (vehiculo_id, fecha, km, horas, ingreso, descripcion)
    )
    conn.commit()
    conn.close()


def eliminar_servicio(servicio_id):
    conn = get_connection()
    conn.execute("DELETE FROM servicios WHERE id=?", (servicio_id,))
    conn.commit()
    conn.close()


def obtener_servicios_vehiculo(vehiculo_id, mes=None):
    """
    mes = "2024-06" → filtra ese mes.
    mes = None → todos los servicios del vehículo.
    """
    conn = get_connection()
    if mes:
        rows = conn.execute("""
            SELECT s.*, v.patente FROM servicios s
            JOIN vehiculos v ON v.id = s.vehiculo_id
            WHERE s.vehiculo_id=? AND strftime('%Y-%m', s.fecha)=?
            ORDER BY s.fecha DESC
        """, (vehiculo_id, mes)).fetchall()
    else:
        rows = conn.execute("""
            SELECT s.*, v.patente FROM servicios s
            JOIN vehiculos v ON v.id = s.vehiculo_id
            WHERE s.vehiculo_id=?
            ORDER BY s.fecha DESC
        """, (vehiculo_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def obtener_servicios_mes(mes):
    """Todos los servicios de todos los coches en un mes."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT s.*, v.patente, v.marca, v.modelo
        FROM servicios s JOIN vehiculos v ON v.id = s.vehiculo_id
        WHERE strftime('%Y-%m', s.fecha) = ?
        ORDER BY v.patente, s.fecha
    """, (mes,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def meses_con_servicios(vehiculo_id=None):
    """Retorna lista de meses (YYYY-MM) que tienen servicios."""
    conn = get_connection()
    if vehiculo_id:
        rows = conn.execute("""
            SELECT DISTINCT strftime('%Y-%m', fecha) as mes FROM servicios
            WHERE vehiculo_id=? ORDER BY mes DESC
        """, (vehiculo_id,)).fetchall()
    else:
        rows = conn.execute("""
            SELECT DISTINCT strftime('%Y-%m', fecha) as mes FROM servicios
            ORDER BY mes DESC
        """).fetchall()
    conn.close()
    return [r["mes"] for r in rows if r["mes"]]


# ── Costos ────────────────────────────────────────────────────────────────────

def agregar_costo(vehiculo_id, mes, tipo, concepto, monto):
    conn = get_connection()
    conn.execute(
        "INSERT INTO costos (vehiculo_id, mes, tipo, concepto, monto) VALUES (?,?,?,?,?)",
        (vehiculo_id, mes, tipo, concepto, monto)
    )
    conn.commit()
    conn.close()


def eliminar_costo(costo_id):
    conn = get_connection()
    conn.execute("DELETE FROM costos WHERE id=?", (costo_id,))
    conn.commit()
    conn.close()


def obtener_costos(vehiculo_id, mes=None):
    conn = get_connection()
    if mes:
        rows = conn.execute(
            "SELECT * FROM costos WHERE vehiculo_id=? AND mes=? ORDER BY tipo, concepto",
            (vehiculo_id, mes)
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM costos WHERE vehiculo_id=? ORDER BY mes DESC, tipo, concepto",
            (vehiculo_id,)
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ── Resúmenes agregados ───────────────────────────────────────────────────────

def resumen_por_mes(vehiculo_id):
    """Agrupa servicios por mes: total km, horas, ingreso, cantidad."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT
            strftime('%Y-%m', fecha) as mes,
            COUNT(*) as cantidad,
            SUM(km) as km_total,
            SUM(horas) as horas_total,
            SUM(ingreso) as ingreso_total
        FROM servicios
        WHERE vehiculo_id=?
        GROUP BY mes
        ORDER BY mes DESC
    """, (vehiculo_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def resumen_produccion(vehiculo_id):
    """Acumula toda la producción del vehículo."""
    conn = get_connection()
    row = conn.execute("""
        SELECT
            COUNT(*) as cantidad,
            SUM(km) as km_total,
            SUM(horas) as horas_total,
            SUM(ingreso) as ingreso_total,
            MIN(fecha) as fecha_inicio,
            MAX(fecha) as fecha_fin
        FROM servicios WHERE vehiculo_id=?
    """, (vehiculo_id,)).fetchone()
    conn.close()
    return dict(row) if row else {}


if __name__ == "__main__":
    inicializar_db()
    print("DB inicializada.")


# ════════════════════════════════════════════════════════════════════════════
#  MANTENIMIENTO PREVENTIVO
# ════════════════════════════════════════════════════════════════════════════

# ── Planes de mantenimiento ──────────────────────────────────────────────

def crear_plan(nombre, descripcion=""):
    """Crea un nuevo plan de mantenimiento. Devuelve (ok, id_o_msg)."""
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO planes_mantenimiento (nombre, descripcion) VALUES (?,?)",
            (nombre.strip(), descripcion.strip())
        )
        conn.commit()
        return True, cur.lastrowid
    except IntegrityError:
        return False, f"Ya existe un plan llamado '{nombre}'."
    finally:
        conn.close()


def obtener_planes():
    """Lista todos los planes con la cantidad de tareas que tiene cada uno."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT p.*, (SELECT COUNT(*) FROM tareas_plan t WHERE t.plan_id = p.id) AS cant_tareas,
               (SELECT COUNT(*) FROM vehiculo_plan vp WHERE vp.plan_id = p.id) AS cant_vehiculos
        FROM planes_mantenimiento p
        ORDER BY p.nombre
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def obtener_plan(plan_id):
    conn = get_connection()
    row = conn.execute("SELECT * FROM planes_mantenimiento WHERE id=?", (plan_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def eliminar_plan(plan_id):
    conn = get_connection()
    # Verificar que no haya vehículos usando este plan
    n = conn.execute("SELECT COUNT(*) c FROM vehiculo_plan WHERE plan_id=?", (plan_id,)).fetchone()["c"]
    if n > 0:
        conn.close()
        return False, f"No se puede eliminar: {n} vehículo(s) usan este plan."
    conn.execute("DELETE FROM planes_mantenimiento WHERE id=?", (plan_id,))
    conn.commit()
    conn.close()
    return True, "Plan eliminado."


# ── Tareas del plan ──────────────────────────────────────────────────────

def agregar_tarea(plan_id, tarea, intervalo_km, categoria=""):
    conn = get_connection()
    conn.execute(
        "INSERT INTO tareas_plan (plan_id, tarea, intervalo_km, categoria) VALUES (?,?,?,?)",
        (plan_id, tarea.strip(), int(intervalo_km), categoria.strip())
    )
    conn.commit()
    conn.close()


def obtener_tareas_plan(plan_id):
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM tareas_plan WHERE plan_id=? ORDER BY intervalo_km, tarea",
        (plan_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def eliminar_tarea(tarea_id):
    conn = get_connection()
    conn.execute("DELETE FROM tareas_plan WHERE id=?", (tarea_id,))
    conn.commit()
    conn.close()


# ── Asignación de plan a vehículo ────────────────────────────────────────

def asignar_plan(vehiculo_id, plan_id, km_inicial=0):
    """Asigna o reemplaza el plan de un vehículo."""
    _olvidar_referencias()
    conn = get_connection()
    conn.execute("""
        INSERT INTO vehiculo_plan (vehiculo_id, plan_id, km_inicial)
        VALUES (?,?,?)
        ON CONFLICT(vehiculo_id) DO UPDATE SET
            plan_id=excluded.plan_id, km_inicial=excluded.km_inicial
    """, (vehiculo_id, plan_id, km_inicial))
    conn.commit()
    conn.close()


def obtener_plan_vehiculo(vehiculo_id):
    """Plan asignado a un vehículo + sus datos. None si no tiene."""
    conn = get_connection()
    row = conn.execute("""
        SELECT vp.*, p.nombre as plan_nombre, p.descripcion as plan_descripcion
        FROM vehiculo_plan vp
        JOIN planes_mantenimiento p ON p.id = vp.plan_id
        WHERE vp.vehiculo_id=?
    """, (vehiculo_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def desasignar_plan(vehiculo_id):
    conn = get_connection()
    conn.execute("DELETE FROM vehiculo_plan WHERE vehiculo_id=?", (vehiculo_id,))
    conn.commit()
    conn.close()


# ── Kilometraje del vehículo ─────────────────────────────────────────────

def _km_resuelto(km_servicios, km_ots, km_manual, verif_ot, km_ots_despues, km_comb=0):
    """La regla del km actual, en un solo lugar (la usan el coche suelto y el
    dashboard de toda la flota).

    Si el kilometraje se verificó en una OT, esa lectura manda: el km es esa
    lectura o el de una OT posterior, si es más alto. Así una corrección hacia
    abajo (alguien tipeó 500.000 en vez de 250.000) se respeta, cosa que con
    "el más alto de todos" era imposible.
    Sin verificación sigue la regla de siempre: el más alto de lo registrado.

    km_comb es el odómetro de las cargas de combustible (la lectura más nueva
    que cierra con las demás; ver lectura_confiable). Si hubo verificación,
    solo cuentan las cargas desde ese día."""
    if int(verif_ot or 0) > 0:
        return max(float(km_manual or 0), float(km_ots_despues or 0), float(km_comb or 0))
    return max(float(km_servicios or 0), float(km_ots or 0), float(km_manual or 0), float(km_comb or 0))


# ── Odómetro de las cargas de combustible ────────────────────────────────
# Cada carga trae lo que marcaba el tablero: es el dato de km más seguido que
# tiene el sistema. Pero se tipea a mano, así que un cero de más (3.691.180 en
# vez de 369.118) no puede mover el km del coche. Se toma la lectura más nueva
# que cierra con la tendencia de las demás.

VENTANA_LECTURAS_DIAS = 180
KM_DIA_MAXIMO = 2500


def _ordinal(fecha):
    from datetime import date
    try:
        return date.fromisoformat(str(fecha)[:10]).toordinal()
    except Exception:
        return None


# _mediana está más abajo (una sola definición: había dos y valía la segunda)


def _tendencia(puntos):
    """Recta robusta (Theil-Sen) por puntos (día, km): la pendiente es la
    mediana de todas las pendientes entre pares, así que una lectura mal
    tipeada no la mueve. Devuelve (km por día, ordenada) o None."""
    pts = sorted(puntos)
    if len(pts) > 60:                       # alcanza con una muestra pareja
        paso = len(pts) / 60.0
        pts = [pts[int(i * paso)] for i in range(60)] + [pts[-1]]
    pend = []
    for i in range(len(pts)):
        di, ki = pts[i]
        for j in range(i + 1, len(pts)):
            dj, kj = pts[j]
            if dj != di:
                pend.append((kj - ki) / float(dj - di))
    if not pend:
        return None
    m = _mediana(pend)
    b = _mediana([k - m * d for d, k in pts])
    return m, b


def lectura_confiable(lecturas, piso=0, referencia=0):
    """De [(fecha, km)], la lectura más nueva en la que se puede confiar.
    referencia: el km que ya se sabe por otro lado (OT, corrección). Con pocas
    lecturas sirve para descartar un dígito de más. Devuelve (km, fecha) o None."""
    pts = []
    for f, k in lecturas:
        d = _ordinal(f)
        try:
            k = float(k or 0)
        except (TypeError, ValueError):
            continue
        if d is None or k <= 0 or k > 3000000 or k < float(piso or 0):
            continue
        pts.append((d, k, str(f)[:10]))
    if not pts:
        return None
    pts.sort()
    if len(pts) >= 4:
        t = _tendencia([(d, k) for d, k, _ in pts])
        if t:
            m, b = t
            tol = max(2500.0, abs(m) * 20)
            for d, k, f in reversed(pts):
                if abs(k - (m * d + b)) <= tol:
                    return k, f
    # Pocas lecturas: la más nueva que no choca con las anteriores (las que
    # se disparan contra lo que ya se sabía ni se miran)
    if referencia:
        pts = [x for x in pts if x[1] <= float(referencia) + 60000]
    for i in range(len(pts) - 1, -1, -1):
        d, k, f = pts[i]
        ok = True
        for dj, kj, _ in pts[:i]:
            dias = max(1, d - dj)
            if k < kj - 500 or k - kj > KM_DIA_MAXIMO * dias:
                ok = False
                break
        if ok:
            return k, f
    return None


def estimar_km_dia(lecturas, hoy_ord=None, ventana=120):
    """Cuántos km por día anda el coche, según sus lecturas de odómetro de los
    últimos meses. Devuelve (km/día, cantidad de lecturas, días que abarcan)
    o None si no alcanza (hacen falta 3 lecturas en al menos 10 días)."""
    from datetime import date
    hoy_ord = hoy_ord or date.today().toordinal()
    pts = []
    for f, k in lecturas:
        d = _ordinal(f)
        try:
            k = float(k or 0)
        except (TypeError, ValueError):
            continue
        if d is None or k <= 0 or k > 3000000 or d < hoy_ord - ventana or d > hoy_ord + 1:
            continue
        pts.append((d, k))
    if len(pts) < 3:
        return None
    span = max(d for d, _ in pts) - min(d for d, _ in pts)
    if span < 10:
        return None
    t = _tendencia(pts)
    if not t:
        return None
    m = max(0.0, min(float(KM_DIA_MAXIMO), t[0]))
    return m, len(pts), span


def _lecturas_combustible(conn, vids=None, desde=None):
    """{vehiculo_id: [(fecha, odómetro), ...]} de las cargas de combustible."""
    from datetime import date, timedelta
    desde = desde or (date.today() - timedelta(days=VENTANA_LECTURAS_DIAS)).isoformat()
    q = "SELECT vehiculo_id, fecha, odometro FROM combustible WHERE odometro > 0 AND fecha >= ?"
    params = [desde]
    if vids:
        vids = list(vids)
        q += f" AND vehiculo_id IN ({','.join('?' * len(vids))})"
        params += vids
    salida = {}
    try:
        for r in conn.execute(q, params).fetchall():
            salida.setdefault(r["vehiculo_id"], []).append((r["fecha"], r["odometro"]))
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
    return salida


def _km_comb_de(lecturas, verif_ot, verif_fecha, km_verificado, km_otros=0):
    """El km que aportan las cargas: si se verificó en una OT, solo las de ese
    día en adelante y no por debajo de lo verificado."""
    if int(verif_ot or 0) > 0:
        desde = str(verif_fecha or "")[:10]
        lecturas = [(f, k) for f, k in (lecturas or []) if str(f)[:10] >= desde]
        res = lectura_confiable(lecturas, piso=km_verificado or 0, referencia=km_verificado or 0)
    else:
        res = lectura_confiable(lecturas or [], referencia=km_otros or 0)
    return res[0] if res else 0


def km_actual_flota(conn=None, vids=None, solo_activos=False):
    """El km actual de muchos coches de una vez, con la misma regla que
    km_actual_vehiculo (pocas consultas grandes: en la nube cada consulta
    cuesta). Devuelve {vehiculo_id: km}.

    En una consulta de pantalla (GET) se calcula una sola vez para toda la
    flota y se reusa: el tablero, por ejemplo, lo pedía dos veces."""
    try:
        from flask import g, has_request_context, request
        if has_request_context() and request.method == "GET":
            memo = g.get("_km_flota")
            if memo is None and vids and len(list(vids)) <= 3:
                # Un coche solo: no vale la pena traer los datos de toda la flota
                return {vid: km for vid, (km, activo) in _km_flota_calculo(conn, vids, solo_activos).items()}
            if memo is None:
                memo = g._km_flota = _km_flota_calculo(conn)
            return {vid: km for vid, (km, activo) in memo.items()
                    if (not solo_activos or activo) and (not vids or vid in set(vids))}
    except Exception:
        pass
    return {vid: km for vid, (km, activo) in _km_flota_calculo(conn, vids, solo_activos).items()}


def _km_flota_calculo(conn=None, vids=None, solo_activos=False):
    """{vehiculo_id: (km, activo)} (ver km_actual_flota)."""
    propia = conn is None
    if propia:
        conn = get_connection()
    filtro, params = [], []
    if solo_activos:
        filtro.append("v.activo=1")
    if vids:
        vids = list(vids)
        filtro.append(f"v.id IN ({','.join('?' * len(vids))})")
        params += vids
    where = ("WHERE " + " AND ".join(filtro)) if filtro else ""
    filas = conn.execute(f"""
        SELECT v.id, COALESCE(v.activo, 1) AS activo,
            COALESCE((SELECT km_inicial FROM vehiculo_plan WHERE vehiculo_id=v.id), 0)
              + COALESCE((SELECT SUM(km) FROM servicios WHERE vehiculo_id=v.id), 0) AS km_servicios,
            COALESCE((SELECT MAX(km) FROM ordenes_trabajo WHERE vehiculo_id=v.id), 0) AS km_ots,
            COALESCE(v.km_manual, 0) AS km_manual,
            COALESCE(v.km_verif_ot, 0) AS verif_ot,
            COALESCE(v.km_verif_fecha, '') AS verif_fecha,
            COALESCE((SELECT MAX(o.km) FROM ordenes_trabajo o WHERE o.vehiculo_id=v.id
                      AND o.id > COALESCE(v.km_verif_ot, 0)), 0) AS km_ots_despues
        FROM vehiculos v {where}
    """, params).fetchall()
    lect = _lecturas_combustible(conn, vids)
    salida = {}
    for r in filas:
        otros = max(float(r["km_servicios"] or 0), float(r["km_ots"] or 0), float(r["km_manual"] or 0))
        comb = _km_comb_de(lect.get(r["id"]), r["verif_ot"], r["verif_fecha"], r["km_manual"], otros)
        salida[r["id"]] = (_km_resuelto(r["km_servicios"], r["km_ots"], r["km_manual"],
                                        r["verif_ot"], r["km_ots_despues"], comb),
                           bool(int(r["activo"] or 0)))
    if propia:
        conn.close()
    return salida


def km_actual_vehiculo(vehiculo_id):
    """
    Calcula el km actual del coche como el ODÓMETRO MÁS ALTO registrado.
    (Si se verificó en una OT, manda esa lectura: ver _km_resuelto.)
    Toma el mayor entre:
      - km_inicial del plan + suma de servicios (cálculo histórico)
      - el odómetro más alto de las OT (lo que ponen los choferes)
      - la corrección manual (km_manual), si se cargó
      - el odómetro de las cargas de combustible (la lectura confiable más nueva)
    Esto permite que los km se actualicen solos con los reportes de los choferes,
    y que el taller pueda corregirlos a mano si hace falta.
    """
    conn = get_connection()
    try:
        return km_actual_flota(conn, [vehiculo_id]).get(vehiculo_id, 0)
    finally:
        conn.close()


def verificar_km_en_ot(ot_id, km, usuario=""):
    """El taller miró el tablero al abrir la OT: se guarda como km de la OT y
    como lectura verificada del coche (manda desde ahora). Devuelve
    (ok, datos o mensaje)."""
    from hora_local import ahora_iso
    conn = get_connection()
    try:
        ot = conn.execute("SELECT id, vehiculo_id, km FROM ordenes_trabajo WHERE id=?", (ot_id,)).fetchone()
        if not ot:
            return False, "La OT no existe."
        vid = ot["vehiculo_id"]
        conn.execute("UPDATE ordenes_trabajo SET km=? WHERE id=?", (float(km), ot_id))
        conn.execute("""UPDATE vehiculos SET km_manual=?, km_verif_ot=?, km_verif_fecha=?, km_verif_por=?
                        WHERE id=?""", (float(km), ot_id, ahora_iso(con_segundos=False), usuario or "", vid))
        conn.commit()
    finally:
        conn.close()
    # Lo que esta OT cargó en el preventivo queda con el km verificado
    try:
        import plan_preventivo
        plan_preventivo.al_verificar_km(ot_id, km)
    except Exception:
        pass
    return True, {"vehiculo_id": vid, "km_actual": km_actual_vehiculo(vid)}


def km_verificacion(vehiculo_id):
    """Dónde y cuándo se verificó por última vez el km del coche."""
    conn = get_connection()
    try:
        r = conn.execute("""SELECT COALESCE(km_verif_ot,0) AS ot, COALESCE(km_verif_fecha,'') AS fecha,
                                   COALESCE(km_verif_por,'') AS por, COALESCE(km_manual,0) AS km
                            FROM vehiculos WHERE id=?""", (vehiculo_id,)).fetchone()
    except Exception:
        r = None
    conn.close()
    if not r or not int(r["ot"] or 0):
        return None
    return {"ot": int(r["ot"]), "fecha": r["fecha"], "por": r["por"], "km": float(r["km"] or 0)}


def guardar_horario_salida(vehiculo_id, horario):
    """Define el horario de salida fijo de un vehículo (ej: '06:00'). Vacío para quitar."""
    conn = get_connection()
    conn.execute("UPDATE vehiculos SET horario_salida=? WHERE id=?",
                 (str(horario or "").strip(), vehiculo_id))
    conn.commit()
    conn.close()


def guardar_km_manual(vehiculo_id, km):
    """Permite corregir a mano el odómetro de un vehículo."""
    conn = get_connection()
    conn.execute("UPDATE vehiculos SET km_manual=? WHERE id=?", (float(km or 0), vehiculo_id))
    conn.commit()
    conn.close()


# ── Mantenimientos realizados ────────────────────────────────────────────

def registrar_mantenimiento(vehiculo_id, tarea_plan_id, fecha, km, costo=0, observaciones=""):
    import plan_preventivo
    plan_preventivo.registrar(vehiculo_id, [{"tarea_id": tarea_plan_id, "km": km, "fecha": fecha,
                                             "costo": costo, "observaciones": observaciones}])


def obtener_historial_mantenimiento(vehiculo_id, limite=None):
    """Devuelve los mantenimientos hechos a un coche, los más recientes primero."""
    conn = get_connection()
    q = """
        SELECT m.*, t.tarea, t.intervalo_km, t.categoria
        FROM mantenimientos_realizados m
        JOIN tareas_plan t ON t.id = m.tarea_plan_id
        WHERE m.vehiculo_id=?
        ORDER BY m.km DESC, m.fecha DESC
    """
    if limite:
        q += f" LIMIT {int(limite)}"
    rows = conn.execute(q, (vehiculo_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def eliminar_mantenimiento(mantenimiento_id):
    conn = get_connection()
    conn.execute("DELETE FROM mantenimientos_realizados WHERE id=?", (mantenimiento_id,))
    conn.commit()
    conn.close()


def estado_mantenimiento(vehiculo_id):
    """
    El estado de cada tarea del plan para un vehículo (último hecho, próximo
    km, km restantes, estado ok/pronto/vencido/nunca). Lo calcula el plan
    preventivo (que además tiene en cuenta el "cada cuánto" propio del coche);
    acá se mantienen las claves de siempre para lo que ya lo usaba.
    None si el coche no tiene plan.
    """
    import plan_preventivo
    return plan_preventivo.estado_legacy(vehiculo_id)


# ════════════════════════════════════════════════════════════════════════════
#  MANTENIMIENTOS CORRECTIVOS (averías)
# ════════════════════════════════════════════════════════════════════════════

def agregar_correctivo(vehiculo_id, fecha, km, tipo_falla, descripcion,
                       reparacion="", costo=0, taller="", estado="pendiente"):
    conn = get_connection()
    conn.execute("""
        INSERT INTO correctivos
            (vehiculo_id, fecha, km, tipo_falla, descripcion, reparacion, costo, taller, estado)
        VALUES (?,?,?,?,?,?,?,?,?)
    """, (vehiculo_id, fecha, km, tipo_falla, descripcion, reparacion, costo, taller, estado))
    conn.commit()
    conn.close()


def obtener_correctivos(vehiculo_id=None, estado=None):
    conn = get_connection()
    q = """
        SELECT c.*, v.patente, v.marca, v.modelo
        FROM correctivos c JOIN vehiculos v ON v.id = c.vehiculo_id
        WHERE 1=1
    """
    params = []
    if vehiculo_id:
        q += " AND c.vehiculo_id = ?"
        params.append(vehiculo_id)
    if estado:
        q += " AND c.estado = ?"
        params.append(estado)
    q += " ORDER BY c.fecha DESC"
    rows = conn.execute(q, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def actualizar_correctivo(id, **kwargs):
    """Actualiza campos de un correctivo. Útil para cambiar estado, agregar reparación, etc."""
    if not kwargs:
        return
    campos = ", ".join(f"{k}=?" for k in kwargs.keys())
    valores = list(kwargs.values()) + [id]
    conn = get_connection()
    conn.execute(f"UPDATE correctivos SET {campos} WHERE id=?", valores)
    conn.commit()
    conn.close()


def eliminar_correctivo(id):
    conn = get_connection()
    conn.execute("DELETE FROM correctivos WHERE id=?", (id,))
    conn.commit()
    conn.close()


# ════════════════════════════════════════════════════════════════════════════
#  DOCUMENTOS Y VENCIMIENTOS
# ════════════════════════════════════════════════════════════════════════════

def _migrar_documentos(conn):
    """Marca como histórico lo que ya fue renovado.

    Antes, renovar creaba un documento nuevo pero dejaba el viejo en la lista:
    el seguro renovado seguía figurando como vencido para siempre y ensuciaba
    las alertas. Ahora el viejo queda guardado como historial y solo cuenta el
    vigente.
    """
    from db_compat import columnas_de_tabla
    try:
        cols = columnas_de_tabla(conn, "documentos")
        for col, ddl in (("reemplazado_por", "INTEGER"),
                         ("fecha_renovacion", "TEXT")):
            if col not in cols:
                conn.execute(f"ALTER TABLE documentos ADD COLUMN {col} {ddl}")
        conn.commit()
    except Exception:
        conn.rollback()
        return

    # Documentos ya renovados antes de este cambio: de cada vehículo, tipo y
    # nombre, el vigente es el de vencimiento más lejano; los anteriores son
    # historial. El nombre cuenta: un coche tiene más de un seguro (pasajeros y
    # responsabilidad civil) y más de una habilitación, y renovar uno no puede
    # mandar al historial al otro.
    try:
        filas = conn.execute("""
            SELECT id, vehiculo_id, tipo, nombre, fecha_vencimiento
            FROM documentos
            WHERE reemplazado_por IS NULL
            ORDER BY vehiculo_id, tipo, fecha_vencimiento DESC
        """).fetchall()
        grupos = {}
        for f in filas:
            nombre = " ".join(str(f["nombre"] or "").lower().split())
            grupos.setdefault((f["vehiculo_id"], f["tipo"], nombre), []).append(dict(f))
        for docs in grupos.values():
            if len(docs) < 2:
                continue
            vigente = docs[0]                       # el de vencimiento más lejano
            for viejo in docs[1:]:
                conn.execute("""UPDATE documentos
                    SET reemplazado_por=?, fecha_renovacion=?
                    WHERE id=?""",
                    (vigente["id"], vigente["fecha_vencimiento"], viejo["id"]))
        conn.commit()
    except Exception:
        conn.rollback()


def renovar_documento(doc_id, fecha_vencimiento, fecha_emision=None,
                      costo=0, proveedor=None, observaciones=None):
    """Renueva un documento: crea el nuevo y deja el anterior como historial.

    El viejo no se borra — sirve para saber cuánto se pagó cada año y cuándo
    se renovó — pero deja de contar como vencido.
    """
    conn = get_connection()
    viejo = conn.execute("SELECT * FROM documentos WHERE id=?", (doc_id,)).fetchone()
    if not viejo:
        conn.close()
        return False, "No encontré ese documento.", None
    v = dict(viejo)
    cur = conn.execute("""
        INSERT INTO documentos
            (vehiculo_id, tipo, nombre, fecha_emision, fecha_vencimiento,
             proveedor, costo, observaciones)
        VALUES (?,?,?,?,?,?,?,?)
    """, (v["vehiculo_id"], v["tipo"], v.get("nombre", ""), fecha_emision,
          fecha_vencimiento,
          proveedor if proveedor is not None else v.get("proveedor", ""),
          costo,
          observaciones if observaciones is not None else v.get("observaciones", "")))
    nuevo_id = cur.lastrowid
    conn.execute("""UPDATE documentos SET reemplazado_por=?, fecha_renovacion=?
                    WHERE id=?""", (nuevo_id, fecha_vencimiento, doc_id))
    conn.commit()
    conn.close()
    return True, f"{v['tipo']} renovado hasta el {fecha_vencimiento}.", nuevo_id


def historial_documento(vehiculo_id, tipo):
    """Todas las renovaciones de un documento, de la más nueva a la más vieja."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT * FROM documentos
        WHERE vehiculo_id=? AND tipo=?
        ORDER BY fecha_vencimiento DESC
    """, (vehiculo_id, tipo)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def agregar_documento(vehiculo_id, tipo, fecha_vencimiento, nombre="",
                       fecha_emision=None, proveedor="", costo=0, observaciones=""):
    conn = get_connection()
    conn.execute("""
        INSERT INTO documentos
            (vehiculo_id, tipo, nombre, fecha_emision, fecha_vencimiento,
             proveedor, costo, observaciones)
        VALUES (?,?,?,?,?,?,?,?)
    """, (vehiculo_id, tipo, nombre, fecha_emision, fecha_vencimiento,
          proveedor, costo, observaciones))
    conn.commit()
    conn.close()


def asegurar_migracion_documentos():
    """Corre una vez al arrancar: agrega las columnas de renovación y ordena
    lo que ya estaba cargado."""
    conn = get_connection()
    try:
        _migrar_documentos(conn)
    finally:
        conn.close()


def obtener_documentos(vehiculo_id=None, incluir_historial=False):
    """Documentos vigentes. Los que ya fueron renovados quedan fuera salvo que
    se pida el historial expresamente."""
    filtro = "" if incluir_historial else " AND d.reemplazado_por IS NULL"
    conn = get_connection()
    if vehiculo_id:
        rows = conn.execute(f"""
            SELECT d.*, v.patente FROM documentos d
            JOIN vehiculos v ON v.id = d.vehiculo_id
            WHERE d.vehiculo_id=?{filtro} ORDER BY d.fecha_vencimiento ASC
        """, (vehiculo_id,)).fetchall()
    else:
        rows = conn.execute(f"""
            SELECT d.*, v.patente, v.marca, v.modelo FROM documentos d
            JOIN vehiculos v ON v.id = d.vehiculo_id
            WHERE 1=1{filtro}
            ORDER BY d.fecha_vencimiento ASC
        """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def actualizar_documento(id, **kwargs):
    if not kwargs:
        return
    campos = ", ".join(f"{k}=?" for k in kwargs.keys())
    valores = list(kwargs.values()) + [id]
    conn = get_connection()
    conn.execute(f"UPDATE documentos SET {campos} WHERE id=?", valores)
    conn.commit()
    conn.close()


def eliminar_documento(id):
    conn = get_connection()
    conn.execute("DELETE FROM documentos WHERE id=?", (id,))
    conn.commit()
    conn.close()


def documentos_proximos_a_vencer(dias=30):
    """Devuelve los documentos que vencen en los próximos N días o ya están vencidos."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT d.*, v.patente, v.marca, v.modelo,
               CAST(julianday(d.fecha_vencimiento) - julianday('now') AS INTEGER) AS dias_restantes
        FROM documentos d
        JOIN vehiculos v ON v.id = d.vehiculo_id
        WHERE v.activo = 1
          AND d.reemplazado_por IS NULL
          AND julianday(d.fecha_vencimiento) - julianday('now') <= ?
        ORDER BY d.fecha_vencimiento ASC
    """, (dias,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ════════════════════════════════════════════════════════════════════════════
#  DASHBOARD GENERAL
# ════════════════════════════════════════════════════════════════════════════

def dashboard_resumen():
    """
    Resumen general de la flota — versión optimizada.
    En vez de hacer 3 consultas por vehículo (lento en la nube), hace pocas
    consultas grandes y arma los datos en memoria.
    """
    conn = get_connection()

    # 1. Todos los vehículos activos (1 consulta)
    vehiculos = [dict(r) for r in conn.execute(
        "SELECT * FROM vehiculos WHERE activo=1 ORDER BY n_interno, patente"
    ).fetchall()]

    # 2. Km actual de TODOS los vehículos de una vez (misma regla que el coche
    #    suelto: OT, servicios, corrección manual y cargas de combustible).
    km_por_veh = km_actual_flota(conn, solo_activos=True)

    # 3. Plan de cada vehículo (1 consulta con JOIN)
    plan_por_veh = {}
    for r in conn.execute("""
        SELECT vp.vehiculo_id, p.nombre AS plan_nombre
        FROM vehiculo_plan vp
        JOIN planes_mantenimiento p ON p.id = vp.plan_id
    """).fetchall():
        plan_por_veh[r["vehiculo_id"]] = r["plan_nombre"]

    # 4. Correctivos pendientes (1 consulta)
    correctivos_pendientes = conn.execute("""
        SELECT COUNT(*) c FROM correctivos
        WHERE estado IN ('pendiente', 'en_reparacion')
    """).fetchone()["c"]

    conn.close()

    # El estado del preventivo de toda la flota sale del plan preventivo, que
    # lo calcula con pocas consultas grandes (si algo falla, el dashboard
    # igual se muestra, sin esas alertas).
    prev = {}
    try:
        import plan_preventivo
        prev = plan_preventivo.resumen_para_dashboard()
    except Exception:
        prev = {}
    estado_vehiculos = []
    coches_vencidos = coches_pronto = 0
    for v in vehiculos:
        plan_nombre = plan_por_veh.get(v["id"])
        p = prev.get(v["id"]) or {}
        if p.get("vencidos"):
            coches_vencidos += 1
        elif p.get("pronto"):
            coches_pronto += 1
        estado_vehiculos.append({
            **v,
            "km_actual": km_por_veh.get(v["id"], 0),
            "plan_nombre": plan_nombre,
            "vencidos": p.get("vencidos", 0),
            "pronto": p.get("pronto", 0),
            "alertas": p.get("alertas", []),
            "estado_general": p.get("estado") or ("ok" if plan_nombre else "sin_plan"),
        })

    # Documentos próximos a vencer (1 consulta)
    docs_proximos = documentos_proximos_a_vencer(30)

    return {
        "vehiculos_activos": len(vehiculos),
        "mant_vencidos": coches_vencidos,
        "mant_proximos": coches_pronto,
        "docs_proximos": len(docs_proximos),
        "correctivos_pendientes": correctivos_pendientes,
        "vehiculos": estado_vehiculos,
        "documentos_proximos": docs_proximos,
    }


# ════════════════════════════════════════════════════════════════════════════
#  NEUMÁTICOS
# ════════════════════════════════════════════════════════════════════════════

# Configuración estándar de posiciones por configuración de ejes:
POSICIONES_POR_CONFIG = {
    # Camioneta: 1 por lado adelante, 1 por lado atrás simple (Hilux, L200) = 4
    "camioneta": ["DI", "DD", "TI-Ext", "TD-Ext"],
    # 2 ejes (bus): 2 adelante (1 p/lado) + 4 atrás gemelas = 6 ruedas
    "2ejes": ["DI", "DD", "TI-Ext", "TI-Int", "TD-Ext", "TD-Int"],
    # 3 ejes (6x2): 2 adelante + eje medio GEMELAS (4) + eje trasero simple (2) = 8 ruedas
    "3ejes": ["DI", "DD",
              "MI-Ext", "MI-Int", "MD-Ext", "MD-Int",
              "TI-Ext", "TD-Ext"],
    # 4 ejes (8x2): 4 adelante (2 ejes) + penúltimo GEMELAS (4) + trasero simple (2) = 10 ruedas
    "4ejes": ["D1I", "D1D", "D2I", "D2D",
              "MI-Ext", "MI-Int", "MD-Ext", "MD-Int",
              "TI-Ext", "TD-Ext"],
    # ── Configuraciones viejas (compatibilidad con datos ya cargados) ──
    "4x2": ["DI", "DD", "TI-Ext", "TD-Ext"],
    "6x2": ["DI", "DD", "TI-Ext", "TI-Int", "TD-Ext", "TD-Int"],
    "6x2/3": ["DI", "DD", "TI-Ext", "TI-Int", "TD-Ext", "TD-Int", "AI", "AD"],
    "8x2": ["DI", "DD", "TI-Ext", "TI-Int", "TD-Ext", "TD-Int", "AI-Ext", "AI-Int", "AD-Ext", "AD-Int"],
    "4patas": ["DI", "DD", "TI-Ext", "TI-Int", "TD-Ext", "TD-Int", "AI", "AD", "RI", "RD"],
}

# Etiqueta amigable de cada configuración (para el selector)
LABEL_CONFIG = {
    "camioneta": "Camioneta — 4 ruedas",
    "2ejes": "2 ejes — 6 ruedas (gemelas atrás)",
    "3ejes": "3 ejes 6x2 — 8 ruedas (gemelas en el medio)",
    "4ejes": "4 ejes 8x2 — 10 ruedas (gemelas en el penúltimo)",
}
# Configuraciones nuevas que se ofrecen en el selector (las viejas quedan ocultas)
CONFIGS_DISPONIBLES = ["camioneta", "2ejes", "3ejes", "4ejes"]

NOMBRE_POSICIONES = {
    "DI": "Dirección Izq.",      "DD": "Dirección Der.",
    "D1I": "Dirección 1 Izq.",   "D1D": "Dirección 1 Der.",
    "D2I": "Dirección 2 Izq.",   "D2D": "Dirección 2 Der.",
    "MI-Ext": "Medio I-Ext.",    "MI-Int": "Medio I-Int.",
    "MD-Ext": "Medio D-Ext.",    "MD-Int": "Medio D-Int.",
    "TI-Ext": "Tracción I-Ext.", "TI-Int": "Tracción I-Int.",
    "TD-Ext": "Tracción D-Ext.", "TD-Int": "Tracción D-Int.",
    "AI": "Apoyo Izq.",          "AD": "Apoyo Der.",
    "AI-Ext": "Apoyo I-Ext.",    "AI-Int": "Apoyo I-Int.",
    "AD-Ext": "Apoyo D-Ext.",    "AD-Int": "Apoyo D-Int.",
    "RI": "Trasero Izq.",        "RD": "Trasero Der.",
}


# ── Configuración de neumáticos del modelo ─────────────────────────────────

def crear_config_neumaticos(plan_id, configuracion, medida="", presion_dir=110,
                              presion_trac=120, vida_util_km=100000):
    """Crea o reemplaza la config de neumáticos asociada a un plan/modelo."""
    cant = len(POSICIONES_POR_CONFIG.get(configuracion, []))
    conn = get_connection()
    # Si ya existe, actualizar
    existe = conn.execute(
        "SELECT id FROM config_neumaticos WHERE plan_id=?", (plan_id,)
    ).fetchone()
    if existe:
        conn.execute("""UPDATE config_neumaticos
            SET configuracion=?, cant_posiciones=?, medida=?, presion_dir=?,
                presion_trac=?, vida_util_km=? WHERE plan_id=?""",
            (configuracion, cant, medida, presion_dir, presion_trac, vida_util_km, plan_id))
    else:
        conn.execute("""INSERT INTO config_neumaticos
            (plan_id, configuracion, cant_posiciones, medida, presion_dir, presion_trac, vida_util_km)
            VALUES (?,?,?,?,?,?,?)""",
            (plan_id, configuracion, cant, medida, presion_dir, presion_trac, vida_util_km))
    conn.commit()
    conn.close()


def obtener_config_neumaticos_plan(plan_id):
    """Devuelve la config de neumáticos de un plan."""
    conn = get_connection()
    row = conn.execute("SELECT * FROM config_neumaticos WHERE plan_id=?", (plan_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def obtener_config_neumaticos_vehiculo(vehiculo_id):
    """Devuelve la config de neumáticos del vehículo.
    PRIORIDAD: la config propia del vehículo; si no tiene, la de su plan."""
    conn = get_connection()
    # 1) ¿Tiene config propia (por unidad)?
    propia = conn.execute(
        "SELECT * FROM config_neumaticos_vehiculo WHERE vehiculo_id=?", (vehiculo_id,)
    ).fetchone()
    if propia:
        d = dict(propia)
        cfg = d["configuracion"]
        # Buscar datos de medida/presión del plan (si los hay) para reutilizarlos
        plan_row = conn.execute("""
            SELECT cn.medida, cn.presion_dir, cn.presion_trac, cn.vida_util_km
            FROM config_neumaticos cn
            JOIN vehiculo_plan vp ON vp.plan_id = cn.plan_id
            WHERE vp.vehiculo_id = ?
        """, (vehiculo_id,)).fetchone()
        conn.close()
        pos = POSICIONES_POR_CONFIG.get(cfg, [])
        out = {
            "configuracion": cfg,
            "cant_posiciones": len(pos),
            "posiciones": pos,
            "verificado": d.get("verificado", 0),
            "medida": "", "presion_dir": 0, "presion_trac": 0, "vida_util_km": 100000,
        }
        if plan_row:
            pr = dict(plan_row)
            out["medida"] = pr.get("medida", "")
            out["presion_dir"] = pr.get("presion_dir", 0)
            out["presion_trac"] = pr.get("presion_trac", 0)
            out["vida_util_km"] = pr.get("vida_util_km", 100000)
        return out

    # 2) Si no tiene config propia, usar la del plan (comportamiento viejo)
    row = conn.execute("""
        SELECT cn.*, p.nombre as plan_nombre
        FROM config_neumaticos cn
        JOIN planes_mantenimiento p ON p.id = cn.plan_id
        JOIN vehiculo_plan vp ON vp.plan_id = cn.plan_id
        WHERE vp.vehiculo_id = ?
    """, (vehiculo_id,)).fetchone()
    conn.close()
    if row:
        d = dict(row)
        d["posiciones"] = POSICIONES_POR_CONFIG.get(d["configuracion"], [])
        d["verificado"] = 1  # las del plan se consideran ya definidas
        return d
    return None


def guardar_config_vehiculo(vehiculo_id, configuracion, verificado=1):
    """Guarda/actualiza la configuración de neumáticos propia de un vehículo."""
    conn = get_connection()
    existe = conn.execute(
        "SELECT id FROM config_neumaticos_vehiculo WHERE vehiculo_id=?", (vehiculo_id,)
    ).fetchone()
    if existe:
        conn.execute(
            "UPDATE config_neumaticos_vehiculo SET configuracion=?, verificado=? WHERE vehiculo_id=?",
            (configuracion, 1 if verificado else 0, vehiculo_id))
    else:
        conn.execute(
            "INSERT INTO config_neumaticos_vehiculo (vehiculo_id, configuracion, verificado) VALUES (?,?,?)",
            (vehiculo_id, configuracion, 1 if verificado else 0))
    conn.commit()
    conn.close()


def asignar_configs_automaticas():
    """Asigna una config inicial a cada vehículo según su número de ejes.
    Marca verificado=0 para que el taller confirme. No pisa las ya confirmadas."""
    conn = get_connection()
    vehiculos = conn.execute("SELECT id, ejes, modelo, tipo FROM vehiculos WHERE activo=1").fetchall()
    asignadas = 0
    for v in vehiculos:
        v = dict(v)
        # ¿Ya tiene config propia? No tocar.
        ya = conn.execute(
            "SELECT verificado FROM config_neumaticos_vehiculo WHERE vehiculo_id=?", (v["id"],)
        ).fetchone()
        if ya:
            continue
        ejes = v.get("ejes") or 0
        modelo = (v.get("modelo") or "").lower()
        tipo = (v.get("tipo") or "").lower()
        # Camionetas (Hilux, L200, etc.) → camioneta
        if ("hilux" in modelo or "l200" in modelo or "camioneta" in modelo
                or "camioneta" in tipo or "pick" in tipo
                or "toyota" in tipo or "mitsubishi" in tipo):
            cfg = "camioneta"
        elif ejes >= 4:
            cfg = "4ejes"
        elif ejes == 3:
            cfg = "3ejes"
        else:
            cfg = "2ejes"
        conn.execute(
            "INSERT INTO config_neumaticos_vehiculo (vehiculo_id, configuracion, verificado) VALUES (?,?,0)",
            (v["id"], cfg))
        asignadas += 1
    conn.commit()
    conn.close()
    return asignadas


# ── Inventario de neumáticos ───────────────────────────────────────────────

def agregar_neumatico(codigo, marca="", modelo="", medida="", dot="",
                       fecha_compra=None, costo_compra=0, profundidad_mm=0,
                       observaciones=""):
    """Agrega un neumático nuevo al inventario."""
    conn = get_connection()
    try:
        cur = conn.execute("""INSERT INTO neumaticos
            (codigo, marca, modelo, medida, dot, fecha_compra, costo_compra,
             profundidad_mm, observaciones)
            VALUES (?,?,?,?,?,?,?,?,?)""",
            (codigo.upper().strip(), marca, modelo, medida, dot,
             fecha_compra, costo_compra, profundidad_mm, observaciones))
        conn.commit()
        return True, cur.lastrowid
    except IntegrityError:
        return False, f"El código '{codigo}' ya existe."
    finally:
        conn.close()


def obtener_neumaticos(estado=None):
    """Lista neumáticos, opcionalmente filtrados por estado."""
    conn = get_connection()
    q = """
        SELECT n.*,
            (SELECT v.patente FROM instalaciones_neumaticos i
             JOIN vehiculos v ON v.id = i.vehiculo_id
             WHERE i.neumatico_id = n.id AND i.fecha_retiro IS NULL) AS patente_actual,
            (SELECT i.posicion FROM instalaciones_neumaticos i
             WHERE i.neumatico_id = n.id AND i.fecha_retiro IS NULL) AS posicion_actual
        FROM neumaticos n
        WHERE 1=1
    """
    params = []
    if estado:
        q += " AND n.estado = ?"
        params.append(estado)
    q += " ORDER BY n.codigo"
    rows = conn.execute(q, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def obtener_neumatico(neumatico_id):
    conn = get_connection()
    row = conn.execute("SELECT * FROM neumaticos WHERE id=?", (neumatico_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def eliminar_neumatico(neumatico_id):
    """Da de baja un neumático (solo si no está instalado)."""
    conn = get_connection()
    instalado = conn.execute("""
        SELECT COUNT(*) c FROM instalaciones_neumaticos
        WHERE neumatico_id=? AND fecha_retiro IS NULL
    """, (neumatico_id,)).fetchone()["c"]
    if instalado > 0:
        conn.close()
        return False, "No se puede eliminar: el neumático está instalado en un vehículo."
    conn.execute("DELETE FROM neumaticos WHERE id=?", (neumatico_id,))
    conn.commit()
    conn.close()
    return True, "Neumático eliminado."


def actualizar_neumatico(neumatico_id, **kwargs):
    if not kwargs:
        return
    campos = ", ".join(f"{k}=?" for k in kwargs.keys())
    valores = list(kwargs.values()) + [neumatico_id]
    conn = get_connection()
    conn.execute(f"UPDATE neumaticos SET {campos} WHERE id=?", valores)
    conn.commit()
    conn.close()


# ── Instalaciones ──────────────────────────────────────────────────────────

def instalar_neumatico(neumatico_id, vehiculo_id, posicion, fecha, km_instalacion):
    """Instala un neumático en una posición de un vehículo."""
    conn = get_connection()

    # Verificar que el neumático esté disponible
    n = conn.execute("SELECT * FROM neumaticos WHERE id=?", (neumatico_id,)).fetchone()
    if not n or n["estado"] != "disponible":
        conn.close()
        return False, "El neumático no está disponible."

    # Verificar que la posición esté libre
    en_uso = conn.execute("""
        SELECT i.* FROM instalaciones_neumaticos i
        WHERE i.vehiculo_id=? AND i.posicion=? AND i.fecha_retiro IS NULL
    """, (vehiculo_id, posicion)).fetchone()
    if en_uso:
        conn.close()
        return False, f"Ya hay un neumático instalado en la posición {posicion}. Retiralo primero."

    # Crear instalación + actualizar estado del neumático
    conn.execute("""INSERT INTO instalaciones_neumaticos
        (neumatico_id, vehiculo_id, posicion, fecha_instalacion, km_instalacion)
        VALUES (?,?,?,?,?)""",
        (neumatico_id, vehiculo_id, posicion, fecha, km_instalacion))
    conn.execute("""UPDATE neumaticos SET estado='instalado', km_actuales_pos=0
                    WHERE id=?""", (neumatico_id,))
    conn.commit()
    conn.close()
    return True, "Neumático instalado."


def retirar_neumatico(neumatico_id, fecha_retiro, km_retiro, motivo,
                       nuevo_estado="disponible"):
    """Retira un neumático de su posición actual."""
    conn = get_connection()

    # Encontrar la instalación activa
    inst = conn.execute("""
        SELECT * FROM instalaciones_neumaticos
        WHERE neumatico_id=? AND fecha_retiro IS NULL
    """, (neumatico_id,)).fetchone()
    if not inst:
        conn.close()
        return False, "El neumático no está instalado actualmente."

    # Calcular km recorridos en esa posición
    km_recorridos = max(0, km_retiro - inst["km_instalacion"])

    # Cerrar la instalación
    conn.execute("""UPDATE instalaciones_neumaticos
        SET fecha_retiro=?, km_retiro=?, motivo_retiro=?
        WHERE id=?""", (fecha_retiro, km_retiro, motivo, inst["id"]))

    # Actualizar neumático: sumar km al acumulado y resetear km actual
    conn.execute("""UPDATE neumaticos
        SET km_acumulados = km_acumulados + ?,
            km_actuales_pos = 0,
            estado = ?
        WHERE id=?""", (km_recorridos, nuevo_estado, neumatico_id))

    # Si es reencauche, incrementar contador
    if nuevo_estado == "reencauche":
        conn.execute("UPDATE neumaticos SET reencauches = reencauches + 1 WHERE id=?",
                     (neumatico_id,))

    conn.commit()
    conn.close()
    return True, f"Neumático retirado. {km_recorridos:.0f} km en esa posición."


def obtener_neumaticos_vehiculo(vehiculo_id):
    """Devuelve los neumáticos actualmente instalados en un vehículo, por posición."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT i.*, n.codigo, n.marca, n.modelo, n.medida, n.km_acumulados,
               n.reencauches, n.profundidad_mm, n.dot
        FROM instalaciones_neumaticos i
        JOIN neumaticos n ON n.id = i.neumatico_id
        WHERE i.vehiculo_id = ? AND i.fecha_retiro IS NULL
        ORDER BY i.posicion
    """, (vehiculo_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def historial_neumatico(neumatico_id):
    """Devuelve toda la historia de un neumático: instalaciones, retiros, km."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT i.*, v.patente, v.marca as veh_marca, v.modelo as veh_modelo
        FROM instalaciones_neumaticos i
        JOIN vehiculos v ON v.id = i.vehiculo_id
        WHERE i.neumatico_id = ?
        ORDER BY i.fecha_instalacion DESC
    """, (neumatico_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def rotar_neumatico(neumatico_id, vehiculo_id, nueva_posicion, fecha, km_vehiculo):
    """
    Mueve un neumático de su posición actual a otra posición del MISMO vehículo,
    en una sola operación. Cierra la instalación vieja (sumando los km recorridos)
    y abre una nueva en el destino. La posición destino debe estar libre.

    Esto es lo que pasa cuando, en el plano, se arrastra una cubierta de una
    rueda a otra rueda vacía: para el operario es un gesto, acá es rotación.
    """
    conn = get_connection()

    # Instalación activa (de dónde sale)
    inst = conn.execute("""
        SELECT * FROM instalaciones_neumaticos
        WHERE neumatico_id=? AND fecha_retiro IS NULL
    """, (neumatico_id,)).fetchone()
    if not inst:
        conn.close()
        return False, "El neumático no está instalado, no se puede rotar."

    pos_origen = inst["posicion"]
    if pos_origen == nueva_posicion:
        conn.close()
        return False, "El neumático ya está en esa posición."

    # La posición destino debe estar libre
    ocupada = conn.execute("""
        SELECT id FROM instalaciones_neumaticos
        WHERE vehiculo_id=? AND posicion=? AND fecha_retiro IS NULL
    """, (vehiculo_id, nueva_posicion)).fetchone()
    if ocupada:
        conn.close()
        return False, f"La posición {nueva_posicion} ya está ocupada. Movela o sacala primero."

    # Km recorridos en la posición de origen
    km_recorridos = max(0, km_vehiculo - inst["km_instalacion"])

    # Cerrar la instalación vieja (motivo: rotación)
    conn.execute("""
        UPDATE instalaciones_neumaticos
        SET fecha_retiro=?, km_retiro=?, motivo_retiro='rotación'
        WHERE id=?
    """, (fecha, km_vehiculo, inst["id"]))

    # Sumar los km al acumulado del neumático (sigue instalado, no cambia estado)
    conn.execute("""
        UPDATE neumaticos
        SET km_acumulados = km_acumulados + ?, km_actuales_pos = 0
        WHERE id=?
    """, (km_recorridos, neumatico_id))

    # Abrir la nueva instalación en el destino
    conn.execute("""
        INSERT INTO instalaciones_neumaticos
        (neumatico_id, vehiculo_id, posicion, fecha_instalacion, km_instalacion)
        VALUES (?,?,?,?,?)
    """, (neumatico_id, vehiculo_id, nueva_posicion, fecha, km_vehiculo))

    conn.commit()
    conn.close()
    return True, f"Rotado de {pos_origen} a {nueva_posicion} ({km_recorridos:.0f} km en la posición anterior)."


# ── Estado del neumático (% de vida útil, semáforo gradual) ────────────────

def estado_neumaticos_vehiculo(vehiculo_id):
    """
    Para cada neumático instalado, calcula:
      - km recorridos en esta posición (desde instalación)
      - km totales (acumulado + actual posición)
      - % de uso (0 a 100+)
      - estado gradual:
          'optimo'    → 0-50%   (verde brillante)
          'bueno'     → 50-70%  (verde claro)
          'regular'   → 70-85%  (amarillo)
          'atencion'  → 85-100% (naranja)
          'vencido'   → >100%   (rojo)

    Usa la vida_util_km de la configuración del modelo.
    """
    config = obtener_config_neumaticos_vehiculo(vehiculo_id)
    if not config:
        return None

    vida_util = config["vida_util_km"] or 100000
    km_actual_veh = km_actual_vehiculo(vehiculo_id)
    instalados = obtener_neumaticos_vehiculo(vehiculo_id)

    resultado = []
    for n in instalados:
        # KM recorridos en la posición actual
        km_en_posicion = max(0, km_actual_veh - n["km_instalacion"])
        # KM totales del neumático (anteriores + actual)
        km_totales = n["km_acumulados"] + km_en_posicion
        # % de vida útil consumida
        porcentaje = (km_totales / vida_util) * 100 if vida_util else 0
        # Estado gradual
        if porcentaje >= 100:
            estado = "vencido"
        elif porcentaje >= 85:
            estado = "atencion"
        elif porcentaje >= 70:
            estado = "regular"
        elif porcentaje >= 50:
            estado = "bueno"
        else:
            estado = "optimo"

        resultado.append({
            **n,
            "posicion_nombre": NOMBRE_POSICIONES.get(n["posicion"], n["posicion"]),
            "km_en_posicion": round(km_en_posicion, 0),
            "km_totales": round(km_totales, 0),
            "porcentaje_uso": round(porcentaje, 1),
            "porcentaje_visual": min(100, round(porcentaje, 1)),  # tope visual 100%
            "estado_grad": estado,
            "vida_util_km": vida_util,
            "km_restantes": max(0, vida_util - km_totales),
        })

    # Llenar las posiciones vacías (sin neumático asignado)
    posiciones_ocupadas = {n["posicion"] for n in resultado}
    todas_posiciones = config["posiciones"]
    for pos in todas_posiciones:
        if pos not in posiciones_ocupadas:
            resultado.append({
                "posicion": pos,
                "posicion_nombre": NOMBRE_POSICIONES.get(pos, pos),
                "vacia": True,
            })

    # Ordenar por posición canónica
    orden_pos = {p: i for i, p in enumerate(todas_posiciones)}
    resultado.sort(key=lambda x: orden_pos.get(x["posicion"], 99))

    return {
        "configuracion": config["configuracion"],
        "medida": config["medida"],
        "vida_util_km": vida_util,
        "presion_dir": config["presion_dir"],
        "presion_trac": config["presion_trac"],
        "verificado": config.get("verificado", 1),
        "neumaticos": resultado,
        "km_actual_vehiculo": km_actual_veh,
    }


# ════════════════════════════════════════════════════════════════════════════
#  ÓRDENES DE TRABAJO (OT)
# ════════════════════════════════════════════════════════════════════════════

def crear_ot(vehiculo_id, fecha_apertura, km=0, conductor="", procedencia="",
             observaciones="", items=None, ot_grupo=None):
    """
    Crea una OT con sus items.
    items: lista de dicts [{descripcion, tipo, costo}]
    ot_grupo: si es un coche más de otra OT, el número de la OT principal.
    """
    conn = get_connection()
    cur = conn.cursor()
    if ot_grupo:
        cur.execute("""
            INSERT INTO ordenes_trabajo
                (vehiculo_id, fecha_apertura, km, conductor, procedencia, observaciones, ot_grupo)
            VALUES (?,?,?,?,?,?,?)
        """, (vehiculo_id, fecha_apertura, km, conductor, procedencia, observaciones, ot_grupo))
    else:
        cur.execute("""
            INSERT INTO ordenes_trabajo
                (vehiculo_id, fecha_apertura, km, conductor, procedencia, observaciones)
            VALUES (?,?,?,?,?,?)
        """, (vehiculo_id, fecha_apertura, km, conductor, procedencia, observaciones))
    ot_id = cur.lastrowid

    if items:
        for it in items:
            cur.execute("""INSERT INTO ot_items
                (ot_id, descripcion, tipo, estado, costo)
                VALUES (?,?,?,?,?)""",
                (ot_id, it["descripcion"], it.get("tipo", "control"),
                 it.get("estado", "pendiente"), it.get("costo", 0)))
    conn.commit()
    # Cada trabajo con su fecha y de dónde vino (para verlos separados por día)
    try:
        import ot_unica
        org = ot_unica.origen_de(procedencia)
        conn.execute("""UPDATE ot_items SET fecha=?, origen=?, reportado_por=?
                        WHERE ot_id=? AND COALESCE(fecha,'')=''""",
                     (fecha_apertura, org, conductor if org == "chofer" else "", ot_id))
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
    conn.close()
    try:
        from integraciones import avisar
        avisar("ot.abierta", ot_id=ot_id)
    except Exception:
        pass
    return ot_id


def obtener_ot(ot_id):
    conn = get_connection()
    ot = conn.execute("""
        SELECT o.*, v.patente, v.marca, v.modelo, v.n_interno
        FROM ordenes_trabajo o
        JOIN vehiculos v ON v.id = o.vehiculo_id
        WHERE o.id=?
    """, (ot_id,)).fetchone()
    if not ot:
        conn.close()
        return None
    try:
        items = conn.execute("""
            SELECT * FROM ot_items WHERE ot_id=? ORDER BY COALESCE(fecha,''), id
        """, (ot_id,)).fetchall()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        items = conn.execute("SELECT * FROM ot_items WHERE ot_id=? ORDER BY id", (ot_id,)).fetchall()
    ot = dict(ot)
    ot["items"] = [dict(i) for i in items]
    # Los materiales de cada trabajo y los otros coches de la OT
    try:
        import ot_materiales as om
        mats = om.materiales_de_items(conn, [i["id"] for i in ot["items"]])
        for i in ot["items"]:
            i["materiales"] = mats.get(i["id"], [])
        ids = om.ids_grupo(conn, ot_id)
        ot["numero"] = ids[0] if ids else ot_id
        ot["grupo"] = om.miembros(conn, ids)
    except Exception:
        for i in ot["items"]:
            i.setdefault("materiales", [])
        ot["numero"] = ot_id
        ot["grupo"] = []
    conn.close()
    # Quién hizo cada ítem (por número del personal de taller)
    try:
        import personal_taller
        gente = personal_taller.asignaciones([i["id"] for i in ot["items"]])
        for i in ot["items"]:
            i["personal"] = gente.get(i["id"], [])
    except Exception:
        for i in ot["items"]:
            i.setdefault("personal", [])
    return ot


def _orden_urgencia_horario(ot):
    """Clave de orden para priorizar OTs por horario de salida.
    Las que tienen horario van primero (más temprano = más urgente);
    las sin horario van al final."""
    h = (ot.get("horario_salida") or "").strip()
    if h and ":" in h:
        try:
            hh, mm = h.split(":")
            return (0, int(hh) * 60 + int(mm))  # 0 = tiene horario, ordenado por minutos del día
        except (ValueError, TypeError):
            pass
    return (1, 0)  # 1 = sin horario, va al final


def obtener_ots(estado=None, vehiculo_id=None, desde=None, hasta=None, solo_activas=False):
    """Lista OTs con filtros opcionales y conteo de items.
    solo_activas: las que no están cerradas (el tablero no necesita la historia)."""
    conn = get_connection()
    q = """
        SELECT o.*, v.patente, v.marca, v.modelo, v.n_interno, v.horario_salida,
            (SELECT COUNT(*) FROM ot_items WHERE ot_id=o.id) AS total_items,
            (SELECT COUNT(*) FROM ot_items WHERE ot_id=o.id AND estado='completado') AS items_completados,
            (SELECT MAX(fecha) FROM ot_items WHERE ot_id=o.id) AS ultima_fecha,
            -- lo de los ítems más lo que se sacó del depósito para esta OT
            COALESCE((SELECT SUM(costo) FROM ot_items WHERE ot_id=o.id), 0)
              + COALESCE((SELECT SUM(m.cantidad * m.costo_unitario) FROM repuestos_movimientos m
                          WHERE m.ot_id=o.id AND m.tipo='salida'), 0) AS costo_total
        FROM ordenes_trabajo o
        JOIN vehiculos v ON v.id = o.vehiculo_id
        WHERE 1=1
    """
    params = []
    if estado:
        q += " AND o.estado=?"; params.append(estado)
    if solo_activas:
        q += " AND COALESCE(o.estado,'') <> 'cerrada'"
    if vehiculo_id:
        q += " AND o.vehiculo_id=?"; params.append(vehiculo_id)
    if desde:
        q += " AND o.fecha_apertura >= ?"; params.append(desde)
    if hasta:
        q += " AND o.fecha_apertura <= ?"; params.append(hasta)
    q += " ORDER BY o.fecha_apertura DESC, o.id DESC"
    rows = conn.execute(q, params).fetchall()
    conn.close()
    salida = [dict(r) for r in rows]
    # El número que ve la gente: el de la OT principal si es un coche agregado
    for o in salida:
        o["numero"] = o.get("ot_grupo") or o["id"]
    return salida


def agregar_item_ot(ot_id, descripcion, tipo="control", costo=0, observaciones="", origen="taller", reportado_por=""):
    conn = get_connection()
    cur = conn.execute("""INSERT INTO ot_items
        (ot_id, descripcion, tipo, costo, observaciones)
        VALUES (?,?,?,?,?)""",
        (ot_id, descripcion, tipo, costo, observaciones))
    iid = cur.lastrowid
    conn.commit()
    try:
        conn.execute("UPDATE ot_items SET fecha=?, origen=?, reportado_por=? WHERE id=?",
                     (hoy(), origen, reportado_por or "", iid))
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
    conn.close()
    return iid


def actualizar_item_ot(item_id, **kwargs):
    if not kwargs:
        return
    # Si se marca como completado, registrar fecha
    if kwargs.get("estado") == "completado" and "fecha_completado" not in kwargs:
        from datetime import date
        kwargs["fecha_completado"] = hoy()
    campos = ", ".join(f"{k}=?" for k in kwargs.keys())
    valores = list(kwargs.values()) + [item_id]
    conn = get_connection()
    conn.execute(f"UPDATE ot_items SET {campos} WHERE id=?", valores)
    conn.commit()

    # Si el item quedó completado y es CORRECTIVO, espejar al módulo de correctivos
    if kwargs.get("estado") == "completado":
        item = conn.execute("""
            SELECT i.*, o.vehiculo_id, o.km, o.id AS ot_id
            FROM ot_items i JOIN ordenes_trabajo o ON o.id = i.ot_id
            WHERE i.id=?""", (item_id,)).fetchone()
        if item and item["tipo"] == "correctivo":
            # Verificar que no esté ya espejado (busca por descripción + ot_id en observaciones)
            marca_espejo = f"[OT#{item['ot_id']}-item{item_id}]"
            ya_existe = conn.execute("""
                SELECT id FROM correctivos WHERE observaciones LIKE ?
            """, (f"%{marca_espejo}%",)).fetchone()
            if not ya_existe:
                conn.execute("""
                    INSERT INTO correctivos
                        (vehiculo_id, fecha, km, tipo_falla, descripcion,
                         reparacion, costo, taller, estado, observaciones)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    item["vehiculo_id"],
                    kwargs.get("fecha_completado") or item["fecha_completado"],
                    item["km"] or 0,
                    "OT correctivo",  # tipo_falla genérico
                    item["descripcion"],
                    item["descripcion"],
                    item["costo"] or 0,
                    "Taller propio",
                    "completado",
                    f"Generado automáticamente desde OT {marca_espejo}",
                ))
                conn.commit()

    conn.close()

    # Si es una tarea del plan (un cambio de aceite, por ejemplo) y quedó
    # completada, se carga sola en el preventivo; si se des-completa, se saca.
    if "estado" in kwargs or "tareas_plan" in kwargs or "descripcion" in kwargs:
        try:
            import plan_preventivo
            plan_preventivo.sincronizar_item(item_id)
        except Exception:
            pass


def eliminar_item_ot(item_id):
    try:
        import plan_preventivo
        plan_preventivo.al_borrar_items([int(item_id)])
    except Exception:
        pass
    try:
        import personal_taller
        personal_taller.al_borrar_items([int(item_id)])
    except Exception:
        pass
    conn = get_connection()
    # El correctivo que se generó solo al completar este ítem se va con él
    conn.execute("DELETE FROM correctivos WHERE observaciones LIKE ?", (f"%-item{int(item_id)}]%",))
    try:
        import ot_materiales
        ot_materiales.borrar_de_items(conn, [int(item_id)])
    except Exception:
        pass
    conn.execute("DELETE FROM ot_items WHERE id=?", (item_id,))
    conn.commit()
    conn.close()


# Lo que es de la OT entera (vale para todos sus coches). El km y el chofer
# son de cada coche.
CAMPOS_DE_TODA_LA_OT = ("estado", "fecha_cierre", "procedencia", "observaciones")


def _ids_de_la_ot(conn, ot_id):
    try:
        import ot_materiales
        return ot_materiales.ids_grupo(conn, ot_id) or [ot_id]
    except Exception:
        return [ot_id]


def actualizar_ot(ot_id, **kwargs):
    if not kwargs:
        return
    conn = get_connection()
    todos = {k: v for k, v in kwargs.items() if k in CAMPOS_DE_TODA_LA_OT}
    propios = {k: v for k, v in kwargs.items() if k not in CAMPOS_DE_TODA_LA_OT}
    ids = _ids_de_la_ot(conn, ot_id) if todos else [ot_id]
    if todos:
        campos = ", ".join(f"{k}=?" for k in todos.keys())
        for i in ids:
            conn.execute(f"UPDATE ordenes_trabajo SET {campos} WHERE id=?", list(todos.values()) + [i])
    if propios:
        campos = ", ".join(f"{k}=?" for k in propios.keys())
        conn.execute(f"UPDATE ordenes_trabajo SET {campos} WHERE id=?", list(propios.values()) + [ot_id])
    conn.commit()
    conn.close()
    try:
        import plan_preventivo
        for i in ids:
            if kwargs.get("estado") == "cerrada":
                plan_preventivo.al_cerrar_ot(i)
            elif kwargs.get("estado") in ("abierta", "en_proceso"):
                plan_preventivo.al_reabrir_ot(i)
    except Exception:
        pass
    if kwargs.get("estado") == "cerrada":
        try:
            from integraciones import avisar
            for i in ids:
                avisar("ot.cerrada", ot_id=i)
        except Exception:
            pass


def nombres_de_choferes():
    """Nombres de chofer para elegir al escribir: los choferes que tienen
    usuario (corporativos y de línea), los de las OTs, los tripulantes del
    tráfico y los de los sobres de combustible. Sin repetir a la misma
    persona escrita distinto ("ALVARENGA, CESAR" y "Cesar Alvarenga" son la
    misma): manda la forma del usuario, que es la que usan sus cargas."""
    import unicodedata

    def clave(t):
        t = unicodedata.normalize("NFD", str(t or "")).encode("ascii", "ignore").decode().upper()
        partes = [x for x in "".join(ch if ch.isalnum() else " " for ch in t).split() if x]
        return " ".join(sorted(partes))

    consultas = [
        # Los choferes con usuario primero: es el nombre con el que cargan
        """SELECT nombre AS n FROM usuarios WHERE rol IN ('chofer_corp', 'chofer')
           AND COALESCE(activo, 1) = 1 ORDER BY nombre""",
        """SELECT conductor AS n FROM ordenes_trabajo WHERE COALESCE(conductor,'') <> ''
           GROUP BY conductor ORDER BY COUNT(*) DESC""",
        "SELECT nombre AS n FROM trafico_tripulantes ORDER BY nombre",
        "SELECT chofer AS n FROM comb_sobres WHERE COALESCE(chofer,'') <> '' GROUP BY chofer ORDER BY COUNT(*) DESC",
    ]
    filas = []
    conn = get_connection()
    try:
        for sql in consultas:
            try:
                filas += [r["n"] for r in conn.execute(sql).fetchall()]
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
    finally:
        conn.close()
    vistos, salida = set(), []
    for n in filas:
        n = " ".join(str(n or "").split())
        k = clave(n)
        if len(k) < 3 or k in vistos:
            continue
        vistos.add(k)
        salida.append(n)
    return salida[:2000]


def cerrar_ot(ot_id, fecha_cierre=None):
    """Marca una OT como cerrada y BORRA sus fotos (ya no se necesitan)."""
    from datetime import date
    fecha = fecha_cierre or hoy()
    conn = get_connection()
    ids = _ids_de_la_ot(conn, ot_id)     # todos los coches de la OT
    for i in ids:
        conn.execute("""UPDATE ordenes_trabajo
            SET estado='cerrada', fecha_cierre=? WHERE id=?""", (fecha, i))
        # Borrar las fotos adjuntas: ya se resolvió, no ocupan más espacio
        conn.execute("DELETE FROM ot_fotos WHERE ot_id=?", (i,))
    conn.commit()
    conn.close()
    # Si el coche había entrado por un turno del preventivo, queda cumplido
    try:
        import plan_preventivo
        for i in ids:
            plan_preventivo.al_cerrar_ot(i)
    except Exception:
        pass
    try:
        from integraciones import avisar
        for i in ids:
            avisar("ot.cerrada", ot_id=i)
    except Exception:
        pass


def eliminar_ot(ot_id):
    """Borra la OT con todo lo que colgaba de ella, esté en la fase que esté
    (abierta, en proceso, cerrada, en Compras, presupuestada, en camino o
    entregada): fotos, ítems, la foto de entrega de Compras y los correctivos
    que se generaron solos al completar sus ítems correctivos (si no, quedaban
    fallas sueltas de una OT que ya no existe y seguían contando en los
    reportes). Los movimientos de stock de repuestos no se tocan: lo que salió
    del depósito salió, aunque se borre la OT. Lo que la OT había cargado en el
    preventivo se saca (y el turno, si lo tenía, vuelve a quedar agendado)."""
    try:
        import plan_preventivo
        plan_preventivo.al_borrar_ot(ot_id)
    except Exception:
        pass
    try:
        import personal_taller
        personal_taller.al_borrar_ot(ot_id)
    except Exception:
        pass
    conn = get_connection()
    conn.execute("DELETE FROM ot_fotos WHERE ot_id=?", (ot_id,))
    try:
        conn.execute("DELETE FROM compras_evidencia WHERE ot_id=?", (ot_id,))
    except Exception:
        pass
    conn.execute("DELETE FROM correctivos WHERE observaciones LIKE ?", (f"%[OT#{ot_id}-item%",))
    try:
        conn.execute("DELETE FROM ot_materiales WHERE ot_id=?", (ot_id,))
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
    conn.execute("DELETE FROM ot_items WHERE ot_id=?", (ot_id,))
    # Si era la OT principal de varios coches, el siguiente pasa a serlo
    # (si no, los demás coches quedarían colgando de una OT que no existe)
    try:
        hijos = [r["id"] for r in conn.execute(
            "SELECT id FROM ordenes_trabajo WHERE ot_grupo=? ORDER BY id", (ot_id,)).fetchall()]
        if hijos:
            conn.execute("UPDATE ordenes_trabajo SET ot_grupo=NULL WHERE id=?", (hijos[0],))
            for h in hijos[1:]:
                conn.execute("UPDATE ordenes_trabajo SET ot_grupo=? WHERE id=?", (hijos[0], h))
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
    conn.execute("DELETE FROM ordenes_trabajo WHERE id=?", (ot_id,))
    conn.commit()
    conn.close()


def eliminar_ot_completa(ot_id):
    """Borra la OT con todos sus coches."""
    conn = get_connection()
    ids = _ids_de_la_ot(conn, ot_id)
    conn.close()
    for i in reversed(ids):       # los agregados primero, la principal al final
        eliminar_ot(i)
    return ids


# ─── Fotos adjuntas a las OTs (se borran al cerrar la OT) ───────────────────
def agregar_foto_ot(ot_id, datos_base64, nombre=""):
    """Guarda una foto (comprimida, en base64) asociada a una OT."""
    from datetime import datetime
    conn = get_connection()
    conn.execute(
        "INSERT INTO ot_fotos (ot_id, datos, nombre, fecha) VALUES (?,?,?,?)",
        (ot_id, datos_base64, nombre, ahora_iso())
    )
    conn.commit()
    conn.close()


def obtener_fotos_ot(ot_id, incluir_datos=True):
    """Devuelve las fotos de una OT. Si incluir_datos=False, solo metadatos."""
    conn = get_connection()
    if incluir_datos:
        rows = conn.execute(
            "SELECT id, ot_id, datos, nombre, fecha FROM ot_fotos WHERE ot_id=? ORDER BY id",
            (ot_id,)).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, ot_id, nombre, fecha FROM ot_fotos WHERE ot_id=? ORDER BY id",
            (ot_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def contar_fotos_ot(ot_id):
    conn = get_connection()
    n = conn.execute("SELECT COUNT(*) c FROM ot_fotos WHERE ot_id=?", (ot_id,)).fetchone()["c"]
    conn.close()
    return n


def eliminar_foto_ot(foto_id):
    conn = get_connection()
    conn.execute("DELETE FROM ot_fotos WHERE id=?", (foto_id,))
    conn.commit()
    conn.close()


# ════════════════════════════════════════════════════════════════════════════
#  CUBIERTAS AUXILIARES (TRUCKY)
# ════════════════════════════════════════════════════════════════════════════

def asignar_trucky(vehiculo_id, neumatico_id, fecha_asignacion, km_asignacion=0,
                    observaciones=""):
    """Asigna una cubierta como trucky (auxiliar a bordo) de un vehículo."""
    conn = get_connection()
    # Verificar que el neumático esté disponible
    n = conn.execute("SELECT estado FROM neumaticos WHERE id=?",
                      (neumatico_id,)).fetchone()
    if not n or n["estado"] != "disponible":
        conn.close()
        return False, "El neumático no está disponible."

    conn.execute("""INSERT INTO truckies
        (vehiculo_id, neumatico_id, fecha_asignacion, km_asignacion, observaciones)
        VALUES (?,?,?,?,?)""",
        (vehiculo_id, neumatico_id, fecha_asignacion, km_asignacion, observaciones))
    # Marcar el neumático como "trucky" (a bordo pero no instalado)
    conn.execute("UPDATE neumaticos SET estado='trucky' WHERE id=?", (neumatico_id,))
    conn.commit()
    conn.close()
    return True, "Trucky asignado."


def obtener_truckies_vehiculo(vehiculo_id):
    """Devuelve las cubiertas auxiliares actualmente a bordo del vehículo."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT t.*, n.codigo, n.marca, n.modelo, n.medida, n.km_acumulados, n.reencauches
        FROM truckies t
        JOIN neumaticos n ON n.id = t.neumatico_id
        WHERE t.vehiculo_id = ? AND t.fecha_uso IS NULL
        ORDER BY t.fecha_asignacion DESC
    """, (vehiculo_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def usar_trucky(trucky_id, fecha_uso, km_uso, motivo=""):
    """Marca una trucky como usada (ya no está a bordo)."""
    conn = get_connection()
    t = conn.execute("SELECT neumatico_id FROM truckies WHERE id=?",
                      (trucky_id,)).fetchone()
    if not t:
        conn.close()
        return False, "Trucky no encontrada."
    conn.execute("""UPDATE truckies
        SET fecha_uso=?, km_uso=?, motivo_uso=? WHERE id=?""",
        (fecha_uso, km_uso, motivo, trucky_id))
    # Devolver el neumático a "disponible"
    conn.execute("UPDATE neumaticos SET estado='disponible' WHERE id=?",
                  (t["neumatico_id"],))
    conn.commit()
    conn.close()
    return True, "Trucky marcada como usada."


def retirar_trucky(trucky_id):
    """Saca una trucky del vehículo sin usar (vuelve al inventario disponible)."""
    return usar_trucky(trucky_id, "", 0, "retirada del coche")


# ════════════════════════════════════════════════════════════════════════════
#  REPORTE GERENCIAL
# ════════════════════════════════════════════════════════════════════════════

def reporte_gerencial(desde, hasta):
    """
    Genera un resumen gerencial de toda la flota entre dos fechas:
      - Cantidad de OTs, items por tipo, costos
      - Mantenimientos preventivos hechos
      - Correctivos
      - Cambios de neumáticos
      - Top vehículos por costo
      - Documentos por vencer
    """
    conn = get_connection()

    # OTs en el período
    ots = conn.execute("""
        SELECT o.*, v.patente, v.n_interno,
            (SELECT SUM(costo) FROM ot_items WHERE ot_id=o.id) AS costo_total,
            (SELECT COUNT(*) FROM ot_items WHERE ot_id=o.id) AS items_total,
            (SELECT COUNT(*) FROM ot_items WHERE ot_id=o.id AND estado='completado') AS items_completados
        FROM ordenes_trabajo o
        JOIN vehiculos v ON v.id = o.vehiculo_id
        WHERE o.fecha_apertura BETWEEN ? AND ?
    """, (desde, hasta)).fetchall()

    # Items por tipo
    items_por_tipo = conn.execute("""
        SELECT i.tipo, COUNT(*) AS cant, COALESCE(SUM(i.costo),0) AS costo
        FROM ot_items i
        JOIN ordenes_trabajo o ON o.id = i.ot_id
        WHERE o.fecha_apertura BETWEEN ? AND ?
        GROUP BY i.tipo
    """, (desde, hasta)).fetchall()

    # Mantenimientos preventivos realizados
    preventivos = conn.execute("""
        SELECT COUNT(*) AS cant, COALESCE(SUM(costo),0) AS costo
        FROM mantenimientos_realizados
        WHERE fecha BETWEEN ? AND ? AND COALESCE(origen, 'manual') <> 'inicial'
    """, (desde, hasta)).fetchone()

    # Correctivos en el período
    correctivos = conn.execute("""
        SELECT COUNT(*) AS cant, COALESCE(SUM(costo),0) AS costo
        FROM correctivos
        WHERE fecha BETWEEN ? AND ?
    """, (desde, hasta)).fetchone()

    # Cambios de neumáticos (retiros)
    neumaticos = conn.execute("""
        SELECT COUNT(*) AS cant
        FROM instalaciones_neumaticos
        WHERE fecha_retiro BETWEEN ? AND ?
    """, (desde, hasta)).fetchone()

    # Top vehículos por costo total (OT + preventivo + correctivo)
    top_vehiculos = conn.execute("""
        SELECT v.id, v.patente, v.n_interno, v.marca, v.modelo,
            (COALESCE((SELECT SUM(costo) FROM ot_items i JOIN ordenes_trabajo o ON o.id=i.ot_id
                       WHERE o.vehiculo_id=v.id AND o.fecha_apertura BETWEEN ? AND ?), 0) +
             COALESCE((SELECT SUM(costo) FROM mantenimientos_realizados
                       WHERE vehiculo_id=v.id AND fecha BETWEEN ? AND ?), 0) +
             COALESCE((SELECT SUM(costo) FROM correctivos
                       WHERE vehiculo_id=v.id AND fecha BETWEEN ? AND ?), 0)) AS costo_total
        FROM vehiculos v
        WHERE v.activo=1
        ORDER BY costo_total DESC
        LIMIT 10
    """, (desde, hasta, desde, hasta, desde, hasta)).fetchall()

    # Documentos próximos a vencer (30 días) o vencidos
    docs_proximos = conn.execute("""
        SELECT d.tipo, d.nombre, d.fecha_vencimiento, v.patente,
            CAST(julianday(d.fecha_vencimiento) - julianday('now') AS INTEGER) AS dias_restantes
        FROM documentos d
        JOIN vehiculos v ON v.id = d.vehiculo_id
        WHERE v.activo=1
          AND d.reemplazado_por IS NULL
          AND julianday(d.fecha_vencimiento) - julianday('now') <= 30
        ORDER BY d.fecha_vencimiento ASC
        LIMIT 20
    """).fetchall()

    conn.close()

    # Costos
    costo_ots = sum(o["costo_total"] or 0 for o in ots)
    costo_prev = preventivos["costo"] or 0
    costo_corr = correctivos["costo"] or 0

    # ─── Datos adicionales para las páginas técnicas del PDF ──────────────
    conn2 = get_connection()

    # 1. Detalle de cada OT con sus items. Todos los ítems en una sola
    #    consulta y se reparten por OT (antes era una consulta por cada OT).
    items_por_ot = {}
    ids_ots = [o["id"] for o in ots]
    if ids_ots:
        marcas = ",".join("?" * len(ids_ots))
        for i in conn2.execute(f"SELECT * FROM ot_items WHERE ot_id IN ({marcas}) ORDER BY ot_id, id",
                               tuple(ids_ots)).fetchall():
            items_por_ot.setdefault(i["ot_id"], []).append(dict(i))
    ots_detalle = []
    for o in ots:
        d = dict(o)
        d["items"] = items_por_ot.get(o["id"], [])
        ots_detalle.append(d)

    # 2. Técnicos involucrados (de los items de OT del período)
    tecnicos_raw = conn2.execute("""
        SELECT i.tecnico,
               COUNT(*) AS total,
               SUM(CASE WHEN i.tipo='preventivo' THEN 1 ELSE 0 END) AS preventivos,
               SUM(CASE WHEN i.tipo='correctivo' THEN 1 ELSE 0 END) AS correctivos,
               COALESCE(SUM(i.costo),0) AS costo
        FROM ot_items i
        JOIN ordenes_trabajo o ON o.id = i.ot_id
        WHERE o.fecha_apertura BETWEEN ? AND ?
          AND i.tecnico IS NOT NULL AND TRIM(i.tecnico) != ''
        GROUP BY i.tecnico
        ORDER BY total DESC
    """, (desde, hasta)).fetchall()
    tecnicos = [{"nombre": t["tecnico"], "total": t["total"],
                 "preventivos": t["preventivos"], "correctivos": t["correctivos"],
                 "costo": t["costo"]} for t in tecnicos_raw]
    # Con los números del personal: cada persona por separado (si un trabajo
    # lo hicieron dos, cuenta para los dos y el costo se reparte)
    try:
        import personal_taller
        tecnicos = personal_taller.tecnicos_para_gerencial(desde, hasta)
    except Exception:
        pass

    # 3. Desglose de costos por vehículo y tipo (solo los que tienen gasto)
    desglose = conn2.execute("""
        SELECT v.patente, v.n_interno,
            COALESCE(SUM(CASE WHEN i.tipo='preventivo' THEN i.costo ELSE 0 END),0) AS preventivo,
            COALESCE(SUM(CASE WHEN i.tipo='correctivo' THEN i.costo ELSE 0 END),0) AS correctivo,
            COALESCE(SUM(CASE WHEN i.tipo='neumaticos' THEN i.costo ELSE 0 END),0) AS neumaticos,
            COALESCE(SUM(CASE WHEN i.tipo IN ('control','otro') THEN i.costo ELSE 0 END),0) AS otro,
            COALESCE(SUM(i.costo),0) AS total
        FROM ot_items i
        JOIN ordenes_trabajo o ON o.id = i.ot_id
        JOIN vehiculos v ON v.id = o.vehiculo_id
        WHERE o.fecha_apertura BETWEEN ? AND ?
        GROUP BY v.id
        HAVING COALESCE(SUM(i.costo),0) > 0
        ORDER BY total DESC
    """, (desde, hasta)).fetchall()
    desglose_por_vehiculo = [dict(d) for d in desglose]

    conn2.close()

    return {
        "desde": desde, "hasta": hasta,
        "ots": [dict(o) for o in ots],
        "items_por_tipo": [dict(i) for i in items_por_tipo],
        "preventivos_count": preventivos["cant"],
        "preventivos_costo": costo_prev,
        "correctivos_count": correctivos["cant"],
        "correctivos_costo": costo_corr,
        "cambios_neumaticos": neumaticos["cant"],
        "top_vehiculos": [dict(t) for t in top_vehiculos if (t["costo_total"] or 0) > 0],
        "docs_proximos": [dict(d) for d in docs_proximos],
        "costo_total": costo_ots + costo_prev + costo_corr,
        "costo_ots": costo_ots,
        # Datos para páginas técnicas:
        "ots_detalle": ots_detalle,
        "tecnicos": tecnicos,
        "desglose_por_vehiculo": desglose_por_vehiculo,
    }


# ════════════════════════════════════════════════════════════════════════════
#  USUARIOS Y AUTENTICACIÓN
# ════════════════════════════════════════════════════════════════════════════
import hashlib
import secrets

def _hash_password(password, salt=None):
    """Hashea una contraseña con PBKDF2 + salt (seguro)."""
    if salt is None:
        salt = secrets.token_hex(16)
    pwd_hash = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'),
                                    salt.encode('utf-8'), 100000)
    return f"{salt}${pwd_hash.hex()}"

def _verificar_password(password, password_hash):
    """Verifica una contraseña contra su hash almacenado."""
    try:
        salt, _ = password_hash.split('$', 1)
        return _hash_password(password, salt) == password_hash
    except (ValueError, AttributeError):
        return False


def crear_usuario(usuario, password, nombre="", rol="taller", secciones="", agencia_id=None):
    """Crea un nuevo usuario. Las secciones solo cuentan para el rol Taller:
    vacío es acceso completo."""
    from permisos import a_texto
    conn = get_connection()
    try:
        conn.execute("""INSERT INTO usuarios (usuario, nombre, password_hash, rol, secciones)
                        VALUES (?,?,?,?,?)""",
                     (usuario.lower().strip(), nombre.strip(),
                      _hash_password(password), rol,
                      a_texto(secciones) if rol == "taller" else ""))
        conn.commit()
        if rol == "agencia" and agencia_id:
            conn.execute("UPDATE usuarios SET agencia_id=? WHERE usuario=?", (int(agencia_id), usuario.lower().strip()))
            conn.commit()
        return True, "Usuario creado."
    except IntegrityError:
        return False, f"El usuario '{usuario}' ya existe."
    finally:
        conn.close()


def autenticar_usuario(usuario, password):
    """Verifica credenciales. Devuelve el usuario (dict) si son válidas, o None."""
    conn = get_connection()
    u = conn.execute("SELECT * FROM usuarios WHERE usuario=? AND activo=1",
                     (usuario.lower().strip(),)).fetchone()
    if u and _verificar_password(password, u["password_hash"]):
        # Registrar último acceso
        from datetime import datetime
        conn.execute("UPDATE usuarios SET ultimo_acceso=? WHERE id=?",
                     (ahora_iso(), u["id"]))
        conn.commit()
        conn.close()
        from permisos import desde_texto
        try:
            secs = desde_texto(u["secciones"])
        except Exception:
            secs = []
        try:
            ag = u["agencia_id"]
        except (KeyError, IndexError):
            ag = None
        return {"id": u["id"], "usuario": u["usuario"],
                "nombre": u["nombre"], "rol": u["rol"], "secciones": secs, "agencia_id": ag}
    conn.close()
    return None


def obtener_usuarios():
    conn = get_connection()
    rows = conn.execute("""SELECT id, usuario, nombre, rol, activo,
                           fecha_creacion, ultimo_acceso,
                           COALESCE(secciones, '') AS secciones,
                           COALESCE(borra_ots, 0) AS borra_ots,
                           COALESCE(edita_km, 0) AS edita_km, agencia_id FROM usuarios
                           ORDER BY usuario""").fetchall()
    nombres_ag = {}
    try:
        nombres_ag = {r["id"]: r["nombre"] for r in conn.execute("SELECT id, nombre FROM agencias").fetchall()}
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
    conn.close()
    from permisos import desde_texto
    salida = []
    for r in rows:
        d = dict(r)
        d["secciones"] = desde_texto(d.get("secciones"))
        d["borra_ots"] = 1 if (d.get("rol") == "admin" or d.get("borra_ots")) else 0
        d["edita_km"] = 1 if (d.get("rol") in ("admin", "taller") or d.get("edita_km")) else 0
        d["agencia"] = nombres_ag.get(d.get("agencia_id")) or ""
        salida.append(d)
    return salida


def puede_borrar_ots(uid, rol=None):
    """Si ese usuario puede eliminar órdenes de trabajo: administración
    siempre; el resto, solo si se lo habilitaron en el panel de Usuarios.
    Se lee de la base en cada pedido, así el cambio rige al instante."""
    if rol == "admin":
        return True
    if not uid:
        return False
    conn = get_connection()
    try:
        r = conn.execute("""SELECT rol, COALESCE(activo, 1) AS activo, COALESCE(borra_ots, 0) AS b
                            FROM usuarios WHERE id=?""", (uid,)).fetchone()
    except Exception:
        r = None
    conn.close()
    if not r or not r["activo"]:
        return False
    return r["rol"] == "admin" or bool(r["b"])


def puede_editar_km(uid, rol=None):
    """Si ese usuario puede corregir el kilometraje de un coche (el
    "Verificar km" de la OT): administración y taller siempre; el resto, solo
    si se lo habilitaron en el panel de Usuarios. Se lee de la base en cada
    pedido, así el cambio rige al instante."""
    if rol in ("admin", "taller"):
        return True
    if not uid:
        return False
    conn = get_connection()
    try:
        r = conn.execute("""SELECT rol, COALESCE(activo, 1) AS activo, COALESCE(edita_km, 0) AS k
                            FROM usuarios WHERE id=?""", (uid,)).fetchone()
    except Exception:
        r = None
    conn.close()
    if not r or not r["activo"]:
        return False
    return r["rol"] in ("admin", "taller") or bool(r["k"])


def secciones_de_usuario(uid):
    """Las secciones del usuario según la base, al momento: si el
    administrador se las cambia, rige desde el próximo clic, sin tener que
    volver a entrar."""
    from permisos import desde_texto
    conn = get_connection()
    try:
        r = conn.execute("SELECT COALESCE(secciones,'') AS s FROM usuarios WHERE id=?",
                         (uid,)).fetchone()
    except Exception:
        r = None
    conn.close()
    return desde_texto(r["s"]) if r else []


# Lo único que se puede modificar de un usuario. Antes el SQL se armaba con
# los nombres de campo que vinieran en el pedido, sin filtrar.
CAMPOS_USUARIO = {"nombre", "rol", "activo", "password_hash", "secciones", "borra_ots", "edita_km", "agencia_id"}


def actualizar_usuario(uid, **kwargs):
    """Actualiza datos de un usuario. Si viene 'password', la hashea."""
    if "password" in kwargs:
        pwd = kwargs.pop("password")
        if pwd:
            kwargs["password_hash"] = _hash_password(pwd)
    if "secciones" in kwargs:
        from permisos import a_texto
        kwargs["secciones"] = a_texto(kwargs["secciones"])
    if "borra_ots" in kwargs:
        kwargs["borra_ots"] = 1 if kwargs["borra_ots"] in (1, True, "1", "true", "si", "sí") else 0
    if "edita_km" in kwargs:
        kwargs["edita_km"] = 1 if kwargs["edita_km"] in (1, True, "1", "true", "si", "sí") else 0
    if "agencia_id" in kwargs:
        kwargs["agencia_id"] = int(kwargs["agencia_id"]) if str(kwargs["agencia_id"] or "").isdigit() else None
    kwargs = {k: v for k, v in kwargs.items() if k in CAMPOS_USUARIO}
    if not kwargs:
        return
    campos = ", ".join(f"{k}=?" for k in kwargs.keys())
    valores = list(kwargs.values()) + [uid]
    conn = get_connection()
    conn.execute(f"UPDATE usuarios SET {campos} WHERE id=?", valores)
    conn.commit()
    conn.close()


def contar_admins_activos(excluir=None):
    """Cuántos administradores activos quedan.

    Sirve para no permitir que el sistema se quede sin nadie que pueda
    administrarlo. Cuenta como activo al que tenga la columna en NULL: un
    usuario viejo sin ese dato es un usuario que funciona, y tratarlo como
    inactivo dejaría trabado el panel de usuarios sin motivo.
    """
    conn = get_connection()
    try:
        if excluir:
            n = conn.execute("""SELECT COUNT(*) AS c FROM usuarios
                                WHERE rol='admin' AND COALESCE(activo,1)=1
                                  AND id<>?""", (excluir,)).fetchone()["c"]
        else:
            n = conn.execute("""SELECT COUNT(*) AS c FROM usuarios
                                WHERE rol='admin' AND COALESCE(activo,1)=1
                             """).fetchone()["c"]
    except Exception:
        # Ante la duda no se traba la gestión de usuarios
        n = 1
    conn.close()
    return n


def eliminar_usuario(uid):
    conn = get_connection()
    conn.execute("DELETE FROM usuarios WHERE id=?", (uid,))
    conn.commit()
    conn.close()


def contar_usuarios():
    conn = get_connection()
    n = conn.execute("SELECT COUNT(*) c FROM usuarios").fetchone()["c"]
    conn.close()
    return n


def crear_admin_por_defecto():
    """Crea un admin inicial si no hay ningún usuario. Devuelve credenciales."""
    # Migrar roles viejos (operador/consulta) al nuevo rol 'taller'
    try:
        conn = get_connection()
        conn.execute("UPDATE usuarios SET rol='taller' WHERE rol IN ('operador','consulta')")
        conn.commit()
        conn.close()
    except Exception:
        pass

    if contar_usuarios() == 0:
        crear_usuario("admin", "santaniana2026", "Administrador", "admin")
        return ("admin", "santaniana2026")
    return None


# ════════════════════════════════════════════════════════════════════════════
#  OEE — Eficiencia General de la Flota (adaptado a buses)
#  OEE = Disponibilidad × Rendimiento × Calidad
# ════════════════════════════════════════════════════════════════════════════

def guardar_meta_km(vehiculo_id, meta_km_mensual):
    """Define la meta de km mensual de un vehículo."""
    conn = get_connection()
    conn.execute("UPDATE vehiculos SET meta_km_mensual=? WHERE id=?",
                 (int(meta_km_mensual or 0), vehiculo_id))
    conn.commit()
    conn.close()


def registrar_fuera_servicio(vehiculo_id, fecha_desde, fecha_hasta=None, motivo=""):
    """Registra un período en que el vehículo estuvo fuera de servicio."""
    conn = get_connection()
    conn.execute(
        "INSERT INTO fuera_servicio (vehiculo_id, fecha_desde, fecha_hasta, motivo) VALUES (?,?,?,?)",
        (vehiculo_id, fecha_desde, fecha_hasta, motivo))
    conn.commit()
    conn.close()


def cerrar_fuera_servicio(registro_id, fecha_hasta):
    """Marca el regreso al servicio de un vehículo."""
    conn = get_connection()
    conn.execute("UPDATE fuera_servicio SET fecha_hasta=? WHERE id=?", (fecha_hasta, registro_id))
    conn.commit()
    conn.close()


def obtener_fuera_servicio(vehiculo_id):
    """Lista los períodos fuera de servicio de un vehículo."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM fuera_servicio WHERE vehiculo_id=? ORDER BY fecha_desde DESC",
        (vehiculo_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def _dias_entre(desde, hasta):
    """Cantidad de días entre dos fechas ISO (inclusive)."""
    from datetime import date
    try:
        d1 = date.fromisoformat(desde)
        d2 = date.fromisoformat(hasta)
        return max(0, (d2 - d1).days + 1)
    except (ValueError, TypeError):
        return 0


def _dias_fuera_servicio(vehiculo_id, desde, hasta, conn, regs=None, ots=None):
    """Calcula cuántos días del período [desde, hasta] el vehículo estuvo fuera de servicio.
    Combina: registros manuales de fuera_servicio + OTs abiertas (en taller)."""
    from datetime import date
    d_ini = date.fromisoformat(desde)
    d_fin = date.fromisoformat(hasta)
    dias_fuera = set()

    # 1) Registros manuales de fuera de servicio
    if regs is None:
        regs = conn.execute(
            "SELECT fecha_desde, fecha_hasta FROM fuera_servicio WHERE vehiculo_id=?",
            (vehiculo_id,)).fetchall()
    for r in regs:
        try:
            fs_ini = date.fromisoformat(r["fecha_desde"])
            fs_fin = date.fromisoformat(r["fecha_hasta"]) if r["fecha_hasta"] else d_fin
        except (ValueError, TypeError):
            continue
        # Intersección con el período
        ini = max(fs_ini, d_ini)
        fin = min(fs_fin, d_fin)
        cur = ini
        while cur <= fin:
            dias_fuera.add(cur.isoformat())
            cur = cur.fromordinal(cur.toordinal() + 1)

    # 2) OTs abiertas/en proceso → días en taller (desde apertura hasta cierre o fin del período)
    if ots is None:
        ots = conn.execute(
            "SELECT fecha_apertura, fecha_cierre, estado FROM ordenes_trabajo WHERE vehiculo_id=?",
            (vehiculo_id,)).fetchall()
    for o in ots:
        try:
            ot_ini = date.fromisoformat(o["fecha_apertura"])
        except (ValueError, TypeError):
            continue
        if o["estado"] == "cerrada" and o["fecha_cierre"]:
            try:
                ot_fin = date.fromisoformat(o["fecha_cierre"])
            except (ValueError, TypeError):
                ot_fin = ot_ini
        else:
            ot_fin = d_fin  # sigue abierta
        ini = max(ot_ini, d_ini)
        fin = min(ot_fin, d_fin)
        cur = ini
        while cur <= fin:
            dias_fuera.add(cur.isoformat())
            cur = cur.fromordinal(cur.toordinal() + 1)

    return len(dias_fuera)


# ════════════════════════════════════════════════════════════════════════════
#  OEE — qué tan bien se aprovecha cada coche
#    Disponibilidad = días que pudo trabajar ÷ días del período
#    Rendimiento    = km de servicios hechos ÷ km que podría haber hecho
#    Calidad        = días sin fallas ÷ días que pudo trabajar
#  Los km salen de los SERVICIOS: el tráfico publicado (cada salida con la
#  distancia de su tramo), las rendiciones de corporativos y las de turismo
#  (km final − km inicial). Ya no hace falta cargar una meta de km a mano: el
#  «km que podría haber hecho» se compara con los mejores coches que hacen el
#  mismo tipo de servicio (si el coche tiene una meta propia cargada, manda esa).
# ════════════════════════════════════════════════════════════════════════════

GRUPOS_OEE = {"nacional": "Línea nacional", "internacional": "Línea internacional",
              "corporativo": "Corporativos", "turismo": "Turismo"}
TIPOS_SERVICIO = ("OMNIBUS", "MINIBUS", "BUS", "MICRO")


def _dias_iso(desde, hasta):
    from datetime import date, timedelta
    try:
        d1, d2 = date.fromisoformat(str(desde)[:10]), date.fromisoformat(str(hasta)[:10])
    except (ValueError, TypeError):
        return []
    return [(d1 + timedelta(days=i)).isoformat() for i in range((d2 - d1).days + 1)]


def cargar_datos_oee(desde, hasta):
    """Todo lo que necesita el OEE, de toda la flota, en pocas consultas (no
    coche por coche: con la base lejos eso era casi un minuto de espera)."""
    conn = get_connection()
    datos = {}

    def de(vid):
        return datos.setdefault(vid, {"regs": [], "ots": [], "fallas": set(), "dias_servicio": set(),
                                      "km": {g: 0.0 for g in GRUPOS_OEE}, "servicios": {g: 0 for g in GRUPOS_OEE},
                                      "sin_distancia": 0})
    por_interno = {}
    for r in conn.execute("SELECT * FROM vehiculos").fetchall():
        de(r["id"])["veh"] = dict(r)
        n = str(r["n_interno"] or "").strip()
        if n and (n not in por_interno or r["activo"]):
            por_interno[n] = r["id"]
    for r in conn.execute("SELECT vehiculo_id, fecha_desde, fecha_hasta FROM fuera_servicio").fetchall():
        de(r["vehiculo_id"])["regs"].append(r)
    for r in conn.execute("SELECT vehiculo_id, fecha_apertura, fecha_cierre, estado FROM ordenes_trabajo "
                          "WHERE fecha_apertura <= ? AND (fecha_cierre IS NULL OR fecha_cierre = '' "
                          "OR fecha_cierre >= ? OR estado <> 'cerrada')", (hasta + "T99", desde)).fetchall():
        de(r["vehiculo_id"])["ots"].append(r)

    # ── Los servicios y sus km ──
    # 1) Tráfico (línea nacional e internacional): cada salida, con la distancia de su tramo
    try:
        from servicios import leer_servicios
        for sv in leer_servicios(conn, desde, hasta):
            vid = por_interno.get(sv["coche"])
            if not vid:
                continue
            g = "internacional" if sv.get("trafico") == "internacional" else "nacional"
            d = de(vid)
            d["servicios"][g] += 1
            d["dias_servicio"].add(sv["fecha"])
            if sv.get("km"):
                d["km"][g] += float(sv["km"])
            else:
                d["sin_distancia"] += 1
    except Exception:
        pass
    # 2) Corporativos: lo rendido por el chofer (km final − km inicial)
    try:
        for r in conn.execute("""SELECT bus_interno, fecha_servicio, km_inicial, km_final FROM rendiciones_corp
                                 WHERE fecha_servicio BETWEEN ? AND ? AND COALESCE(estado,'') <> 'suspendido'""",
                              (desde, hasta)).fetchall():
            vid = por_interno.get(str(r["bus_interno"] or "").strip())
            if not vid:
                continue
            d = de(vid)
            d["servicios"]["corporativo"] += 1
            d["dias_servicio"].add(str(r["fecha_servicio"])[:10])
            km = float(r["km_final"] or 0) - float(r["km_inicial"] or 0)
            if 0 < km < 1500:
                d["km"]["corporativo"] += km
    except Exception:
        pass
    # 3) Turismo: lo rendido del viaje (km final − km inicial), todos los días del viaje
    try:
        for r in conn.execute("""SELECT coche, fecha_salida, fecha_regreso, km_inicial, km_final
                                 FROM turismo_rendiciones WHERE fecha_salida BETWEEN ? AND ?""",
                              (desde, hasta)).fetchall():
            coche = str(r["coche"] or "").strip()
            vid = por_interno.get(coche) or por_interno.get("".join(ch for ch in coche if ch.isdigit()))
            if not vid:
                continue
            d = de(vid)
            d["servicios"]["turismo"] += 1
            for dia in _dias_iso(r["fecha_salida"], r["fecha_regreso"] or r["fecha_salida"]):
                if desde <= dia <= hasta:
                    d["dias_servicio"].add(dia)
            km = float(r["km_final"] or 0) - float(r["km_inicial"] or 0)
            if 0 < km < 20000:
                d["km"]["turismo"] += km
    except Exception:
        pass

    # ── Los días con falla: lo cargado como correctivo, las OT con trabajos
    #    correctivos y lo que reportaron los choferes ──
    for sql in ("SELECT vehiculo_id, fecha AS f FROM correctivos WHERE fecha BETWEEN ? AND ?",
                """SELECT o.vehiculo_id, SUBSTR(o.fecha_apertura,1,10) AS f FROM ordenes_trabajo o
                   WHERE SUBSTR(o.fecha_apertura,1,10) BETWEEN ? AND ?
                   AND EXISTS (SELECT 1 FROM ot_items i WHERE i.ot_id = o.id AND i.tipo = 'correctivo')""",
                "SELECT vehiculo_id, SUBSTR(fecha,1,10) AS f FROM ot_pedido_reportes WHERE SUBSTR(fecha,1,10) BETWEEN ? AND ?"):
        try:
            for r in conn.execute(sql, (desde, hasta)).fetchall():
                if r["f"]:
                    de(r["vehiculo_id"])["fallas"].add(str(r["f"])[:10])
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
    conn.close()
    return datos


def _percentil(valores, p):
    v = sorted(valores)
    if not v:
        return 0
    k = (len(v) - 1) * p
    i = int(k)
    return v[i] + (v[min(i + 1, len(v) - 1)] - v[i]) * (k - i)


def _oee_base(vehiculo_id, desde, hasta, d):
    """Disponibilidad, km y calidad de un coche (sin el rendimiento, que
    necesita la referencia de toda la flota)."""
    veh = d.get("veh")
    if not veh:
        return None
    dias_periodo = _dias_entre(desde, hasta)
    if dias_periodo == 0:
        return None
    # Días fuera: fuera de servicio o en el taller... salvo que ese día haya
    # hecho un servicio (una OT abierta por algo chico no deja el coche parado)
    from datetime import date, timedelta
    fuera = set()
    d_ini, d_fin = date.fromisoformat(desde), date.fromisoformat(hasta)

    def marcar(ini, fin):
        ini, fin = max(ini, d_ini), min(fin, d_fin)
        while ini <= fin:
            fuera.add(ini.isoformat())
            ini += timedelta(days=1)
    for r in d.get("regs", []):
        try:
            marcar(date.fromisoformat(str(r["fecha_desde"])[:10]),
                   date.fromisoformat(str(r["fecha_hasta"])[:10]) if r["fecha_hasta"] else d_fin)
        except (ValueError, TypeError):
            continue
    for o in d.get("ots", []):
        try:
            ini = date.fromisoformat(str(o["fecha_apertura"])[:10])
        except (ValueError, TypeError):
            continue
        try:
            fin = date.fromisoformat(str(o["fecha_cierre"])[:10]) if (o["estado"] == "cerrada" and o["fecha_cierre"]) else d_fin
        except (ValueError, TypeError):
            fin = ini
        marcar(ini, fin)
    trabajo = d.get("dias_servicio", set())
    dias_fuera = len(fuera - trabajo)
    dias_operativo = max(0, dias_periodo - dias_fuera)
    km = d.get("km") or {}
    servicios = d.get("servicios") or {}
    km_total = sum(km.values())
    n_serv = sum(servicios.values())
    grupo = max(GRUPOS_OEE, key=lambda g: (km.get(g, 0), servicios.get(g, 0))) if n_serv else ""
    dias_con_falla = len({f for f in d.get("fallas", set()) if desde <= f <= hasta})
    calidad = max(0, dias_operativo - dias_con_falla) / dias_operativo if dias_operativo else 0
    return {
        "vehiculo_id": vehiculo_id, "patente": veh.get("patente"), "n_interno": veh.get("n_interno"),
        "tipo": veh.get("tipo") or "", "activo": bool(veh.get("activo", 1)),
        "desde": desde, "hasta": hasta, "dias_periodo": dias_periodo,
        "dias_operativo": dias_operativo, "dias_fuera": dias_fuera,
        "dias_con_servicio": len({x for x in trabajo if desde <= x <= hasta}),
        "servicios": n_serv, "km_recorridos": round(km_total),
        "km_por_tipo": {g: round(v) for g, v in km.items() if v},
        "servicios_por_tipo": {g: v for g, v in servicios.items() if v},
        "sin_distancia": d.get("sin_distancia", 0),
        "grupo": grupo, "grupo_nombre": GRUPOS_OEE.get(grupo, ""),
        "km_dia": round(km_total / dias_operativo) if dias_operativo else 0,
        "dias_con_falla": dias_con_falla,
        "disponibilidad": dias_operativo / dias_periodo, "calidad": calidad,
        "meta_mensual": float(veh.get("meta_km_mensual") or 0),
    }


def oee_de_la_flota(desde, hasta, datos=None):
    """El OEE de cada coche y la referencia de km por día de cada tipo de
    servicio. Devuelve (resultados, referencias)."""
    datos = datos if datos is not None else cargar_datos_oee(desde, hasta)
    bases = [b for b in (_oee_base(vid, desde, hasta, d) for vid, d in datos.items()) if b]
    # Referencia por tipo de servicio: el km por día operativo de los que más
    # rinden (percentil 90), entre los coches con al menos 3 días de servicio.
    # Así un bus de corporativos (tramos cortos) se compara con los de
    # corporativos y no con los que van a Ciudad del Este.
    referencias = {}
    for g in GRUPOS_OEE:
        vals = [b["km_recorridos"] / b["dias_operativo"] for b in bases
                if b["grupo"] == g and b["dias_con_servicio"] >= 3 and b["dias_operativo"] and b["km_recorridos"]]
        if vals:
            referencias[g] = {"km_dia": round(_percentil(vals, 0.9)), "coches": len(vals), "nombre": GRUPOS_OEE[g]}
    resultados = []
    for b in bases:
        if b["meta_mensual"]:
            ref, fuente = b["meta_mensual"] / 30.0, "meta del coche"
        elif b["grupo"] in referencias:
            ref, fuente = referencias[b["grupo"]]["km_dia"], f"mejores de {GRUPOS_OEE[b['grupo']].lower()}"
        else:
            ref, fuente = 0, ""
        posible = ref * b["dias_operativo"]
        rendimiento = min(1.0, b["km_recorridos"] / posible) if posible else 0
        oee = b["disponibilidad"] * rendimiento * b["calidad"]
        faltantes = []
        if not b["servicios"]:
            faltantes.append("no tiene servicios en el período")
        elif not b["km_recorridos"]:
            faltantes.append("sus servicios no tienen km (falta la distancia de los tramos)")
        if b["sin_distancia"]:
            faltantes.append(f"{b['sin_distancia']} salida{'s' if b['sin_distancia'] != 1 else ''} sin distancia cargada")
        r = dict(b)
        r.update({
            "km_dia_ref": round(ref), "fuente_ref": fuente, "km_posibles": round(posible),
            "meta_periodo": round(posible),
            "disponibilidad": round(b["disponibilidad"] * 100, 1),
            "rendimiento": round(rendimiento * 100, 1),
            "calidad": round(b["calidad"] * 100, 1),
            "oee": round(oee * 100, 1),
            "faltantes": faltantes,
            # Los coches de servicio (buses) y los que hicieron servicios cuentan
            # para el promedio; una camioneta de taller sin servicios, no.
            "cuenta": bool(b["servicios"]) or any(t in str(b["tipo"]).upper() for t in TIPOS_SERVICIO),
        })
        resultados.append(r)
    return resultados, referencias


def calcular_oee_vehiculo(vehiculo_id, desde, hasta, datos=None):
    """El OEE de un coche en un período (ver oee_de_la_flota). Se calcula con la
    flota completa porque el rendimiento se compara con los coches que hacen el
    mismo tipo de servicio."""
    if _dias_entre(desde, hasta) == 0:
        return None
    resultados, _ = oee_de_la_flota(desde, hasta)
    return next((r for r in resultados if r["vehiculo_id"] == vehiculo_id), None)


# ════════════════════════════════════════════════════════════════════════════
#  FLUJO DE COMPRAS / DEPÓSITO
#  Circuito: Taller pide materiales → En espera → Compras presupuesta →
#  Presupuestado (PDF para Tesorería) → Compras entrega + foto → Entregado
# ════════════════════════════════════════════════════════════════════════════

# En Compras una OT de varios coches va junta: todo lo que cambia de estado
# se aplica a todos sus coches.

def _en_compras(conn, ot_id, sets, valores):
    ids = _ids_de_la_ot(conn, ot_id)
    for i in ids:
        conn.execute(f"UPDATE ordenes_trabajo SET {sets} WHERE id=?", list(valores) + [i])
    return ids


def enviar_ot_a_compras(ot_id, nota=""):
    """El taller manda la OT a Compras. Queda 'en_espera'."""
    conn = get_connection()
    _en_compras(conn, ot_id, "estado_compras='en_espera', fecha_envio_compras=?, nota_compras=?",
                (ahora_iso(), nota))
    conn.commit()
    conn.close()


def guardar_presupuesto_compras(ot_id, precios_por_item, precios_materiales=None, proveedores_items=None, proveedores_materiales=None):
    """Compras carga los precios: por unidad de cada material
    (precios_materiales = {material_id: precio}) y, para el trabajo que no
    tiene materiales anotados, el precio del trabajo (precios_por_item =
    {item_id: precio}). La OT pasa a 'presupuestado'."""
    conn = get_connection()
    ids = _ids_de_la_ot(conn, ot_id)
    marcas_ids = ",".join("?" * len(ids))
    con_materiales = set()
    try:
        import ot_materiales
        ot_materiales.precios_de_materiales(conn, ids, precios_materiales or {})
        filas = conn.execute(f"SELECT DISTINCT item_id FROM ot_materiales WHERE ot_id IN ({marcas_ids})",
                             ids).fetchall()
        con_materiales = {r["item_id"] for r in filas}
    except Exception:
        pass
    for item_id, precio in (precios_por_item or {}).items():
        if int(item_id) in con_materiales:
            continue          # su precio es la suma de sus materiales
        conn.execute(f"UPDATE ot_items SET precio_compras=? WHERE id=? AND ot_id IN ({marcas_ids})",
                     [float(precio or 0), int(item_id)] + ids)
    # Guardar proveedores por renglón, validando que pertenezcan a esta OT.
    for item_id, proveedor in (proveedores_items or {}).items():
        conn.execute(f"UPDATE ot_items SET proveedor_compras=? WHERE id=? AND ot_id IN ({marcas_ids})",
                     [str(proveedor or "").strip()[:160], int(item_id)] + ids)
    for material_id, proveedor in (proveedores_materiales or {}).items():
        try:
            import ot_materiales as om
            conn.execute(f"UPDATE ot_materiales SET proveedor=? WHERE id=? AND ot_id IN ({marcas_ids})",
                         [str(proveedor or "").strip()[:160], int(material_id)] + ids)
        except Exception:
            pass
    _en_compras(conn, ot_id, "estado_compras='presupuestado', fecha_presupuesto=?", (ahora_iso(),))
    conn.commit()
    conn.close()


def guardar_proveedor_compras(ot_id, proveedor):
    """Compatibilidad con proveedores globales de órdenes antiguas."""
    conn = get_connection()
    ids = _ids_de_la_ot(conn, ot_id)
    if not ids:
        conn.close()
        return False
    marcas = ",".join("?" * len(ids))
    nombre = str(proveedor or "").strip()[:160]
    conn.execute(f"UPDATE ordenes_trabajo SET proveedor_compras=? WHERE id IN ({marcas})",
                 [nombre] + ids)
    conn.commit()
    conn.close()
    return True


def marcar_en_camino_compras(ot_id):
    """Compras marca que ya fue a buscar los repuestos. La OT pasa a 'en_camino'."""
    conn = get_connection()
    _en_compras(conn, ot_id, "estado_compras='en_camino', fecha_en_camino=?", (ahora_iso(),))
    conn.commit()
    conn.close()


# ════════════════════════════════════════════════════════════════════════════
#  STAND-BY PRESUPUESTARIO (tesorería no siempre cubre todo)
# ════════════════════════════════════════════════════════════════════════════
# La clave: el estado del DINERO vive en el ítem, no en la OT. Tesorería
# habilita ítem por ítem; el trabajo avanza con lo habilitado y lo que falta
# queda en una cola visible en vez de perderse.

def firmar_presupuesto(ot_id, ids_habilitados):
    """Tesorería firma: los ítems de `ids_habilitados` quedan habilitados y el
    resto de esa OT pasa a 'espera'. La OT avanza si hay al menos uno habilitado.
    Si se habilitan todos, es el caso normal de siempre."""
    from datetime import datetime
    ahora = ahora_iso()
    ids = set(int(i) for i in (ids_habilitados or []))
    conn = get_connection()
    ots = _ids_de_la_ot(conn, ot_id)
    items = conn.execute(f"SELECT id FROM ot_items WHERE ot_id IN ({','.join('?' * len(ots))})",
                         ots).fetchall()
    if not items:
        conn.close()
        return False, "La orden no tiene ítems."
    for it in items:
        if it["id"] in ids:
            conn.execute("""UPDATE ot_items
                SET estado_pago='habilitado', fecha_habilitado=?, fecha_espera=NULL
                WHERE id=?""", (ahora, it["id"]))
        else:
            # Solo marcar espera si no estaba ya habilitado antes
            conn.execute("""UPDATE ot_items
                SET estado_pago='espera',
                    fecha_espera=COALESCE(fecha_espera, ?)
                WHERE id=? AND estado_pago != 'habilitado'""", (ahora, it["id"]))
    if ids:
        _en_compras(conn, ot_id, "estado_compras='en_camino', fecha_en_camino=?", (ahora,))
        msg = f"{len(ids)} ítem(s) habilitado(s), {len(items)-len(ids)} en espera."
    else:
        msg = "Ningún ítem habilitado: la orden completa quedó en espera de fondos."
    conn.commit()
    conn.close()
    return True, msg


def liberar_items(item_ids):
    """Tesorería libera ítems que estaban esperando fondos. Si la OT de esos
    ítems ya había sido entregada, vuelve a 'en_camino' para el segundo tramo."""
    from datetime import datetime
    ahora = ahora_iso()
    conn = get_connection()
    ots_tocadas = set()
    for iid in item_ids:
        row = conn.execute("SELECT ot_id FROM ot_items WHERE id=?", (int(iid),)).fetchone()
        if row:
            ots_tocadas.add(row["ot_id"])
        conn.execute("""UPDATE ot_items
            SET estado_pago='habilitado', fecha_habilitado=?, fecha_espera=NULL
            WHERE id=?""", (ahora, int(iid)))
    for ot_id in {i for o in ots_tocadas for i in _ids_de_la_ot(conn, o)}:
        conn.execute("""UPDATE ordenes_trabajo
            SET estado_compras='en_camino', fecha_en_camino=?
            WHERE id=? AND estado_compras IN ('entregado','presupuestado','en_espera')""",
            (ahora, ot_id))
    conn.commit()
    conn.close()
    return True, f"{len(item_ids)} ítem(s) liberado(s)."


def cola_espera_fondos():
    """Los ítems esperando fondos, más viejos primero. Es la cola de tesorería
    y, sumada, la demanda de mantenimiento sin cubrir."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT i.id, i.descripcion, i.material_pedido, i.precio_compras,
               i.fecha_espera, i.tipo,
               o.id AS ot_id, COALESCE(o.ot_grupo, o.id) AS numero, o.fecha_apertura, o.estado AS estado_ot,
               v.patente, v.n_interno, v.marca, v.modelo
        FROM ot_items i
        JOIN ordenes_trabajo o ON o.id = i.ot_id
        JOIN vehiculos v ON v.id = o.vehiculo_id
        WHERE i.estado_pago='espera'
        ORDER BY i.fecha_espera ASC, i.id ASC
    """).fetchall()
    conn.close()
    items = [dict(r) for r in rows]
    total = sum(float(i.get("precio_compras") or 0) for i in items)
    dias_max = 0
    if items and items[0].get("fecha_espera"):
        from datetime import datetime
        try:
            d0 = datetime.fromisoformat(items[0]["fecha_espera"])
            dias_max = (ahora().replace(tzinfo=None) - d0).days
        except Exception:
            pass
    return {"items": items, "total": round(total),
            "cantidad": len(items), "dias_espera_max": dias_max}


def resumen_pagos_ot(ot_id):
    """Cuánto de una OT está habilitado y cuánto espera — para mostrar el estado
    real de la orden (completa, parcial, o toda en espera)."""
    conn = get_connection()
    ots = _ids_de_la_ot(conn, ot_id)
    rows = conn.execute(f"""
        SELECT estado_pago, COUNT(*) AS cant, COALESCE(SUM(precio_compras),0) AS monto
        FROM ot_items WHERE ot_id IN ({','.join('?' * len(ots))}) GROUP BY estado_pago
    """, ots).fetchall()
    conn.close()
    r = {"habilitado": {"cant": 0, "monto": 0}, "espera": {"cant": 0, "monto": 0},
         "sin_presupuestar": {"cant": 0, "monto": 0}}
    for row in rows:
        clave = row["estado_pago"] or "sin_presupuestar"
        if clave in r:
            r[clave] = {"cant": row["cant"], "monto": round(float(row["monto"] or 0))}
    r["parcial"] = r["habilitado"]["cant"] > 0 and r["espera"]["cant"] > 0
    r["completa"] = r["espera"]["cant"] == 0 and r["habilitado"]["cant"] > 0
    return r


def registrar_entrega_compras(ot_id, foto_base64=None, nombre="entrega.jpg",
                              taller_entrega="", recibido_por=""):
    """Compras entrega el material. Registra DÓNDE se entregó (taller propio o
    externo) y QUIÉN recibió — esto transfiere la responsabilidad del material
    de Compras a la persona que lo recibe. La foto es opcional."""
    from datetime import datetime
    conn = get_connection()
    if foto_base64:
        conn.execute(
            "INSERT INTO compras_evidencia (ot_id, datos, nombre, fecha) VALUES (?,?,?,?)",
            (ot_id, foto_base64, nombre, ahora_iso()))
    _en_compras(conn, ot_id, "estado_compras='entregado', fecha_entrega=?, taller_entrega=?, recibido_por=?",
                (ahora_iso(), taller_entrega.strip(), recibido_por.strip()))
    conn.commit()
    conn.close()


def talleres_usados():
    """Lista de talleres externos ya registrados en entregas anteriores,
    para autocompletar y no tipear siempre lo mismo."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT DISTINCT taller_entrega FROM ordenes_trabajo
        WHERE taller_entrega IS NOT NULL AND taller_entrega != ''
          AND taller_entrega != 'Taller propio'
        ORDER BY taller_entrega
    """).fetchall()
    conn.close()
    return [r["taller_entrega"] for r in rows]


def obtener_evidencia_compras(ot_id):
    """Devuelve las fotos de evidencia de entrega de una OT."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT id, ot_id, datos, nombre, fecha FROM compras_evidencia WHERE ot_id=? ORDER BY id",
        (ot_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def obtener_ots_compras(estado_compras=None):
    """Lista las OTs que están en el circuito de compras (para la pantalla de
    Compras). Una OT de varios coches sale una sola vez, con los trabajos de
    todos sus coches (cada trabajo dice de qué coche es) y sus materiales."""
    conn = get_connection()
    sql = """
        SELECT o.*, v.patente, v.marca, v.modelo, v.n_interno
        FROM ordenes_trabajo o
        JOIN vehiculos v ON v.id = o.vehiculo_id
        WHERE o.estado_compras IS NOT NULL AND o.estado_compras != ''
    """
    params = []
    if estado_compras:
        sql += " AND o.estado_compras=?"
        params.append(estado_compras)
    sql += " ORDER BY o.fecha_envio_compras DESC"
    rows = conn.execute(sql, params).fetchall()
    try:
        import ot_materiales as om
    except Exception:
        om = None
    ots, vistas = [], set()
    for r in rows:
        d = dict(r)
        ids = om.ids_grupo(conn, d["id"]) if om else [d["id"]]
        if ids[0] in vistas:
            continue
        vistas.add(ids[0])
        if ids[0] != d["id"]:
            cab = conn.execute("""SELECT o.*, v.patente, v.marca, v.modelo, v.n_interno
                                  FROM ordenes_trabajo o JOIN vehiculos v ON v.id = o.vehiculo_id
                                  WHERE o.id=?""", (ids[0],)).fetchone()
            if cab:
                d = dict(cab)
        d["numero"] = d["id"]
        m = ",".join("?" * len(ids))
        items = conn.execute(f"""
            SELECT i.*, v.n_interno AS coche_n, v.patente AS coche_patente
            FROM ot_items i JOIN ordenes_trabajo o ON o.id = i.ot_id
            JOIN vehiculos v ON v.id = o.vehiculo_id
            WHERE i.ot_id IN ({m}) ORDER BY i.ot_id, i.id
        """, ids).fetchall()
        orden = {oid: k for k, oid in enumerate(ids)}
        d["items"] = sorted([dict(i) for i in items], key=lambda i: (orden.get(i["ot_id"], 99), i["id"]))
        if om:
            mats = om.materiales_de_items(conn, [i["id"] for i in d["items"]])
            for i in d["items"]:
                i["materiales"] = mats.get(i["id"], [])
            d["coches"] = om.miembros(conn, ids)
        else:
            d["coches"] = []
        d["tiene_evidencia"] = conn.execute(
            "SELECT COUNT(*) c FROM compras_evidencia WHERE ot_id=?", (d["id"],)).fetchone()["c"] > 0
        # Estado presupuestario: cuánto habilitado vs. cuánto esperando fondos
        hab = sum(1 for i in d["items"] if i.get("estado_pago") == "habilitado")
        esp = [i for i in d["items"] if i.get("estado_pago") == "espera"]
        d["pagos"] = {
            "habilitados": hab,
            "en_espera": len(esp),
            "monto_espera": round(sum(float(i.get("precio_compras") or 0) for i in esp)),
            "parcial": hab > 0 and len(esp) > 0,
        }
        ots.append(d)
    conn.close()
    return ots


# ════════════════════════════════════════════════════════════════════════════
#  CORRECTIVOS agrupados por OT (los items tipo 'correctivo' de las órdenes)
# ════════════════════════════════════════════════════════════════════════════
def obtener_correctivos_por_ot(desde=None, hasta=None):
    """
    Devuelve los items tipo 'correctivo' agrupados por la OT a la que pertenecen.
    Cada grupo es una OT con sus datos + la lista de sus items correctivos.
    Permite filtrar por rango de fechas de la OT.
    """
    conn = get_connection()
    sql = """
        SELECT o.id AS ot_id, o.fecha_apertura, o.estado, o.km, o.conductor, o.procedencia,
               o.estado_compras, v.patente, v.marca, v.modelo, v.n_interno
        FROM ordenes_trabajo o
        JOIN vehiculos v ON v.id = o.vehiculo_id
        WHERE EXISTS (SELECT 1 FROM ot_items WHERE ot_id=o.id AND tipo='correctivo')
    """
    params = []
    if desde:
        sql += " AND o.fecha_apertura >= ?"
        params.append(desde)
    if hasta:
        sql += " AND o.fecha_apertura <= ?"
        params.append(hasta)
    sql += " ORDER BY o.fecha_apertura DESC, o.id DESC"
    ots = conn.execute(sql, params).fetchall()

    # Los ítems de todas esas OT en una sola consulta (antes era una por OT:
    # con miles de OT, miles de viajes a la base).
    resultado = [dict(o) for o in ots]
    por_ot = {d["ot_id"]: [] for d in resultado}
    sql_items = "SELECT i.* FROM ot_items i JOIN ordenes_trabajo o ON o.id = i.ot_id WHERE i.tipo='correctivo'"
    if desde:
        sql_items += " AND o.fecha_apertura >= ?"
    if hasta:
        sql_items += " AND o.fecha_apertura <= ?"
    for it in conn.execute(sql_items + " ORDER BY i.id", params).fetchall():
        if it["ot_id"] in por_ot:
            por_ot[it["ot_id"]].append(dict(it))
    for d in resultado:
        d["items"] = por_ot[d["ot_id"]]
    conn.close()
    return resultado


# ════════════════════════════════════════════════════════════════════════════
#  PRESUPUESTOS DE TURISMO
#  Calcula el costo completo de un servicio de turismo/charter y el precio final.
# ════════════════════════════════════════════════════════════════════════════

def guardar_consumo_vehiculo(vehiculo_id, consumo_km_litro):
    """Define el consumo (km/litro) de un vehículo."""
    conn = get_connection()
    conn.execute("UPDATE vehiculos SET consumo_km_litro=? WHERE id=?",
                 (float(consumo_km_litro or 0), vehiculo_id))
    conn.commit()
    conn.close()


def obtener_config_turismo():
    """Devuelve la configuración global de turismo (valores por defecto)."""
    conn = get_connection()
    row = conn.execute("SELECT * FROM config_turismo WHERE id=1").fetchone()
    conn.close()
    return dict(row) if row else {}


def guardar_config_turismo(datos):
    """Actualiza la configuración global de turismo."""
    campos = ["precio_gasoil", "jornal_chofer", "viatico_dia", "comida_dia",
              "hospedaje_noche", "cpk_cubiertas", "costo_mant_km",
              "margen_sugerido", "iva_porcentaje", "consumo_defecto"]
    conn = get_connection()
    sets = ", ".join(f"{c}=?" for c in campos)
    valores = [float(datos.get(c, 0) or 0) for c in campos]
    conn.execute(f"UPDATE config_turismo SET {sets} WHERE id=1", valores)
    conn.commit()
    conn.close()


def calcular_presupuesto_turismo(datos):
    """
    Calcula un presupuesto de turismo completo.
    'datos' trae los valores del viaje (algunos del usuario, otros pueden venir vacíos
    y se completan con la config o con el vehículo).
    Devuelve el desglose completo de costos y el precio final.
    """
    cfg = obtener_config_turismo()

    def val(clave, default_cfg=None):
        """Toma el valor de datos si vino, si no de la config."""
        v = datos.get(clave)
        if v is None or v == "":
            return float(cfg.get(default_cfg, 0) or 0) if default_cfg else 0
        return float(v)

    # ── Datos del viaje ──
    km_total = float(datos.get("km_total", 0) or 0)
    dias = int(datos.get("dias", 1) or 1)
    noches = int(datos.get("noches", 0) or 0)
    pasajeros = int(datos.get("pasajeros", 0) or 0)

    # ── Consumo del bus: del vehículo, o el editado, o el default de config ──
    consumo = float(datos.get("consumo_km_litro", 0) or 0)
    if consumo <= 0:
        consumo = float(cfg.get("consumo_defecto", 2.5) or 2.5)

    # ── Valores (del presupuesto o de la config) ──
    precio_gasoil = val("precio_gasoil", "precio_gasoil")
    jornal = val("jornal_chofer", "jornal_chofer")
    viatico = val("viatico_dia", "viatico_dia")
    comida = val("comida_dia", "comida_dia")
    hospedaje = val("hospedaje_noche", "hospedaje_noche")
    cpk = val("cpk_cubiertas", "cpk_cubiertas")
    costo_mant_km = val("costo_mant_km", "costo_mant_km")
    margen = val("margen", "margen_sugerido")
    iva = val("iva", "iva_porcentaje")

    # Costos directos que carga el usuario
    peajes = float(datos.get("peajes", 0) or 0)
    peajes_exterior = float(datos.get("peajes_exterior", 0) or 0)
    otros = float(datos.get("otros", 0) or 0)
    seguro_viaje = float(datos.get("seguro_viaje", 0) or 0)
    tramites = float(datos.get("tramites", 0) or 0)

    # Segundo chofer: duplica chofer + viáticos + comidas
    segundo_chofer = bool(datos.get("segundo_chofer"))
    factor_chofer = 2 if segundo_chofer else 1

    # % de imprevistos (opcional)
    imprevistos_pct = float(datos.get("imprevistos_pct", 0) or 0)

    # ── CÁLCULOS ──
    # Variables (por km)
    litros = (km_total / consumo) if consumo else 0
    costo_combustible = litros * precio_gasoil
    costo_cubiertas = km_total * cpk
    costo_mantenimiento = km_total * costo_mant_km

    # Por días (×2 si hay segundo chofer)
    costo_chofer = dias * jornal * factor_chofer
    costo_viaticos = dias * viatico * factor_chofer
    costo_comidas = dias * comida * factor_chofer
    costo_hospedaje = noches * hospedaje

    # Subtotal de costos operativos
    subtotal = (costo_combustible + costo_cubiertas + costo_mantenimiento +
                costo_chofer + costo_viaticos + costo_comidas + costo_hospedaje +
                peajes + peajes_exterior + otros + seguro_viaje + tramites)

    # Imprevistos (colchón sobre el subtotal de costos)
    monto_imprevistos = subtotal * (imprevistos_pct / 100.0)
    subtotal_con_imprevistos = subtotal + monto_imprevistos

    # Margen e impuestos
    monto_margen = subtotal_con_imprevistos * (margen / 100.0)
    precio_sin_iva = subtotal_con_imprevistos + monto_margen
    monto_iva = precio_sin_iva * (iva / 100.0)
    precio_final = precio_sin_iva + monto_iva

    precio_por_pasajero = (precio_final / pasajeros) if pasajeros else 0

    return {
        # entradas usadas
        "km_total": km_total, "dias": dias, "noches": noches, "pasajeros": pasajeros,
        "consumo_km_litro": round(consumo, 2), "precio_gasoil": precio_gasoil,
        "litros_estimados": round(litros, 1),
        "segundo_chofer": segundo_chofer,
        # desglose de costos
        "costo_combustible": round(costo_combustible),
        "costo_cubiertas": round(costo_cubiertas),
        "costo_mantenimiento": round(costo_mantenimiento),
        "costo_chofer": round(costo_chofer),
        "costo_viaticos": round(costo_viaticos),
        "costo_comidas": round(costo_comidas),
        "costo_hospedaje": round(costo_hospedaje),
        "peajes": round(peajes), "peajes_exterior": round(peajes_exterior),
        "otros": round(otros), "seguro_viaje": round(seguro_viaje), "tramites": round(tramites),
        "subtotal": round(subtotal),
        # imprevistos
        "imprevistos_pct": imprevistos_pct, "monto_imprevistos": round(monto_imprevistos),
        # margen e impuestos
        "margen_pct": margen, "monto_margen": round(monto_margen),
        "precio_sin_iva": round(precio_sin_iva),
        "iva_pct": iva, "monto_iva": round(monto_iva),
        "precio_final": round(precio_final),
        "precio_por_pasajero": round(precio_por_pasajero),
    }


def guardar_presupuesto_turismo(datos, resultado):
    """Guarda un presupuesto de turismo calculado."""
    import json
    from datetime import datetime
    conn = get_connection()
    cur = conn.execute("""
        INSERT INTO presupuestos_turismo
        (fecha_creacion, destino, descripcion, cliente, vehiculo_id, patente,
         km_total, dias, noches, pasajeros, datos_json, precio_final)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
    """, (
        ahora_iso(),
        datos.get("destino", ""), datos.get("descripcion", ""), datos.get("cliente", ""),
        datos.get("vehiculo_id"), datos.get("patente", ""),
        float(datos.get("km_total", 0) or 0), int(datos.get("dias", 1) or 1),
        int(datos.get("noches", 0) or 0), int(datos.get("pasajeros", 0) or 0),
        json.dumps({"datos": datos, "resultado": resultado}),
        resultado.get("precio_final", 0),
    ))
    conn.commit()
    pid = cur.lastrowid
    conn.close()
    return pid


def obtener_presupuestos_turismo():
    """Lista los presupuestos de turismo guardados (más nuevos primero)."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM presupuestos_turismo ORDER BY fecha_creacion DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def obtener_presupuesto_turismo(pid):
    """Devuelve un presupuesto de turismo con todos sus datos."""
    import json
    conn = get_connection()
    row = conn.execute("SELECT * FROM presupuestos_turismo WHERE id=?", (pid,)).fetchone()
    conn.close()
    if not row:
        return None
    d = dict(row)
    try:
        d["completo"] = json.loads(d.get("datos_json") or "{}")
    except (ValueError, TypeError):
        d["completo"] = {}
    return d


def eliminar_presupuesto_turismo(pid):
    """Elimina un presupuesto de turismo."""
    conn = get_connection()
    conn.execute("DELETE FROM presupuestos_turismo WHERE id=?", (pid,))
    conn.commit()
    conn.close()


# ════════════════════════════════════════════════════════════════════════════
#  AUDITORÍA — historial de todas las acciones del sistema (solo admin lo ve)
# ════════════════════════════════════════════════════════════════════════════
def registrar_auditoria(usuario, rol, accion, categoria="", detalle="", referencia=""):
    """Registra una acción en el historial de auditoría.
    'referencia' permite vincular el registro con su evidencia (ej: 'compras:45')."""
    from datetime import datetime
    try:
        conn = get_connection()
        conn.execute("""
            INSERT INTO auditoria (fecha_hora, usuario, rol, accion, categoria, detalle, referencia)
            VALUES (?,?,?,?,?,?,?)
        """, (ahora_iso(),
              usuario or "", rol or "", accion or "", categoria or "", detalle or "", referencia or ""))
        conn.commit()
        conn.close()
    except Exception:
        # La auditoría nunca debe romper la operación principal
        pass


def obtener_auditoria(desde=None, hasta=None, categoria=None, usuario=None, limite=500):
    """Lista el historial de auditoría, filtrable. Más reciente primero."""
    conn = get_connection()
    sql = "SELECT * FROM auditoria WHERE 1=1"
    params = []
    if desde:
        sql += " AND fecha_hora >= ?"
        params.append(desde)
    if hasta:
        sql += " AND fecha_hora <= ?"
        params.append(hasta + "T23:59:59")
    if categoria:
        sql += " AND categoria = ?"
        params.append(categoria)
    if usuario:
        sql += " AND usuario = ?"
        params.append(usuario)
    sql += " ORDER BY fecha_hora DESC, id DESC LIMIT ?"
    params.append(limite)
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def estadisticas_auditoria(desde=None, hasta=None):
    """Resumen del historial: total de acciones, por categoría, por usuario."""
    conn = get_connection()
    cond = "WHERE 1=1"
    params = []
    if desde:
        cond += " AND fecha_hora >= ?"
        params.append(desde)
    if hasta:
        cond += " AND fecha_hora <= ?"
        params.append(hasta + "T23:59:59")
    total = conn.execute(f"SELECT COUNT(*) AS n FROM auditoria {cond}", params).fetchone()["n"]
    por_cat = conn.execute(
        f"SELECT categoria, COUNT(*) AS n FROM auditoria {cond} GROUP BY categoria ORDER BY n DESC",
        params).fetchall()
    por_user = conn.execute(
        f"SELECT usuario, COUNT(*) AS n FROM auditoria {cond} GROUP BY usuario ORDER BY n DESC",
        params).fetchall()
    conn.close()
    return {
        "total": total,
        "por_categoria": [dict(r) for r in por_cat],
        "por_usuario": [dict(r) for r in por_user],
    }


# ════════════════════════════════════════════════════════════════════════════
#  COMBUSTIBLE — cargas y cálculo de rendimiento real (km/litro)
# ════════════════════════════════════════════════════════════════════════════
def _migrar_combustible(conn):
    """Agrega las columnas que distinguen las cargas hechas por los choferes
    de corporativos desde el celular."""
    from db_compat import columnas_de_tabla
    try:
        cols = columnas_de_tabla(conn, "combustible")
        for col, ddl in (("origen", "TEXT DEFAULT 'taller'"),
                         ("cliente", "TEXT DEFAULT ''"),
                         # Momento exacto de la carga, en hora de Paraguay. Se
                         # guarda solo, sin pedirle nada a nadie: permite ver
                         # dos cargas del mismo coche con pocas horas de diferencia.
                         ("cargado_el", "TEXT"),
                         # Dónde se cargó: en el taller (tanque propio) o en una
                         # estación de afuera, y en ese caso de qué emblema
                         ("lugar_carga", "TEXT DEFAULT ''"),
                         ("emblema", "TEXT DEFAULT ''")):
            if col not in cols:
                conn.execute(f"ALTER TABLE combustible ADD COLUMN {col} {ddl}")
        conn.commit()
    except Exception:
        conn.rollback()


def _momento_carga():
    try:
        from hora_local import ahora_iso
        return ahora_iso()
    except Exception:
        return None


def registrar_carga_combustible(datos):
    """Registra una carga de combustible. Calcula el costo total si no vino."""
    conn = get_connection()
    litros = float(datos.get("litros", 0) or 0)
    precio = float(datos.get("precio_litro", 0) or 0)
    costo = float(datos.get("costo_total", 0) or 0)
    if costo <= 0 and litros > 0 and precio > 0:
        costo = litros * precio
    elif precio <= 0 and costo > 0 and litros > 0:
        precio = costo / litros
    cur = conn.execute("""
        INSERT INTO combustible
        (vehiculo_id, fecha, odometro, litros, precio_litro, costo_total,
         estacion, chofer, tanque_lleno, observaciones, registrado_por,
         origen, cliente, cargado_el, lugar_carga, emblema)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, (
        int(datos["vehiculo_id"]), datos.get("fecha", ""),
        float(datos.get("odometro", 0) or 0), litros, precio, costo,
        datos.get("estacion", ""), datos.get("chofer", ""),
        1 if datos.get("tanque_lleno", True) else 0,
        datos.get("observaciones", ""), datos.get("registrado_por", ""),
        datos.get("origen", "taller"), datos.get("cliente", ""),
        _momento_carga(),
        datos.get("lugar_carga", ""), datos.get("emblema", ""),
    ))
    conn.commit()
    cid = cur.lastrowid
    conn.close()
    # Actualizar el consumo del vehículo con el rendimiento promedio (para turismo)
    _actualizar_consumo_desde_combustible(int(datos["vehiculo_id"]))
    try:
        from integraciones import avisar
        avisar("combustible.cargado", carga_id=cid)
    except Exception:
        pass
    return cid


# Rendimientos fuera de este rango son un dato mal cargado, no un consumo
# real: un colectivo hace entre 1,5 y 6 km por litro. Un valor de 40 km/L
# significa que alguien tipeó mal el odómetro, y si se promedia arruina el
# número de todo el vehículo.
REND_MIN_KM_L = 0.5
REND_MAX_KM_L = 12.0
# Un tramo que da menos del 55 % de lo que gasta ese motor seguido de uno que
# da más del 145 % no son dos tramos raros: es un tanque que no se llenó y se
# completó en la carga siguiente. Se miden juntos.
PARCIAL_SI_MENOS_DE = 0.55
PARCIAL_SIGUIENTE_MAS_DE = 1.45


def obtener_cargas_combustible(vehiculo_id=None, desde=None, hasta=None,
                               limite=500, origen=None, chofer=None, vehiculos=None):
    """Lista las cargas con el consumo de cada tramo.

    El consumo se mide de tanque a tanque: los kilómetros recorridos desde la
    carga anterior se dividen por los litros que hizo falta para volver a
    llenar. Si en el medio hubo cargas parciales, sus litros se suman al tramo
    en vez de generar un cálculo aparte, que daría un número sin sentido.

    De cada tramo se informan las dos medidas que se usan habitualmente:
    kilómetros por litro y litros cada 100 km.
    """
    # En un mismo pedido se pide varias veces lo mismo (la lista y el resumen):
    # el cálculo, que recorre toda la historia, se hace una sola vez.
    # «vehiculos»: calcular solo esos coches (para lo de un chofer no hace
    # falta recorrer la historia de toda la flota).
    vehs = tuple(sorted({int(v) for v in vehiculos})) if vehiculos is not None else None
    if vehs is not None and not vehs:
        return []
    clave = ("_cargas_comb", vehiculo_id, desde, hasta, vehs)
    try:
        from flask import g, has_request_context
        if has_request_context():
            memo = g.setdefault("_memo_comb", {})
            if clave not in memo:
                memo[clave] = _calcular_cargas_combustible(vehiculo_id, desde, hasta, vehs)
            filas = memo[clave]
        else:
            filas = _calcular_cargas_combustible(vehiculo_id, desde, hasta, vehs)
    except RuntimeError:
        filas = _calcular_cargas_combustible(vehiculo_id, desde, hasta, vehs)

    # Recién ahora se filtra: cada carga ya tiene su consumo calculado contra
    # la secuencia real del vehículo.
    if origen:
        if isinstance(origen, (list, tuple, set)):
            filas = [f for f in filas if (f.get("origen") or "taller") in origen]
        else:
            filas = [f for f in filas if (f.get("origen") or "taller") == origen]
    if chofer:
        filas = [f for f in filas if f.get("chofer") == chofer]
    return filas[:limite] if limite else list(filas)


# Las cargas de los sobres de la rendición de combustible (origen 'rendicion')
# ya no se usan (dic 2026): eran el mismo ticket que el chofer ya había cargado
# desde el celular y duplicaban litros. Quedan guardadas, pero no cuentan en
# ningún total ni en el consumo.
SIN_SOBRES = "COALESCE(origen,'taller') <> 'rendicion'"


def _calcular_cargas_combustible(vehiculo_id=None, desde=None, hasta=None, vehiculos=None):
    """Las cargas con el consumo de cada tramo ya calculado, de la más nueva a
    la más vieja (ver obtener_cargas_combustible)."""
    conn = get_connection()
    sql = """
        SELECT c.*, v.patente, v.marca, v.modelo, v.n_interno
        FROM combustible c
        JOIN vehiculos v ON v.id = c.vehiculo_id
        WHERE COALESCE(c.origen,'taller') <> 'rendicion'
    """
    params = []
    if vehiculo_id:
        sql += " AND c.vehiculo_id = ?"
        params.append(vehiculo_id)
    if vehiculos:
        sql += f" AND c.vehiculo_id IN ({','.join('?' * len(vehiculos))})"
        params.extend(vehiculos)
    if desde:
        sql += " AND c.fecha >= ?"
        params.append(desde)
    if hasta:
        sql += " AND c.fecha <= ?"
        params.append(hasta)
    # El origen y el chofer NO se filtran acá: el consumo de un tramo se mide
    # contra la carga anterior del mismo bus, sea del taller o de corporativos.
    # Si se filtrara antes del cálculo, el tramo quedaría sin referencia y el
    # consumo daría cero. Se filtra al final, ya calculado.
    # Orden cronológico, no por odómetro: una carga sin kilometraje queda en
    # cero y si se ordenara por ese campo se iría al principio, descolocando
    # los litros del tramo al que pertenece.
    sql += " ORDER BY c.vehiculo_id, c.fecha ASC, c.id ASC"
    filas = [dict(r) for r in conn.execute(sql, params).fetchall()]
    conn.close()

    # Estado por vehículo: dónde quedó el último tanque lleno y cuántos litros
    # se cargaron desde entonces (contando las parciales del medio).
    estado = {}

    # Lo esperado para cada coche (L/100 km), para reconocer una carga parcial
    # que se anotó como tanque lleno: pocos litros para muchos km.
    refs = {"datos": None}

    def ref_l100(vid):
        if refs["datos"] is None:
            try:
                from flask import g, has_request_context
                if has_request_context():
                    if getattr(g, "_refs_consumo", None) is None:
                        g._refs_consumo = _todas_las_referencias()
                    refs["datos"] = g._refs_consumo
                else:
                    refs["datos"] = _todas_las_referencias()
            except Exception:
                refs["datos"] = _todas_las_referencias()
        d = (refs["datos"] or {}).get(vid)
        if not d:
            return None
        propia, _plan, ref_modelo = d
        return propia if propia > 0 else (ref_modelo or None)
    # Para cada carga, el próximo tanque lleno con kilometraje del mismo coche
    siguiente, pendiente = {}, {}
    for k in range(len(filas) - 1, -1, -1):
        v = filas[k]["vehiculo_id"]
        if pendiente.get(v) is not None:
            siguiente[k] = pendiente[v]
        if float(filas[k].get("odometro") or 0) > 0 and bool(filas[k].get("tanque_lleno", 1)):
            pendiente[v] = k


    for i, f in enumerate(filas):
        vid = f["vehiculo_id"]
        odo = float(f.get("odometro") or 0)
        litros = float(f.get("litros") or 0)
        lleno = bool(f.get("tanque_lleno", 1))
        # "previas" guarda qué cargas del medio se sumaron al tramo: si una fue
        # sin kilometraje, el consumo de ese tramo ya no es solo de quien lo
        # cerró, y no se le puede atribuir entero a él.
        e = estado.setdefault(vid, {"odo_ref": None, "litros_acum": 0.0, "previas": []})

        f["km_recorridos"] = None
        f["rendimiento"] = None          # km por litro
        f["litros_100km"] = None         # litros cada 100 km
        f["costo_por_km"] = None
        f["consumo_valido"] = False

        # Una carga sin kilometraje no se puede medir, pero tampoco tiene que
        # arruinar las que vienen: se le suman los litros al tramo en curso y
        # se deja la referencia donde estaba.
        if odo <= 0:
            e["litros_acum"] += litros
            e["previas"].append({"id": f.get("id"), "chofer": f.get("chofer") or "",
                                 "litros": round(litros, 2), "sin_km": True,
                                 "fecha": f.get("fecha")})
            f["sin_odometro"] = True
            continue

        if e["odo_ref"] is not None and odo > e["odo_ref"]:
            km = odo - e["odo_ref"]
            consumidos = e["litros_acum"] + litros
            # Pocos litros para los km recorridos: no llenó el tanque aunque
            # se haya anotado como lleno (ej. 11 litros después de 450 km).
            # Se toma como carga parcial: sus litros se suman a la carga que
            # sigue y el tramo se mide desde el último tanque lleno. Si no, esta
            # carga sale como "revisar" y la siguiente como un pico falso.
            if lleno and consumidos > 0:
                # Se mira junto con la carga siguiente, para no confundirlo con
                # otra cosa (un coche que gasta poco, una referencia mal puesta,
                # un kilometraje mal tipeado o cargas que no se anotaron):
                #  - este tramo da muy poco (o más km por litro de lo posible),
                #  - el siguiente da muy alto (el tanque se llenó recién ahí),
                #  - y los dos juntos dan un consumo normal.
                l100 = consumidos / km * 100
                ref = ref_l100(vid)
                par = False
                j = siguiente.get(i)
                if j is not None:
                    km2 = float(filas[j].get("odometro") or 0) - odo
                    lit2 = sum(float(filas[k].get("litros") or 0) for k in range(i + 1, j + 1))
                    if km2 > 0 and lit2 > 0:
                        rend_junto = (km + km2) / (consumidos + lit2)
                        base = ref or ((consumidos + lit2) / (km + km2) * 100)
                        bajo = km / consumidos > REND_MAX_KM_L or l100 < base * PARCIAL_SI_MENOS_DE
                        alto = lit2 / km2 * 100 > base * PARCIAL_SIGUIENTE_MAS_DE
                        par = bajo and alto and REND_MIN_KM_L <= rend_junto <= REND_MAX_KM_L
                if par:
                    f["km_recorridos"] = round(km)
                    f["parcial_deducida"] = True
                    e["litros_acum"] += litros
                    e["previas"].append({"id": f.get("id"), "chofer": f.get("chofer") or "",
                                         "litros": round(litros, 2), "sin_km": False, "parcial": True,
                                         "fecha": f.get("fecha")})
                    continue
            if lleno and consumidos > 0:
                rend = km / consumidos
                # Un dato absurdo no se promedia con los buenos: se marca y
                # se muestra, pero no entra en el promedio del vehículo.
                if REND_MIN_KM_L <= rend <= REND_MAX_KM_L:
                    f["km_recorridos"] = round(km)
                    f["rendimiento"] = round(rend, 2)
                    f["litros_100km"] = round(consumidos / km * 100, 2)
                    f["litros_del_tramo"] = round(consumidos, 2)
                    f["consumo_valido"] = True
                    f["incluye"] = list(e["previas"])
                    # Tramo "limpio": todo lo consumido lo cargó quien lo
                    # cerró. Es el único que se le puede atribuir a un chofer.
                    f["tramo_limpio"] = not any(
                        p.get("sin_km") or (p.get("parcial") and p.get("chofer") != (f.get("chofer") or ""))
                        for p in e["previas"])
                    costo = float(f.get("costo_total") or 0)
                    f["costo_por_km"] = round(costo / km) if km else 0
                else:
                    f["km_recorridos"] = round(km)
                    f["rendimiento_dudoso"] = round(rend, 2)

        if lleno:
            # Tanque lleno: acá arranca el próximo tramo
            e["odo_ref"] = odo
            e["litros_acum"] = 0.0
            e["previas"] = []
        else:
            # Carga parcial: sus litros se suman al tramo en curso
            e["litros_acum"] += litros
            e["previas"].append({"id": f.get("id"), "chofer": f.get("chofer") or "",
                                 "litros": round(litros, 2), "sin_km": False,
                                 "fecha": f.get("fecha")})
            if e["odo_ref"] is None:
                e["odo_ref"] = odo

    filas.sort(key=lambda x: (x.get("fecha") or "", x.get("id") or 0), reverse=True)
    return filas


def consumo_promedio(cargas):
    """El consumo promedio real de un conjunto de cargas.

    Se suman todos los kilómetros y todos los litros y se divide una vez, en
    vez de promediar los rendimientos de cada tramo. Promediar ratios da un
    número engañoso: un tramo corto de 50 km pesaría lo mismo que uno de 800.
    """
    km = sum(c.get("km_recorridos") or 0 for c in cargas if c.get("consumo_valido"))
    litros = sum(c.get("litros_del_tramo") or 0 for c in cargas if c.get("consumo_valido"))
    tramos = sum(1 for c in cargas if c.get("consumo_valido"))
    if not litros or not km:
        return {"km_l": 0, "litros_100km": 0, "km_totales": 0,
                "litros_totales": 0, "tramos": 0}
    return {
        "km_l": round(km / litros, 2),
        "litros_100km": round(litros / km * 100, 2),
        "km_totales": round(km),
        "litros_totales": round(litros, 2),
        "tramos": tramos,
    }


def _actualizar_consumo_desde_combustible(vehiculo_id):
    """Guarda el consumo promedio del vehículo, que usan los presupuestos de
    turismo. Se calcula sobre el total de km y litros, no promediando tramos."""
    cargas = obtener_cargas_combustible(vehiculo_id=vehiculo_id, limite=1000)
    prom = consumo_promedio(cargas)
    if prom["km_l"]:
        conn = get_connection()
        conn.execute("UPDATE vehiculos SET consumo_km_litro=? WHERE id=?",
                     (prom["km_l"], vehiculo_id))
        conn.commit()
        conn.close()


def obtener_carga_combustible(carga_id):
    """Una carga puntual, para poder corregirla."""
    conn = get_connection()
    row = conn.execute("""
        SELECT c.*, v.patente, v.n_interno, v.marca, v.modelo
        FROM combustible c
        JOIN vehiculos v ON v.id = c.vehiculo_id
        WHERE c.id=?
    """, (carga_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def actualizar_carga_combustible(carga_id, datos):
    """Corrige una carga mal cargada.

    Se recalcula el costo y se vuelve a computar el consumo del vehículo, que
    depende de la secuencia de odómetros: cambiar un kilometraje afecta el
    rendimiento de esa carga y de la siguiente.
    """
    conn = get_connection()
    actual = conn.execute("SELECT * FROM combustible WHERE id=?", (carga_id,)).fetchone()
    if not actual:
        conn.close()
        return False, "No encontré esa carga."
    a = dict(actual)

    def num(clave, por_defecto):
        """Interpreta el número respetando los decimales: en litros el punto
        puede ser decimal, no separador de miles."""
        if clave not in datos or datos[clave] in (None, ""):
            return por_defecto
        from corporativos import a_numero
        v = a_numero(datos[clave], decimales=True)
        return v if v or str(datos[clave]).strip() in ("0", "0.0") else por_defecto

    litros = num("litros", a.get("litros") or 0)
    precio = num("precio_litro", a.get("precio_litro") or 0)
    odo = num("odometro", a.get("odometro") or 0)
    if litros <= 0:
        conn.close()
        return False, "Los litros tienen que ser mayores a cero."
    from corporativos import MAX_LITROS_POR_CARGA
    if litros > MAX_LITROS_POR_CARGA:
        conn.close()
        return False, (f"{litros:,.0f} litros es demasiado para una carga. "
                       f"Revisá el número.").replace(",", ".")
    if odo <= 0:
        conn.close()
        return False, "El kilometraje tiene que ser mayor a cero."

    costo = num("costo_total", 0) or (litros * precio)
    vehiculo_id = int(datos.get("vehiculo_id") or a["vehiculo_id"])

    conn.execute("""
        UPDATE combustible SET
            vehiculo_id=?, fecha=?, odometro=?, litros=?, precio_litro=?,
            costo_total=?, estacion=?, chofer=?, observaciones=?
        WHERE id=?
    """, (vehiculo_id,
          datos.get("fecha") or a.get("fecha"),
          odo, litros, precio, costo,
          datos.get("estacion", a.get("estacion") or ""),
          datos.get("chofer", a.get("chofer") or ""),
          datos.get("observaciones", a.get("observaciones") or ""),
          carga_id))
    conn.commit()
    conn.close()

    # El rendimiento se calcula sobre la secuencia de odómetros, así que hay
    # que recalcular el del vehículo viejo y el nuevo si se cambió de coche.
    _actualizar_consumo_desde_combustible(vehiculo_id)
    if vehiculo_id != a["vehiculo_id"]:
        _actualizar_consumo_desde_combustible(a["vehiculo_id"])
    return True, "Carga actualizada."


# ════════════════════════════════════════════════════════════════════════════
# CONSUMO DE REFERENCIA POR MODELO Y MOTOR
# ════════════════════════════════════════════════════════════════════════════
# Un consumo de 4,3 km/L no dice nada solo. Dice mucho comparado con lo que
# debería consumir ESE motor: un Scania K410 de 410 HP y una Sprinter no juegan
# en la misma cancha. Cada plan de mantenimiento ya identifica el modelo y el
# motor, así que la referencia se cuelga de ahí.

# Valores de arranque, en litros cada 100 km. Son órdenes de magnitud típicos
# para uso interurbano; se corrigen desde la pantalla con lo que mida la flota.
REFERENCIAS_CONSUMO = {
    "Scania K310":      33.0,
    "Scania K340":      34.0,
    "Scania K360":      34.5,
    "Scania K380":      35.0,
    "Scania K410":      36.0,
    "Scania K420":      36.5,
    "Scania K124":      38.0,
    "Mercedes-Benz O500 RS":  34.0,
    "Mercedes-Benz O500 RSD": 36.0,
    "Mercedes-Benz Sprinter": 13.0,
    "Volvo B430R":      36.0,
    "Volvo B420R":      35.0,
    "Volkswagen 9.150": 22.0,
    # 24 y no 25: la empresa lo fijó un poco más exigente a propósito
    "Mercedes-Benz LO-915": 24.0,
    "Agrale Volare":    18.0,
    "Hyundai H350":     12.0,
}


def _migrar_referencias_consumo(conn):
    """Agrega la columna de consumo de referencia a los planes y la completa
    con los valores de arranque para los que todavía no tienen."""
    from db_compat import columnas_de_tabla
    try:
        cols = columnas_de_tabla(conn, "planes_mantenimiento")
        if "consumo_referencia" not in cols:
            conn.execute("ALTER TABLE planes_mantenimiento "
                         "ADD COLUMN consumo_referencia REAL DEFAULT 0")
        conn.commit()
    except Exception:
        conn.rollback()
        return
    try:
        planes = conn.execute("""SELECT id, nombre FROM planes_mantenimiento
                                 WHERE COALESCE(consumo_referencia,0) = 0""").fetchall()
        for p in planes:
            nombre = p["nombre"] or ""
            for clave, valor in REFERENCIAS_CONSUMO.items():
                if nombre.upper().startswith(clave.upper()):
                    conn.execute("UPDATE planes_mantenimiento SET consumo_referencia=? WHERE id=?",
                                 (valor, p["id"]))
                    break
        conn.commit()
    except Exception:
        conn.rollback()


# Micros Marcopolo Senior sobre chasis Mercedes-Benz LO-915. Habían quedado
# con el plan de Volkswagen porque ese plan se llama "Senior", que es la
# carrocería y no la marca.
MOVILES_MB_LO915 = ["1500", "1600", "1700", "1800", "1900", "2108"]


def reasignar_mercedes_lo915():
    """Pasa esos móviles al plan del Mercedes LO-915.

    Solo toca a los que tienen el plan de Volkswagen o ninguno: si después
    alguien los asigna a mano a otro plan, no se pisa. Conserva el kilometraje
    inicial del plan anterior, así el preventivo sigue contando desde donde
    venía. La marca se corrige solo si decía Volkswagen o estaba vacía.
    """
    conn = get_connection()
    try:
        nuevo = conn.execute("""SELECT id FROM planes_mantenimiento
                                WHERE nombre LIKE 'Mercedes-Benz LO-915%'""").fetchone()
        viejo = conn.execute("""SELECT id FROM planes_mantenimiento
                                WHERE nombre LIKE 'Volkswagen 9.150%'""").fetchone()
        if not nuevo:
            conn.close()
            return 0
        nuevo_id = nuevo["id"]
        viejo_id = viejo["id"] if viejo else None
        cambiados = 0
        for interno in MOVILES_MB_LO915:
            v = conn.execute("SELECT id, marca FROM vehiculos WHERE n_interno=?",
                             (interno,)).fetchone()
            if not v:
                continue
            vp = conn.execute("SELECT plan_id FROM vehiculo_plan WHERE vehiculo_id=?",
                              (v["id"],)).fetchone()
            if vp and vp["plan_id"] not in (viejo_id, None):
                continue                        # tiene otro plan a propósito
            if vp and vp["plan_id"] == nuevo_id:
                continue                        # ya estaba bien
            # Se conserva el kilometraje inicial que tenía, así el preventivo
            # sigue contando desde donde venía. Mismo patrón que asignar_plan:
            # un INSERT directo falla en PostgreSQL porque esta tabla no tiene
            # columna id.
            km_ini = conn.execute("SELECT km_inicial FROM vehiculo_plan WHERE vehiculo_id=?",
                                  (v["id"],)).fetchone()
            km_ini = float(km_ini["km_inicial"] or 0) if km_ini else 0
            conn.execute("""
                INSERT INTO vehiculo_plan (vehiculo_id, plan_id, km_inicial)
                VALUES (?,?,?)
                ON CONFLICT(vehiculo_id) DO UPDATE SET plan_id=excluded.plan_id
            """, (v["id"], nuevo_id, km_ini))
            cambiados += 1
            marca = (v["marca"] or "").strip().upper()
            if not marca or "VOLKSWAGEN" in marca or marca == "VW":
                conn.execute("UPDATE vehiculos SET marca=?, modelo=? WHERE id=?",
                             ("Mercedes-Benz", "LO-915 Marcopolo Senior", v["id"]))
        conn.commit()
    except Exception:
        conn.rollback()
        cambiados = 0
    conn.close()
    return cambiados


def sembrar_referencias_consumo():
    """Completa el consumo esperado de los planes que no lo tengan. Se llama
    después de crear los planes, no antes: si no, no habría nada que completar."""
    conn = get_connection()
    try:
        _migrar_referencias_consumo(conn)
    finally:
        conn.close()


def _todas_las_referencias():
    """La referencia de consumo de todos los coches, en una sola consulta."""
    conn = get_connection()
    try:
        rows = conn.execute("""
            SELECT v.id, COALESCE(v.consumo_referencia_propia, 0) AS propia,
                   p.nombre AS plan, COALESCE(p.consumo_referencia, 0) AS ref_modelo
            FROM vehiculos v
            LEFT JOIN vehiculo_plan vp ON vp.vehiculo_id = v.id
            LEFT JOIN planes_mantenimiento p ON p.id = vp.plan_id
        """).fetchall()
    except Exception:
        rows = []
    conn.close()
    return {r["id"]: (float(r["propia"] or 0), r["plan"], float(r["ref_modelo"] or 0))
            for r in rows}


def _olvidar_referencias():
    """Cuando se cambia una referencia, el pedido en curso deja de usar lo que
    tenía guardado."""
    try:
        from flask import g, has_request_context
        if has_request_context():
            g._refs_consumo = None
    except Exception:
        pass


def referencia_de_vehiculo(vehiculo_id):
    """El consumo esperado de ese bus.

    Si al coche se le cargó un consumo propio, manda ese; si no, el de su
    modelo y motor. Devuelve None si no tiene ni uno ni otro (sin plan
    asignado y sin valor propio).

    Las pantallas de combustible piden la referencia de cada coche, y antes
    eso eran dos consultas por coche: 356 consultas para una flota de 89, que
    con la base en otra región se volvían segundos de espera. Ahora la primera
    vez que se pide se traen las de todos los coches juntas y el resto del
    pedido las reusa.
    """
    datos = None
    try:
        from flask import g, has_request_context
        if has_request_context():
            if getattr(g, "_refs_consumo", None) is None:
                g._refs_consumo = _todas_las_referencias()
            datos = g._refs_consumo.get(vehiculo_id)
        else:
            datos = _todas_las_referencias().get(vehiculo_id)
    except Exception:
        datos = _todas_las_referencias().get(vehiculo_id)
    if not datos:
        return None
    propia, plan, ref_modelo = datos

    if propia > 0:
        return {
            "modelo": "este coche (referencia propia)",
            "litros_100km": round(propia, 2),
            "km_l": round(100 / propia, 2),
            "propia": True,
            "modelo_plan": plan,
            "ref_modelo": round(ref_modelo, 2) if ref_modelo else None,
        }
    if not ref_modelo:
        return None
    return {
        "modelo": plan,
        "litros_100km": round(ref_modelo, 2),
        "km_l": round(100 / ref_modelo, 2),
        "propia": False,
    }


def comparar_con_referencia(vehiculo_id, consumo_real):
    """Compara el consumo medido contra lo esperado para ese motor.

    Cuando no se puede comparar informa POR QUÉ, que son dos cosas distintas
    y se arreglan de manera distinta: o al bus le falta el plan de
    mantenimiento (de ahí sale el modelo y su consumo esperado), o todavía no
    hay con qué medir su consumo real, que necesita al menos dos cargas
    seguidas con el kilometraje bien cargado.
    """
    ref = referencia_de_vehiculo(vehiculo_id)
    hay_consumo = bool(consumo_real and consumo_real.get("litros_100km"))

    if not ref and not hay_consumo:
        return {"sin_datos": True, "estado": "sin_datos",
                "motivo": "falta el plan del bus y no hay consumo medido",
                "que_hacer": "Asignale el plan de mantenimiento y cargá al menos "
                             "dos cargas seguidas con el kilometraje."}
    if not ref:
        return {"sin_datos": True, "estado": "sin_plan",
                "motivo": "el bus no tiene plan de mantenimiento asignado",
                "que_hacer": "En Planes, asignale el modelo que corresponde: "
                             "de ahí sale cuánto debería consumir."}
    if not hay_consumo:
        return {"sin_datos": True, "estado": "sin_consumo",
                "modelo": ref["modelo"],
                "esperado_litros_100km": ref["litros_100km"],
                "motivo": "todavía no se puede medir su consumo",
                "que_hacer": "Hacen falta al menos dos cargas seguidas del mismo "
                             "bus con el kilometraje del tablero bien cargado."}
    real = consumo_real["litros_100km"]
    esperado = ref["litros_100km"]
    desvio = (real - esperado) / esperado * 100

    if desvio > 15:
        estado, lectura = "malo", "consume bastante más de lo esperado para este motor"
    elif desvio > 7:
        estado, lectura = "atencion", "consume algo más de lo esperado"
    elif desvio < -15:
        estado, lectura = "revisar", "consume mucho menos de lo esperado: puede faltar cargar kilómetros"
    else:
        estado, lectura = "bien", "dentro de lo esperado para este motor"

    return {
        "modelo": ref["modelo"],
        "esperado_litros_100km": esperado,
        "esperado_km_l": ref["km_l"],
        "real_litros_100km": real,
        "real_km_l": consumo_real.get("km_l", 0),
        "desvio_pct": round(desvio, 1),
        "estado": estado,
        "lectura": lectura,
    }


def referencias_consumo():
    """Todas las referencias cargadas, para verlas y corregirlas."""
    conn = get_connection()
    try:
        rows = [dict(r) for r in conn.execute("""
            SELECT p.id, p.nombre, COALESCE(p.consumo_referencia,0) AS consumo_referencia,
                   (SELECT COUNT(*) FROM vehiculo_plan vp WHERE vp.plan_id = p.id) AS vehiculos
            FROM planes_mantenimiento p ORDER BY p.nombre
        """).fetchall()]
    except Exception:
        rows = []
    conn.close()
    for r in rows:
        ref = float(r["consumo_referencia"] or 0)
        r["km_l"] = round(100 / ref, 2) if ref else 0
    return rows


def guardar_referencia_consumo(plan_id, litros_100km):
    """Corrige el consumo esperado de un modelo."""
    _olvidar_referencias()
    try:
        v = float(str(litros_100km).replace(",", "."))
    except Exception:
        return False, "El valor no es un número."
    if v < 0 or v > 200:
        return False, "Ese consumo está fuera de rango."
    conn = get_connection()
    conn.execute("UPDATE planes_mantenimiento SET consumo_referencia=? WHERE id=?",
                 (v, plan_id))
    conn.commit()
    conn.close()
    return True, f"Consumo de referencia actualizado a {v} L cada 100 km."


def referencias_por_coche():
    """Cada coche con el consumo de su modelo y, si tiene, el propio."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT v.id, v.n_interno, v.patente, v.marca, v.modelo,
               COALESCE(v.consumo_referencia_propia, 0) AS propia,
               p.nombre AS plan, COALESCE(p.consumo_referencia, 0) AS ref_modelo
        FROM vehiculos v
        LEFT JOIN vehiculo_plan vp ON vp.vehiculo_id = v.id
        LEFT JOIN planes_mantenimiento p ON p.id = vp.plan_id
        WHERE COALESCE(v.activo, 1) = 1
    """).fetchall()
    conn.close()
    salida = []
    for r in rows:
        d = dict(r)
        d["propia"] = round(float(d["propia"] or 0), 2) or None
        d["ref_modelo"] = round(float(d["ref_modelo"] or 0), 2) or None
        d["vigente"] = d["propia"] or d["ref_modelo"]
        salida.append(d)
    # Ordenados por número de coche; los que tienen letras, al final
    def orden(d):
        n = str(d.get("n_interno") or "").strip()
        return (0, int(n), "") if n.isdigit() else (1, 0, n.upper() or "~")
    return sorted(salida, key=orden)


def guardar_referencia_coche(vehiculo_id, litros_100km):
    """Le pone a un coche su propio consumo esperado. Vacío o cero lo saca y
    el coche vuelve a usar el de su modelo."""
    _olvidar_referencias()
    txt = str(litros_100km if litros_100km is not None else "").strip()
    if not txt:
        v = 0.0
    else:
        try:
            v = float(txt.replace(",", "."))
        except Exception:
            return False, "El valor no es un número."
        if v < 0 or v > 200:
            return False, "Ese consumo está fuera de rango."
    conn = get_connection()
    conn.execute("UPDATE vehiculos SET consumo_referencia_propia=? WHERE id=?",
                 (v, vehiculo_id))
    conn.commit()
    conn.close()
    if not v:
        return True, "Se le sacó el valor propio: vuelve a usar el de su modelo."
    num = f"{v:g}".replace(".", ",")
    return True, f"Este coche ahora se compara contra {num} L cada 100 km."


# ════════════════════════════════════════════════════════════════════════════
# CONTROL ESTADÍSTICO DEL CONSUMO — detección de desvíos y posibles robos
# ════════════════════════════════════════════════════════════════════════════
# Lo que enseña el control estadístico de procesos: cada coche tiene su propio
# consumo normal, que sale de su propia historia y no de una ficha técnica. Se
# arma una banda alrededor de ese normal y todo lo que cae fuera se revisa.
#
# Una diferencia con la planilla del curso: la banda NO se calcula con el
# promedio y la desviación estándar comunes, sino con la mediana y la
# desviación mediana. Motivo: si un tanque robado entra en el cálculo del
# promedio, agranda la banda y termina escondiéndose adentro. La mediana no se
# deja arrastrar por un valor extremo, así que el robo queda afuera.

TANQUES_MIN_ESTANDAR = 5      # con menos, la banda de un coche no es confiable
SIGMAS_REVISAR = 2            # afuera de 2 desvíos: hay que mirarlo
SIGMAS_ALERTA = 3             # afuera de 3 desvíos: muy improbable que sea normal
DESVIO_MIN_PCT = 6            # piso de la banda: el "tanque lleno" nunca es exacto,
                              # así que diferencias chicas no son señal de nada


def _mediana(v):
    v = sorted(v)
    n = len(v)
    if not n:
        return 0
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


def _estandar_de(valores):
    """Consumo normal de un coche y su banda de control.

    Devuelve la mediana, el desvío robusto (1,4826 × desviación mediana, que
    equivale a la desviación estándar cuando los datos son normales) y los
    límites. También el promedio y la desviación estándar comunes, que son los
    que muestra la planilla del curso, para poder compararlos.
    """
    import statistics as st
    med = _mediana(valores)
    mad = _mediana([abs(x - med) for x in valores])
    sigma = 1.4826 * mad
    sigma = max(sigma, med * DESVIO_MIN_PCT / 100)
    return {
        "mediana": round(med, 2),
        "sigma": round(sigma, 2),
        "lcs": round(med + SIGMAS_REVISAR * sigma, 2),
        "lcs_alerta": round(med + SIGMAS_ALERTA * sigma, 2),
        "lci": round(max(0, med - SIGMAS_REVISAR * sigma), 2),
        "promedio": round(st.mean(valores), 2),
        "desv_estandar": round(st.pstdev(valores), 2) if len(valores) > 1 else 0,
        "tanques": len(valores),
    }


def control_estadistico_combustible(desde=None, hasta=None):
    """Revisa las cargas buscando consumos que no cierran.

    La banda de cada coche se arma con TODA su historia hasta la fecha de
    corte, no solo con el período elegido: cinco tanques de una semana no
    alcanzan para saber qué es normal. Las alertas sí se muestran solo del
    período.

    Busca cinco cosas:
      - tanques que consumieron fuera de la banda del propio coche
      - choferes que, en los coches que manejan, consumen sistemáticamente más
        que el normal de cada coche
      - cargas más grandes de lo que suele entrar en ese coche (esto funciona
        aunque no se haya cargado el kilometraje)
      - dos cargas del mismo coche el mismo día
      - cargas sin kilometraje, que quedan afuera de todo control
    """
    todas = obtener_cargas_combustible(hasta=hasta, limite=100000)
    en_periodo = [c for c in todas
                  if (not desde or (c.get("fecha") or "") >= desde)
                  and (not hasta or (c.get("fecha") or "") <= hasta)]
    ids_periodo = {c["id"] for c in en_periodo}

    # ── Estándar propio de cada coche ──
    por_bus = {}
    for c in todas:
        por_bus.setdefault(c["vehiculo_id"], []).append(c)

    estandares = {}
    for vid, cargas in por_bus.items():
        medidos = [c["litros_100km"] for c in cargas if c.get("consumo_valido")]
        if len(medidos) >= TANQUES_MIN_ESTANDAR:
            estandares[vid] = _estandar_de(medidos)

    def _info_bus(c):
        return {"vehiculo_id": c["vehiculo_id"], "bus": c.get("n_interno") or c.get("patente") or "—",
                "patente": c.get("patente") or ""}

    # ── 1. Tanques fuera de la banda ──
    alertas = []
    for c in en_periodo:
        if not c.get("consumo_valido"):
            continue
        est = estandares.get(c["vehiculo_id"])
        l100 = c["litros_100km"]
        if est:
            base, lcs, lcs_a, lci = est["mediana"], est["lcs"], est["lcs_alerta"], est["lci"]
            fuente = "propio"
        else:
            ref = referencia_de_vehiculo(c["vehiculo_id"])
            if not ref:
                continue
            # Sin historia suficiente se compara contra el motor, con más margen
            base = ref["litros_100km"]
            lcs, lcs_a, lci = base * 1.20, base * 1.35, base * 0.75
            fuente = "motor"
        if l100 > lcs_a:
            nivel = "alerta"
        elif l100 > lcs:
            nivel = "revisar"
        elif l100 < lci:
            nivel = "bajo"
        else:
            continue
        litros_de_mas = max(0, (l100 - base) / 100 * (c.get("km_recorridos") or 0))
        # Si el tramo incluye cargas sin kilometraje, lo consumido no es solo
        # de quien lo cerró: se muestran todos los que cargaron en el medio.
        sin_km_previas = [p for p in (c.get("incluye") or []) if p.get("sin_km")]
        involucrados = sorted({p["chofer"] for p in sin_km_previas if p["chofer"]}
                              | ({c.get("chofer")} if c.get("chofer") else set()))
        alertas.append({**_info_bus(c), "id": c["id"], "fecha": c["fecha"],
                        "chofer": c.get("chofer") or "", "origen": c.get("origen") or "taller",
                        "ambigua": bool(sin_km_previas),
                        "involucrados": involucrados,
                        "cargas_sin_km": [{"chofer": p["chofer"] or "—", "litros": p["litros"],
                                           "fecha": p["fecha"]} for p in sin_km_previas],
                        "litros": round(float(c.get("litros") or 0), 2),
                        "km": c.get("km_recorridos"), "litros_100km": l100,
                        "normal": round(base, 2), "limite": round(lcs, 2),
                        "desvio_pct": round((l100 - base) / base * 100, 1) if base else 0,
                        "litros_de_mas": round(litros_de_mas, 1),
                        "gs_de_mas": round(litros_de_mas * float(c.get("precio_litro") or 0)),
                        "nivel": nivel, "estandar": fuente})
    orden = {"alerta": 0, "revisar": 1, "bajo": 2}
    alertas.sort(key=lambda a: (orden[a["nivel"]], -a["desvio_pct"]))

    # ── Agrupar por coche y distinguir dos situaciones muy distintas ──
    # Un robo da picos sueltos: el coche anda normal y de golpe un tanque se
    # dispara. Un coche que da SIEMPRE el mismo número alto no es un robo: es
    # que la referencia de su motor no le corresponde (plan mal asignado o
    # valor a ajustar). Mezclarlos llena la lista de falsas alarmas.
    por_coche = {}
    for a in alertas:
        g = por_coche.setdefault(a["vehiculo_id"], {
            "vehiculo_id": a["vehiculo_id"], "bus": a["bus"], "patente": a["patente"],
            "estandar": a["estandar"], "normal": a["normal"], "tanques": []})
        g["tanques"].append(a)

    for vid, g in por_coche.items():
        medidos = [c["litros_100km"] for c in por_bus.get(vid, []) if c.get("consumo_valido")]
        g["medidos"] = len(medidos)
        g["patron"] = "puntual"
        # Con estándar propio el nivel parejo ya está absorbido en la banda:
        # lo que queda afuera son picos. Solo se evalúa contra el motor.
        if g["estandar"] == "motor" and len(medidos) >= 2:
            lcs_motor = g["tanques"][0]["limite"]
            arriba = sum(1 for v in medidos if v > lcs_motor) / len(medidos)
            med = _mediana(medidos)
            dispersion = (max(medidos) - min(medidos)) / med if med else 1
            if arriba >= 0.7 and dispersion <= 0.20:
                g["patron"] = "parejo"
                g["consumo_real"] = round(med, 2)
        g["desvio_max"] = max(t["desvio_pct"] for t in g["tanques"])
        g["litros_de_mas"] = round(sum(t["litros_de_mas"] for t in g["tanques"]), 1)
        g["gs_de_mas"] = round(sum(t["gs_de_mas"] for t in g["tanques"]))
        g["nivel"] = min((t["nivel"] for t in g["tanques"]), key=lambda n: orden[n])
        g["tanques"].sort(key=lambda t: t["fecha"])
        g["fechas"] = [t["fecha"] for t in g["tanques"]]
        for t in g["tanques"]:
            t["patron"] = g["patron"]

    coches = sorted(por_coche.values(),
                    key=lambda g: (g["patron"] == "parejo", orden[g["nivel"]], -g["desvio_max"]))

    # ── 2. Choferes: cuánto se apartan del normal de cada coche que manejan ──
    ch = {}
    for c in en_periodo:
        nombre = (c.get("chofer") or "").strip()
        if not nombre:
            continue
        d = ch.setdefault(nombre, {"chofer": nombre, "cargas": 0, "medidos": 0,
                                   "sin_km": 0, "ratios": [], "buses": set(),
                                   "alertas": 0, "litros": 0.0})
        d["cargas"] += 1
        d["litros"] += float(c.get("litros") or 0)
        d["buses"].add(c.get("n_interno") or c.get("patente") or "—")
        if c.get("sin_odometro") or not float(c.get("odometro") or 0):
            d["sin_km"] += 1
        est = estandares.get(c["vehiculo_id"])
        # Solo cuentan los tramos limpios: si en el medio hubo una carga sin
        # kilometraje de otro chofer, no se le puede cargar la cuenta a este.
        if c.get("consumo_valido") and c.get("tramo_limpio") and est and est["mediana"]:
            d["medidos"] += 1
            d["ratios"].append(c["litros_100km"] / est["mediana"])
    # Solo los picos cuentan contra el chofer: un coche que consume parejo
    # por encima de su motor no es responsabilidad de quien lo maneja
    ids_alerta = {(a["chofer"], a["id"]) for a in alertas
                  if a["nivel"] in ("alerta", "revisar") and not a["ambigua"]
                  and a.get("patron") != "parejo"}
    for a in ids_alerta:
        if a[0] in ch:
            ch[a[0]]["alertas"] += 1
    choferes = []
    for d in ch.values():
        r = d.pop("ratios")
        d["buses"] = sorted(d["buses"])
        d["litros"] = round(d["litros"], 2)
        d["desvio_pct"] = round((_mediana(r) - 1) * 100, 1) if len(r) >= 2 else None
        d["pct_sin_km"] = round(d["sin_km"] / d["cargas"] * 100) if d["cargas"] else 0
        choferes.append(d)
    choferes.sort(key=lambda d: (d["desvio_pct"] is None, -(d["desvio_pct"] or 0)))

    # ── 3. Cargas más grandes de lo que suele entrar en el coche ──
    # No necesita kilometraje: un tanque no se estira. Si un coche siempre
    # carga alrededor de 200 litros y aparece una de 320, esos 120 litros
    # fueron a algún lado.
    grandes = []
    for vid, cargas in por_bus.items():
        tam = [float(c.get("litros") or 0) for c in cargas if float(c.get("litros") or 0) > 0]
        if len(tam) < TANQUES_MIN_ESTANDAR:
            continue
        # Mismo criterio que el consumo: mediana y desvío robusto, así una
        # carga inflada no agranda el "tamaño normal" y se esconde.
        med = _mediana(tam)
        sig = max(1.4826 * _mediana([abs(x - med) for x in tam]), med * 0.10)
        tope = med + SIGMAS_ALERTA * sig
        for c in cargas:
            lit = float(c.get("litros") or 0)
            if c["id"] in ids_periodo and lit > tope:
                grandes.append({**_info_bus(c), "id": c["id"], "fecha": c["fecha"],
                                "chofer": c.get("chofer") or "",
                                "sin_km": not float(c.get("odometro") or 0),
                                "litros": round(lit, 2), "habitual": round(med, 1),
                                "tope": round(tope, 1), "exceso": round(lit - med, 1)})
    grandes.sort(key=lambda g: -g["exceso"])

    # ── 4. Dos cargas del mismo coche el mismo día ──
    dia = {}
    for c in en_periodo:
        if float(c.get("litros") or 0) >= 30:
            dia.setdefault((c["vehiculo_id"], c["fecha"]), []).append(c)
    mismo_dia = []
    for (vid, fecha), cs in dia.items():
        if len(cs) < 2:
            continue
        mismo_dia.append({**_info_bus(cs[0]), "fecha": fecha, "cantidad": len(cs),
                          "litros": round(sum(float(x.get("litros") or 0) for x in cs), 2),
                          "detalle": [{"id": x["id"], "chofer": x.get("chofer") or "—",
                                       "litros": round(float(x.get("litros") or 0), 2),
                                       "hora": (x.get("cargado_el") or "")[11:16]} for x in cs]})
    mismo_dia.sort(key=lambda m: m["fecha"], reverse=True)

    # ── 5. Resumen por coche, con la serie para el gráfico de control ──
    buses = []
    for vid, est in estandares.items():
        cargas = por_bus[vid]
        medidas = sorted([c for c in cargas if c.get("consumo_valido")], key=lambda c: c["fecha"])
        km = sum(c.get("km_recorridos") or 0 for c in medidas)
        costo = sum(float(c.get("costo_total") or 0) for c in medidas)
        ref = referencia_de_vehiculo(vid)
        buses.append({**_info_bus(cargas[0]), **est,
                      "cpk": round(costo / km) if km else 0,
                      "referencia_motor": ref["litros_100km"] if ref else None,
                      "alertas": sum(1 for a in alertas if a["vehiculo_id"] == vid
                                     and a["nivel"] in ("alerta", "revisar")),
                      "serie": [{"fecha": c["fecha"], "l100": c["litros_100km"],
                                 "chofer": c.get("chofer") or "",
                                 "km": c.get("km_recorridos"),
                                 "litros": c.get("litros_del_tramo")} for c in medidas[-40:]]})
    buses.sort(key=lambda b: (-b["alertas"], b["bus"]))

    sin_km = sum(1 for c in en_periodo if not float(c.get("odometro") or 0))
    return {
        "alertas": alertas,
        "choferes": choferes,
        "cargas_grandes": grandes,
        "mismo_dia": mismo_dia,
        "buses": buses,
        "resumen": {
            "cargas": len(en_periodo),
            "medidas": sum(1 for c in en_periodo if c.get("consumo_valido")),
            "sin_km": sin_km,
            "pct_sin_km": round(sin_km / len(en_periodo) * 100) if en_periodo else 0,
            "buses_con_estandar": len(estandares),
            "buses_total": len({c["vehiculo_id"] for c in en_periodo}),
            "alertas": sum(1 for a in alertas if a["nivel"] == "alerta" and a.get("patron") != "parejo"),
            "revisar": sum(1 for a in alertas if a["nivel"] == "revisar" and a.get("patron") != "parejo"),
            "coches_puntuales": sum(1 for g in coches if g["patron"] == "puntual" and g["nivel"] != "bajo"),
            "coches_parejos": sum(1 for g in coches if g["patron"] == "parejo"),
            "gs_de_mas": round(sum(a["gs_de_mas"] for a in alertas
                                   if a["nivel"] in ("alerta", "revisar") and a.get("patron") != "parejo")),
            "litros_de_mas": round(sum(a["litros_de_mas"] for a in alertas
                                       if a["nivel"] in ("alerta", "revisar") and a.get("patron") != "parejo"), 1),
            # Si nadie cargó precio, los guaraníes dan cero: se avisa en vez
            # de mostrar "Gs. 0" como si no hubiera costo
            "sin_precio": not any(float(c.get("precio_litro") or 0) > 0 for c in en_periodo),
        },
        "coches": coches,
        "parametros": {"tanques_min": TANQUES_MIN_ESTANDAR,
                       "sigmas_revisar": SIGMAS_REVISAR, "sigmas_alerta": SIGMAS_ALERTA},
    }


def eliminar_carga_combustible(carga_id):
    """Elimina una carga de combustible."""
    conn = get_connection()
    vid = conn.execute("SELECT vehiculo_id FROM combustible WHERE id=?", (carga_id,)).fetchone()
    conn.execute("DELETE FROM combustible WHERE id=?", (carga_id,))
    conn.commit()
    conn.close()
    if vid:
        _actualizar_consumo_desde_combustible(vid["vehiculo_id"])


def estadisticas_combustible(desde=None, hasta=None):
    """Resumen del combustible: total litros, total gasto, rendimiento por vehículo."""
    cargas = obtener_cargas_combustible(desde=desde, hasta=hasta, limite=5000)
    total_litros = sum(float(c.get("litros") or 0) for c in cargas)
    total_gasto = sum(float(c.get("costo_total") or 0) for c in cargas)
    # Agrupar rendimiento por vehículo
    por_veh = {}
    for c in cargas:
        vid = c["vehiculo_id"]
        if vid not in por_veh:
            por_veh[vid] = {
                "vehiculo_id": vid, "patente": c.get("patente"), "n_interno": c.get("n_interno"),
                "litros": 0, "gasto": 0, "rendimientos": [], "cargas": 0,
            }
        por_veh[vid]["litros"] += float(c.get("litros") or 0)
        por_veh[vid]["gasto"] += float(c.get("costo_total") or 0)
        por_veh[vid]["cargas"] += 1
        if c.get("rendimiento"):
            por_veh[vid]["rendimientos"].append(c["rendimiento"])
    # Calcular promedio de rendimiento por vehículo
    ranking = []
    for v in por_veh.values():
        rends = v.pop("rendimientos")
        v["rendimiento_prom"] = round(sum(rends) / len(rends), 2) if rends else None
        v["litros"] = round(v["litros"])
        v["gasto"] = round(v["gasto"])
        ranking.append(v)
    ranking.sort(key=lambda x: (x["rendimiento_prom"] is None, x["rendimiento_prom"] or 0))
    return {
        "total_litros": round(total_litros),
        "total_gasto": round(total_gasto),
        "total_cargas": len(cargas),
        "ranking": ranking,
    }
