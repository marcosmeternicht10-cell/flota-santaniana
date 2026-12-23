// ════════════════════════════════════════════════════════════════════════════
// RENDICIONES Y PAGOS (Corporativos → Rendiciones y pagos)
//
// Lo que rindió cada chofer en un período: por chofer, por día (una grilla
// chofer × día) y el detalle día por día. Los datos salen de
// /api/corp/rendiciones; la liquidación, editar el monto, borrar y el resto de
// las herramientas son las de siempre (app.js), que siguen usando los campos
// #corp-chofer, #corp-desde y #corp-hasta y llaman a cargarRendiciones().
// ════════════════════════════════════════════════════════════════════════════

const cr = { desde: "", hasta: "", preset: "semana", chofer: "", cliente: "", estado: "", q: "", pend: false,
             vista: "choferes", d: null, choferes: [], seq: 0, dia: "" };
const crE = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const crD = f => new Date(f + "T12:00:00");
const crIso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const crSuma = (f, n) => { const d = crD(f); d.setDate(d.getDate() + n); return crIso(d); };
const CR_DIAS = ["dom", "lun", "mar", "mié", "jue", "vie", "sáb"];
const CR_DIAS_L = ["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"];
const CR_MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"];
const CR_EST = { completado: "Completo", entrante: "Entrante", saliente: "Saliente", suspendido: "Suspendido" };
const crIni = n => String(n || "").replace(/,/g, "").split(/\s+/).filter(Boolean).slice(0, 2).map(x => x[0]).join("").toUpperCase();
const crGs = n => "Gs. " + fmtNum(Math.round(n || 0));

function crRango(p) {
  const hoy = crIso(new Date()), d = crD(hoy), dow = (d.getDay() + 6) % 7;
  const lunes = crSuma(hoy, -dow);
  const ini = (y, m) => crIso(new Date(y, m, 1)), fin = (y, m) => crIso(new Date(y, m + 1, 0));
  return {
    hoy: [hoy, hoy], ayer: [crSuma(hoy, -1), crSuma(hoy, -1)],
    semana: [lunes, crSuma(lunes, 6) > hoy ? hoy : crSuma(lunes, 6)], semana_ant: [crSuma(lunes, -7), crSuma(lunes, -1)],
    mes: [ini(d.getFullYear(), d.getMonth()), hoy], mes_ant: [ini(d.getFullYear(), d.getMonth() - 1), fin(d.getFullYear(), d.getMonth() - 1)],
    d30: [crSuma(hoy, -29), hoy],
  }[p];
}
const CR_PRESETS = [["hoy", "Hoy"], ["ayer", "Ayer"], ["semana", "Esta semana"], ["semana_ant", "Semana pasada"],
                    ["mes", "Este mes"], ["mes_ant", "Mes pasado"], ["d30", "Últimos 30 días"]];

function crTextoPeriodo(a, b) {
  const da = crD(a), db = crD(b);
  if (a === b) return `${CR_DIAS_L[da.getDay()]} ${da.getDate()} de ${CR_MESES[da.getMonth()]}`;
  const mismoMes = da.getMonth() === db.getMonth() && da.getFullYear() === db.getFullYear();
  return `${da.getDate()}${mismoMes ? "" : " de " + CR_MESES[da.getMonth()]} al ${db.getDate()} de ${CR_MESES[db.getMonth()]}`
    + (db.getFullYear() !== new Date().getFullYear() ? ` de ${db.getFullYear()}` : "");
}

async function renderCorpResumen() {
  status("Rendiciones de los choferes de corporativos");
  if (!cr.desde) [cr.desde, cr.hasta] = crRango(cr.preset);
  const op = puedeOperarCorp(), ges = puedeGestionarCorp();
  content.innerHTML = `
    <div class="page-header cr-cab">
      <div><h1><i class="ti ti-clipboard-check"></i> Rendiciones y pagos</h1>
        <p>Lo que rindió cada chofer, por fechas</p></div>
      <div class="cr-cab-acc">
        ${op ? `<button class="btn btn-success" onclick="lgAbrir()" title="Liquidación conjunta de todos los choferes"><i class="ti ti-cash"></i> Liquidar a todos</button>` : ""}
        <button class="btn btn-pdf" onclick="crPdfAbrir(true)" title="Una hoja con el total de cada chofer"><i class="ti ti-file-type-pdf"></i> PDF resumido</button>
        <button class="btn btn-pdf" onclick="crPdfAbrir(false)" title="Una hoja por chofer con el detalle"><i class="ti ti-file-description"></i> PDF detallado</button>
        ${op || ges ? `<details class="cr-mas"><summary class="btn btn-ghost"><i class="ti ti-tool"></i> Herramientas <i class="ti ti-chevron-down"></i></summary>
          <div class="cr-mas-menu">
            ${op ? `<button onclick="crCerrarMas();abrirSospechosas()"><i class="ti ti-shield-search"></i><span>Revisar cargas<small>Lo que llama la atención</small></span></button>
            <button onclick="crCerrarMas();abrirDescartables()"><i class="ti ti-eraser"></i><span>Limpiar servicios<small>Pruebas y repetidos</small></span></button>
            <button onclick="crCerrarMas();bpcAbrir()"><i class="ti ti-user-x"></i><span>Borrar por chofer<small>Todo lo de un chofer en un período</small></span></button>` : ""}
            ${ges ? `<button onclick="crCerrarMas();verAccesosChoferes()"><i class="ti ti-key"></i><span>Accesos<small>Usuarios de los choferes</small></span></button>
            <button onclick="crCerrarMas();abrirConfigPlus()"><i class="ti ti-gift"></i><span>Plus semanal</span></button>
            <button onclick="crCerrarMas();abrirTarifas()"><i class="ti ti-currency-guarani"></i><span>Tarifas</span></button>` : ""}
          </div></details>` : ""}
      </div>
    </div>
    <div class="section cr-raiz">
      <div class="cr-periodo">
        <div class="cr-presets" role="group" aria-label="Período">${CR_PRESETS.map(([k, t]) =>
          `<button class="chip ${cr.preset === k ? "activo" : ""}" onclick="crPreset('${k}')">${t}</button>`).join("")}</div>
        <div class="cr-fechas">
          <button class="sm-flecha" onclick="crCorrer(-1)" aria-label="Período anterior"><i class="ti ti-chevron-left"></i></button>
          <b id="cr-titulo">${crTextoPeriodo(cr.desde, cr.hasta)}</b>
          <button class="sm-flecha" id="cr-sig" onclick="crCorrer(1)" aria-label="Período siguiente"><i class="ti ti-chevron-right"></i></button>
          <label class="cr-f"><span>Desde</span><input id="corp-desde" type="date" value="${cr.desde}" onchange="crFechas()"></label>
          <label class="cr-f"><span>Hasta</span><input id="corp-hasta" type="date" value="${cr.hasta}" onchange="crFechas()"></label>
        </div>
      </div>
      <div class="cr-filtros">
        <label class="cr-f cr-f-chofer"><span>Chofer</span><select id="corp-chofer" onchange="cr.chofer=this.value.toLowerCase();crPintar()"><option value="">Todos los choferes</option></select></label>
        <div class="cr-chips" id="cr-clientes"></div>
        <div class="cr-chips" id="cr-estados"></div>
        <label class="cs-busca cr-busca"><i class="ti ti-search"></i><input type="search" value="${crE(cr.q)}" placeholder="Buscar tramo, coche o chofer" oninput="cr.q=this.value;crPintar()"></label>
        <label class="cr-toggle"><input type="checkbox" ${cr.pend ? "checked" : ""} onchange="cr.pend=this.checked;crPintar()"> Solo sin liquidar</label>
      </div>
      <div id="cr-propuestas"></div>
      <div id="corp-resultado"><div class="dossier-loading"><div class="dossier-spinner"></div></div></div>
    </div>`;
  if (op) crPropuestas();
  api("/api/corp/choferes").then(l => {
    cr.choferes = Array.isArray(l) ? l : [];
    const sel = $("#corp-chofer");
    if (sel) sel.innerHTML = `<option value="">Todos los choferes</option>` + cr.choferes.map(c =>
      `<option value="${crE(c.usuario)}" ${c.usuario.toLowerCase() === cr.chofer ? "selected" : ""}>${crE(c.nombre)}${c.activo === 0 ? " (inactivo)" : ""}</option>`).join("");
  }).catch(() => {});
  cargarRendiciones();
}

