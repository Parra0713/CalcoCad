'use strict';
/* Calco a CAD — interfaz local. Sin dependencias ni paso de compilación.
   Coordenadas: todo en píxeles de la imagen COMPLETA (centro del píxel en enteros). La vista convierte
   imagen → pantalla con  pantalla = imagen·s + t. La lupa dibuja la imagen completa (no la previa). */

const $ = (id) => document.getElementById(id);
const DPR = () => window.devicePixelRatio || 1;

const C = {
  ink: '#0f7c80', inkFill: 'rgba(15,124,128,0.16)', amber: '#e8a010', cal: '#3b74e6', join: '#d23db8', bad: '#e0493d',
  contact: 'rgba(255,255,255,0.9)', contactDark: 'rgba(30,34,38,0.85)', label: '#ffffff', muted: '#9aa4ad',
};

const S = {
  sid: null, st: null, img: null, mask: null, maskVer: 0,
  view: { s: 1, tx: 0, ty: 0 }, tool: 'navegar', lupa: false, lupaZoom: 8,
  mouse: null, mouseScreen: null, snap: null, snapTimer: null, snapSeq: 0,
  temp: [], cand: null, measure: null, dragPt: -1,
  pending: null, inflight: false, fullTimer: null, exportSel: null, highlight: null,
  pan: null, space: false, anim: null,
};

const TOOL_INFO = {
  navegar: 'Arrastra para mover · rueda para acercar · clic sobre un lazo para clasificarlo',
  medir: 'Medir: clic en dos puntos',
  unir: 'Unir: clic en los dos extremos del trazo abierto',
  clic_cuadro: 'Haz clic sobre un punto del trazo del cuadro (no en su centro)',
  esquinas: 'Marca las 4 esquinas del cuadro · arrastra para corregir · Ctrl+Z deshace',
  dos_puntos: 'Clic en dos puntos cuya distancia real conoces',
  agujero: 'Clic en el centro del agujero (se ajusta a la cruz dibujada)',
  ranura: 'Clic en los dos centros de la ranura',
  sesgo: 'Clic dentro del calco del objeto de medida conocida',
};
const SNAP_KIND = { esquinas: 'esquina', clic_cuadro: 'trazo', unir: 'trazo', agujero: 'marca', ranura: 'marca' };
const AUTO_LUPA = new Set(['esquinas', 'clic_cuadro']);

// ------------------------------------------------------------------------------------- API
async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  const ct = r.headers.get('content-type') || '';
  if (!r.ok) {
    let msg = `Error ${r.status}`;
    if (ct.includes('json')) { try { msg = (await r.json()).detail || msg; } catch (e) { /* nada */ } }
    throw new Error(msg);
  }
  return ct.includes('json') ? r.json() : r;
}
const post = (path, body) => api(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
const del = (path) => api(path, { method: 'DELETE' });

function toast(msg, err = false, ms = 3800) {
  const t = $('toast');
  t.textContent = msg; t.className = 'toast' + (err ? ' err' : ''); t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.hidden = true), ms);
}
function busy(on) { $('busy').hidden = !on; }

async function run(fn) {
  busy(true);
  try { return await fn(); } catch (e) { toast(e.message, true, 6000); } finally { busy(false); }
}

// ------------------------------------------------------------------------------------- apertura
async function openFile(file) {
  if (!file) return;
  const fd = new FormData(); fd.append('archivo', file);
  $('fileName').textContent = file.name + ' · abriendo…';
  await run(async () => {
    const st = await api('/api/abrir', { method: 'POST', body: fd });
    S.sid = st.sid; S.exportSel = null; S.temp = []; S.cand = null; S.measure = null; S.highlight = null;
    const img = new Image();
    img.decoding = 'async';
    img.src = `/api/${S.sid}/imagen`;
    await img.decode();
    S.img = img;
    $('drop').classList.add('hide');
    $('fileName').textContent = `${file.name} · ${st.imagen.ancho}×${st.imagen.alto} px`;
    setState(st);
    fit();
    scheduleFull(150);
    for (const n of st.imagen.notas || []) toast(n);
  });
}

// ------------------------------------------------------------------------------------- estado
function setState(st, opts = {}) {
  S.st = st;
  $('resBadge').textContent = st.res === 'full' ? 'resolución completa' : 'vista previa';
  renderPanel();
  if (!opts.keepMask) loadMask();
  draw();
}

function loadMask() {
  if (!S.sid) return;
  clearTimeout(loadMask._t);
  loadMask._t = setTimeout(() => {
    const m = new Image();
    const v = ++S.maskVer;
    m.onload = () => { if (v === S.maskVer) { S.mask = m; draw(); } };
    m.src = `/api/${S.sid}/mascara.png?v=${v}`;
  }, 120);
}

// Parámetros: envío coalescido (nunca más de una petición en vuelo) + pasada en alta resolución al soltar.
function setParam(obj, full = true) {
  if (!S.sid) return;
  S.pending = Object.assign(S.pending || {}, obj);
  pump();
  if (full) scheduleFull();
}
async function pump() {
  if (S.inflight || !S.pending) return;
  const body = S.pending; S.pending = null; S.inflight = true;
  try { setState(await post(`/api/${S.sid}/parametros`, body)); } catch (e) { toast(e.message, true); }
  S.inflight = false;
  if (S.pending) pump();
}
function scheduleFull(ms = 450) {
  clearTimeout(S.fullTimer);
  if (!S.sid) return;
  S.fullTimer = setTimeout(async () => {
    if (S.inflight || S.pending) { scheduleFull(200); return; }
    if (!S.st || !S.st.calibracion) return;
    busy(true);
    try { setState(await api(`/api/${S.sid}/estado?res=full`), { keepMask: true }); } catch (e) { toast(e.message, true); }
    busy(false);
  }, ms);
}
async function act(promise) {
  const st = await run(() => promise);
  if (st && st.sid) { setState(st); scheduleFull(); }
  return st;
}

