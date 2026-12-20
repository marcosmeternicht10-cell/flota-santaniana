// Panel de gerencia: lee /api/gerencia/panel y presenta lo que requiere
// atención, la operación del día, el taller, las finanzas y los indicadores
// del mes. Solo consulta: no hay nada que guardar desde esta pantalla.
"use strict";

const G = { fecha: null, mes: null, d: null, todas: false, soloSin: false, parados: false, cargado: 0,
  abiertos: {}, todasOts: false };
const NF = new Intl.NumberFormat("es-PY", { maximumFractionDigits: 0 });
const MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
  "setiembre", "octubre", "noviembre", "diciembre"];
const NOMBRE = (() => {
  const t = (document.getElementById("gSaludo").textContent || "").trim().replace(/,/g, " ");
  const p = t.split(/\s+/).filter(Boolean);
  // "FRANCO, JAVIER" → Javier · "Javier Franco" → Javier
  const n = (t === t.toUpperCase() && p.length > 1) ? p[p.length - 1] : (p[0] || "");
  return n ? n[0].toUpperCase() + n.slice(1).toLowerCase() : "";
})();

function num(n) { return NF.format(Math.round(n || 0)); }
function gs(n) { return "Gs. " + num(n); }
function corto(n) {
  n = Math.round(n || 0);
  const a = Math.abs(n);
  const f = (v, dec) => v.toLocaleString("es-PY", { maximumFractionDigits: dec });
  if (a >= 1e9) return f(n / 1e9, 2) + " mil M";
  if (a >= 1e6) return f(n / 1e6, a >= 1e8 ? 0 : 1) + " M";
  if (a >= 1e3) return f(n / 1e3, 0) + " mil";
  return String(n);
}
function gsCorto(n) { return "Gs. " + corto(n); }
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function plural(n, uno, varios) { return `${num(n)} ${n === 1 ? uno : varios}`; }
function cap(s) { s = String(s || ""); return s ? s[0].toUpperCase() + s.slice(1) : s; }
function isoMas(iso, dias) {
  const d = new Date(iso + "T12:00:00");
  d.setDate(d.getDate() + dias);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
function minutos(h) { return (+String(h).slice(0, 2)) * 60 + (+String(h).slice(3, 5)); }

// ─── Carga ──────────────────────────────────────────────────────────────────
async function gCargar() {
  const act = document.getElementById("gAct");
  act.classList.add("g-girando");
  const q = new URLSearchParams();
  if (G.fecha) q.set("fecha", G.fecha);
  if (G.mes) q.set("mes", G.mes);
  try {
    const r = await fetch("/api/gerencia/panel?" + q.toString(), { credentials: "same-origin", cache: "no-store" });
    if (r.status === 401) { location.href = "/login"; return; }
    if (!r.ok) throw new Error("HTTP " + r.status);
    G.d = await r.json();
    G.cargado = Date.now();
    pintar();
    act.innerHTML = `<i class="ti ti-refresh"></i> Actualizado ${esc(G.d.actualizado)}`;
  } catch (e) {
    act.innerHTML = `<i class="ti ti-wifi-off"></i> Sin conexión; se reintentará en unos minutos`;
  } finally {
    act.classList.remove("g-girando");
  }
}

function gMoverDia(n) {
  if (!G.d) return;
  const f = isoMas(G.d.operacion.fecha, n);
  G.fecha = f === G.d.hoy ? null : f;
  G.todas = false; G.soloSin = false;
  gCargar();
}
function gIrHoy() { G.fecha = null; G.todas = false; G.soloSin = false; gCargar(); }
function gMes(m) { G.mes = m; gCargar(); }
function gVerTodas() { G.todas = !G.todas; G.soloSin = false; pintarOperacion(); }
function gSoloSin() { G.soloSin = !G.soloSin; G.todas = false; pintarOperacion(); }
function gVerParados() { G.parados = !G.parados; pintarOperacion(); }
async function gSalir() {
  try { await fetch("/api/logout", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }); } catch (e) { /* sigue */ }
  location.href = "/login";
}

// ─── Pintado ────────────────────────────────────────────────────────────────
function pintar() {
  const d = G.d, op = d.operacion;
  document.getElementById("gSaludo").textContent = NOMBRE ? `${d.saludo}, ${NOMBRE}` : d.saludo;
  document.getElementById("gFecha").textContent = fechaLargaHoy(d.hoy);
  document.getElementById("gResumen").innerHTML = resumenHero(d.resumen);
  pintarEstado();
  document.getElementById("gBtnHoy").classList.toggle("g-activo", op.es_hoy);
  document.getElementById("gOpTit").textContent = op.es_hoy ? "Operación del día" : cap(op.fecha_larga);
  pintarTiles();
  pintarAtencion();
  pintarOperacion();
  pintarTaller();
  pintarPlata();
  pintarIndicadores();
}

const DIAS_SEM = ["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"];
function fechaLargaHoy(iso) {
  const f = new Date(iso + "T12:00:00");
  return `${cap(DIAS_SEM[f.getDay()])} ${f.getDate()} de ${MESES[f.getMonth()]}`;
}

function resumenHero(r) {
  const k = r.kpis, partes = [];
  if (!k.trafico_cargado) {
    partes.push("El tráfico del día aún no fue cargado.");
  } else {
    partes.push(`<b>${plural(k.salidas, "salida programada", "salidas programadas")}</b> para hoy: ` +
      `${num(k.salieron)} ya ${k.salieron === 1 ? "cumplió" : "cumplieron"} su horario.`);
    if (k.sin_coche) partes.push(`<span class="g-alerta-txt">${plural(k.sin_coche, "salida sin coche asignado", "salidas sin coche asignado")}.</span>`);
  }
  partes.push(`Flota disponible: <b>${num(k.flota_disponible)} de ${num(k.flota_total)}</b> coches.`);
  return partes.join(" ");
}

function pintarEstado() {
  const a = G.d.resumen.atencion, el = document.getElementById("gEstado");
  const altas = a.filter(x => x.nivel === "alta").length;
  el.hidden = false;
  el.className = "g-estado " + (altas ? "rojo" : a.length ? "ambar" : "verde");
  el.innerHTML = a.length
    ? `<i class="ti ${altas ? "ti-alert-octagon" : "ti-alert-triangle"}"></i><span>${plural(a.length, "situación requiere atención", "situaciones requieren atención")}${altas ? ` · ${plural(altas, "prioritaria", "prioritarias")}` : ""}</span><i class="ti ti-arrow-down"></i>`
    : `<i class="ti ti-circle-check"></i><span>Operación sin situaciones pendientes</span>`;
  const b = document.getElementById("gNavAten");
  b.hidden = !a.length;
  b.textContent = a.length;
  b.className = altas ? "rojo" : "";
}