function crCerrarMas() { document.querySelector(".cr-mas")?.removeAttribute("open"); }
function crPreset(p) { cr.preset = p; [cr.desde, cr.hasta] = crRango(p); renderCorpResumen(); }
function crFechas() {
  const a = $("#corp-desde").value, b = $("#corp-hasta").value;
  if (!a || !b) return;
  [cr.desde, cr.hasta] = a <= b ? [a, b] : [b, a];
  cr.preset = ""; renderCorpResumen();
}
function crCorrer(n) {
  const largo = Math.round((crD(cr.hasta) - crD(cr.desde)) / 864e5) + 1;
  let a, b;
  if (["mes", "mes_ant"].includes(cr.preset) || (cr.desde.endsWith("-01") && crSuma(cr.hasta, 1).endsWith("-01"))) {
    const d = crD(cr.desde); d.setMonth(d.getMonth() + n);
    a = crIso(new Date(d.getFullYear(), d.getMonth(), 1)); b = crIso(new Date(d.getFullYear(), d.getMonth() + 1, 0));
  } else { a = crSuma(cr.desde, n * largo); b = crSuma(cr.hasta, n * largo); }
  const hoy = crIso(new Date());
  if (a > hoy) return;
  cr.desde = a; cr.hasta = b > hoy ? hoy : b; cr.preset = ""; renderCorpResumen();
}

async function cargarRendiciones() {
  const cont = $("#corp-resultado");
  if (!cont) return;
  const seq = ++cr.seq;
  cont.classList.add("cargando");
  const d = await api(`/api/corp/rendiciones?desde=${cr.desde}&hasta=${cr.hasta}`).catch(() => null);
  if (seq !== cr.seq || !$("#corp-resultado")) return;
  cont.classList.remove("cargando");
  if (!d || d.error) { cont.innerHTML = `<div class="empty"><i class="ti ti-alert-circle"></i>${crE((d && d.error) || "No se pudieron traer las rendiciones")}</div>`; return; }
  cr.d = d;
  const sig = $("#cr-sig"); if (sig) sig.disabled = cr.hasta >= (d.hoy || crIso(new Date()));
  crPintar();
}

function crFiltradas(sinEstado) {
  const q = cr.q.trim().toLowerCase();
  return cr.d.rendiciones.filter(r =>
    (!cr.chofer || r.usuario === cr.chofer) && (!cr.cliente || r.cliente_c === cr.cliente) &&
    (sinEstado || !cr.estado || (cr.estado === "medias" ? ["entrante", "saliente"].includes(r.estado) : r.estado === cr.estado)) &&
    (!cr.pend || !r.liquidado) &&
    (!q || `${r.chofer} ${r.usuario} ${r.cliente_c} ${r.tramo_c} ${r.bus_interno}`.toLowerCase().includes(q)));
}

function crPintar() {
  const cont = $("#corp-resultado");
  if (!cont || !cr.d) return;
  const base = crFiltradas(true), rs = crFiltradas();
  // Chips de empresas y estados, con cuántos hay
  const porCli = {};
  cr.d.rendiciones.forEach(r => { porCli[r.cliente_c] = (porCli[r.cliente_c] || 0) + 1; });
  $("#cr-clientes").innerHTML = `<button class="chip ${!cr.cliente ? "activo" : ""}" onclick="cr.cliente='';crPintar()">Todas las empresas</button>` +
    Object.entries(porCli).sort((a, b) => b[1] - a[1]).map(([c, n]) =>
      `<button class="chip ${cr.cliente === c ? "activo" : ""}" onclick="cr.cliente=cr.cliente==='${crE(c)}'?'':'${crE(c)}';crPintar()">${crE(c)} <span class="chip-nota">${n}</span></button>`).join("");
  const cuenta = k => base.filter(r => k === "medias" ? ["entrante", "saliente"].includes(r.estado) : r.estado === k).length;
  $("#cr-estados").innerHTML = [["", "Todos", base.length], ["completado", "Completos", cuenta("completado")],
    ["medias", "Medias", cuenta("medias")], ["suspendido", "Suspendidos", cuenta("suspendido")]].map(([k, t, n]) =>
    `<button class="chip ${cr.estado === k ? "activo" : ""}" onclick="cr.estado='${k}';crPintar()">${t} <span class="chip-nota">${n}</span></button>`).join("");

  if (!cr.d.rendiciones.length) {
    cont.innerHTML = `<div class="sm-vacio"><i class="ti ti-calendar-off"></i><b>Nadie rindió en este período</b><span>Probá con otras fechas, arriba.</span></div>`;
    return;
  }
  const vivas = rs.filter(r => r.estado !== "suspendido");
  const choferes = new Set(rs.map(r => r.usuario));
  const dias = new Set(vivas.map(r => r.fecha_servicio));
  const filtrado = cr.cliente || cr.estado || cr.q || cr.pend;
  const liq = cr.d.liquidacion.filter(l => !cr.chofer || (l.chofer_usuario || "").toLowerCase() === cr.chofer);
  const aPagar = filtrado ? rs.reduce((s, r) => s + (+r.monto || 0), 0) : liq.reduce((s, l) => s + (l.total || 0), 0);
  const pend = rs.filter(r => !r.liquidado).reduce((s, r) => s + (+r.monto || 0), 0);
  cont.innerHTML = `
    <div class="cr-kpis">
      <div class="cr-kpi grande"><b>${rs.length}</b><span>${rs.length === 1 ? "servicio" : "servicios"} rendidos</span>
        <small>${vivas.length !== rs.length ? `${vivas.length} hechos · ${rs.length - vivas.length} suspendidos` : `en ${dias.size} ${dias.size === 1 ? "día" : "días"}`}</small></div>
      <div class="cr-kpi"><b>${choferes.size}</b><span>${choferes.size === 1 ? "chofer" : "choferes"}</span></div>
      <div class="cr-kpi"><b>${rs.filter(r => r.estado === "completado").length}</b><span>completos</span></div>
      <div class="cr-kpi"><b>${rs.filter(r => ["entrante", "saliente"].includes(r.estado)).length}</b><span>medias</span></div>
      <div class="cr-kpi plata"><b>${crGs(aPagar)}</b><span>${filtrado ? "en tramos (con el filtro)" : "a pagar en el período, con plus"}</span>
        ${pend && pend !== aPagar ? `<small>${crGs(pend)} todavía sin liquidar</small>` : ""}</div>
    </div>
    <div class="cr-tabs" role="tablist">
      ${[["choferes", "users", "Por chofer"], ["dias", "calendar-stats", "Por día"], ["detalle", "list-details", "Detalle"]].map(([k, i, t]) =>
        `<button role="tab" aria-selected="${cr.vista === k}" class="${cr.vista === k ? "on" : ""}" onclick="cr.vista='${k}';crPintar()"><i class="ti ti-${i}"></i> ${t}</button>`).join("")}
      ${cr.dia || cr.chofer ? `<span class="cr-tab-filtro">${cr.chofer ? `<b>${crE((rs[0] || {}).chofer || cr.chofer)}</b>` : ""}${cr.dia ? ` ${crTextoPeriodo(cr.dia, cr.dia)}` : ""}
        <button class="sm-link" onclick="crQuitar()">Ver todo</button></span>` : ""}
    </div>
    <div id="cr-vista">${!rs.length ? `<div class="empty chico">Ningún servicio con esos filtros</div>`
      : cr.vista === "dias" ? crVistaDias(rs) : cr.vista === "detalle" ? crVistaDetalle(rs) : crVistaChoferes(rs, liq, filtrado)}</div>`;
}