// ------------------------------------------------------------------------------------- vista
const cPhoto = $('cPhoto'), cMask = $('cMask'), cLupa = $('cLupa');
function resize() {
  for (const c of [cPhoto, cMask]) {
    const r = c.getBoundingClientRect();
    c.width = Math.max(1, Math.round(r.width * DPR()));
    c.height = Math.max(1, Math.round(r.height * DPR()));
  }
  draw();
}
function fit(target) {
  if (!S.st) return;
  const W = S.st.imagen.ancho, H = S.st.imagen.alto;
  const r = cPhoto.getBoundingClientRect();
  let [x0, y0, x1, y1] = target || [0, 0, W, H];
  const pad = target ? 0.15 : 0.03;
  const w = (x1 - x0) * (1 + 2 * pad), h = (y1 - y0) * (1 + 2 * pad);
  const s = Math.min(r.width / w, r.height / h);
  const v = { s, tx: r.width / 2 - ((x0 + x1) / 2) * s, ty: r.height / 2 - ((y0 + y1) / 2) * s };
  if (target) animateTo(v); else { S.view = v; draw(); }
}
function animateTo(v) {
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (reduce) { S.view = v; draw(); return; }
  const a = { ...S.view }, t0 = performance.now(), dur = 380;
  cancelAnimationFrame(S.anim);
  const step = (t) => {
    const k = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - k, 3);
    // interpolación logarítmica de la escala para que el zoom se sienta uniforme
    const s = Math.exp(Math.log(a.s) + (Math.log(v.s) - Math.log(a.s)) * e);
    const cx = (cPhoto.clientWidth / 2 - a.tx) / a.s + (((cPhoto.clientWidth / 2 - v.tx) / v.s) - (cPhoto.clientWidth / 2 - a.tx) / a.s) * e;
    const cy = (cPhoto.clientHeight / 2 - a.ty) / a.s + (((cPhoto.clientHeight / 2 - v.ty) / v.s) - (cPhoto.clientHeight / 2 - a.ty) / a.s) * e;
    S.view = { s, tx: cPhoto.clientWidth / 2 - cx * s, ty: cPhoto.clientHeight / 2 - cy * s };
    draw();
    if (k < 1) S.anim = requestAnimationFrame(step);
  };
  S.anim = requestAnimationFrame(step);
}
const toImg = (sx, sy) => [(sx - S.view.tx) / S.view.s, (sy - S.view.ty) / S.view.s];
const toScr = (x, y) => [x * S.view.s + S.view.tx, y * S.view.s + S.view.ty];

let drawQueued = false;
function draw() {
  if (drawQueued) return;
  drawQueued = true;
  requestAnimationFrame(() => { drawQueued = false; drawPhoto(); drawMask(); drawLupa(); });
}

function drawPhoto() {
  // el cursor no se movió en pantalla pero la vista sí (zoom animado): actualizar el punto bajo el cursor
  if (S.mouseScreen && S.mouse && !S.pan && S.dragPt < 0) S.mouse = toImg(S.mouseScreen[0], S.mouseScreen[1]);
  const ctx = cPhoto.getContext('2d');
  const d = DPR();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.clearRect(0, 0, cPhoto.width, cPhoto.height);
  if (!S.img) return;
  ctx.setTransform(d * S.view.s, 0, 0, d * S.view.s, d * S.view.tx, d * S.view.ty);
  ctx.imageSmoothingEnabled = S.view.s < 2;
  // la imagen ocupa [−0.5, W−0.5] en coordenadas de centro de píxel
  ctx.drawImage(S.img, -0.5, -0.5);
  ctx.setTransform(d, 0, 0, d, 0, 0);
  overlays(ctx, (x, y) => toScr(x, y), 1, false);
}

function drawMask() {
  const ctx = cMask.getContext('2d');
  const d = DPR();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.fillStyle = '#181a1e'; ctx.fillRect(0, 0, cMask.width, cMask.height);
  if (!S.mask || !S.st) return;
  const f = S.st.imagen.escala_previa;
  ctx.setTransform(d * S.view.s / f, 0, 0, d * S.view.s / f, d * S.view.tx, d * S.view.ty);
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(S.mask, -0.5 * f, -0.5 * f);
  ctx.setTransform(d, 0, 0, d, 0, 0);
  overlays(ctx, (x, y) => toScr(x, y), 1, true);
}

function pathRing(ctx, ring, tf) {
  if (!ring || ring.length < 2) return;
  let p = tf(ring[0][0], ring[0][1]);
  ctx.moveTo(p[0], p[1]);
  for (let i = 1; i < ring.length; i++) { p = tf(ring[i][0], ring[i][1]); ctx.lineTo(p[0], p[1]); }
  ctx.closePath();
}
function polyline(ctx, pts, tf) {
  let p = tf(pts[0][0], pts[0][1]); ctx.moveTo(p[0], p[1]);
  for (let i = 1; i < pts.length; i++) { p = tf(pts[i][0], pts[i][1]); ctx.lineTo(p[0], p[1]); }
}
function dot(ctx, tf, x, y, r, color, fill = true) {
  const p = tf(x, y); ctx.beginPath(); ctx.arc(p[0], p[1], r, 0, Math.PI * 2);
  if (fill) { ctx.fillStyle = color; ctx.fill(); } else { ctx.strokeStyle = color; ctx.stroke(); }
}
function label(ctx, tf, x, y, text, color = C.label, dx = 8, dy = -8) {
  const p = tf(x, y);
  ctx.font = '600 12px ' + getComputedStyle(document.body).fontFamily;
  ctx.lineWidth = 3; ctx.strokeStyle = 'rgba(20,24,28,0.75)';
  ctx.strokeText(text, p[0] + dx, p[1] + dy);
  ctx.fillStyle = color; ctx.fillText(text, p[0] + dx, p[1] + dy);
}

function overlays(ctx, tf, k, onMask) {
  const st = S.st;
  if (!st) return;
  ctx.lineJoin = 'round'; ctx.lineCap = 'round';
  const cal = st.calibracion;
  // calibración
  if (cal) {
    if (cal.zona_px) {
      ctx.beginPath(); pathRing(ctx, cal.zona_px, tf);
      ctx.setLineDash([6, 5]); ctx.strokeStyle = C.cal; ctx.lineWidth = 1.2 * k; ctx.stroke(); ctx.setLineDash([]);
    }
    if (cal.cuadro_px) {
      ctx.beginPath(); pathRing(ctx, cal.cuadro_px, tf);
      ctx.strokeStyle = C.cal; ctx.lineWidth = 2 * k; ctx.stroke();
      for (const p of cal.cuadro_px) dot(ctx, tf, p[0], p[1], 3 * k, C.cal);
    }
    if (cal.puntos_px) {
      ctx.beginPath(); polyline(ctx, cal.puntos_px, tf); ctx.strokeStyle = C.cal; ctx.lineWidth = 2 * k; ctx.stroke();
    }
  }
  // cuadros candidatos (cuando la calibración automática dudó entre varios)
  if (st.candidatos_cuadro && st.candidatos_cuadro.length) {
    st.candidatos_cuadro.forEach((c, i) => {
      ctx.beginPath(); pathRing(ctx, c.eje, tf);
      ctx.setLineDash([7, 5]); ctx.strokeStyle = C.cal; ctx.lineWidth = 2 * k; ctx.stroke(); ctx.setLineDash([]);
      if (!onMask) {
        const top = c.eje.reduce((a, b) => (b[1] < a[1] ? b : a));
        label(ctx, tf, top[0], top[1], `cuadro ${String.fromCharCode(65 + i)}`, '#9cc0ff', 4, -8);
      }
    });
  }
  // piezas
  const showContact = $('showContact').checked;
  for (const p of st.piezas) {
    const hl = S.highlight === p.lazo;
    ctx.beginPath();
    for (const r of p.final_px) pathRing(ctx, r, tf);
    if (p.relleno && !onMask) { ctx.fillStyle = hl ? 'rgba(15,124,128,0.32)' : C.inkFill; ctx.fill('evenodd'); }
    ctx.strokeStyle = C.ink; ctx.lineWidth = (hl ? 2.6 : 1.7) * k; ctx.stroke();
    if (showContact) {
      ctx.beginPath();
      for (const r of p.contacto_px) pathRing(ctx, r, tf);
      ctx.setLineDash([3, 3]); ctx.strokeStyle = onMask ? '#ffd27a' : C.contactDark; ctx.lineWidth = 1 * k; ctx.stroke(); ctx.setLineDash([]);
    }
    for (const seg of p.reconstruidos_px) {
      if (seg.length < 2) continue;
      ctx.beginPath(); polyline(ctx, seg, tf); ctx.strokeStyle = C.amber; ctx.lineWidth = 4 * k; ctx.globalAlpha = 0.8; ctx.stroke(); ctx.globalAlpha = 1;
    }
    for (const r of p.insertados_px) {
      ctx.beginPath(); pathRing(ctx, r, tf); ctx.setLineDash([5, 3]); ctx.strokeStyle = C.cal; ctx.lineWidth = 2 * k; ctx.stroke(); ctx.setLineDash([]);
    }
    if (!onMask) label(ctx, tf, p.ref[0], p.ref[1], p.nombre.replace('_', ' '));
  }
  // lazos que no son pieza pero están listados (agujeros sueltos, ignorados por tamaño, cuadro)
  for (const l of st.lazos) {
    if (l.rol === 'pieza' || onMask) continue;
    if (l.rol === 'agujero' && !l.manual) continue;
    const txt = { ignorado: 'no es pieza', calibracion: 'cuadro de calibración', agujero: 'agujero' }[l.rol] || l.rol;
    label(ctx, tf, l.ref[0], l.ref[1], txt, l.rol === 'calibracion' ? '#9cc0ff' : C.muted);
  }
  // uniones
  for (const b of st.puentes) {
    ctx.beginPath(); polyline(ctx, [b.p1, b.p2], tf); ctx.strokeStyle = C.join; ctx.lineWidth = 1.5 * k; ctx.stroke();
  }
  // trazos abiertos
  for (const g of st.abiertos) {
    for (const e of g.extremos) dot(ctx, tf, e[0], e[1], 6 * k, C.bad, false);
    ctx.beginPath(); polyline(ctx, g.par, tf); ctx.setLineDash([2, 4]); ctx.strokeStyle = C.bad; ctx.lineWidth = 1.5 * k; ctx.stroke(); ctx.setLineDash([]);
  }
  // herramienta en curso
  toolOverlay(ctx, tf, k);
}