// ─── Indicadores clave (arriba de todo) ─────────────────────────────────────
function pintarTiles() {
  const r = G.d.resumen, k = r.kpis, p = G.d.plata;
  const pct = k.salidas ? Math.round(k.salieron * 100 / k.salidas) : 0;
  const disp = k.flota_total ? Math.round(k.flota_disponible * 100 / k.flota_total) : 0;
  const varTxt = (p.variacion === null || p.variacion === undefined) ? "sin período anterior para comparar"
    : p.variacion === 0 ? `sin variación respecto de ${p.mes_ant_txt}` : `${p.variacion > 0 ? "▲" : "▼"} ${Math.abs(p.variacion)} % respecto de ${p.mes_ant_txt}`;
  const tiles = [
    { ir: "s-operacion", ic: "ti-bus", lbl: "Salidas de hoy",
      num: k.trafico_cargado ? `${num(k.salieron)}<small>/${num(k.salidas)}</small>` : "—",
      sub: !k.trafico_cargado ? "tráfico sin cargar" : k.sin_coche ? `<span class="rojo">${num(k.sin_coche)} sin coche asignado</span>` : "todas con coche asignado",
      barra: k.trafico_cargado ? pct : null, cls: k.sin_coche ? "alerta" : "" },
    { ir: "s-operacion", ic: "ti-steering-wheel", lbl: "Flota disponible",
      num: `${num(k.flota_disponible)}<small>/${num(k.flota_total)}</small>`,
      sub: [`${num(k.en_taller)} en taller`, k.fuera_servicio ? `${num(k.fuera_servicio)} fuera de servicio` : ""].filter(Boolean).join(" · "),
      barra: disp, cls: "" },
    { ir: "s-taller", ic: "ti-tool", lbl: "Órdenes de trabajo abiertas", num: num(k.ots),
      sub: `${plural(k.trabajos_pendientes, "trabajo pendiente", "trabajos pendientes")}${k.urgentes ? ` · <span class="rojo">${plural(k.urgentes, "urgente", "urgentes")}</span>` : ""}`,
      cls: k.urgentes ? "alerta" : "" },
    { ir: "s-atencion", ic: "ti-message-report", lbl: "Reportes de choferes", num: num(k.reportes_nuevos),
      sub: k.reportes_nuevos ? `pendientes de decisión${r.reportes.urgentes ? ` · <span class="rojo">${plural(r.reportes.urgentes, "urgente", "urgentes")}</span>` : ""}` : "sin reportes pendientes",
      cls: r.reportes.urgentes ? "alerta" : "" },
    { ir: "s-finanzas", ic: "ti-coin", lbl: `Gasto de ${p.mes_txt.split(" ")[0]}`, num: `<small>Gs.</small>${esc(corto(p.total))}`,
      sub: `<span class="${p.variacion > 0 ? "rojo" : p.variacion < 0 ? "verde" : ""}">${esc(varTxt)}</span>`, cls: "" },
  ];
  document.getElementById("gTiles").innerHTML = tiles.map(t => `
    <a class="g-tile ${t.cls}" href="#${t.ir}">
      <div class="g-tile-lbl"><i class="ti ${t.ic}"></i>${esc(t.lbl)}</div>
      <div class="g-tile-num">${t.num}</div>
      <div class="g-tile-sub">${t.sub}</div>
      ${t.barra !== null && t.barra !== undefined ? `<div class="g-barrita"><i style="width:${t.barra}%"></i></div>` : ""}
    </a>`).join("");
}

// ─── Requiere atención ─────────────────────────────────────────────────────
const IC_AREA = { "Tráfico": "ti-route", "Taller": "ti-tool", "Turismo": "ti-map-2", "Administración": "ti-file-certificate",
  "Tesorería": "ti-building-bank", "Corporativos": "ti-building-factory-2" };

function claveAten(x) { return x.area + "|" + String(x.titulo).replace(/^[\d.\sGs]+/, ""); }

function pintarAtencion() {
  const a = G.d.resumen.atencion, cont = document.getElementById("gAtencion");
  cont.classList.remove("g-cargando");
  document.getElementById("gAtenSub").textContent = a.length ? "Ordenado por prioridad, con el área responsable" : "";
  if (!a.length) {
    cont.innerHTML = `<div class="g-aten-ok"><i class="ti ti-circle-check"></i><div><b>No hay situaciones que requieran atención en este momento.</b>
      <span>Salidas con coche asignado, taller sin urgencias, reportes de choferes al día y documentación vigente.</span></div></div>`;
    return;
  }
  cont.innerHTML = `<div class="g-aten-lista">${a.map((x, i) => {
    const abierto = !!G.abiertos[claveAten(x)];
    return `<article class="g-aten-item ${x.nivel}">
      <div class="g-aten-ic"><i class="ti ${IC_AREA[x.area] || "ti-alert-circle"}"></i></div>
      <div class="g-aten-cuerpo">
        <div class="g-aten-cab"><span class="g-area">${esc(x.area)}</span>${x.nivel === "alta" ? `<span class="g-prio">Prioritario</span>` : ""}</div>
        <h3>${esc(x.titulo)}</h3>
        ${x.detalle ? `<p>${esc(x.detalle)}</p>` : ""}
        ${x.lista.length ? `
          <button type="button" class="g-mas" onclick="gAbrir(${i})" aria-expanded="${abierto}">
            <i class="ti ${abierto ? "ti-chevron-up" : "ti-chevron-down"}"></i>${abierto ? "Ocultar detalle" : `Ver detalle (${x.lista.length})`}</button>
          ${abierto ? `<ul class="g-aten-det">${x.lista.map(l => `<li><b>${esc(l.t)}</b><span>${esc(l.s)}</span></li>`).join("")}</ul>` : ""}` : ""}
      </div>
    </article>`;
  }).join("")}</div>`;
}
function gAbrir(i) {
  const x = G.d.resumen.atencion[i];
  if (!x) return;
  const k = claveAten(x);
  G.abiertos[k] = !G.abiertos[k];
  pintarAtencion();
}