function crQuitar() {
  cr.dia = ""; cr.chofer = "";
  const s = $("#corp-chofer"); if (s) s.value = "";
  crPintar();
}
function crVerChofer(u, vista) {
  cr.chofer = u; cr.vista = vista || "detalle";
  const s = $("#corp-chofer"); if (s) s.value = [...s.options].find(o => o.value.toLowerCase() === u)?.value || "";
  crPintar(); window.scrollTo({ top: 0, behavior: "smooth" });
}
function crVerCelda(u, f) { cr.dia = f; crVerChofer(u, "detalle"); }

// ── Por chofer ──
function crVistaChoferes(rs, liq, filtrado) {
  const fechas = crFechasPeriodo();
  const por = {};
  rs.forEach(r => {
    const c = por[r.usuario] = por[r.usuario] || { u: r.usuario, nombre: r.chofer, n: 0, comp: 0, med: 0, susp: 0, monto: 0, pend: 0, dias: {}, clientes: {} };
    c.n++; c.monto += +r.monto || 0;
    if (!r.liquidado) c.pend += +r.monto || 0;
    if (r.estado === "completado") c.comp++; else if (r.estado === "suspendido") c.susp++; else c.med++;
    if (r.estado !== "suspendido") c.dias[r.fecha_servicio] = (c.dias[r.fecha_servicio] || 0) + 1;
    c.clientes[r.cliente_c] = (c.clientes[r.cliente_c] || 0) + 1;
  });
  const liqDe = u => liq.find(l => (l.chofer_usuario || "").toLowerCase() === u);
  const filas = Object.values(por).sort((a, b) => b.n - a.n || a.nombre.localeCompare(b.nombre));
  const max = Math.max(1, ...filas.map(f => f.n));
  const op = puedeOperarCorp();
  return `<div class="cr-tabla-caja"><table class="cr-tabla">
    <thead><tr><th>#</th><th>Chofer</th><th class="num">Servicios</th><th class="center">Días</th>
      <th class="cr-sp">${fechas.length <= 31 ? "Día por día" : "Servicios"}</th>
      <th class="num">Tramos</th>${filtrado ? "" : `<th class="num">Plus</th><th class="num">Total</th>`}${op ? "<th></th>" : ""}</tr></thead>
    <tbody>${filas.map((f, i) => {
      const l = liqDe(f.u) || {};
      return `<tr>
        <td class="cr-pos">${i + 1}</td>
        <td><button class="cr-quien" onclick="crVerChofer('${crE(f.u)}')" title="Ver sus servicios">
          <span class="sm-avatar">${crIni(f.nombre)}</span>
          <span><b>${crE(f.nombre)}</b><small><span class="cr-usu" title="Usuario con el que entra">${crE(f.u)}</span> · ${Object.entries(f.clientes).sort((a, b) => b[1] - a[1]).map(([c, n]) => `${crE(c)} ${n}`).join(" · ")}</small></span></button></td>
        <td class="num"><span class="cr-n"><b>${f.n}</b><i style="width:${Math.max(4, Math.round(56 * f.n / max))}px"></i></span>
          <small class="cr-desg">${[f.comp && `${f.comp} completos`, f.med && `${f.med} medias`, f.susp && `${f.susp} susp.`].filter(Boolean).join(" · ")}</small></td>
        <td class="center">${Object.keys(f.dias).length}</td>
        <td class="cr-sp">${fechas.length <= 31 ? `<span class="cr-tira">${fechas.map(x => {
          const n = f.dias[x] || 0;
          return `<i class="n${Math.min(n, 3)}" title="${CR_DIAS[crD(x).getDay()]} ${crD(x).getDate()}: ${n || "nada"}" onclick="crVerCelda('${crE(f.u)}','${x}')"></i>`;
        }).join("")}</span>` : ""}</td>
        <td class="num">${fmtNum(Math.round(f.monto))}${f.pend && f.pend !== f.monto ? `<small class="cr-desg">${fmtNum(Math.round(f.pend))} sin liquidar</small>` : ""}</td>
        ${filtrado ? "" : `<td class="num">${l.tiene_plus ? fmtNum(l.plus) : "—"}</td><td class="num"><b>${fmtNum(Math.round(l.total || f.monto))}</b></td>`}
        ${op ? `<td class="center cr-acc-ch"><button class="btn btn-ghost btn-sm" title="Rendir por fechas: PDF con lo que hizo de tal a tal fecha" onclick="rksRendir('${crE(f.u)}','${crE(f.nombre).replace(/'/g, "\\'")}', cr.desde, cr.hasta)"><i class="ti ti-file-type-pdf"></i> PDF</button>
              ${f.u && f.pend ? `<button class="btn btn-ghost btn-sm" onclick="abrirLiquidacion('${crE(f.u)}','${crE(f.nombre).replace(/'/g, "\\'")}')"><i class="ti ti-cash"></i> Liquidar</button>`
              : `<span class="cr-ok"><i class="ti ti-circle-check"></i> Al día</span>`}</td>` : ""}
      </tr>`;
    }).join("")}</tbody></table></div>
    ${fechas.length <= 31 ? `<p class="cr-nota"><i class="ti ti-info-circle"></i> En «Día por día» cada cuadrito es un día del período: más oscuro, más servicios. Tocalo para ver ese día.</p>` : ""}`;
}

function crFechasPeriodo() {
  const out = [];
  for (let f = cr.desde; f <= cr.hasta && out.length < 400; f = crSuma(f, 1)) out.push(f);
  return out;
}

// ── Por día: grilla chofer × día ──
function crVistaDias(rs) {
  let cols = crFechasPeriodo(), semanal = false;
  if (cols.length > 31) {                // períodos largos: por semana
    semanal = true;
    const lunes = f => crSuma(f, -((crD(f).getDay() + 6) % 7));
    cols = [...new Set(cols.map(lunes))];
  }
  const clave = f => semanal ? crSuma(f, -((crD(f).getDay() + 6) % 7)) : f;
  const por = {}, tot = {};
  rs.forEach(r => {
    if (r.estado === "suspendido" && cr.estado !== "suspendido") return;
    const k = clave(r.fecha_servicio);
    const c = por[r.usuario] = por[r.usuario] || { u: r.usuario, nombre: r.chofer, n: 0, k: {} };
    c.k[k] = (c.k[k] || 0) + 1; c.n++;
    tot[k] = (tot[k] || 0) + 1;
  });
  const filas = Object.values(por).sort((a, b) => a.nombre.localeCompare(b.nombre));
  const max = Math.max(1, ...filas.flatMap(f => Object.values(f.k)));
  const hoy = cr.d.hoy;
  const cab = f => semanal ? `<b>${crD(f).getDate()}/${crD(f).getMonth() + 1}</b><small>sem.</small>`
    : `<small>${CR_DIAS[crD(f).getDay()]}</small><b>${crD(f).getDate()}</b>`;
  return `<div class="cr-tabla-caja"><table class="cr-grilla">
    <thead><tr><th class="cr-g-nom">Chofer</th>${cols.map(f => `<th class="${!semanal && [0, 6].includes(crD(f).getDay()) ? "finde" : ""} ${f === hoy ? "hoy" : ""}">${cab(f)}</th>`).join("")}<th class="cr-g-tot">Total</th></tr></thead>
    <tbody>${filas.map(f => `<tr><th class="cr-g-nom"><button class="cr-link" onclick="crVerChofer('${crE(f.u)}')">${crE(f.nombre)}</button></th>
      ${cols.map(k => { const n = f.k[k] || 0;
        return `<td>${n ? `<button class="cr-celda" style="--a:${(0.18 + 0.82 * n / max).toFixed(2)}" onclick="${semanal ? `crVerChofer('${crE(f.u)}')` : `crVerCelda('${crE(f.u)}','${k}')`}" title="${crE(f.nombre)}: ${n} el ${semanal ? "semana del " : ""}${crD(k).getDate()}/${crD(k).getMonth() + 1}">${n}</button>` : `<span class="cr-cero">·</span>`}</td>`; }).join("")}
      <td class="cr-g-tot"><b>${f.n}</b></td></tr>`).join("")}</tbody>
    <tfoot><tr><th class="cr-g-nom">Total del ${semanal ? "período" : "día"}</th>${cols.map(k => `<td><b>${tot[k] || ""}</b></td>`).join("")}<td class="cr-g-tot"><b>${Object.values(tot).reduce((a, b) => a + b, 0)}</b></td></tr></tfoot>
  </table></div>
  <p class="cr-nota"><i class="ti ti-info-circle"></i> Cantidad de servicios ${cr.estado === "suspendido" ? "suspendidos" : "hechos (sin los suspendidos)"} de cada chofer ${semanal ? "por semana" : "por día"}. Tocá un número para ver el detalle.</p>`;
}

// ── Detalle, agrupado por día ──
function crVistaDetalle(rs) {
  const lista = cr.dia ? rs.filter(r => r.fecha_servicio === cr.dia) : rs;
  if (!lista.length) return `<div class="empty chico">Ese día no rindió nada con estos filtros</div>`;
  const porDia = {};
  lista.forEach(r => (porDia[r.fecha_servicio] = porDia[r.fecha_servicio] || []).push(r));
  const op = puedeOperarCorp();
  const movibles = lista.filter(r => !r.liquidado);
  const filtrado = cr.chofer || cr.q.trim() || cr.dia || cr.cliente;
  const quienes = [...new Set(movibles.map(r => r.chofer))];
  cr.lote = movibles.map(r => r.id);
  const barra = op && filtrado && movibles.length ? `<div class="cr-lote">
      <i class="ti ti-users-group"></i>
      <span>${movibles.length} ${movibles.length === 1 ? "servicio" : "servicios"} de <b>${crE(quienes.slice(0, 3).join(", "))}${quienes.length > 3 ? " y otros" : ""}</b> con este filtro.
        ¿Los hizo otro chofer? Pasalos todos juntos.</span>
      <button class="btn btn-primary btn-sm" onclick="crPasarLote()"><i class="ti ti-user-share"></i> Pasar los ${movibles.length} a otro chofer</button></div>` : "";
  return barra + Object.keys(porDia).sort().reverse().map(f => {
    const items = porDia[f].sort((a, b) => a.cliente_c.localeCompare(b.cliente_c) || a.tramo_c.localeCompare(b.tramo_c) || a.chofer.localeCompare(b.chofer));
    const monto = items.reduce((s, r) => s + (+r.monto || 0), 0);
    return `<section class="cr-dia">
      <header><b>${crTextoPeriodo(f, f)}</b><span>${items.length} ${items.length === 1 ? "servicio" : "servicios"} · ${crGs(monto)}</span></header>
      <div class="cr-filas">${items.map(r => {
        const km = (+r.km_final || 0) - (+r.km_inicial || 0);
        const datos = [r.bus_interno && `Coche ${crE(r.bus_interno)}`, (r.hora_inicio || r.hora_fin) && `${crE(r.hora_inicio || "?")}${r.hora_fin ? "–" + crE(r.hora_fin) : ""}`,
                       km > 0 && km < 2000 && `${fmtNum(km)} km`, r.pasajeros && `${r.pasajeros} pasajeros`,
                       r.cargado && `marcado ${r.cargado.slice(0, 10) !== f ? "el " + csFC(r.cargado.slice(0, 10)) + " " : ""}a las ${r.cargado.slice(11, 16)}`,
                       r.editado_por && (r.editado_por.startsWith("cargado por") ? crE(r.editado_por) : "corregido por " + crE(r.editado_por))].filter(Boolean);
        return `<div class="cr-fila ${r.estado === "suspendido" ? "susp" : ""}">
          <span class="sm-avatar">${crIni(r.chofer)}</span>
          <div class="cr-fila-quien"><button class="cr-link" onclick="crVerChofer('${crE(r.usuario)}')"><b>${crE(r.chofer)}</b></button>
            <small>${datos.join(" · ") || "Sin más datos"}</small>
            ${r.observacion ? `<small class="cr-obs"><i class="ti ti-message"></i> ${crE(r.observacion)}</small>` : ""}</div>
          <div class="cr-fila-que"><span class="sm-cli">${crE(r.cliente_c)}</span> ${crE(r.tramo_c)}</div>
          <span class="sm-estado e-${crE(r.estado)}">${CR_EST[r.estado] || crE(r.estado)}</span>
          <span class="cr-monto">${r.monto ? fmtNum(Math.round(r.monto)) : "—"}${r.monto_fijo ? ` <i class="ti ti-pin-filled" title="Monto fijado a mano por ${crE(r.editado_por || "admin")}"></i>` : ""}</span>
          ${op ? (r.liquidado ? `<span class="sm-liq" title="Ya está liquidado"><i class="ti ti-lock"></i> Liquidado</span>`
            : `<span class="sm-acc">
                <button class="sm-borrar cr-ed" title="Cambiar el monto" onclick="editarMontoRendicion(${r.id}, ${+r.monto || 0}, ${r.monto_fijo ? 1 : 0})"><i class="ti ti-pencil"></i></button>
                <button class="sm-borrar cr-ed" title="Corregir fecha, empresa, tramo o lo que hizo" onclick="crCorregir(cr.d.rendiciones.find(x => x.id === ${r.id}), cargarRendiciones)"><i class="ti ti-replace"></i></button>
                <button class="sm-borrar cr-ed" title="Pasar a otro chofer" onclick="crPasar(${r.id})"><i class="ti ti-user-share"></i></button>
                <button class="sm-borrar" title="Eliminar" onclick="borrarRendicion(${r.id}, '${crE(r.chofer).replace(/'/g, "\\'")}', '${f}')"><i class="ti ti-trash"></i></button></span>`) : ""}
        </div>`;
      }).join("")}</div></section>`;
  }).join("");
}