function toolOverlay(ctx, tf, k) {
  const t = S.tool;
  if (S.cand) {
    ctx.beginPath(); pathRing(ctx, S.cand, tf); ctx.strokeStyle = '#ffffff'; ctx.lineWidth = 4 * k; ctx.stroke();
    ctx.beginPath(); pathRing(ctx, S.cand, tf); ctx.strokeStyle = C.cal; ctx.lineWidth = 2 * k; ctx.stroke();
  }
  if (S.temp.length) {
    ctx.strokeStyle = t === 'unir' ? C.join : C.cal; ctx.lineWidth = 2 * k;
    if (t === 'esquinas' && S.temp.length >= 2) {
      ctx.beginPath(); polyline(ctx, S.temp, tf); if (S.temp.length === 4) ctx.closePath(); ctx.stroke();
    } else if (S.temp.length === 2) {
      ctx.beginPath(); polyline(ctx, S.temp, tf); ctx.stroke();
    }
    S.temp.forEach((p, i) => {
      dot(ctx, tf, p[0], p[1], 4.5 * k, '#ffffff'); dot(ctx, tf, p[0], p[1], 3 * k, C.cal);
      if (t === 'esquinas') label(ctx, tf, p[0], p[1], String(i + 1), '#ffffff', 7, -7);
    });
    if (S.mouse && (t === 'medir' || t === 'dos_puntos' || t === 'unir' || t === 'ranura') && S.temp.length === 1) {
      const m = S.snap && S.snap.snap ? [S.snap.x, S.snap.y] : S.mouse;
      ctx.beginPath(); polyline(ctx, [S.temp[0], m], tf); ctx.setLineDash([4, 4]); ctx.stroke(); ctx.setLineDash([]);
    }
  }
  if (S.measure) {
    const m = S.measure;
    ctx.beginPath(); polyline(ctx, [m.p1, m.p2], tf); ctx.strokeStyle = '#ffffff'; ctx.lineWidth = 3.5 * k; ctx.stroke();
    ctx.beginPath(); polyline(ctx, [m.p1, m.p2], tf); ctx.strokeStyle = C.cal; ctx.lineWidth = 1.8 * k; ctx.stroke();
    const mx = (m.p1[0] + m.p2[0]) / 2, my = (m.p1[1] + m.p2[1]) / 2;
    label(ctx, tf, mx, my, m.text, '#ffffff', 10, -10);
  }
  if ((t === 'agujero' || t === 'ranura') && S.mouse && S.st && S.st.calibracion) {
    const pxmm = S.st.calibracion.px_por_mm, d = parseFloat($('holeSize').value) || 0;
    const c = S.snap && S.snap.snap ? [S.snap.x, S.snap.y] : S.mouse;
    const p = tf(c[0], c[1]), q = tf(c[0] + d / 2 * pxmm, c[1]), r = Math.abs(q[0] - p[0]);
    ctx.beginPath(); ctx.arc(p[0], p[1], Math.max(r, 1), 0, Math.PI * 2); ctx.setLineDash([4, 3]); ctx.strokeStyle = C.cal; ctx.lineWidth = 1.5; ctx.stroke(); ctx.setLineDash([]);
  }
  if (S.snap && S.snap.snap && SNAP_KIND[t]) {
    const p = tf(S.snap.x, S.snap.y);
    ctx.strokeStyle = '#ffd400'; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.arc(p[0], p[1], 7, 0, Math.PI * 2); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(p[0] - 11, p[1]); ctx.lineTo(p[0] + 11, p[1]); ctx.moveTo(p[0], p[1] - 11); ctx.lineTo(p[0], p[1] + 11); ctx.stroke();
  }
}

// ------------------------------------------------------------------------------------- lupa
let lupaTf = null;
function lupaVisible() { return !!S.img && !!S.mouse && (S.lupa || AUTO_LUPA.has(S.tool)); }
function drawLupa() {
  const vis = lupaVisible();
  cLupa.hidden = !vis;
  if (!vis) return;
  const size = 230, d = DPR();
  if (cLupa.width !== size * d) { cLupa.width = size * d; cLupa.height = size * d; }
  // ubicación: arriba a la derecha del cursor; se da vuelta cerca de los bordes; nunca tapa el cursor
  const [mx, my] = S.mouseScreen, W = cPhoto.clientWidth, H = cPhoto.clientHeight, off = 28;
  let lx = mx + off, ly = my - size - off;
  if (lx + size > W) lx = mx - size - off;
  if (ly < 0) ly = my + off;
  if (ly + size > H) ly = Math.max(0, H - size);
  cLupa.style.left = lx + 'px'; cLupa.style.top = ly + 'px';
  const ctx = cLupa.getContext('2d');
  const z = S.lupaZoom; // px de pantalla por px de imagen
  const [cx, cy] = S.mouse;
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, cLupa.width, cLupa.height);
  ctx.setTransform(d * z, 0, 0, d * z, d * (size / 2 - cx * z), d * (size / 2 - cy * z));
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(S.img, -0.5, -0.5);
  ctx.setTransform(d, 0, 0, d, 0, 0);
  lupaTf = (x, y) => [size / 2 + (x - cx) * z, size / 2 + (y - cy) * z];
  overlays(ctx, lupaTf, 1, false);
  // retícula central
  ctx.strokeStyle = 'rgba(220,40,40,0.9)'; ctx.lineWidth = 1;
  ctx.beginPath(); ctx.moveTo(size / 2 - 14, size / 2); ctx.lineTo(size / 2 - 4, size / 2); ctx.moveTo(size / 2 + 4, size / 2); ctx.lineTo(size / 2 + 14, size / 2);
  ctx.moveTo(size / 2, size / 2 - 14); ctx.lineTo(size / 2, size / 2 - 4); ctx.moveTo(size / 2, size / 2 + 4); ctx.lineTo(size / 2, size / 2 + 14); ctx.stroke();
  ctx.font = '11px ' + getComputedStyle(document.body).fontFamily; ctx.fillStyle = 'rgba(20,24,28,0.75)';
  ctx.fillText(`${z}×`, size / 2 - 8, size - 12);
}