// ─── Taller ────────────────────────────────────────────────────────────────
function pintarTaller() {
  const t = G.d.resumen.taller, rp = G.d.resumen.reportes, cont = document.getElementById("gTaller");
  cont.classList.remove("g-cargando");
  const mini = [
    ["Órdenes abiertas", num(t.ots), ""],
    ["Trabajos pendientes", num(t.pendientes), ""],
    ["Urgentes", num(t.urgentes), t.urgentes ? "rojo" : ""],
    ["Atrasados", num(t.atrasados), t.atrasados ? "ambar" : ""],
  ].map(([l, n, c]) => `<div class="g-mini ${c}"><span>${l}</span><b>${n}</b></div>`).join("");
  const lista = G.todasOts ? t.lista : t.lista.slice(0, 6);
  const filas = lista.map(o => {
    const pills = [];
    if (o.salida) pills.push(`<span class="g-pill rojo"><i class="ti ti-clock-exclamation"></i> Sale ${esc(o.salida.cuando)}</span>`);
    if (o.urgentes) pills.push(`<span class="g-pill rojo">${plural(o.urgentes, "urgente", "urgentes")}</span>`);
    if (o.atrasados) pills.push(`<span class="g-pill ambar">${plural(o.atrasados, "atrasado", "atrasados")}${o.motivo ? ` · ${esc(o.motivo)}` : ""}</span>`);
    if (o.compras) pills.push(`<span class="g-pill gris">${esc(o.compras)}</span>`);
    if (o.espera_fondos) pills.push(`<span class="g-pill ambar">Pendiente de fondos</span>`);
    const pct = o.total ? Math.round(o.hechos * 100 / o.total) : 0;
    return `<li class="g-ot ${o.salida ? "sale" : ""}">
      <div class="g-ot-coche"><small>Coche</small><b>${esc(o.coche)}</b></div>
      <div class="g-ot-cuerpo">
        <div class="g-ot-cab"><span>${o.dias ? `Abierta hace ${plural(o.dias, "día", "días")}` : "Abierta hoy"}</span>
          <span class="g-ot-avance">${num(o.hechos)} de ${plural(o.total, "trabajo", "trabajos")} completados</span></div>
        <div class="g-barrita"><i style="width:${pct}%"></i></div>
        ${pills.length ? `<div class="g-pills g-pills-izq">${pills.join("")}</div>` : ""}
        ${o.salida ? `<div class="g-ot-sal"><i class="ti ti-route"></i>${esc(o.salida.detalle)} · ${plural(o.pendientes, "trabajo pendiente", "trabajos pendientes")}</div>` : ""}
      </div>
    </li>`;
  }).join("");
  const filasMot = t.motivos.concat(t.sin_motivo ? [{ motivo: "Sin motivo registrado", n: t.sin_motivo, sin: true }] : []);
  const motivos = filasMot.length ? `
    <div class="g-bloque">
      <div class="g-bloque-cab"><h3>Motivos de los trabajos atrasados</h3></div>
      <div class="g-motivos">${filasMot.map(m => {
        const w = t.atrasados ? Math.max(4, m.n * 100 / t.atrasados) : 0;
        return `<div class="g-motivo ${m.sin ? "sin" : ""}"><span>${esc(m.motivo)}</span><div class="g-cat-barra"><i style="width:${w.toFixed(1)}%"></i></div><b>${num(m.n)}</b></div>`;
      }).join("")}</div>
    </div>` : "";
  const reportes = `<div class="g-bloque"><div class="g-linea-info"><i class="ti ti-message-report"></i><div class="g-linea-txt">${rp.nuevos
    ? `<span><b>${plural(rp.nuevos, "reporte de chofer pendiente", "reportes de choferes pendientes")}</b> de decisión${rp.urgentes ? ` · <span class="g-pill rojo">${plural(rp.urgentes, "urgente", "urgentes")}</span>` : ""}${rp.dias_max ? ` · el más antiguo, de hace ${plural(rp.dias_max, "día", "días")}` : ""}</span>`
    : "<span>No hay reportes de choferes pendientes de decisión.</span>"}</div></div></div>`;
  cont.innerHTML = `
    <div class="g-minis">${mini}</div>
    <div class="g-bloque">
      <div class="g-bloque-cab"><h3>Órdenes abiertas${t.con_salida ? ` · <span class="g-rojo-txt">${plural(t.con_salida, "coche con salida próxima", "coches con salida próxima")}</span>` : ""}</h3></div>
      ${t.lista.length ? `<ul class="g-lista g-ots">${filas}</ul>
        ${t.lista.length > 6 ? `<button type="button" class="g-mas" onclick="G.todasOts=!G.todasOts;pintarTaller()">${G.todasOts ? `<i class="ti ti-chevron-up"></i> Ver menos` : `<i class="ti ti-list"></i> Ver las ${num(t.lista.length)} órdenes`}</button>` : ""}`
        : `<div class="g-vacio"><i class="ti ti-circle-check"></i>No hay órdenes de trabajo abiertas</div>`}
    </div>
    ${motivos}
    ${reportes}`;
}

// ─── Indicadores del mes ───────────────────────────────────────────────────
function valorInd(i, v) {
  if (v === null || v === undefined) return "—";
  if (i.clave === "dias_cierre") return (Math.round(v * 10) / 10).toLocaleString("es-PY");
  return i.unidad === "L" ? corto(v) : num(v);
}
function pintarIndicadores() {
  const d = G.d.indicadores, cont = document.getElementById("gIndicadores");
  cont.classList.remove("g-cargando");
  document.getElementById("gIndTit").textContent = "Indicadores de " + d.mes_txt.split(" ")[0];
  const fin = d.hasta.slice(8, 10).replace(/^0/, "");
  const grupos = [];
  d.indicadores.forEach(i => { let g = grupos.find(x => x.n === i.grupo); if (!g) grupos.push(g = { n: i.grupo, l: [] }); g.l.push(i); });
  cont.innerHTML = `<p class="g-ind-intro">${d.es_actual ? `Del 1 al ${fin} de ${esc(d.mes_txt.split(" ")[0])}, comparado con el mismo período de ${esc(d.mes_ant_txt)}.`
    : `${esc(cap(d.mes_txt))} completo, comparado con ${esc(d.mes_ant_txt)}.`}</p>
    ${grupos.map(g => `<div class="g-ind-grupo"><h3>${esc(g.n)}</h3><div class="g-ind-grid">${g.l.map(i => {
      let delta = `<span class="g-delta neutro">sin comparación</span>`;
      if (i.valor !== null && i.anterior !== null && i.anterior !== undefined && i.anterior > 0) {
        const v = Math.round((i.valor - i.anterior) * 100 / i.anterior);
        const bueno = i.mejor === "sube" ? v > 0 : i.mejor === "baja" ? v < 0 : null;
        const cls = v === 0 || bueno === null ? "neutro" : bueno ? "bien" : "mal";
        delta = `<span class="g-delta ${cls}">${v === 0 ? "sin variación" : `${v > 0 ? "▲" : "▼"} ${Math.abs(v)} %`}</span>`;
      } else if (i.valor && !i.anterior) {
        delta = `<span class="g-delta neutro">sin registros previos</span>`;
      }
      return `<div class="g-ind">
        <span class="g-ind-nom">${esc(i.nombre)}</span>
        <b class="g-ind-num">${valorInd(i, i.valor)}${i.unidad && i.valor !== null ? `<small> ${esc(i.unidad)}</small>` : ""}</b>
        <div class="g-ind-pie">${delta}<span>${esc(cap(d.mes_ant_txt))}: ${valorInd(i, i.anterior)}</span></div>
      </div>`;
    }).join("")}</div></div>`).join("")}`;
}