// Pasar un servicio a otro chofer (lo marcó uno y lo hizo otro)
function crPasar(id) {
  const r = cr.d.rendiciones.find(x => x.id === id);
  if (!r) return;
  const lista = cr.choferes.filter(c => c.activo !== 0 && c.usuario.toLowerCase() !== r.usuario);
  rvModal({
    titulo: "Pasar a otro chofer", icono: "user-share", ancho: 460,
    sub: `${crE(r.cliente_c)} ${crE(r.tramo_c)} · ${crTextoPeriodo(r.fecha_servicio, r.fecha_servicio)}. Hoy figura a nombre de <b>${crE(r.chofer)}</b>.`,
    cuerpo: `<input class="form-input" id="cr-pasar-q" placeholder="Buscar chofer…" autocomplete="off" style="margin-bottom:8px">
      <select class="form-input" id="cr-pasar-a" size="8" style="height:auto">${lista.map(c => `<option value="${crE(c.usuario)}">${crE(c.nombre)} (${crE(c.usuario)})</option>`).join("")}</select>`,
    pie: `<button class="btn btn-ghost" onclick="this.closest('.modal-overlay').remove()">Cancelar</button>
          <button class="btn btn-primary" id="cr-pasar-si"><i class="ti ti-user-share"></i> Pasar</button>`,
  });
  const sel = $("#cr-pasar-a");
  $("#cr-pasar-q").oninput = e => { const q = e.target.value.trim().toLowerCase(); [...sel.options].forEach(o => { o.hidden = q && !o.textContent.toLowerCase().includes(q); }); };
  $("#cr-pasar-si").onclick = async e => {
    if (!sel.value) { toast("Elegí el chofer", "error"); return; }
    e.target.disabled = true;
    const x = await api(`/api/corp/marcados/${id}/chofer`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ usuario: sel.value }) }).catch(err => ({ error: err.message }));
    document.querySelector(".modal-overlay")?.remove();
    toast((x && (x.msg || x.error)) || "No se pudo pasar", x && x.ok ? "success" : "error");
    cargarRendiciones();
  };
}