// ------------------------------------------------------------------------------------- snap
function requestSnap() {
  const kind = SNAP_KIND[S.tool];
  if (!kind || !S.mouse || !S.sid) { S.snap = null; return; }
  clearTimeout(S.snapTimer);
  S.snapTimer = setTimeout(async () => {
    const seq = ++S.snapSeq;
    const [x, y] = S.mouse;
    try {
      const r = await post(`/api/${S.sid}/snap`, { x, y, tipo: kind });
      if (seq === S.snapSeq) { S.snap = r; draw(); }
    } catch (e) { /* sin snap */ }
  }, 70);
}
function snapped() {
  if (S.snap && S.snap.snap && SNAP_KIND[S.tool]) {
    const r = 30 / S.view.s + 25;
    if (Math.hypot(S.snap.x - S.mouse[0], S.snap.y - S.mouse[1]) < r) return [S.snap.x, S.snap.y];
  }
  return S.mouse.slice();
}

// ------------------------------------------------------------------------------------- herramientas
function setTool(t) {
  S.tool = t; S.temp = []; S.measure = t === 'medir' ? S.measure : null; S.snap = null;
  if (t !== 'clic_cuadro') S.cand = null;
  document.querySelectorAll('[data-tool]').forEach((b) => b.classList.toggle(b.classList.contains('tool') ? 'active' : 'on', b.dataset.tool === t));
  $('statusTool').textContent = TOOL_INFO[t] || '';
  $('biasForm').hidden = t !== 'sesgo';
  hidePrompt();
  if (t === 'clic_cuadro') showPrompt('No se detectó el cuadro con certeza. Haz clic sobre un punto del perímetro del cuadro.');
  if (t === 'esquinas') showPrompt('Marca las 4 esquinas del cuadro (en cualquier orden). Se ajustan solas a la esquina más cercana.');
  draw();
}
function showPrompt(html, buttons = []) {
  const p = $('prompt'); p.innerHTML = '';
  const span = document.createElement('span'); span.innerHTML = html; p.appendChild(span);
  for (const [text, fn, primary] of buttons) {
    const b = document.createElement('button'); b.className = 'btn small' + (primary ? ' primary' : ''); b.textContent = text; b.onclick = fn; p.appendChild(b);
  }
  p.hidden = false;
}
function hidePrompt() { $('prompt').hidden = true; }

async function onClick(pt, ev) {
  const t = S.tool;
  if (!S.sid) return;
  if (t === 'navegar') { openRoleMenu(pt, ev); return; }
  const p = snapped();
  if (t === 'medir') {
    if (S.temp.length >= 1) {
      const a = S.temp[0];
      S.temp = [];
      const r = await run(() => post(`/api/${S.sid}/medir`, { p1: a, p2: p }));
      if (r) S.measure = { p1: a, p2: p, text: r.mm == null ? `${r.px.toFixed(1)} px (sin calibrar)` : `${r.mm.toFixed(2)} mm  ±${r.incertidumbre_mm.toFixed(2)}` };
    } else { S.temp = [p]; S.measure = null; }
  } else if (t === 'unir') {
    if (S.temp.length === 1) { const a = S.temp[0]; S.temp = []; await act(post(`/api/${S.sid}/unir`, { p1: a, p2: p })); } else S.temp = [p];
  } else if (t === 'dos_puntos') {
    if (S.temp.length === 1) {
      S.temp.push(p);
      showPrompt('Distancia real entre los dos puntos: <input type="number" id="dpMm" step="0.01" min="0.1"> mm', [
        ['Calibrar', async () => {
          const mm = parseFloat($('dpMm').value);
          if (!(mm > 0)) { toast('Escribe la distancia medida con calibre o regla.', true); return; }
          const [a, b] = S.temp; await act(post(`/api/${S.sid}/calibrar/dos_puntos`, { p1: a, p2: b, mm })); setTool('navegar');
        }, true], ['Cancelar', () => setTool('navegar')]]);
      setTimeout(() => $('dpMm') && $('dpMm').focus(), 30);
    } else if (S.temp.length === 0) S.temp = [p];
  } else if (t === 'clic_cuadro') {
    const r = await run(() => post(`/api/${S.sid}/calibrar/clic`, { x: p[0], y: p[1] }));
    if (!r) return;
    if (!r.ok) { toast(r.mensaje); setTool('esquinas'); return; }
    S.cand = r.cuadro;
    const xs = r.cuadro.map((q) => q[0]), ys = r.cuadro.map((q) => q[1]);
    fit([Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)]);
    showPrompt('¿Es este el cuadro de calibración?', [
      ['Sí, usarlo', async () => { await act(post(`/api/${S.sid}/calibrar/clic/confirmar`)); S.cand = null; setTool('navegar'); }, true],
      ['No, marcar esquinas', () => { S.cand = null; setTool('esquinas'); }]]);
  } else if (t === 'esquinas') {
    if (S.temp.length < 4) S.temp.push(p);
    if (S.temp.length === 4) {
      showPrompt('4 esquinas marcadas. Arrástralas para corregir si hace falta.', [
        ['Aplicar', async () => { await act(post(`/api/${S.sid}/calibrar/esquinas`, { puntos: S.temp })); setTool('navegar'); const c = S.st && S.st.calibracion; if (c) toast(`Ortogonalidad tras rectificar: ${c.detalles.ortogonalidad_max_desv_grados}° · lados ${c.detalles.relacion_lados}:1`); }, true],
        ['Deshacer', () => { S.temp.pop(); hidePrompt(); draw(); }]]);
    }
  } else if (t === 'agujero') {
    const d = parseFloat($('holeSize').value);
    if (!(d > 0)) { toast('Escribe el diámetro medido con calibre.', true); return; }
    await act(post(`/api/${S.sid}/agujero`, { tipo: 'circulo', c1: p, medida: d }));
  } else if (t === 'ranura') {
    if (S.temp.length === 1) {
      const d = parseFloat($('holeSize').value), a = S.temp[0]; S.temp = [];
      await act(post(`/api/${S.sid}/agujero`, { tipo: 'ranura', c1: a, c2: p, medida: d }));
    } else S.temp = [p];
  } else if (t === 'sesgo') {
    const dims = ($('biasDims').value || '').split(/[x×*,; ]+/).map(parseFloat).filter((v) => v > 0);
    const kind = $('biasKind').value;
    if ((kind === 'circulo' && dims.length < 1) || (kind === 'rectangulo' && dims.length < 2)) { toast('Escribe la medida real del objeto (diámetro, o ancho × alto).', true); return; }
    const st = await act(post(`/api/${S.sid}/sesgo`, { x: pt[0], y: pt[1], tipo: kind, medidas: dims }));
    if (st && st.medicion_sesgo) {
      const m = st.medicion_sesgo;
      toast(`Medido ${m.medido_mm.map((v) => v.toFixed(2)).join(' × ')} mm frente a ${m.real_mm.join(' × ')} mm → sesgo ${m.sesgo_mm >= 0 ? '+' : ''}${m.sesgo_mm.toFixed(3)} mm por lado`, false, 7000);
      setTool('navegar');
    }
  }
  draw();
}