// ─── Operación del día ─────────────────────────────────────────────────────
function pintarOperacion() {
  const cont = document.getElementById("gOperacion");
  cont.classList.remove("g-cargando");
  cont.innerHTML = htmlOperacion(G.d.operacion);
}

function htmlOperacion(op) {
  const t = op.trafico, tu = op.turismo, fl = op.flota;
  const pct = t.total ? Math.round(t.salieron * 100 / t.total) : 0;
  const subSalidas = !t.existe ? "tráfico sin cargar"
    : op.es_hoy ? `${num(t.salieron)} cumplidas · ${num(t.por_salir)} pendientes`
      : (op.fecha < G.d.hoy ? `${plural(t.coches, "coche", "coches")} en servicio` : "programadas");
  const tuSub = [];
  if (tu.completados) tuSub.push(`${num(tu.completados)} ${tu.completados === 1 ? "cumplido" : "cumplidos"}`);
  if (tu.sin_asignar) tuSub.push(`${num(tu.sin_asignar)} sin asignar`);
  if (tu.en_viaje.length) tuSub.push(`${num(tu.en_viaje.length)} en viaje`);
  const flSub = [];
  flSub.push(`${num(fl.en_taller)} en taller`);
  if (fl.fuera_servicio) flSub.push(`${num(fl.fuera_servicio)} fuera de servicio`);

  return `
    <div class="g-kpis">
      <div class="g-kpi">
        <div class="g-kpi-lbl"><i class="ti ti-bus"></i> Salidas</div>
        <div class="g-kpi-num">${num(t.total)}</div>
        <div class="g-kpi-sub">${subSalidas}</div>
        ${op.es_hoy && t.total ? `<div class="g-barrita" title="${pct} % de las salidas del día cumplió su horario"><i style="width:${pct}%"></i></div>` : ""}
      </div>
      <button type="button" class="g-kpi ${t.sin_coche ? "g-rojo" : t.total ? "g-verde" : ""}" onclick="gSoloSin()" ${t.sin_coche ? "" : "disabled"}
        title="${t.sin_coche ? "Ver el detalle" : ""}">
        <div class="g-kpi-lbl"><i class="ti ${t.sin_coche ? "ti-alert-triangle" : "ti-circle-check"}"></i> Sin coche</div>
        <div class="g-kpi-num">${num(t.sin_coche)}</div>
        <div class="g-kpi-sub">${t.sin_coche ? (G.soloSin ? "detalle en pantalla" : "seleccione para ver el detalle") : (t.total ? "todas con coche asignado" : "—")}</div>
      </button>
      <div class="g-kpi">
        <div class="g-kpi-lbl"><i class="ti ti-map-2"></i> Turismo</div>
        <div class="g-kpi-num">${num(tu.total)}</div>
        <div class="g-kpi-sub">${tuSub.join(" · ") || (tu.total ? "agendados" : "sin servicios")}</div>
      </div>
      <button type="button" class="g-kpi" onclick="gVerParados()" title="${G.parados ? "Ocultar" : "Ver"} los coches no disponibles">
        <div class="g-kpi-lbl"><i class="ti ti-tool"></i> Flota disponible</div>
        <div class="g-kpi-num">${num(fl.disponibles)}<small>/${num(fl.activos)}</small></div>
        <div class="g-kpi-sub">${flSub.join(" · ")}</div>
      </button>
    </div>
    ${G.parados ? htmlParados(fl) : ""}
    ${htmlFranja(op)}
    <div class="g-dos g-bloque">
      <div>${htmlSalidas(op)}</div>
      <div>${htmlTurismo(op)}</div>
    </div>
    ${htmlInternacional(op)}
    ${htmlCorporativos(op)}`;
}

function htmlParados(fl) {
  if (!fl.parados.length) {
    return `<div class="g-parados"><span class="g-parado">Toda la flota está disponible</span></div>`;
  }
  return `<div class="g-parados">${fl.parados.map(p => `
    <span class="g-parado ${p.tipo}" title="${esc(p.motivo)} desde el ${esc(p.desde.split("-").reverse().join("/"))}">
      <b>${esc(p.coche)}</b>${p.tipo === "fuera" ? esc(p.motivo) : "en taller"} · ${p.dias ? plural(p.dias, "día", "días") : "desde hoy"}
    </span>`).join("")}</div>`;
}