// Pasar todo lo que se ve (con el filtro puesto) a otro chofer
function crPasarLote() {
  const ids = cr.lote || [];
  if (!ids.length) return;
  rvModal({
    titulo: `Pasar ${ids.length} ${ids.length === 1 ? "servicio" : "servicios"} a otro chofer`, icono: "user-share", ancho: 480,
    sub: "Para cuando los marcó un chofer (o alguien entró con su usuario) y los hizo otro. Lo liquidado no se mueve. Queda en la auditoría.",
    cuerpo: `<input class="form-input" id="cr-lote-q" placeholder="Buscar chofer…" autocomplete="off" style="margin-bottom:8px" autofocus>
      <select class="form-input" id="cr-lote-a" size="9" style="height:auto">${cr.choferes.map(c => `<option value="${crE(c.usuario)}">${crE(c.nombre)} (${crE(c.usuario)})</option>`).join("")}</select>`,
    pie: `<button class="btn btn-ghost" onclick="this.closest('.modal-overlay').remove()">Cancelar</button>
          <button class="btn btn-primary" id="cr-lote-si"><i class="ti ti-user-share"></i> Pasar</button>`,
  });
  const sel = $("#cr-lote-a");
  $("#cr-lote-q").oninput = e => { const q = e.target.value.trim().toLowerCase(); [...sel.options].forEach(o => { o.hidden = q && !o.textContent.toLowerCase().includes(q); }); };
  $("#cr-lote-si").onclick = async e => {
    if (!sel.value) { toast("Elegí el chofer", "error"); return; }
    if (!confirm(`¿Pasar los ${ids.length} servicios a ${sel.selectedOptions[0].textContent}?`)) return;
    e.target.disabled = true;
    const r = await api("/api/corp/marcados/pasar_lote", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids, usuario: sel.value }) }).catch(err => ({ error: err.message }));
    document.querySelector(".modal-overlay")?.remove();
    toast((r && (r.msg || r.error)) || "No se pudo", r && r.ok ? "success" : "error");
    cargarRendiciones();
  };
}

// Corregir un servicio ya marcado: la fecha, la empresa, el tramo o lo que
// hizo (completo, una mitad, suspendido). Se usa acá y en la ventana de
// servicios del chofer (Ranking). Las reglas las controla el servidor.
let crCfg = null;
async function crCorregir(r, alListo) {
  if (!r) return;
  if (!crCfg) crCfg = await api("/api/corp/config").catch(() => null);
  const ct = Object.assign({}, (crCfg && crCfg.clientes_tramos) || {});
  if (!ct[r.cliente_c]) ct[r.cliente_c] = [r.tramo_c];
  const op = (v, t, sel) => `<option value="${crE(v)}" ${sel ? "selected" : ""}>${crE(t)}</option>`;
  const est = r.estado === "ok" ? "completado" : r.estado;
  rvModal({
    titulo: "Corregir servicio", icono: "replace", ancho: 560,
    sub: `${crE(r.chofer)} · hoy figura <b>${crE(r.cliente_c)} ${crE(r.tramo_c)}</b> del ${csFC(r.fecha_servicio)} (${(CR_EST[est] || est).toLowerCase()}).`,
    cuerpo: `<div class="cr-corr">
      <label class="rv-f"><span>Fecha</span><input type="date" id="crc-fecha" value="${r.fecha_servicio}" max="${crIso(new Date())}"></label>
      <label class="rv-f"><span>Empresa</span><select id="crc-cli">${Object.keys(ct).map(c => op(c, c, c === r.cliente_c)).join("")}</select></label>
      <label class="rv-f cr-corr-ancho"><span>Tramo</span><select id="crc-tramo"></select></label>
      <label class="rv-f cr-corr-ancho"><span>¿Qué hizo?</span><select id="crc-est">
        ${op("completado", "Completo (entrante y saliente)", est === "completado")}${op("entrante", "Solo el entrante", est === "entrante")}
        ${op("saliente", "Solo el saliente", est === "saliente")}${op("suspendido", "Suspendido", est === "suspendido")}</select></label>
      <label class="rv-f cr-corr-ancho"><span>Observación <small id="crc-obs-oblig">${est === "suspendido" ? "(obligatoria: el motivo)" : ""}</small></span>
        <input id="crc-obs" value="${crE(r.observacion || "")}" placeholder="Por ejemplo: no salió el coche"></label>
    </div>
    <p class="cr-nota"><i class="ti ti-info-circle"></i> Si el tramo ya lo marcó otro ese día, no deja guardar y te dice quién. El monto se recalcula (salvo que lo hayas fijado a mano). Queda en la auditoría.</p>`,
    pie: `<button class="btn btn-ghost" onclick="this.closest('.modal-overlay').remove()">Cancelar</button>
          <button class="btn btn-primary" id="crc-ok"><i class="ti ti-check"></i> Guardar</button>`,
  });
  const cli = $("#crc-cli"), tr = $("#crc-tramo");
  const tramos = () => { tr.innerHTML = (ct[cli.value] || []).map(t => op(t, t, cli.value === r.cliente_c && t === r.tramo_c)).join(""); };
  cli.onchange = tramos; tramos();
  $("#crc-est").onchange = e => { $("#crc-obs-oblig").textContent = e.target.value === "suspendido" ? "(obligatoria: el motivo)" : ""; };
  $("#crc-ok").onclick = async e => {
    e.target.disabled = true;
    const x = await api(`/api/corp/rendicion/${r.id}/mover`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ fecha: $("#crc-fecha").value, cliente: cli.value, tramo: tr.value, estado: $("#crc-est").value, observacion: $("#crc-obs").value }) })
      .catch(err => ({ error: err.message }));
    toast((x && (x.msg || x.error)) || "No se pudo", x && x.ok ? "success" : "error");
    if (x && x.ok) { document.querySelector(".modal-overlay")?.remove(); if (alListo) alListo(); }
    else e.target.disabled = false;
  };
}