function openRoleMenu(pt, ev) {
  const menu = $('roleMenu');
  menu.style.left = ev.clientX + 'px'; menu.style.top = ev.clientY + 'px'; menu.hidden = false;
  menu.dataset.x = pt[0]; menu.dataset.y = pt[1];
}

// ------------------------------------------------------------------------------------- eventos del visor
function bindViewer(canvas) {
  canvas.addEventListener('wheel', (e) => {
    if (!S.img) return;
    e.preventDefault();
    const r = canvas.getBoundingClientRect();
    const sx = e.clientX - r.left, sy = e.clientY - r.top;
    const [ix, iy] = toImg(sx, sy);
    const f = Math.exp(-e.deltaY * (e.deltaMode ? 0.05 : 0.0015));
    const s = Math.min(64, Math.max(0.02, S.view.s * f));
    S.view = { s, tx: sx - ix * s, ty: sy - iy * s };
    draw();
  }, { passive: false });
  canvas.addEventListener('pointerdown', (e) => {
    if (!S.img) return;
    canvas.setPointerCapture(e.pointerId);
    const r = canvas.getBoundingClientRect();
    const sx = e.clientX - r.left, sy = e.clientY - r.top;
    $('roleMenu').hidden = true;
    // ¿arrastrar una esquina ya marcada?
    if (S.tool === 'esquinas' && e.button === 0) {
      const i = S.temp.findIndex((p) => { const q = toScr(p[0], p[1]); return Math.hypot(q[0] - sx, q[1] - sy) < 10; });
      if (i >= 0) { S.dragPt = i; return; }
    }
    S.pan = { sx, sy, tx: S.view.tx, ty: S.view.ty, moved: false, button: e.button };
  });
  canvas.addEventListener('pointermove', (e) => {
    const r = canvas.getBoundingClientRect();
    const sx = e.clientX - r.left, sy = e.clientY - r.top;
    S.mouseScreen = [sx, sy];
    S.mouse = toImg(sx, sy);
    if (S.dragPt >= 0) { S.temp[S.dragPt] = S.mouse.slice(); draw(); return; }
    if (S.pan) {
      const dx = sx - S.pan.sx, dy = sy - S.pan.sy;
      if (Math.hypot(dx, dy) > 4) S.pan.moved = true;
      if (S.pan.moved) { S.view.tx = S.pan.tx + dx; S.view.ty = S.pan.ty + dy; }
    }
    updatePos();
    requestSnap();
    draw();
  });
  canvas.addEventListener('pointerup', async (e) => {
    if (S.dragPt >= 0) {
      const i = S.dragPt; S.dragPt = -1;
      // al soltar, ajustar a la esquina más cercana
      try { const sn = await post(`/api/${S.sid}/snap`, { x: S.temp[i][0], y: S.temp[i][1], tipo: 'esquina' }); if (sn.snap) S.temp[i] = [sn.x, sn.y]; } catch (er) { /* sin snap */ }
      draw(); return;
    }
    const p = S.pan; S.pan = null;
    if (p && !p.moved && p.button === 0) await onClick(S.mouse.slice(), e);
  });
  canvas.addEventListener('pointerleave', () => { S.mouse = null; draw(); });
  canvas.addEventListener('contextmenu', (e) => e.preventDefault());
}
function updatePos() {
  if (!S.mouse) return;
  const [x, y] = S.mouse;
  const c = S.st && S.st.calibracion;
  $('statusPos').textContent = `x ${x.toFixed(1)}  y ${y.toFixed(1)} px` + (c ? `  ·  ${(c.mm_por_px).toFixed(4)} mm/px` : '');
}

// ------------------------------------------------------------------------------------- panel
const fmt = (v, n = 2) => (v == null || isNaN(v) ? '—' : Number(v).toFixed(n));
const LEVEL_NOTE = {
  marcadores: 'homografía de toda la hoja', escaneo: 'resolución del escáner', hoja: 'bordes de la hoja',
  auto: 'cuadro detectado', clic: 'cuadro elegido con clic', esquinas: 'cuadro por 4 esquinas', dos_puntos: 'distancia entre 2 puntos',
};