function htmlFranja(op) {
  const t = op.trafico;
  const conHora = t.salidas.map((s, i) => ({ s, i })).filter(x => x.s.hora);
  if (!conHora.length) return "";
  const pos = m => 2 + (m / 1440) * 96;
  const bins = {};
  conHora.forEach(x => { const b = Math.floor(minutos(x.s.hora) / 20); (bins[b] = bins[b] || []).push(x); });
  const piezas = [];
  Object.values(bins).forEach(lista => {
    lista.forEach((x, k) => {
      const m = minutos(x.s.hora);
      if (k < 3) {
        const cls = x.s.sin_coche ? "sin" : x.s.estado;
        piezas.push(`<button type="button" class="g-dot ${cls}" style="left:${pos(m).toFixed(2)}%;bottom:${28 + k * 17}px"
          data-i="${x.i}" aria-label="${esc(x.s.hora + " " + (x.s.corredor || x.s.destino))}"></button>`);
      } else if (k === 3) {
        piezas.push(`<span class="g-dot-mas" style="left:${pos(m).toFixed(2)}%;bottom:${28 + 3 * 17}px">+${lista.length - 3}</span>`);
      }
    });
  });
  const eje = [0, 3, 6, 9, 12, 15, 18, 21, 24].map(h => `<span style="left:${pos(h * 60)}%">${h} h</span>`).join("");
  let ahora = "";
  if (op.es_hoy && op.hora) {
    const p = pos(minutos(op.hora));
    ahora = `<div class="g-franja-pasado" style="width:${p.toFixed(2)}%"></div>
      <span class="g-franja-ahora" style="left:${Math.min(94, Math.max(6, p)).toFixed(2)}%">Ahora ${esc(op.hora)}</span>`;
  }
  return `
    <div class="g-bloque">
      <div class="g-bloque-cab">
        <h3>Distribución horaria de las salidas</h3>
        <div class="g-leyenda">
          ${op.es_hoy ? `<span><i class="g-pt salio"></i> Horario cumplido</span><span><i class="g-pt por_salir"></i> Pendiente</span>`
            : `<span><i class="g-pt ${op.fecha < G.d.hoy ? "salio" : "programada"}"></i> Salida</span>`}
          <span><i class="g-pt sin"></i> Sin coche</span>
        </div>
      </div>
      <div class="g-franja" id="gFranja">${ahora}${piezas.join("")}<div class="g-franja-eje">${eje}</div></div>
    </div>`;
}

function filaSalida(s, sinTipo) {
  const tramo = s.origen && s.llega ? `${esc(s.origen)} → ${esc(s.llega)}` : esc(s.destino);
  const extra = [];
  if (s.tipo === "internacional" && sinTipo !== true) extra.push("Internacional");
  if (s.lado === "regreso") extra.push("regreso");
  const der = s.sin_coche
    ? `<span class="g-pill rojo"><i class="ti ti-alert-triangle"></i> ${s.a_confirmar ? "A confirmar" : "Sin coche"}</span>`
    : `<span class="g-pill coche">${esc(s.coche)}</span>`;
  return `<li class="g-fila ${s.estado === "salio" && !s.sin_coche ? "salio" : ""}">
    <span class="g-hora">${esc(s.hora || "--:--")}</span>
    <div style="min-width:0">
      <div class="g-fila-tit">${esc(s.corredor || s.destino || "Salida")}</div>
      <div class="g-fila-sub">${tramo}${extra.length ? " · " + esc(extra.join(" · ")) : ""}</div>
    </div>
    ${der}
  </li>`;
}

function htmlSalidas(op) {
  const t = op.trafico;
  if (!t.existe || !t.total) {
    return `<div class="g-bloque-cab"><h3>Salidas</h3></div>
      <div class="g-vacio"><i class="ti ti-calendar-off"></i>${op.es_hoy ? "El tráfico del día aún no fue cargado" : "No hay tráfico cargado para esa fecha"}</div>`;
  }
  let lista, titulo;
  if (G.soloSin) {
    lista = t.salidas.filter(s => s.sin_coche);
    titulo = "Salidas sin coche";
  } else if (G.todas) {
    lista = t.salidas;
    titulo = `Todas las salidas (${num(t.total)})`;
  } else if (op.es_hoy) {
    lista = t.salidas.filter(s => s.estado === "por_salir").slice(0, 6);
    titulo = "Próximas salidas";
  } else {
    lista = t.salidas.slice(0, 6);
    titulo = "Primeras salidas del día";
  }
  const cuerpo = lista.length
    ? `<ul class="g-lista">${lista.map(filaSalida).join("")}</ul>`
    : `<div class="g-vacio"><i class="ti ti-circle-check"></i>Todas las salidas del día cumplieron su horario</div>`;
  const boton = G.soloSin
    ? `<button type="button" class="g-mas" onclick="gSoloSin()"><i class="ti ti-arrow-back-up"></i> Volver a las próximas</button>`
    : `<button type="button" class="g-mas" onclick="gVerTodas()">${G.todas ? `<i class="ti ti-chevron-up"></i> Ver menos` : `<i class="ti ti-list"></i> Ver las ${num(t.total)} salidas`}</button>`;
  return `<div class="g-bloque-cab"><h3>${titulo}</h3></div>${cuerpo}${boton}`;
}

const ESTADO_TUR = {
  agendado: ["gris", "Agendado"], confirmado: ["", "Confirmado"], en_curso: ["", "En curso"],
  completado: ["verde", "Cumplido"], cancelado: ["gris", "Cancelado"],
};

function filaTurismo(s, enViaje) {
  const [cls, txt] = ESTADO_TUR[s.estado] || ["gris", s.estado];
  const pills = [];
  if (enViaje) pills.push(`<span class="g-pill gris">Día ${num(s.dia_n)} de ${num(s.dias)}</span>`);
  else if (s.sin_asignar) pills.push(`<span class="g-pill rojo"><i class="ti ti-alert-triangle"></i> Falta ${esc(s.falta || "asignar")}</span>`);
  else pills.push(`<span class="g-pill ${cls}">${esc(txt)}</span>`);
  const sub = [];
  if (s.salida || s.destino) sub.push(`${esc(s.salida || "?")} → ${esc(s.destino || "?")}`);
  if (s.coches.length) sub.push((s.coches.length > 1 ? "coches " : "coche ") + esc(s.coches.join(", ")));
  if (s.pasajeros) sub.push(`${num(s.pasajeros)} pasajeros`);
  return `<li class="g-fila g-fila-2 ${s.estado === "cancelado" ? "salio" : ""}">
    <span class="g-hora">${esc(enViaje ? "···" : (s.hora || "--:--"))}</span>
    <div style="min-width:0">
      <div class="g-fila-tit">${esc(s.cliente)}</div>
      <div class="g-fila-sub">${sub.join(" · ")}</div>
      <div class="g-pills">${pills.join("")}</div>
    </div>
  </li>`;
}

function htmlTurismo(op) {
  const tu = op.turismo;
  const filas = tu.servicios.map(s => filaTurismo(s, false)).concat(tu.en_viaje.map(s => filaTurismo(s, true)));
  return `<div class="g-bloque-cab"><h3>Turismo</h3></div>` + (filas.length
    ? `<ul class="g-lista">${filas.join("")}</ul>`
    : `<div class="g-vacio"><i class="ti ti-beach"></i>No hay servicios de turismo para esa fecha</div>`);
}