// ── Correcciones listas para aplicar (corp_propuestas.py) ──
// Un grupo de servicios que tiene que quedar a nombre de un chofer: se ve cómo
// está cada uno hoy y se aplica con un botón.
const CR_SIT = { ok: ["Ya está a su nombre", "ok"], otro: ["", "otro"], falta: ["No está cargado: se carga", "falta"], liquidado: ["", "liq"] };
async function crPropuestas() {
  const box = $("#cr-propuestas");
  if (!box) return;
  const d = await api("/api/corp/propuestas").catch(() => null);
  if (!$("#cr-propuestas")) return;
  const ps = (d && d.propuestas) || [];
  box.innerHTML = ps.map(p => {
    const c = p.cuenta, hacer = c.otro + c.falta;
    const txt = it => it.situacion === "otro" ? `Está a nombre de <b>${crE(it.quien)}</b> (${crE(it.quien_usuario)}): se pasa`
      : it.situacion === "liquidado" ? `Está liquidado a nombre de ${crE(it.quien)}: no se puede mover` : CR_SIT[it.situacion][0];
    return `<div class="cr-prop">
      <div class="cr-prop-cab"><i class="ti ti-clipboard-list"></i>
        <div><b>${crE(p.titulo)} → ${crE(p.chofer)}</b>
          <span>${crE(p.motivo)} ${c.ok ? `${c.ok} ya están a su nombre. ` : ""}${c.otro ? `${c.otro} están a nombre de otro chofer. ` : ""}${c.falta ? `${c.falta} no están cargados. ` : ""}${c.liquidado ? `${c.liquidado} ya liquidados a otro.` : ""}</span></div>
        ${!p.existe_chofer ? `<span class="cr-prop-mal">No encontré la cuenta de ${crE(p.chofer)}</span>`
          : hacer ? `<button class="btn btn-primary" onclick="crAplicarPropuesta('${crE(p.clave)}', this, ${hacer}, '${crE(p.chofer).replace(/'/g, "\\'")}')"><i class="ti ti-user-check"></i> Pasar todo a ${crE(p.chofer)}</button>`
          : `<button class="btn btn-ghost" onclick="crAplicarPropuesta('${crE(p.clave)}', this, 0, '')"><i class="ti ti-check"></i> Ya está todo: cerrar</button>`}
      </div>
      <details class="cr-prop-det"><summary>Ver los ${p.items.length} servicios</summary>
        ${p.items.map(it => `<div class="cr-prop-it ${CR_SIT[it.situacion][1]}"><span>${csFC(it.fecha)}</span><span><span class="sm-cli">${crE(it.cliente)}</span> ${crE(it.tramo)} · ${(CR_EST[it.estado] || it.estado).toLowerCase()}</span><span>${txt(it)}</span></div>`).join("")}
      </details></div>`;
  }).join("");
}
async function crAplicarPropuesta(clave, btn, n, chofer) {
  if (n && !confirm(`¿Pasar a ${chofer} los ${n} servicios que no están a su nombre?\n\nLos que están a nombre de otro chofer se le pasan y los que faltan se cargan. Queda en la auditoría.`)) return;
  btn.disabled = true;
  const r = await api(`/api/corp/propuestas/${encodeURIComponent(clave)}/aplicar`, { method: "POST" }).catch(e => ({ error: e.message }));
  toast((r && (r.msg || r.error)) || "No se pudo", r && r.ok && !(r.errores || []).length ? "success" : "error");
  if (r && r.errores && r.errores.length) alert("Algunos no se pudieron:\n\n" + r.errores.join("\n"));
  crPropuestas(); cargarRendiciones();
}


// ════════════════════════════════════════════════════════════════════════════
// LIQUIDACIÓN GENERAL: todos los choferes de una vez
//
// Los choferes de corporativos cobran el mismo día, así que la liquidación se
// hace en conjunto: se eligen las semanas, se revisa a quiénes incluye y se
// confirma. Cada chofer–semana se registra igual que una liquidación
// individual (mismo plus, misma forma de revertirla).
// ════════════════════════════════════════════════════════════════════════════
const lg = { d: null, sel: new Set(), fuera: new Set(), paso: "elegir", res: null, enviando: false, deshacer: false, revertido: false };
const lgClave = s => `${s.anio}-${s.semana_iso}`;

function lgFechaCorta(f) { const d = crD(f); return `${d.getDate()} de ${CR_MESES[d.getMonth()]}`; }
function lgRango(s) {
  const a = crD(s.desde), b = crD(s.hasta);
  return a.getMonth() === b.getMonth() ? `${a.getDate()} al ${b.getDate()} de ${CR_MESES[b.getMonth()]}`
    : `${lgFechaCorta(s.desde)} al ${lgFechaCorta(s.hasta)}`;
}

async function lgAbrir() {
  lg.d = null; lg.sel = new Set(); lg.fuera = new Set(); lg.paso = "elegir"; lg.res = null; lg.enviando = false;
  lg.deshacer = false; lg.revertido = false;
  document.getElementById("lg-overlay")?.remove();
  const ov = document.createElement("div");
  ov.id = "lg-overlay";
  ov.className = "modal-overlay firma-overlay";
  ov.innerHTML = `<div class="firma-modal lg-modal" role="dialog" aria-modal="true" aria-labelledby="lg-tit">
      <div class="firma-head">
        <div><h2 id="lg-tit"><i class="ti ti-cash"></i> Liquidación general</h2>
          <p>Pago conjunto de los choferes de corporativos. Seleccione las semanas y verifique los choferes incluidos.</p></div>
        <button class="firma-x" onclick="lgCerrar()" aria-label="Cerrar"><i class="ti ti-x"></i></button>
      </div>
      <div id="lg-cuerpo" class="lg-cuerpo"><div class="dossier-loading"><div class="dossier-spinner"></div></div></div>
      <div id="lg-pie" class="firma-acciones lg-pie"></div>
    </div>`;
  ov.onclick = e => { if (e.target === ov && !lg.enviando) lgCerrar(); };
  document.body.appendChild(ov);
  const d = await api("/api/corp/liquidacion_general").catch(() => null);
  if (!document.getElementById("lg-overlay")) return;
  if (!d || d.error) {
    $("#lg-cuerpo").innerHTML = `<div class="empty"><i class="ti ti-alert-circle"></i>${crE((d && d.error) || "No fue posible obtener los pagos pendientes.")}</div>`;
    $("#lg-pie").innerHTML = `<span style="flex:1"></span><button class="btn btn-ghost" onclick="lgCerrar()">Cerrar</button>`;
    return;
  }
  lg.d = d;
  // Por defecto, la última semana ya cerrada (de lunes a domingo)
  const cerradas = d.semanas.filter(s => s.hasta < d.hoy);
  if (cerradas.length) lg.sel.add(lgClave(cerradas[cerradas.length - 1]));
  lgPintar();
}

function lgCerrar() {
  if (lg.enviando) return;
  document.getElementById("lg-overlay")?.remove();
}

// Choferes de las semanas elegidas, sumados
function lgChoferes() {
  const por = {};
  (lg.d?.semanas || []).filter(s => lg.sel.has(lgClave(s))).forEach(s => s.choferes.forEach(c => {
    const x = por[c.usuario] = por[c.usuario] || { usuario: c.usuario, nombre: c.nombre, servicios: 0, suspendidos: 0, monto_tramos: 0, plus: 0, total: 0, semanas: [] };
    x.servicios += c.servicios; x.suspendidos += c.suspendidos;
    x.monto_tramos += c.monto_tramos; x.plus += c.plus; x.total += c.total;
    x.semanas.push({ anio: s.anio, semana_iso: s.semana_iso });
  }));
  return Object.values(por).sort((a, b) => a.nombre.localeCompare(b.nombre));
}

function lgPintar() {
  const cuerpo = $("#lg-cuerpo"), pie = $("#lg-pie");
  if (!cuerpo || !lg.d) return;
  if (lg.paso === "hecho") return lgPintarResultado();
  const semanas = lg.d.semanas;
  if (!semanas.length) {
    cuerpo.innerHTML = `<div class="lg-vacio"><i class="ti ti-circle-check"></i><b>No hay pagos pendientes</b><span>Todos los servicios registrados se encuentran liquidados.</span></div>`;
    pie.innerHTML = `<span style="flex:1"></span><button class="btn btn-ghost" onclick="lgCerrar()">Cerrar</button>`;
    return;
  }
  const chs = lgChoferes(), inc = chs.filter(c => !lg.fuera.has(c.usuario));
  const tot = inc.reduce((a, c) => a + c.total, 0), serv = inc.reduce((a, c) => a + c.servicios, 0);
  const enCurso = semanas.some(s => lg.sel.has(lgClave(s)) && s.hasta >= lg.d.hoy);
  const bloqueado = lg.paso === "confirmar";
  cuerpo.innerHTML = `
    <div class="lg-sec"><h3>Semanas pendientes</h3>
      <div class="lg-semanas">${semanas.slice().reverse().map(s => {
        const k = lgClave(s), on = lg.sel.has(k), curso = s.hasta >= lg.d.hoy;
        return `<label class="lg-sem ${on ? "on" : ""}">
          <input type="checkbox" ${on ? "checked" : ""} ${bloqueado ? "disabled" : ""} onchange="lgSemana('${k}', this.checked)">
          <span class="lg-sem-txt"><b>${lgRango(s)}</b>
            <small>Semana ${s.semana_iso} · ${s.choferes.length} ${s.choferes.length === 1 ? "chofer" : "choferes"} · ${s.servicios} ${s.servicios === 1 ? "servicio" : "servicios"}</small></span>
          ${curso ? `<span class="lg-tag">En curso</span>` : ""}
          <span class="lg-sem-tot">${crGs(s.total)}</span>
        </label>`;
      }).join("")}</div>
      ${enCurso ? `<p class="lg-aviso"><i class="ti ti-info-circle"></i> La semana en curso aún no finalizó: los servicios que se registren después de esta liquidación quedarán pendientes para el próximo pago.</p>` : ""}
    </div>
    <div class="lg-sec"><h3>Choferes incluidos${chs.length ? ` <span>${inc.length} de ${chs.length}</span>` : ""}</h3>
      ${!chs.length ? `<div class="lg-nada">Seleccione al menos una semana.</div>` : `
      <div class="lg-tabla-caja"><table class="lg-tabla">
        <thead><tr><th class="lg-ck"><input type="checkbox" aria-label="Incluir a todos" ${inc.length === chs.length ? "checked" : ""} ${bloqueado ? "disabled" : ""} onchange="lgTodos(this.checked)"></th>
          <th>Chofer</th><th class="num">Servicios</th><th class="num">Tramos</th><th class="num">Plus</th><th class="num">Total</th></tr></thead>
        <tbody>${chs.map(c => { const on = !lg.fuera.has(c.usuario);
          return `<tr class="${on ? "" : "lg-fuera"}">
            <td class="lg-ck"><input type="checkbox" ${on ? "checked" : ""} ${bloqueado ? "disabled" : ""} aria-label="Incluir a ${crE(c.nombre)}" onchange="lgChofer('${crE(c.usuario)}', this.checked)"></td>
            <td><b>${crE(c.nombre)}</b>${c.semanas.length > 1 ? `<small>${c.semanas.length} semanas</small>` : ""}</td>
            <td class="num">${c.servicios}${c.suspendidos ? `<small>${c.suspendidos} susp.</small>` : ""}</td>
            <td class="num">${fmtNum(c.monto_tramos)}</td>
            <td class="num">${c.plus ? fmtNum(c.plus) : "—"}</td>
            <td class="num"><b>${fmtNum(c.total)}</b></td></tr>`; }).join("")}</tbody>
        <tfoot><tr><td></td><th>Total a liquidar</th><td class="num">${serv}</td>
          <td class="num">${fmtNum(inc.reduce((a, c) => a + c.monto_tramos, 0))}</td>
          <td class="num">${fmtNum(inc.reduce((a, c) => a + c.plus, 0))}</td>
          <td class="num"><b>${fmtNum(tot)}</b></td></tr></tfoot>
      </table></div>`}
    </div>`;
  const pdf = inc.length ? `<button class="btn btn-ghost" onclick="lgPdf()" title="Planilla de liquidación de los choferes seleccionados, para la firma"><i class="ti ti-file-type-pdf"></i> Planilla para firmar</button>` : "";
  pie.innerHTML = bloqueado
    ? `<div class="lg-confirma"><i class="ti ti-alert-triangle"></i><span>Se registrará el pago de <b>${crGs(tot)}</b> a <b>${inc.length} ${inc.length === 1 ? "chofer" : "choferes"}</b> (${serv} ${serv === 1 ? "servicio" : "servicios"}). Las rendiciones dejarán de figurar como pendientes en el celular de cada chofer.</span></div>
       <span style="flex:1"></span>
       <button class="btn btn-ghost" onclick="lg.paso='elegir';lgPintar()" ${lg.enviando ? "disabled" : ""}>Volver</button>
       <button class="btn btn-success" id="lg-ok" onclick="lgConfirmar()" ${lg.enviando ? "disabled" : ""}><i class="ti ti-check"></i> ${lg.enviando ? "Registrando…" : "Confirmar liquidación"}</button>`
    : `<div class="lg-resumen"><b>${crGs(tot)}</b><span>${inc.length} ${inc.length === 1 ? "chofer" : "choferes"} · ${serv} ${serv === 1 ? "servicio" : "servicios"}</span></div>
       <span style="flex:1"></span>${pdf}
       <button class="btn btn-success" ${inc.length ? "" : "disabled"} onclick="lg.paso='confirmar';lgPintar()"><i class="ti ti-cash"></i> Liquidar ${inc.length ? `a ${inc.length}` : ""}</button>`;
}

function lgSemana(k, on) { on ? lg.sel.add(k) : lg.sel.delete(k); lgPintar(); }
function lgChofer(u, on) { on ? lg.fuera.delete(u) : lg.fuera.add(u); lgPintar(); }
function lgTodos(on) { lgChoferes().forEach(c => on ? lg.fuera.delete(c.usuario) : lg.fuera.add(c.usuario)); lgPintar(); }

function lgPdf() {
  const sems = lg.d.semanas.filter(s => lg.sel.has(lgClave(s)));
  const inc = lgChoferes().filter(c => !lg.fuera.has(c.usuario));
  if (!sems.length || !inc.length) return;
  const q = new URLSearchParams({
    desde: sems[0].desde, hasta: sems[sems.length - 1].hasta, pendientes: "1",
    semanas: sems.map(lgClave).join(","), choferes: inc.map(c => c.usuario).join(","),
  });
  window.open(`/api/corp/rendiciones_pdf?${q}`, "_blank");
}

async function lgConfirmar() {
  if (lg.enviando) return;
  const items = lgChoferes().filter(c => !lg.fuera.has(c.usuario))
    .flatMap(c => c.semanas.map(s => ({ chofer: c.usuario, anio: s.anio, semana_iso: s.semana_iso })));
  if (!items.length) return;
  lg.enviando = true; lgPintar();
  const r = await api("/api/corp/liquidar_lote", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ items }),
  }).catch(() => null);
  lg.enviando = false;
  if (!r) { toast("No fue posible registrar la liquidación. Intente nuevamente.", "error"); lgPintar(); return; }
  lg.res = r; lg.paso = "hecho";
  lgPintar();
  if (r.ok) toast(r.msg, "success");
  cargarRendiciones();
}

function lgPintarResultado() {
  const r = lg.res, nom = u => (lgChoferes().find(c => c.usuario === u) || {}).nombre || u;
  $("#lg-cuerpo").innerHTML = `
    <div class="lg-vacio ${r.ok ? "" : "mal"}"><i class="ti ${r.ok ? "ti-circle-check" : "ti-alert-circle"}"></i>
      <b>${r.ok ? "Liquidación registrada" : "No se registró la liquidación"}</b><span>${crE(r.msg)}</span></div>
    ${r.fallidos && r.fallidos.length ? `<div class="lg-sec"><h3>No liquidados</h3><ul class="lg-fallos">${r.fallidos.map(f =>
      `<li><b>${crE(nom(f.chofer))}</b>${f.semana_iso ? ` · semana ${f.semana_iso}` : ""}<span>${crE(f.msg)}</span></li>`).join("")}</ul></div>` : ""}
    `;
  const pie = $("#lg-pie");
  if (r.ok && !lg.revertido && lg.deshacer) {
    pie.innerHTML = `<div class="lg-confirma"><i class="ti ti-arrow-back-up"></i><span>Las ${r.servicios} rendiciones liquidadas volverán a quedar pendientes de pago.</span></div>
      <span style="flex:1"></span>
      <button class="btn btn-ghost" onclick="lg.deshacer=false;lgPintar()" ${lg.enviando ? "disabled" : ""}>Volver</button>
      <button class="btn btn-danger" onclick="lgDeshacer()" ${lg.enviando ? "disabled" : ""}><i class="ti ti-arrow-back-up"></i> ${lg.enviando ? "Revirtiendo…" : "Confirmar reversión"}</button>`;
    return;
  }
  pie.innerHTML = `${r.ok && !lg.revertido ? `<button class="btn btn-ghost" onclick="lg.deshacer=true;lgPintar()" title="Por si se confirmó por error"><i class="ti ti-arrow-back-up"></i> Deshacer esta liquidación</button>` : ""}
    <span style="flex:1"></span><button class="btn btn-primary" onclick="lgCerrar()">Cerrar</button>`;
}

async function lgDeshacer() {
  if (lg.enviando || !lg.res) return;
  lg.enviando = true; lgPintar();
  const r = await api("/api/corp/revertir_lote", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ items: lg.res.hechos }),
  }).catch(() => null);
  lg.enviando = false;
  if (!r || !r.ok) { toast((r && r.msg) || "No fue posible revertir la liquidación.", "error"); lgPintar(); return; }
  toast(r.msg, "success");
  // Se vuelve a la selección con los datos actualizados
  lg.revertido = false; lg.deshacer = false; lg.res = null; lg.paso = "elegir";
  const d = await api("/api/corp/liquidacion_general").catch(() => null);
  if (d && !d.error) lg.d = d;
  lgPintar();
  cargarRendiciones();
}

// ── PDF resumido y detallado, con observación por chofer ──────────────────
// Antes de generar el PDF se puede escribir una observación para cada chofer;
// la que quede vacía sale en blanco, para completarla a mano. Se recuerdan en
// este navegador por período, por si hay que volver a generarlo.
const CR_OBS_CLAVE = "corp_obs_pdf";
function crObsLeer() {
  try { return JSON.parse(localStorage.getItem(CR_OBS_CLAVE) || "{}") || {}; } catch { return {}; }
}
function crObsGuardar(periodo, obs) {
  try {
    const todo = crObsLeer();
    delete todo[periodo];
    if (Object.keys(obs).length) todo[periodo] = obs;
    const claves = Object.keys(todo);                       // se guardan los últimos 30 períodos
    while (claves.length > 30) delete todo[claves.shift()];
    localStorage.setItem(CR_OBS_CLAVE, JSON.stringify(todo));
  } catch { /* sin almacenamiento no se recuerdan, pero el PDF sale igual */ }
}

function crPdfAbrir(resumido) {
  const desde = $("#corp-desde")?.value || cr.desde, hasta = $("#corp-hasta")?.value || cr.hasta;
  const chofer = $("#corp-chofer")?.value || "";
  cr.pdf = { resumido, desde, hasta, chofer };
  const liq = ((cr.d && cr.d.liquidacion) || [])
    .filter(l => !chofer || (l.chofer_usuario || "").toLowerCase() === chofer.toLowerCase())
    .slice().sort((a, b) => (a.chofer_nombre || "").localeCompare(b.chofer_nombre || "", "es"));
  if (!liq.length) { crPdfGenerar({}); return; }           // sin choferes no hay nada que anotar
  const previas = crObsLeer()[`${desde}|${hasta}`] || {};
  rvModal({
    titulo: resumido ? "PDF resumido" : "PDF detallado", icono: resumido ? "file-type-pdf" : "file-description",
    ancho: 660, clase: "crpdf-modal",
    sub: `Observaciones del ${crTextoPeriodo(desde, hasta)}. Las que queden vacías salen en blanco, para completarlas a mano.`,
    cuerpo: `<div class="crpdf-lista">${liq.map((l, i) => {
      const u = (l.chofer_usuario || "").toLowerCase();
      return `<label class="crpdf-fila">
          <span class="crpdf-nom"><b>${crE(l.chofer_nombre)}</b><small>${crGs(l.total)}</small></span>
          <input class="rv-sel crpdf-in" data-u="${crE(u)}" maxlength="300" value="${crE(previas[u] || "")}"
                 placeholder="Sin observación" onkeydown="crPdfTecla(event, this)" ${i === 0 ? "autofocus" : ""}>
        </label>`;
    }).join("")}</div>`,
    pie: `<button class="btn btn-ghost crpdf-vaciar" onclick="crPdfVaciar()"><i class="ti ti-eraser"></i> Vaciar</button>
      <button class="btn btn-ghost" onclick="this.closest('.modal-overlay').remove()">Cancelar</button>
      <button class="btn btn-primary" onclick="crPdfConfirmar(this)"><i class="ti ti-file-download"></i> Generar PDF</button>`,
  });
}

// Enter pasa al chofer siguiente; en el último, genera el PDF
function crPdfTecla(e, inp) {
  if (e.key !== "Enter") return;
  e.preventDefault();
  const todos = [...document.querySelectorAll(".crpdf-in")];
  const sig = todos[todos.indexOf(inp) + 1];
  if (sig) sig.focus();
  else crPdfConfirmar(inp);
}

function crPdfVaciar() {
  document.querySelectorAll(".crpdf-in").forEach(i => { i.value = ""; });
  document.querySelector(".crpdf-in")?.focus();
}

function crPdfConfirmar(el) {
  const obs = {};
  document.querySelectorAll(".crpdf-in").forEach(i => {
    const t = i.value.trim();
    if (t) obs[i.dataset.u] = t;
  });
  crObsGuardar(`${cr.pdf.desde}|${cr.pdf.hasta}`, obs);
  el.closest(".modal-overlay")?.remove();
  crPdfGenerar(obs);
}

// Sin observaciones, el mismo enlace de siempre. Con observaciones se mandan
// por POST: en la dirección no entrarían si son muchas.
function crPdfGenerar(obs) {
  const { resumido, desde, hasta, chofer } = cr.pdf;
  const campos = {};
  if (resumido) campos.resumen = "1";
  if (chofer) campos.chofer = chofer;
  if (desde) campos.desde = desde;
  if (hasta) campos.hasta = hasta;
  if (!Object.keys(obs).length) {
    window.open(`/api/corp/rendiciones_pdf?${new URLSearchParams(campos)}`, "_blank");
    return;
  }
  campos.obs = JSON.stringify(obs);
  const f = document.createElement("form");
  f.method = "post"; f.action = "/api/corp/rendiciones_pdf"; f.target = "_blank"; f.style.display = "none";
  Object.entries(campos).forEach(([k, v]) => {
    const i = document.createElement("input");
    i.type = "hidden"; i.name = k; i.value = v;
    f.appendChild(i);
  });
  document.body.appendChild(f);
  f.submit();
  f.remove();
}