function renderPanel() {
  const st = S.st;
  const has = !!st;
  const cal = has && st.calibracion;
  // chip superior
  const chip = $('calChip');
  chip.hidden = !has;
  if (has) {
    if (!cal) { chip.className = 'calchip none'; chip.textContent = 'Sin calibrar'; }
    else {
      chip.className = 'calchip' + (cal.pendiente_confirmar || cal.confianza < 0.6 ? ' warn' : '');
      chip.textContent = `${cal.etiqueta} · ±${fmt(cal.incertidumbre_100mm, 2)} mm en 100 mm`;
    }
  }
  // tarjeta de calibración
  const box = $('calInfo');
  if (!has) { box.className = 'calinfo empty'; box.textContent = 'Abre una imagen para empezar.'; }
  else if (!cal) {
    box.className = 'calinfo';
    const cands = st.candidatos_cuadro || [];
    if (cands.length >= 2) {
      const sides = cands.slice(0, 2).map((c) => c.lado_px).sort((a, b) => b - a);
      const diff = (100 * (sides[0] / sides[1] - 1)).toFixed(1);
      box.innerHTML = `<div class="lvl">Elige el cuadro de referencia</div>
        <p class="hint">Hay ${cands.length} cuadros en la foto (marcados en azul). Sus lados difieren ${diff} %, así que no pueden medir ambos ${fmt(st.parametros.ref_size_mm, 1)} mm.
        Haz clic sobre el trazo del que mide ${fmt(st.parametros.ref_size_mm, 1)} mm.</p>
        <div class="pending"><button class="btn small primary" id="btnPickSquare">Elegir cuadro</button></div>`;
      $('btnPickSquare').onclick = () => setTool('clic_cuadro');
    } else {
      box.innerHTML = `<div class="lvl">Sin calibrar</div><p class="hint">No se encontró ninguna referencia automática. Usa <b>Clic en cuadro</b>, <b>4 esquinas</b> o <b>2 puntos</b>, o indica los dpi si es un escaneo.</p>`;
    }
  } else {
    const d = cal.detalles || {};
    let extra = '';
    if (d.marcadores) extra += `<span>Marcadores</span><span>${d.marcadores} de ${d.marcadores_esperados} · residuo ${fmt(d.residuo_rms_mm, 3)} mm</span>`;
    if (d.distorsion_modelo && d.distorsion_modelo !== 'ninguna') extra += `<span>Lente</span><span>distorsión ${d.distorsion_modelo} corregida</span>`;
    if (d.modelo) extra += `<span>Perspectiva</span><span>${d.modelo === 'proyectivo' ? 'corregida' : 'no significativa (afín)'}</span>`;
    if (d.ortogonalidad_max_desv_grados != null) extra += `<span>Ortogonalidad</span><span>${fmt(d.ortogonalidad_max_desv_grados, 2)}° · lados ${fmt(d.relacion_lados, 3)}:1</span>`;
    if (d.verificacion_cuadro_mm) extra += `<span>Cuadro medido</span><span>${fmt(d.verificacion_cuadro_mm, 2)} mm (nominal ${fmt(d.verificacion_cuadro_nominal_mm, 1)})</span>`;
    if (d.dpi) extra += `<span>Resolución</span><span>${fmt(d.dpi, 0)} dpi</span>`;
    if (d.hoja) extra += `<span>Hoja</span><span>${d.hoja}</span>`;
    box.className = 'calinfo';
    box.innerHTML = `<div class="lvl">${cal.etiqueta}</div><div class="muted" style="font-size:12.5px">${LEVEL_NOTE[cal.nivel] || ''}</div>
      <div class="bar-conf" title="Confianza ${fmt(cal.confianza * 100, 0)} %"><i style="width:${Math.round(cal.confianza * 100)}%"></i></div>
      <div class="nums"><span>Escala</span><span>${fmt(cal.mm_por_px, 5)} mm/px</span>
      <span>Incertidumbre</span><span>±${fmt(cal.incertidumbre_100mm, 3)} mm en 100 mm (95 %)</span>${extra}</div>
      ${cal.avisos && cal.avisos.length ? `<ul class="warn">${cal.avisos.map((a) => `<li>${a}</li>`).join('')}</ul>` : ''}
      ${cal.pendiente_confirmar ? `<div class="pending"><span>Pendiente de confirmar.</span><button class="btn small primary" id="btnConfirmCal">Confirmar</button></div>` : ''}
      ${(st.candidatos_cuadro || []).length >= 2 ? `<p class="hint">También hay ${st.candidatos_cuadro.length} cuadros dibujados (en azul). Si uno es tu referencia, elígelo: <button class="btn small" id="btnPickSquare2">Elegir cuadro</button></p>` : ''}`;
    const bp = $('btnPickSquare2');
    if (bp) bp.onclick = () => setTool('clic_cuadro');
    const bc = $('btnConfirmCal');
    if (bc) bc.onclick = () => {
      if (cal.nivel === 'escaneo') act(post(`/api/${S.sid}/calibrar/dpi`, { dpi: d.dpi }));
      else if (cal.nivel === 'hoja') act(post(`/api/${S.sid}/calibrar/hoja`, { tamano: d.hoja_clave }));
    };
    if (d.dpi) $('dpiIn').placeholder = fmt(d.dpi, 0);
  }
  $('calLog').innerHTML = has ? (st.intentos || []).map((i) => `<li class="${i.ok ? 'ok' : 'no'}"><b>${i.nivel}</b>: ${i.motivo}</li>`).join('') : '';
  // grosor
  if (has) {
    const g = st.grosor;
    $('strokeInfo').textContent = `Grosor del trazo: ${fmt(g.mediana_px, 1)} px` + (g.mediana_mm != null ? ` = ${fmt(g.mediana_mm, 2)} mm (±${fmt(g.dispersion_mm / 2, 2)})` : '') + (st.res === 'full' ? '' : '');
  }
  // parámetros (reflejar lo que tiene el servidor sin pisar lo que el usuario está moviendo)
  if (has && !S.pending) syncParams(st.parametros);
  modeUi();
  // sesgo
  if (has) {
    const b = st.sesgo;
    $('biasInfo').textContent = b.mediciones ? `Sesgo medido: ${b.mm >= 0 ? '+' : ''}${fmt(b.mm, 3)} mm por lado (${b.mediciones} medición${b.mediciones > 1 ? 'es' : ''}). Se aplica antes de la holgura.` : 'Sin perfil. Calca una moneda o un bloque de medida conocida y mídelo aquí.';
    $('biasOn').checked = !!b.activo;
  }
  renderPieces();
  // exportar
  const ok = has && !!cal && st.piezas.length > 0;
  for (const id of ['btnSvg', 'btnDxf', 'btnReport']) $(id).disabled = !ok;
  // snap geométrico
  if (has) {
    const rep = st.piezas.flatMap((p) => p.snap || []);
    const cand = rep.filter((e) => e.candidato);
    if (st.res !== 'full') $('snapReport').textContent = '';
    else if (!rep.length) $('snapReport').textContent = '';
    else {
      const byType = {};
      for (const e of cand) { byType[e.tipo] = byType[e.tipo] || []; byType[e.tipo].push(e.desviacion_mm); }
      const parts = Object.entries(byType).map(([k, v]) => `${v.length} ${k}${v.length > 1 ? (k.endsWith('o') ? 's' : 's') : ''} (desv. máx ${fmt(Math.max(...v), 3)} mm)`);
      $('snapReport').textContent = parts.length ? (st.parametros.snap_enabled ? 'Aplicado: ' : 'Se pueden ajustar: ') + parts.join(', ') : 'Ningún tramo cumple la tolerancia.';
    }
  }
  if (has) $('statusTime').textContent = `cálculo ${st.tiempos_ms.total ?? 0} ms`;
}

function syncParams(p) {
  const set = (id, v, dec) => { const el = $(id); if (el && document.activeElement !== el) { if (el.type === 'checkbox') el.checked = !!v; else el.value = dec != null ? Number(v).toFixed(dec) : v; } };
  set('sens', p.sensitivity); $('sensOut').textContent = fmt(p.sensitivity, 2);
  set('gap', p.gap_factor); $('gapOut').textContent = fmt(p.gap_factor, 1);
  set('minPiece', p.min_piece_mm); set('ignColor', p.ignore_color);
  set('smooth', p.smoothing_mm); $('smOut').textContent = fmt(p.smoothing_mm, 2);
  set('mode', p.mode); set('literalEdge', p.literal_edge); set('wall', p.wall_mm);
  set('clr', p.holgura_mm); $('clrOut').textContent = (p.holgura_mm >= 0 ? '+' : '') + fmt(p.holgura_mm, 2);
  set('join', p.join); set('output', p.output); set('snapGeo', p.snap_enabled); set('snapTol', p.snap_tol_mm);
  set('refSize', p.ref_size_mm); set('sqConv', p.square_convention); set('straighten', p.straighten);
}