// Buenos Aires (el tráfico internacional) aparte: con la lista de próximas
// salidas se perdía entre las nacionales
function htmlInternacional(op) {
  const t = op.trafico;
  const sal = (t.salidas || []).filter(s => s.tipo === "internacional");
  const cargado = (t.planillas || []).some(p => p.tipo === "internacional");
  const prox = op.internacional_proximo;
  const cuando = op.es_hoy ? "hoy" : "en esa fecha";
  let cuerpo;
  if (sal.length) {
    const ida = sal.filter(s => s.lado !== "regreso").length, vuelta = sal.length - ida;
    const det = [ida ? `${num(ida)} de ida` : "", vuelta ? `${num(vuelta)} de regreso` : ""].filter(Boolean).join(" · ");
    cuerpo = `<p class="g-int-res"><b>${plural(sal.length, "salida", "salidas")}</b> ${cuando}${det ? " · " + det : ""}</p>
      <ul class="g-lista">${sal.map(s => filaSalida(s, true)).join("")}</ul>`;
  } else {
    const msg = !cargado
      ? `El tráfico internacional ${op.es_hoy ? "del día" : "de esa fecha"} no fue cargado.`
      : `${cap(cuando)} no hay salidas a Buenos Aires.`;
    cuerpo = `<div class="g-int-vacio"><i class="ti ${cargado ? "ti-calendar-off" : "ti-alert-circle"}"></i><span>${msg}${!cargado ? " Se carga en Tráfico → Internacional." : ""}</span></div>`;
    if (prox) cuerpo += `<p class="g-int-res">Próximas: <b>${esc(cap(prox.fecha_larga))}</b> · ${plural(prox.salidas.length, "salida", "salidas")}</p>
      <ul class="g-lista">${prox.salidas.map(s => filaSalida(s, true)).join("")}</ul>`;
  }
  return `<div class="g-bloque g-int"><div class="g-bloque-cab"><h3><i class="ti ti-world"></i> Buenos Aires</h3></div>${cuerpo}</div>`;
}

function htmlCorporativos(op) {
  const co = op.corporativos;
  const det = co.servicios || co.suspendidos
    ? `<span><b>${plural(co.servicios, "servicio corporativo", "servicios corporativos")}</b> reportados por los choferes` +
      (co.suspendidos ? ` · <span class="g-pill ambar">${plural(co.suspendidos, "suspendido", "suspendidos")}</span>` : "") + `</span>` +
      co.clientes.map(c => `<span class="g-pill gris">${esc(c.cliente)} ${num(c.servicios)}</span>`).join("")
    : `<span>${op.es_hoy ? "Aún no hay servicios corporativos reportados para hoy." : "No hay servicios corporativos reportados para esa fecha."}</span>`;
  return `<div class="g-bloque"><div class="g-linea-info"><i class="ti ti-building-factory-2"></i><div class="g-linea-txt">${det}</div></div></div>`;
}

// ─── Plata del mes ─────────────────────────────────────────────────────────
const COLOR_CAT = { combustible: "var(--c-combustible)", taller: "var(--c-taller)", corporativos: "var(--c-corporativos)" };

function pintarPlata() {
  const p = G.d.plata;
  const actual = p.mes_actual_param;
  const anterior = isoMas(actual + "-01", -1).slice(0, 7);
  const seg = [[actual, "Mes actual"], [anterior, "Mes anterior"]]
    .map(([m, txt]) => `<button type="button" class="${p.mes === m ? "g-activo" : ""}" onclick="gMes('${m}')">${txt}</button>`).join("");
  document.getElementById("gMeses").innerHTML = seg;
  document.getElementById("gMeses2").innerHTML = seg;
  document.getElementById("gPlataTit").textContent = cap(p.mes_txt);
  const cont = document.getElementById("gPlata");
  cont.classList.remove("g-cargando");
  cont.innerHTML = htmlPlata(p);
  dibujarGrafico();
}

function deltaTxt(monto, ant) {
  if (!ant) return "";
  const v = Math.round((monto - ant) * 100 / ant);
  if (v === 0) return `<span class="g-delta">sin variación</span>`;
  return `<span class="g-delta ${v > 0 ? "sube" : "baja"}">${v > 0 ? "▲" : "▼"} ${Math.abs(v)} %</span>`;
}

function detalleCat(c, p) {
  const i = c.info || {};
  if (c.clave === "combustible") {
    const t = [`${num(i.litros)} litros`, plural(i.cargas || 0, "carga", "cargas")];
    if (i.estimadas) t.push("precio estimado");
    return t.join(" · ");
  }
  if (c.clave === "taller") return plural(i.items || 0, "trabajo o repuesto comprado", "trabajos y repuestos comprados");
  if (c.clave === "corporativos") {
    return `${plural(i.servicios || 0, "servicio", "servicios")}${i.pagado ? ` · ${gsCorto(i.pagado)} ya liquidados` : ""}`;
  }
  return "";
}

function htmlPlata(p) {
  const comparaCon = p.es_actual ? `el mismo período de ${p.mes_ant_txt}` : p.mes_ant_txt;
  let variacion;
  if (p.variacion === null || p.variacion === undefined) {
    variacion = `<span class="g-sub">Sin gastos registrados en ${esc(p.mes_ant_txt)} para comparar</span>`;
  } else if (p.variacion === 0) {
    variacion = `<span class="g-pill gris">Sin variación</span><span>respecto de ${esc(comparaCon)} (${esc(gsCorto(p.total_ant))})</span>`;
  } else {
    const sube = p.variacion > 0;
    variacion = `<span class="g-pill ${sube ? "rojo" : "verde"}">${sube ? "▲" : "▼"} ${Math.abs(p.variacion)} %</span>
      <span>respecto de ${esc(comparaCon)} (${esc(gsCorto(p.total_ant))})</span>`;
  }
  const comb = p.categorias.find(c => c.clave === "combustible");
  const sinPrecio = comb && comb.monto === 0 && comb.info && comb.info.litros > 0;
  const cats = p.categorias.map(c => {
    const share = p.total ? Math.max(c.monto ? 1.5 : 0, c.monto * 100 / p.total) : 0;
    const montoTxt = (c.clave === "combustible" && sinPrecio) ? `<span class="g-sub">sin precio</span>` : esc(gs(c.monto));
    const d = deltaTxt(c.monto, c.monto_ant);
    return `<div class="g-cat">
      <div class="g-cat-cab">
        <span class="g-cat-nom"><i style="background:${COLOR_CAT[c.clave]}"></i>${esc(c.nombre)}</span>
        <span class="g-cat-monto">${montoTxt}</span>
      </div>
      <div class="g-cat-barra"><i style="width:${share.toFixed(1)}%;background:${COLOR_CAT[c.clave]}"></i></div>
      <div class="g-cat-pie"><span>${esc(detalleCat(c, p))}</span>
        <span>${d ? `${d} respecto de ${esc(p.mes_ant_txt)}` : ""}</span></div>
    </div>`;
  }).join("");
  const e = p.espera_fondos;
  const espera = e.items
    ? `<div class="g-espera"><i class="ti ti-hourglass-high"></i><div><b>${esc(gs(e.monto))}</b> pendientes de fondos de tesorería
        · ${plural(e.items, "trabajo o repuesto", "trabajos y repuestos")}${e.dias_max ? `; el más antiguo, desde hace ${plural(e.dias_max, "día", "días")}` : ""}.
        <div style="margin-top:2px">No se incluye en el gasto del mes por estar pendiente de pago.</div></div></div>`
    : `<div class="g-espera ok"><i class="ti ti-circle-check"></i><div>No hay trabajos ni repuestos pendientes de fondos de tesorería.</div></div>`;
  const notas = [];
  if (comb && comb.info && comb.info.estimadas && comb.info.precio) {
    notas.push(`Combustible: ${plural(comb.info.estimadas, "carga sin precio se valuó", "cargas sin precio se valuaron")} al último precio cargado (${gs(comb.info.precio)} el litro).`);
  }
  if (sinPrecio) notas.push("Combustible: no hay cargas con precio registrado, por lo que no es posible expresarlo en guaraníes. Se informan los litros.");
  return `
    <div class="g-total-lbl">${p.es_actual ? `Gasto del 1 al ${num(p.hasta_dia)} de ${esc(p.mes_txt.split(" ")[0])}` : `Gasto de ${esc(p.mes_txt)}`}</div>
    <div class="g-total"><small>Gs.</small>${num(p.total)}</div>
    <div class="g-var">${variacion}</div>
    <div class="g-graf">
      <div class="g-graf-leyenda">
        <span><i></i>${esc(cap(p.mes_txt.split(" ")[0]))}, acumulado</span>
        <span><i class="ant"></i>${esc(cap(p.mes_ant_txt))}</span>
      </div>
      <div id="gGraf"></div>
    </div>
    <div class="g-cats">${cats}</div>
    ${espera}
    ${notas.length ? `<div class="g-nota">${notas.map(esc).join("<br>")}</div>` : ""}`;
}

function pasoLindo(bruto) {
  if (bruto <= 0) return 1;
  const e = Math.pow(10, Math.floor(Math.log10(bruto)));
  const f = bruto / e;
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * e;
}