const CLR_HELP = {
  replica: 'Positiva: la réplica sale más chica por fuera y con agujeros más grandes (entra con juego en su alojamiento). Negativa: ajuste a presión. Típico en FDM 0.4 mm: +0.10 a +0.20 para deslizar, 0 a −0.05 para presión.',
  pared_interior: 'Positiva: achica el contorno exterior; la pared conserva su espesor.',
  pared_exterior: 'Positiva: agranda la cavidad para que la pieza real entre con juego; la pared conserva su espesor. +0.15 es un buen inicio en FDM 0.4 mm.',
  literal: 'El trazo literal no admite holgura.',
};
function modeUi() {
  const m = $('mode').value;
  $('wallBox').hidden = !(m === 'pared_interior' || m === 'pared_exterior');
  $('literalBox').hidden = m !== 'literal';
  $('clearBox').style.opacity = m === 'literal' ? 0.45 : 1;
  $('clr').disabled = m === 'literal';
  $('clrHelp').textContent = CLR_HELP[m];
}

function renderPieces() {
  const st = S.st, box = $('pieceList');
  if (!st) return;
  const pieceByLoop = new Map(st.piezas.map((p) => [p.lazo, p]));
  if (!S.exportSel) S.exportSel = new Set(st.piezas.map((p) => p.nombre));
  const rows = [];
  for (const l of st.lazos) {
    if (l.rol === 'agujero' && !l.manual) continue;
    if (l.rol === 'marcador' || l.rol === 'fuera') continue;
    const p = pieceByLoop.get(l.id);
    const name = p ? p.nombre.replace('_', ' ') : (l.rol === 'calibracion' ? 'Cuadro de calibración' : 'Lazo');
    const ender = p && p.enderezado && p.enderezado.giro_deg !== 0 && p.caja_enderezada_mm;
    const caja = ender ? p.caja_enderezada_mm : p && p.caja_mm;
    const giro = ender ? ` · al exportar gira ${fmt(Math.abs(p.enderezado.giro_deg), 1)}° ${p.enderezado.giro_deg > 0 ? '↻' : '↺'}` : '';
    const meta = p && !p.caja_mm ? (p.avisos[0] || 'Contorno no válido.') : p ? `${fmt(caja[0], 1)} × ${fmt(caja[1], 1)} mm${giro} · ${p.agujeros} agujero${p.agujeros === 1 ? '' : 's'} · cerrada` + (p.reconstruidos_px.length ? ` · ${p.reconstruidos_px.length} tramo${p.reconstruidos_px.length > 1 ? 's' : ''} reconstruido${p.reconstruidos_px.length > 1 ? 's' : ''}` : '')
      : (l.motivo || '');
    const checked = p && S.exportSel.has(p.nombre) ? 'checked' : '';
    rows.push(`<div class="item${S.highlight === l.id ? ' sel' : ''}" data-loop="${l.id}" data-x="${l.ref[0]}" data-y="${l.ref[1]}">
      <input type="checkbox" class="exp" ${p ? '' : 'disabled'} ${checked} title="Incluir al exportar" data-name="${p ? p.nombre : ''}">
      <div><div>${name}</div><div class="meta" title="${p && p.enderezado ? p.enderezado.texto : ''}">${meta}</div></div>
      ${l.rol === 'calibracion' ? '<span class="meta">referencia</span>' : `<select class="role" title="Clasificación">
        <option value="pieza" ${l.rol === 'pieza' ? 'selected' : ''}>pieza</option>
        <option value="agujero" ${l.rol === 'agujero' ? 'selected' : ''}>agujero</option>
        <option value="ignorado" ${l.rol === 'ignorado' ? 'selected' : ''}>no es pieza</option>
        <option value="auto">automático</option></select>`}</div>`);
  }
  box.innerHTML = rows.length ? rows.join('') : '<p class="muted">No hay lazos cerrados. Sube la sensibilidad o une los extremos marcados en rojo.</p>';
  box.querySelectorAll('.item').forEach((it) => {
    it.addEventListener('click', (e) => {
      if (e.target.closest('select, input')) return;
      const id = +it.dataset.loop; S.highlight = S.highlight === id ? null : id;
      const p = pieceByLoop.get(id);
      if (p && S.highlight) {
        const xs = p.final_px.flat().map((q) => q[0]), ys = p.final_px.flat().map((q) => q[1]);
        if (xs.length) fit([Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)]);
      }
      renderPieces(); draw();
    });
    const sel = it.querySelector('select.role');
    if (sel) sel.addEventListener('change', () => act(post(`/api/${S.sid}/rol`, { x: +it.dataset.x, y: +it.dataset.y, rol: sel.value })));
    const cb = it.querySelector('input.exp');
    cb.addEventListener('change', () => { if (cb.checked) S.exportSel.add(cb.dataset.name); else S.exportSel.delete(cb.dataset.name); });
  });
  // abiertos
  $('openList').innerHTML = st.abiertos.map((g, i) => `<div class="item open"><span></span><div><div class="state-open">Contorno abierto, falta unir</div>
    <div class="meta">extremos a ${fmt(g.distancia_px / (st.calibracion ? st.calibracion.px_por_mm : 1), 1)} ${st.calibracion ? 'mm' : 'px'}</div></div>
    <div class="row"><button class="btn small" data-open="${i}" data-act="ver">Ver</button><button class="btn small primary" data-open="${i}" data-act="unir">Unir</button></div></div>`).join('');
  $('openList').querySelectorAll('button').forEach((b) => b.addEventListener('click', () => {
    const g = st.abiertos[+b.dataset.open];
    if (b.dataset.act === 'ver') {
      const xs = g.extremos.map((q) => q[0]), ys = g.extremos.map((q) => q[1]);
      fit([Math.min(...xs) - 40, Math.min(...ys) - 40, Math.max(...xs) + 40, Math.max(...ys) + 40]);
    } else act(post(`/api/${S.sid}/unir`, { p1: g.par[0], p2: g.par[1] }));
  }));
  // agujeros insertados
  $('holeList').innerHTML = st.agujeros.map((h) => `<div class="item"><div>${h.tipo === 'circulo' ? 'Círculo Ø' : 'Ranura de ancho '}${fmt(h.medida, 2)} mm <span class="meta">insertado</span></div>
    <button class="btn small ghost" data-hole="${h.id}">Quitar</button></div>`).join('');
  $('holeList').querySelectorAll('button').forEach((b) => b.addEventListener('click', () => act(del(`/api/${S.sid}/agujero/${b.dataset.hole}`))));
}

// ------------------------------------------------------------------------------------- exportar
async function download(kind) {
  if (!S.sid) return;
  const names = S.st.piezas.map((p) => p.nombre).filter((n) => S.exportSel.has(n));
  if (!names.length) { toast('Marca al menos una pieza para exportar.', true); return; }
  const q = new URLSearchParams({ piezas: names.length === S.st.piezas.length ? 'todas' : names.join(','), estilo: $('dxfStyle').value });
  const path = { svg: 'exportar.svg', dxf: 'exportar.dxf', zip: 'informe.zip' }[kind];
  await run(async () => {
    const r = await api(`/api/${S.sid}/${path}?${q}`);
    const blob = await r.blob();
    const cd = r.headers.get('content-disposition') || '';
    const m = cd.match(/filename="([^"]+)"/);
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = m ? m[1] : path;
    document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    toast(kind === 'zip' ? 'Informe descargado.' : `${kind.toUpperCase()} descargado (${names.length} pieza${names.length > 1 ? 's' : ''}).`);
  });
}