function dibujarGrafico() {
  const cont = document.getElementById("gGraf");
  const p = G.d && G.d.plata;
  if (!cont || !p) return;
  const act = p.acumulado.actual, ant = p.acumulado.anterior;
  const W = Math.max(280, cont.clientWidth || 560), H = 210;
  const m = { l: 48, r: 14, t: 14, b: 24 };
  const nDias = Math.max(p.dias_mes, p.dias_mes_ant, 2);
  const maxV = Math.max(1, ...act, ...ant);
  const paso = pasoLindo(maxV / 3);
  const tope = Math.ceil(maxV / paso) * paso;
  const x = dia => m.l + (dia - 1) / (nDias - 1) * (W - m.l - m.r);
  const y = v => m.t + (1 - v / tope) * (H - m.t - m.b);
  const linea = serie => serie.map((v, i) => `${i ? "L" : "M"}${x(i + 1).toFixed(1)},${y(v).toFixed(1)}`).join("");
  let s = "";
  for (let v = 0; v <= tope + 1; v += paso) {
    s += `<line x1="${m.l}" x2="${W - m.r}" y1="${y(v)}" y2="${y(v)}" stroke="#EFEDE8" stroke-width="1"/>`;
    s += `<text x="${m.l - 8}" y="${y(v) + 4}" text-anchor="end">${esc(corto(v))}</text>`;
  }
  const marcas = [1, 5, 10, 15, 20, 25, nDias].filter((d, i, a) => d <= nDias && a.indexOf(d) === i && !(d !== nDias && nDias - d < 3));
  marcas.forEach(d => { s += `<text x="${x(d)}" y="${H - 6}" text-anchor="middle">${d}</text>`; });
  if (ant.length) s += `<path d="${linea(ant)}" fill="none" stroke="var(--serie-ant)" stroke-width="2" stroke-dasharray="5 4" stroke-linejoin="round"/>`;
  if (act.length) {
    const area = `${linea(act)}L${x(act.length).toFixed(1)},${y(0)}L${x(1)},${y(0)}Z`;
    s += `<defs><linearGradient id="gArea" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#14263D" stop-opacity=".14"/><stop offset="1" stop-color="#14263D" stop-opacity="0"/></linearGradient></defs>`;
    s += `<path d="${area}" fill="url(#gArea)"/>`;
    s += `<path d="${linea(act)}" fill="none" stroke="var(--navy)" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"/>`;
    const ux = x(act.length), uy = y(act[act.length - 1]);
    s += `<circle cx="${ux}" cy="${uy}" r="4.5" fill="var(--navy)" stroke="#fff" stroke-width="2"/>`;
  }
  s += `<line id="gCruz" x1="0" x2="0" y1="${m.t}" y2="${H - m.b}" stroke="#9AA7B6" stroke-width="1" opacity="0"/>`;
  s += `<circle id="gCruzA" r="4" fill="var(--navy)" stroke="#fff" stroke-width="2" opacity="0"/>`;
  s += `<circle id="gCruzB" r="4" fill="var(--serie-ant)" stroke="#fff" stroke-width="2" opacity="0"/>`;
  s += `<rect id="gZona" x="${m.l}" y="${m.t}" width="${W - m.l - m.r}" height="${H - m.t - m.b}" fill="transparent"/>`;
  cont.innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img"
    aria-label="Gasto acumulado día por día de ${esc(p.mes_txt)} contra ${esc(p.mes_ant_txt)}">${s}</svg>`;

  const zona = document.getElementById("gZona");
  const mover = ev => {
    const svg = zona.ownerSVGElement.getBoundingClientRect();
    const px = (ev.touches ? ev.touches[0].clientX : ev.clientX) - svg.left;
    const dia = Math.max(1, Math.min(nDias, Math.round((px - m.l) / (W - m.l - m.r) * (nDias - 1) + 1)));
    const va = act[dia - 1], vb = ant[dia - 1];
    const cx = x(dia);
    const cruz = document.getElementById("gCruz");
    cruz.setAttribute("x1", cx); cruz.setAttribute("x2", cx); cruz.setAttribute("opacity", "1");
    const a = document.getElementById("gCruzA"), b = document.getElementById("gCruzB");
    if (va !== undefined) { a.setAttribute("cx", cx); a.setAttribute("cy", y(va)); a.setAttribute("opacity", "1"); } else a.setAttribute("opacity", "0");
    if (vb !== undefined) { b.setAttribute("cx", cx); b.setAttribute("cy", y(vb)); b.setAttribute("opacity", "1"); } else b.setAttribute("opacity", "0");
    const filas = [];
    if (va !== undefined) filas.push(`${esc(cap(p.mes_txt.split(" ")[0]))}: <b>${esc(gsCorto(va))}</b>`);
    if (vb !== undefined) filas.push(`<span class="g-tip-sub">${esc(cap(p.mes_ant_txt))}: ${esc(gsCorto(vb))}</span>`);
    mostrarTip(`<div class="g-tip-sub">Al día ${dia}</div>${filas.join("<br>")}`,
      svg.left + cx, svg.top + Math.min(y(va ?? 0), y(vb ?? 0)));
  };
  const salir = () => {
    ["gCruz", "gCruzA", "gCruzB"].forEach(id => document.getElementById(id).setAttribute("opacity", "0"));
    ocultarTip();
  };
  zona.addEventListener("mousemove", mover);
  zona.addEventListener("touchstart", mover, { passive: true });
  zona.addEventListener("touchmove", mover, { passive: true });
  zona.addEventListener("mouseleave", salir);
  zona.addEventListener("touchend", () => setTimeout(salir, 1500));
}

// ─── Tooltip ────────────────────────────────────────────────────────────────
function mostrarTip(html, cx, cy) {
  const tip = document.getElementById("gTip");
  tip.innerHTML = html;
  tip.classList.add("ver");
  const r = tip.getBoundingClientRect();
  let left = cx - r.width / 2, top = cy - r.height - 12;
  left = Math.max(8, Math.min(window.innerWidth - r.width - 8, left));
  if (top < 8) top = cy + 16;
  tip.style.left = left + "px";
  tip.style.top = top + "px";
}
function ocultarTip() { document.getElementById("gTip").classList.remove("ver"); }

function tipSalida(btn) {
  const s = G.d.operacion.trafico.salidas[+btn.dataset.i];
  if (!s) return;
  const r = btn.getBoundingClientRect();
  const tramo = s.origen && s.llega ? `${s.origen} → ${s.llega}` : s.destino;
  const estado = s.estado === "salio" ? "horario cumplido" : s.estado === "por_salir" ? "pendiente" : "programada";
  mostrarTip(`<b>${esc(s.hora)}</b> · ${esc(s.corredor || s.destino)}<br>
    <span class="g-tip-sub">${esc(tramo)} · ${esc(estado)}</span><br>
    ${s.sin_coche ? `<span style="color:#FFB3BE">${s.a_confirmar ? "Coche a confirmar" : "Sin coche asignado"}</span>` : `Coche ${esc(s.coche)}`}`,
  r.left + r.width / 2, r.top);
}

document.addEventListener("mouseover", ev => {
  const b = ev.target.closest && ev.target.closest(".g-dot");
  if (b) tipSalida(b);
});
document.addEventListener("mouseout", ev => {
  if (ev.target.closest && ev.target.closest(".g-dot")) ocultarTip();
});
document.addEventListener("focusin", ev => {
  const b = ev.target.closest && ev.target.closest(".g-dot");
  if (b) tipSalida(b);
});
document.addEventListener("focusout", ev => {
  if (ev.target.closest && ev.target.closest(".g-dot")) ocultarTip();
});
document.addEventListener("click", ev => {
  const b = ev.target.closest && ev.target.closest(".g-dot");
  if (b) { tipSalida(b); setTimeout(ocultarTip, 2500); }
});

// ─── Navegación por secciones ───────────────────────────────────────────────
(function navegacion() {
  const nav = document.getElementById("gNav");
  const links = [...nav.querySelectorAll("a")];
  const suave = () => matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
  function irA(id) {
    const el = document.getElementById(id);
    if (!el) return;
    const y = id === "s-resumen" ? 0 : el.getBoundingClientRect().top + window.scrollY - nav.offsetHeight - 12;
    window.scrollTo({ top: y, behavior: suave() });
  }
  document.addEventListener("click", ev => {
    const a = ev.target.closest && ev.target.closest('a[href^="#s-"]');
    if (!a) return;
    ev.preventDefault();
    irA(a.getAttribute("href").slice(1));
  });
  const marcar = () => {
    const tope = nav.offsetHeight + 40;
    let actual = links[0];
    for (const a of links) {
      const el = document.getElementById(a.getAttribute("href").slice(1));
      if (el && el.getBoundingClientRect().top - tope <= 0) actual = a;
    }
    if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4) actual = links[links.length - 1];
    links.forEach(a => a.classList.toggle("g-activo", a === actual));
    const caja = nav.getBoundingClientRect(), r = actual.getBoundingClientRect();
    if (r.left < caja.left || r.right > caja.right) {
      const cont = nav.querySelector(".g-nav-in");
      cont.scrollTo({ left: cont.scrollLeft + (r.left - caja.left) - (caja.width - r.width) / 2, behavior: "auto" });
    }
    nav.classList.toggle("g-pegado", nav.getBoundingClientRect().top <= 0.5);
  };
  let t = null;
  window.addEventListener("scroll", () => { if (!t) t = requestAnimationFrame(() => { t = null; marcar(); }); }, { passive: true });
  window.addEventListener("resize", marcar);
})();

// ─── Arranque y refresco ───────────────────────────────────────────────────
let _redim = null;
window.addEventListener("resize", () => { clearTimeout(_redim); _redim = setTimeout(dibujarGrafico, 150); });
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && Date.now() - G.cargado > 60 * 1000) gCargar();
});
setInterval(() => { if (document.visibilityState === "visible") gCargar(); }, 5 * 60 * 1000);
gCargar();