// ------------------------------------------------------------------------------------- enlaces de la interfaz
function bindUi() {
  $('fileInput').addEventListener('change', (e) => openFile(e.target.files[0]));
  $('btnOpen').addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') $('fileInput').click(); });
  const stage = $('vPhoto');
  ['dragenter', 'dragover'].forEach((ev) => stage.addEventListener(ev, (e) => { e.preventDefault(); $('drop').classList.add('over'); $('drop').classList.remove('hide'); }));
  ['dragleave', 'drop'].forEach((ev) => stage.addEventListener(ev, (e) => { e.preventDefault(); $('drop').classList.remove('over'); if (S.img) $('drop').classList.add('hide'); }));
  stage.addEventListener('drop', (e) => { const f = e.dataTransfer.files[0]; if (f) openFile(f); });

  document.querySelectorAll('[data-tool]').forEach((b) => b.addEventListener('click', () => setTool(S.tool === b.dataset.tool && !b.classList.contains('tool') ? 'navegar' : b.dataset.tool)));
  $('btnLupa').addEventListener('click', () => { S.lupa = !S.lupa; $('btnLupa').classList.toggle('active', S.lupa); draw(); });
  $('btnFit').addEventListener('click', () => fit());
  $('viewMode').addEventListener('change', () => { $('viewers').className = 'viewers' + ($('viewMode').value === 'both' ? '' : ' ' + $('viewMode').value); resize(); });
  $('showContact').addEventListener('change', draw);
  $('btnGuide').addEventListener('click', () => $('guide').showModal());

  const slider = (id, out, key, dec, sign) => {
    $(id).addEventListener('input', () => {
      const v = parseFloat($(id).value);
      $(out).textContent = (sign && v >= 0 ? '+' : '') + v.toFixed(dec);
      setParam({ [key]: v });
    });
  };
  slider('sens', 'sensOut', 'sensitivity', 2);
  slider('gap', 'gapOut', 'gap_factor', 1);
  slider('smooth', 'smOut', 'smoothing_mm', 2);
  slider('clr', 'clrOut', 'holgura_mm', 2, true);
  const field = (id, key, conv = parseFloat) => $(id).addEventListener('change', () => setParam({ [key]: $(id).type === 'checkbox' ? $(id).checked : conv($(id).value) }));
  field('minPiece', 'min_piece_mm'); field('ignColor', 'ignore_color'); field('wall', 'wall_mm'); field('join', 'join', String);
  field('output', 'output', String); field('snapGeo', 'snap_enabled'); field('snapTol', 'snap_tol_mm'); field('literalEdge', 'literal_edge', String);
  field('refSize', 'ref_size_mm'); field('sqConv', 'square_convention', String); field('biasOn', 'bias_enabled'); field('straighten', 'straighten', String);
  $('mode').addEventListener('change', () => {
    const m = $('mode').value; const body = { mode: m };
    // valores por defecto de holgura según el modo (0.00 en réplica, +0.15 en pared exterior)
    if (m === 'pared_exterior' && Math.abs(parseFloat($('clr').value)) < 1e-9) body.holgura_mm = 0.15;
    if (m === 'replica' && Math.abs(parseFloat($('clr').value) - 0.15) < 1e-9) body.holgura_mm = 0;
    modeUi(); setParam(body);
  });
  $('btnAutoCal').addEventListener('click', () => act(post(`/api/${S.sid}/calibrar/auto`)));
  $('btnDpi').addEventListener('click', () => {
    const v = parseFloat($('dpiIn').value || $('dpiIn').placeholder);
    if (!(v > 0)) { toast('Escribe la resolución del escaneo en dpi.', true); return; }
    act(post(`/api/${S.sid}/calibrar/dpi`, { dpi: v }));
  });
  $('paperSize').addEventListener('change', () => document.querySelectorAll('label.custom').forEach((l) => (l.hidden = $('paperSize').value !== 'personalizado')));
  $('btnPaper').addEventListener('click', () => act(post(`/api/${S.sid}/calibrar/hoja`, { tamano: $('paperSize').value, ancho: parseFloat($('paperW').value) || 0, alto: parseFloat($('paperH').value) || 0 })));
  $('btnBiasReset').addEventListener('click', () => act(del(`/api/${S.sid}/sesgo`)));
  $('btnClearJoins').addEventListener('click', () => act(del(`/api/${S.sid}/uniones`)));
  $('btnSvg').addEventListener('click', () => download('svg'));
  $('btnDxf').addEventListener('click', () => download('dxf'));
  $('btnReport').addEventListener('click', () => download('zip'));
  $('roleMenu').querySelectorAll('button').forEach((b) => b.addEventListener('click', () => {
    const m = $('roleMenu'); m.hidden = true;
    act(post(`/api/${S.sid}/rol`, { x: +m.dataset.x, y: +m.dataset.y, rol: b.dataset.rol })).then((st) => {
      // "Pieza" sobre un contorno abierto: el servidor intenta cerrarlo y cuenta qué hizo
      if (st && st.mensaje_rol) toast(st.mensaje_rol.ok ? `Pieza marcada: ${st.mensaje_rol.motivo}. Las uniones se ven en ámbar; "Quitar uniones manuales" las deshace.` : `No se pudo marcar la pieza: ${st.mensaje_rol.motivo}.`, !st.mensaje_rol.ok, 7000);
    });
  }));
  document.addEventListener('pointerdown', (e) => { if (!e.target.closest('#roleMenu') && e.target !== cPhoto) $('roleMenu').hidden = true; });

  window.addEventListener('keydown', (e) => {
    if (e.target.closest('input, select, textarea')) return;
    if (e.key === 'Escape') { $('roleMenu').hidden = true; setTool('navegar'); }
    else if (e.key === 'l' || e.key === 'L') $('btnLupa').click();
    else if (e.key === 'f' || e.key === 'F') fit();
    else if (e.key === 'm' || e.key === 'M') setTool('medir');
    else if (e.key === 'u' || e.key === 'U') setTool('unir');
    else if ((e.key === 'z' && (e.ctrlKey || e.metaKey)) || e.key === 'Backspace') { if (S.temp.length) { S.temp.pop(); hidePrompt(); draw(); e.preventDefault(); } }
    else if (e.key === '+' || e.key === '=') { if (S.lupa || AUTO_LUPA.has(S.tool)) { S.lupaZoom = Math.min(10, S.lupaZoom + 1); draw(); } }
    else if (e.key === '-') { if (S.lupa || AUTO_LUPA.has(S.tool)) { S.lupaZoom = Math.max(6, S.lupaZoom - 1); draw(); } }
  });
  bindViewer(cPhoto); bindViewer(cMask);
  new ResizeObserver(resize).observe($('viewers'));
  setTool('navegar');
}

bindUi();
resize();
