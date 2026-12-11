'use strict';
/* CalcoCad — local interface. No dependencies and no build step.
   Coordinates: everything is in pixels of the FULL image (pixel centres on integers). The view maps
   image → screen with  screen = image·s + t. The magnifier draws the full image (not the preview). */

const $ = (id) => document.getElementById(id);
const DPR = () => window.devicePixelRatio || 1;

// ------------------------------------------------------------------------------------- i18n
// Every visible text goes through t(key, params). Catalogs come from /api/i18n/{lang} (already merged
// over English). Keys are always written as literal strings so the tests can check them statically.
const I18N = { lang: 'en', msg: {}, loaded: false };
function t(key, params = {}) {
  if (!I18N.loaded) return '';
  let s = I18N.msg[key];
  if (s == null && params.n != null) {
    let cat = 'other';
    try { cat = new Intl.PluralRules(I18N.lang).select(Number(params.n)); } catch (e) { /* unknown locale */ }
    s = I18N.msg[`${key}.${cat}`] ?? I18N.msg[`${key}.other`];
  }
  if (s == null) { console.error('missing translation key:', key); return key; }
  return s.replace(/\{(\w+)\}/g, (m, k) => (k in params ? String(params[k]) : m));
}
function storedLang() { try { return localStorage.getItem('calco.lang'); } catch (e) { return null; } }
function storeLang(code) { try { localStorage.setItem('calco.lang', code); } catch (e) { /* storage disabled */ } }
function pickLang(codes) {
  const wanted = [storedLang(), ...(navigator.languages || []), navigator.language].filter(Boolean);
  for (const w of wanted) {
    const tag = String(w).toLowerCase();
    if (codes.includes(tag)) return tag;
    if (codes.includes(tag.split('-')[0])) return tag.split('-')[0];
  }
  return 'en';
}
function applyStatic() {
  document.documentElement.lang = I18N.lang;
  document.querySelectorAll('[data-i18n]').forEach((el) => { el.textContent = t(el.dataset.i18n); });
  document.querySelectorAll('[data-i18n-html]').forEach((el) => { el.innerHTML = t(el.dataset.i18nHtml); });
  for (const attr of ['title', 'placeholder', 'aria-label']) {
    document.querySelectorAll(`[data-i18n-${attr}]`).forEach((el) => el.setAttribute(attr, t(el.getAttribute(`data-i18n-${attr}`))));
  }
  document.querySelectorAll('a.tpl').forEach((a) => { a.href = `/api/plantilla.pdf?tamano=${a.dataset.size}&lang=${I18N.lang}`; });
}
async function setLang(code) {
  const r = await api(`/api/i18n/${encodeURIComponent(code)}`);
  I18N.lang = r.lang; I18N.msg = r.messages; I18N.loaded = true;
  storeLang(r.lang);
  $('langSel').value = r.lang;
  applyStatic();
  $('statusTool').textContent = toolInfo(S.tool);
  if (S.promptSpec) showPrompt(...S.promptSpec);
  if (S.st) {
    renderPanel(); draw();
    // texts built by the server (reasons, warnings) come back in the new language; nothing is recomputed
    try { setState(await api(`/api/${S.sid}/estado?res=${S.st.res}`), { keepMask: true }); } catch (e) { /* session expired */ }
  }
}
async function initI18n() {
  try {
    const r = await api('/api/i18n');
    const sel = $('langSel');
    sel.innerHTML = '';
    for (const l of r.languages) {
      const o = document.createElement('option'); o.value = l.code; o.textContent = l.native_name; sel.appendChild(o);
    }
    await setLang(pickLang(r.languages.map((l) => l.code)));
  } catch (e) { console.error(e); }
}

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
  pan: null, space: false, anim: null, promptSpec: null,
};

const TOOL_INFO = {
  navegar: 'ui.tool_info.navigate', medir: 'ui.tool_info.measure', unir: 'ui.tool_info.join',
  clic_cuadro: 'ui.tool_info.click_square', esquinas: 'ui.tool_info.corners', dos_puntos: 'ui.tool_info.two_points',
  agujero: 'ui.tool_info.hole', ranura: 'ui.tool_info.slot', sesgo: 'ui.tool_info.bias',
};
const toolInfo = (tool) => (TOOL_INFO[tool] ? t(TOOL_INFO[tool]) : '');
const SNAP_KIND = { esquinas: 'esquina', clic_cuadro: 'trazo', unir: 'trazo', agujero: 'marca', ranura: 'marca' };
const AUTO_LUPA = new Set(['esquinas', 'clic_cuadro']);

// ------------------------------------------------------------------------------------- API
async function api(path, opts = {}) {
  const headers = Object.assign({ 'Accept-Language': I18N.lang }, opts.headers || {});
  const r = await fetch(path, { ...opts, headers });
  const ct = r.headers.get('content-type') || '';
  if (!r.ok) {
    let msg = t('ui.error.http', { status: r.status });
    if (ct.includes('json')) { try { msg = (await r.json()).detail || msg; } catch (e) { /* not JSON */ } }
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

// ------------------------------------------------------------------------------------- opening
async function openFile(file) {
  if (!file) return;
  const fd = new FormData(); fd.append('archivo', file);
  $('fileName').textContent = t('ui.file.opening', { name: file.name });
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

// ------------------------------------------------------------------------------------- state
function setState(st, opts = {}) {
  S.st = st;
  $('resBadge').textContent = st.res === 'full' ? t('ui.res.full') : t('ui.res.preview');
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

// Parameters: coalesced sending (never more than one request in flight) + a full-resolution pass on release.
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

// ------------------------------------------------------------------------------------- view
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
    // logarithmic interpolation of the scale so the zoom feels even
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
  // the cursor did not move on screen but the view did (animated zoom): update the point under the cursor
  if (S.mouseScreen && S.mouse && !S.pan && S.dragPt < 0) S.mouse = toImg(S.mouseScreen[0], S.mouseScreen[1]);
  const ctx = cPhoto.getContext('2d');
  const d = DPR();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.clearRect(0, 0, cPhoto.width, cPhoto.height);
  if (!S.img) return;
  ctx.setTransform(d * S.view.s, 0, 0, d * S.view.s, d * S.view.tx, d * S.view.ty);
  ctx.imageSmoothingEnabled = S.view.s < 2;
  // the image spans [−0.5, W−0.5] in pixel-centre coordinates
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
  // calibration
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
  // candidate squares (when the automatic calibration hesitated between several)
  if (st.candidatos_cuadro && st.candidatos_cuadro.length) {
    st.candidatos_cuadro.forEach((c, i) => {
      ctx.beginPath(); pathRing(ctx, c.eje, tf);
      ctx.setLineDash([7, 5]); ctx.strokeStyle = C.cal; ctx.lineWidth = 2 * k; ctx.stroke(); ctx.setLineDash([]);
      if (!onMask) {
        const top = c.eje.reduce((a, b) => (b[1] < a[1] ? b : a));
        label(ctx, tf, top[0], top[1], t('ui.canvas.square', { letter: String.fromCharCode(65 + i) }), '#9cc0ff', 4, -8);
      }
    });
  }
  // parts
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
    if (!onMask) label(ctx, tf, p.ref[0], p.ref[1], pieceName(p.nombre));
  }
  // listed loops that are not parts (loose holes, ignored by size, the square)
  for (const l of st.lazos) {
    if (l.rol === 'pieza' || onMask) continue;
    if (l.rol === 'agujero' && !l.manual) continue;
    const txt = ROLE_LABEL[l.rol] ? t(ROLE_LABEL[l.rol]) : l.rol;
    label(ctx, tf, l.ref[0], l.ref[1], txt, l.rol === 'calibracion' ? '#9cc0ff' : C.muted);
  }
  // joins
  for (const b of st.puentes) {
    ctx.beginPath(); polyline(ctx, [b.p1, b.p2], tf); ctx.strokeStyle = C.join; ctx.lineWidth = 1.5 * k; ctx.stroke();
  }
  // open strokes
  for (const g of st.abiertos) {
    for (const e of g.extremos) dot(ctx, tf, e[0], e[1], 6 * k, C.bad, false);
    ctx.beginPath(); polyline(ctx, g.par, tf); ctx.setLineDash([2, 4]); ctx.strokeStyle = C.bad; ctx.lineWidth = 1.5 * k; ctx.stroke(); ctx.setLineDash([]);
  }
  // tool in progress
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
    label(ctx, tf, mx, my, measureText(m.r), '#ffffff', 10, -10);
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

// ------------------------------------------------------------------------------------- magnifier
let lupaTf = null;
function lupaVisible() { return !!S.img && !!S.mouse && (S.lupa || AUTO_LUPA.has(S.tool)); }
function drawLupa() {
  const vis = lupaVisible();
  cLupa.hidden = !vis;
  if (!vis) return;
  const size = 230, d = DPR();
  if (cLupa.width !== size * d) { cLupa.width = size * d; cLupa.height = size * d; }
  // placement: above right of the cursor; flips near the edges; never covers the cursor
  const [mx, my] = S.mouseScreen, W = cPhoto.clientWidth, H = cPhoto.clientHeight, off = 28;
  let lx = mx + off, ly = my - size - off;
  if (lx + size > W) lx = mx - size - off;
  if (ly < 0) ly = my + off;
  if (ly + size > H) ly = Math.max(0, H - size);
  cLupa.style.left = lx + 'px'; cLupa.style.top = ly + 'px';
  const ctx = cLupa.getContext('2d');
  const z = S.lupaZoom; // screen px per image px
  const [cx, cy] = S.mouse;
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, cLupa.width, cLupa.height);
  ctx.setTransform(d * z, 0, 0, d * z, d * (size / 2 - cx * z), d * (size / 2 - cy * z));
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(S.img, -0.5, -0.5);
  ctx.setTransform(d, 0, 0, d, 0, 0);
  lupaTf = (x, y) => [size / 2 + (x - cx) * z, size / 2 + (y - cy) * z];
  overlays(ctx, lupaTf, 1, false);
  // centre crosshair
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
    } catch (e) { /* no snap */ }
  }, 70);
}
function snapped() {
  if (S.snap && S.snap.snap && SNAP_KIND[S.tool]) {
    const r = 30 / S.view.s + 25;
    if (Math.hypot(S.snap.x - S.mouse[0], S.snap.y - S.mouse[1]) < r) return [S.snap.x, S.snap.y];
  }
  return S.mouse.slice();
}

// ------------------------------------------------------------------------------------- tools
function setTool(t) {
  S.tool = t; S.temp = []; S.measure = t === 'medir' ? S.measure : null; S.snap = null;
  if (t !== 'clic_cuadro') S.cand = null;
  document.querySelectorAll('[data-tool]').forEach((b) => b.classList.toggle(b.classList.contains('tool') ? 'active' : 'on', b.dataset.tool === t));
  $('statusTool').textContent = toolInfo(t);
  $('biasForm').hidden = t !== 'sesgo';
  hidePrompt();
  if (t === 'clic_cuadro') showPrompt('ui.prompt.click_square');
  if (t === 'esquinas') showPrompt('ui.prompt.corners');
  draw();
}
// key + params instead of text, so a language change can redraw an open prompt
function showPrompt(key, params = {}, buttons = []) {
  S.promptSpec = [key, params, buttons];
  const p = $('prompt');
  const prev = p.querySelector('input');
  const kept = prev ? prev.value : null;
  p.innerHTML = '';
  const span = document.createElement('span'); span.innerHTML = t(key, params); p.appendChild(span);
  const input = span.querySelector('input');
  if (input && kept != null) input.value = kept;
  for (const [textKey, fn, primary] of buttons) {
    const b = document.createElement('button'); b.className = 'btn small' + (primary ? ' primary' : ''); b.textContent = t(textKey); b.onclick = fn; p.appendChild(b);
  }
  p.hidden = false;
}
function hidePrompt() { const p = $('prompt'); p.hidden = true; p.innerHTML = ''; S.promptSpec = null; }
function measureText(r) {
  return r.mm == null ? t('ui.measure.uncalibrated', { px: r.px.toFixed(1) })
    : t('ui.measure.mm', { mm: r.mm.toFixed(2), unc: r.incertidumbre_mm.toFixed(2) });
}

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
      if (r) S.measure = { p1: a, p2: p, r };
    } else { S.temp = [p]; S.measure = null; }
  } else if (t === 'unir') {
    if (S.temp.length === 1) { const a = S.temp[0]; S.temp = []; await act(post(`/api/${S.sid}/unir`, { p1: a, p2: p })); } else S.temp = [p];
  } else if (t === 'dos_puntos') {
    if (S.temp.length === 1) {
      S.temp.push(p);
      showPrompt('ui.prompt.two_points', { input: '<input type="number" id="dpMm" step="0.01" min="0.1">' }, [
        ['ui.prompt.calibrate', async () => {
          const mm = parseFloat($('dpMm').value);
          if (!(mm > 0)) { toast(t('ui.toast.need_distance'), true); return; }
          const [a, b] = S.temp; await act(post(`/api/${S.sid}/calibrar/dos_puntos`, { p1: a, p2: b, mm })); setTool('navegar');
        }, true], ['ui.prompt.cancel', () => setTool('navegar')]]);
      setTimeout(() => $('dpMm') && $('dpMm').focus(), 30);
    } else if (S.temp.length === 0) S.temp = [p];
  } else if (t === 'clic_cuadro') {
    const r = await run(() => post(`/api/${S.sid}/calibrar/clic`, { x: p[0], y: p[1] }));
    if (!r) return;
    if (!r.ok) { toast(r.mensaje); setTool('esquinas'); return; }
    S.cand = r.cuadro;
    const xs = r.cuadro.map((q) => q[0]), ys = r.cuadro.map((q) => q[1]);
    fit([Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)]);
    showPrompt('ui.prompt.is_square', {}, [
      ['ui.prompt.yes_use', async () => { await act(post(`/api/${S.sid}/calibrar/clic/confirmar`)); S.cand = null; setTool('navegar'); }, true],
      ['ui.prompt.no_corners', () => { S.cand = null; setTool('esquinas'); }]]);
  } else if (t === 'esquinas') {
    if (S.temp.length < 4) S.temp.push(p);
    if (S.temp.length === 4) {
      showPrompt('ui.prompt.corners_done', {}, [
        ['ui.prompt.apply', async () => { await act(post(`/api/${S.sid}/calibrar/esquinas`, { puntos: S.temp })); setTool('navegar'); const c = S.st && S.st.calibracion; if (c) toast(t('ui.cal.orthogonality_toast', { deg: c.detalles.ortogonalidad_max_desv_grados, ratio: c.detalles.relacion_lados })); }, true],
        ['ui.prompt.undo', () => { S.temp.pop(); hidePrompt(); draw(); }]]);
    }
  } else if (t === 'agujero') {
    const d = parseFloat($('holeSize').value);
    if (!(d > 0)) { toast(t('ui.toast.need_diameter'), true); return; }
    await act(post(`/api/${S.sid}/agujero`, { tipo: 'circulo', c1: p, medida: d }));
  } else if (t === 'ranura') {
    if (S.temp.length === 1) {
      const d = parseFloat($('holeSize').value), a = S.temp[0]; S.temp = [];
      await act(post(`/api/${S.sid}/agujero`, { tipo: 'ranura', c1: a, c2: p, medida: d }));
    } else S.temp = [p];
  } else if (t === 'sesgo') {
    const dims = ($('biasDims').value || '').split(/[x×*,; ]+/).map(parseFloat).filter((v) => v > 0);
    const kind = $('biasKind').value;
    if ((kind === 'circulo' && dims.length < 1) || (kind === 'rectangulo' && dims.length < 2)) { toast(t('ui.toast.need_size'), true); return; }
    const st = await act(post(`/api/${S.sid}/sesgo`, { x: pt[0], y: pt[1], tipo: kind, medidas: dims }));
    if (st && st.medicion_sesgo) {
      const m = st.medicion_sesgo;
      toast(t('ui.bias.toast', { measured: m.medido_mm.map((v) => v.toFixed(2)).join(' × '), real: m.real_mm.join(' × '), bias: (m.sesgo_mm >= 0 ? '+' : '') + m.sesgo_mm.toFixed(3) }), false, 7000);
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

// ------------------------------------------------------------------------------------- viewer events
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
    // dragging a corner already placed?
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
      // on release, snap to the nearest corner
      try { const sn = await post(`/api/${S.sid}/snap`, { x: S.temp[i][0], y: S.temp[i][1], tipo: 'esquina' }); if (sn.snap) S.temp[i] = [sn.x, sn.y]; } catch (er) { /* no snap */ }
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
  marcadores: 'ui.cal.note.markers', escaneo: 'ui.cal.note.scan', hoja: 'ui.cal.note.sheet', auto: 'ui.cal.note.auto',
  clic: 'ui.cal.note.click', esquinas: 'ui.cal.note.corners', dos_puntos: 'ui.cal.note.two_points',
};
const LEVEL_NAME = {
  marcadores: 'ui.cal.level.markers', escaneo: 'ui.cal.level.scan', hoja: 'ui.cal.level.sheet', auto: 'ui.cal.level.auto',
  clic: 'ui.cal.level.click', esquinas: 'ui.cal.level.corners', dos_puntos: 'ui.cal.level.two_points', ninguna: 'ui.cal.level.none',
};
const ROLE_LABEL = { pieza: 'ui.role.piece', agujero: 'ui.role.hole', ignorado: 'ui.role.ignored', calibracion: 'ui.role.calibration' };
const PIECE_KIND = { pieza: 'ui.piece.name.part', trazo: 'ui.piece.name.stroke' };
const SNAP_TYPE = { recta: 'ui.snap.type.line', arco: 'ui.snap.type.arc', 'círculo': 'ui.snap.type.circle' };
function pieceName(name) {
  const m = /^([a-z]+)_(\d+)$/.exec(name || '');
  return m && PIECE_KIND[m[1]] ? t(PIECE_KIND[m[1]], { n: m[2] }) : name;
}

function renderPanel() {
  const st = S.st;
  const has = !!st;
  const cal = has && st.calibracion;
  // top chip
  const chip = $('calChip');
  chip.hidden = !has;
  if (has) {
    if (!cal) { chip.className = 'calchip none'; chip.textContent = t('ui.cal.uncalibrated'); }
    else {
      chip.className = 'calchip' + (cal.pendiente_confirmar || cal.confianza < 0.6 ? ' warn' : '');
      chip.textContent = t('ui.cal.chip', { label: cal.etiqueta, unc: fmt(cal.incertidumbre_100mm, 2) });
    }
  }
  // calibration card
  const box = $('calInfo');
  if (!has) { box.className = 'calinfo empty'; box.textContent = t('ui.cal.empty'); }
  else if (!cal) {
    box.className = 'calinfo';
    const cands = st.candidatos_cuadro || [];
    if (cands.length >= 2) {
      const sides = cands.slice(0, 2).map((c) => c.lado_px).sort((a, b) => b - a);
      const diff = (100 * (sides[0] / sides[1] - 1)).toFixed(1);
      box.innerHTML = `<div class="lvl">${t('ui.cal.choose_title')}</div>
        <p class="hint">${t('ui.cal.choose_hint', { n: cands.length, diff, size: fmt(st.parametros.ref_size_mm, 1) })}</p>
        <div class="pending"><button class="btn small primary" id="btnPickSquare">${t('ui.cal.choose_button')}</button></div>`;
      $('btnPickSquare').onclick = () => setTool('clic_cuadro');
    } else {
      box.innerHTML = `<div class="lvl">${t('ui.cal.uncalibrated')}</div><p class="hint">${t('ui.cal.none_hint', { click: t('ui.cal.click_square'), corners: t('ui.cal.corners'), two: t('ui.cal.two_points') })}</p>`;
    }
  } else {
    const d = cal.detalles || {};
    let extra = '';
    const row = (k, v) => `<span>${t(k)}</span><span>${v}</span>`;
    if (d.marcadores) extra += row('ui.cal.markers', t('ui.cal.markers.value', { n: d.marcadores, expected: d.marcadores_esperados, rms: fmt(d.residuo_rms_mm, 3) }));
    if (d.distorsion_modelo && d.distorsion_modelo !== 'ninguna') extra += row('ui.cal.lens', t('ui.cal.lens.value', { model: d.distorsion_modelo }));
    if (d.modelo) extra += row('ui.cal.perspective', d.modelo === 'proyectivo' ? t('ui.cal.perspective.corrected') : t('ui.cal.perspective.affine'));
    if (d.ortogonalidad_max_desv_grados != null) extra += row('ui.cal.orthogonality', t('ui.cal.orthogonality.value', { deg: fmt(d.ortogonalidad_max_desv_grados, 2), ratio: fmt(d.relacion_lados, 3) }));
    if (d.verificacion_cuadro_mm) extra += row('ui.cal.square_measured', t('ui.cal.square_measured.value', { mm: fmt(d.verificacion_cuadro_mm, 2), nominal: fmt(d.verificacion_cuadro_nominal_mm, 1) }));
    if (d.dpi) extra += row('ui.cal.resolution', t('ui.cal.resolution.value', { dpi: fmt(d.dpi, 0) }));
    if (d.hoja) extra += row('ui.cal.sheet_used', d.hoja);
    box.className = 'calinfo';
    box.innerHTML = `<div class="lvl">${cal.etiqueta}</div><div class="muted" style="font-size:12.5px">${LEVEL_NOTE[cal.nivel] ? t(LEVEL_NOTE[cal.nivel]) : ''}</div>
      <div class="bar-conf" title="${t('ui.cal.confidence', { pct: fmt(cal.confianza * 100, 0) })}"><i style="width:${Math.round(cal.confianza * 100)}%"></i></div>
      <div class="nums">${row('ui.cal.scale', `${fmt(cal.mm_por_px, 5)} mm/px`)}
      ${row('ui.cal.uncertainty', t('ui.cal.uncertainty.value', { unc: fmt(cal.incertidumbre_100mm, 3) }))}${extra}</div>
      ${cal.avisos && cal.avisos.length ? `<ul class="warn">${cal.avisos.map((a) => `<li>${a}</li>`).join('')}</ul>` : ''}
      ${cal.pendiente_confirmar ? `<div class="pending"><span>${t('ui.cal.pending')}</span><button class="btn small primary" id="btnConfirmCal">${t('ui.cal.confirm')}</button></div>` : ''}
      ${(st.candidatos_cuadro || []).length >= 2 ? `<p class="hint">${t('ui.cal.also_squares', { n: st.candidatos_cuadro.length })} <button class="btn small" id="btnPickSquare2">${t('ui.cal.choose_button')}</button></p>` : ''}`;
    const bp = $('btnPickSquare2');
    if (bp) bp.onclick = () => setTool('clic_cuadro');
    const bc = $('btnConfirmCal');
    if (bc) bc.onclick = () => {
      if (cal.nivel === 'escaneo') act(post(`/api/${S.sid}/calibrar/dpi`, { dpi: d.dpi }));
      else if (cal.nivel === 'hoja') act(post(`/api/${S.sid}/calibrar/hoja`, { tamano: d.hoja_clave }));
    };
    if (d.dpi) $('dpiIn').placeholder = fmt(d.dpi, 0);
  }
  $('calLog').innerHTML = has ? (st.intentos || []).map((i) => `<li class="${i.ok ? 'ok' : 'no'}"><b>${LEVEL_NAME[i.nivel] ? t(LEVEL_NAME[i.nivel]) : i.nivel}</b>: ${i.motivo}</li>`).join('') : '';
  // stroke width
  if (has) {
    const g = st.grosor;
    $('strokeInfo').textContent = t('ui.det.stroke', { px: fmt(g.mediana_px, 1) }) + (g.mediana_mm != null ? t('ui.det.stroke_mm', { mm: fmt(g.mediana_mm, 2), spread: fmt(g.dispersion_mm / 2, 2) }) : '');
  }
  // parameters (mirror the server without overwriting what the user is moving)
  if (has && !S.pending) syncParams(st.parametros);
  modeUi();
  // pencil bias
  if (has) {
    const b = st.sesgo;
    $('biasInfo').textContent = b.mediciones ? t('ui.bias.measured', { bias: (b.mm >= 0 ? '+' : '') + fmt(b.mm, 3), n: b.mediciones }) : t('ui.bias.none_hint');
    $('biasOn').checked = !!b.activo;
  }
  renderPieces();
  // export
  const ok = has && !!cal && st.piezas.length > 0;
  for (const id of ['btnSvg', 'btnDxf', 'btnReport']) $(id).disabled = !ok;
  // geometric snap
  if (has) {
    const rep = st.piezas.flatMap((p) => p.snap || []);
    const cand = rep.filter((e) => e.candidato);
    if (st.res !== 'full') $('snapReport').textContent = '';
    else if (!rep.length) $('snapReport').textContent = '';
    else {
      const byType = {};
      for (const e of cand) { byType[e.tipo] = byType[e.tipo] || []; byType[e.tipo].push(e.desviacion_mm); }
      const parts = Object.entries(byType).map(([k, v]) => t('ui.snap.item', { count: SNAP_TYPE[k] ? t(SNAP_TYPE[k], { n: v.length }) : `${v.length} ${k}`, dev: fmt(Math.max(...v), 3) }));
      $('snapReport').textContent = parts.length ? (st.parametros.snap_enabled ? t('ui.snap.applied') : t('ui.snap.possible')) + parts.join(', ') : t('ui.snap.none');
    }
  }
  if (has) $('statusTime').textContent = t('ui.status.time', { ms: st.tiempos_ms.total ?? 0 });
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
  replica: 'ui.clr_help.replica', pared_interior: 'ui.clr_help.inner_wall', pared_exterior: 'ui.clr_help.outer_wall', literal: 'ui.clr_help.literal',
};
function modeUi() {
  const m = $('mode').value;
  $('wallBox').hidden = !(m === 'pared_interior' || m === 'pared_exterior');
  $('literalBox').hidden = m !== 'literal';
  $('clearBox').style.opacity = m === 'literal' ? 0.45 : 1;
  $('clr').disabled = m === 'literal';
  $('clrHelp').textContent = CLR_HELP[m] ? t(CLR_HELP[m]) : '';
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
    const name = p ? pieceName(p.nombre) : (l.rol === 'calibracion' ? t('ui.piece.calib_square') : t('ui.piece.loop'));
    const ender = p && p.enderezado && p.enderezado.giro_deg !== 0 && p.caja_enderezada_mm;
    const caja = ender ? p.caja_enderezada_mm : p && p.caja_mm;
    const giro = ender ? t('ui.piece.rotates', { deg: fmt(Math.abs(p.enderezado.giro_deg), 1), arrow: p.enderezado.giro_deg > 0 ? '↻' : '↺' }) : '';
    const meta = p && !p.caja_mm ? (p.avisos[0] || t('ui.piece.invalid'))
      : p ? t('ui.piece.summary', { w: fmt(caja[0], 1), h: fmt(caja[1], 1), rotation: giro, holes: t('ui.piece.holes', { n: p.agujeros }) })
          + (p.reconstruidos_px.length ? t('ui.piece.rebuilt', { n: p.reconstruidos_px.length }) : '')
      : (l.motivo || '');
    const checked = p && S.exportSel.has(p.nombre) ? 'checked' : '';
    rows.push(`<div class="item${S.highlight === l.id ? ' sel' : ''}" data-loop="${l.id}" data-x="${l.ref[0]}" data-y="${l.ref[1]}">
      <input type="checkbox" class="exp" ${p ? '' : 'disabled'} ${checked} title="${t('ui.piece.include')}" data-name="${p ? p.nombre : ''}">
      <div><div>${name}</div><div class="meta" title="${p && p.enderezado ? p.enderezado.texto : ''}">${meta}</div></div>
      ${l.rol === 'calibracion' ? `<span class="meta">${t('ui.piece.reference')}</span>` : `<select class="role" title="${t('ui.piece.classification')}">
        <option value="pieza" ${l.rol === 'pieza' ? 'selected' : ''}>${t('ui.role.piece')}</option>
        <option value="agujero" ${l.rol === 'agujero' ? 'selected' : ''}>${t('ui.role.hole')}</option>
        <option value="ignorado" ${l.rol === 'ignorado' ? 'selected' : ''}>${t('ui.role.ignored')}</option>
        <option value="auto">${t('ui.role.auto')}</option></select>`}</div>`);
  }
  box.innerHTML = rows.length ? rows.join('') : `<p class="muted">${t('ui.pieces.no_loops')}</p>`;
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
  // open outlines
  $('openList').innerHTML = st.abiertos.map((g, i) => `<div class="item open"><span></span><div><div class="state-open">${t('ui.open.title')}</div>
    <div class="meta">${t('ui.open.ends', { d: fmt(g.distancia_px / (st.calibracion ? st.calibracion.px_por_mm : 1), 1), unit: st.calibracion ? 'mm' : 'px' })}</div></div>
    <div class="row"><button class="btn small" data-open="${i}" data-act="ver">${t('ui.open.show')}</button><button class="btn small primary" data-open="${i}" data-act="unir">${t('ui.open.join')}</button></div></div>`).join('');
  $('openList').querySelectorAll('button').forEach((b) => b.addEventListener('click', () => {
    const g = st.abiertos[+b.dataset.open];
    if (b.dataset.act === 'ver') {
      const xs = g.extremos.map((q) => q[0]), ys = g.extremos.map((q) => q[1]);
      fit([Math.min(...xs) - 40, Math.min(...ys) - 40, Math.max(...xs) + 40, Math.max(...ys) + 40]);
    } else act(post(`/api/${S.sid}/unir`, { p1: g.par[0], p2: g.par[1] }));
  }));
  // inserted holes
  $('holeList').innerHTML = st.agujeros.map((h) => `<div class="item"><div>${h.tipo === 'circulo' ? t('ui.holes.circle_item', { d: fmt(h.medida, 2) }) : t('ui.holes.slot_item', { d: fmt(h.medida, 2) })} <span class="meta">${t('ui.holes.inserted')}</span></div>
    <button class="btn small ghost" data-hole="${h.id}">${t('ui.holes.remove')}</button></div>`).join('');
  $('holeList').querySelectorAll('button').forEach((b) => b.addEventListener('click', () => act(del(`/api/${S.sid}/agujero/${b.dataset.hole}`))));
}

// ------------------------------------------------------------------------------------- export
async function download(kind) {
  if (!S.sid) return;
  const names = S.st.piezas.map((p) => p.nombre).filter((n) => S.exportSel.has(n));
  if (!names.length) { toast(t('ui.toast.need_selection'), true); return; }
  const q = new URLSearchParams({ piezas: names.length === S.st.piezas.length ? 'todas' : names.join(','), estilo: $('dxfStyle').value });
  const path = { svg: 'exportar.svg', dxf: 'exportar.dxf', zip: 'informe.zip' }[kind];
  await run(async () => {
    const r = await api(`/api/${S.sid}/${path}?${q}`);
    const blob = await r.blob();
    const cd = r.headers.get('content-disposition') || '';
    const m = cd.match(/filename="([^"]+)"/);
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = m ? m[1] : path;
    document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    toast(kind === 'zip' ? t('ui.toast.report_downloaded') : t('ui.toast.downloaded', { kind: kind.toUpperCase(), n: names.length }));
  });
}

// ------------------------------------------------------------------------------------- interface bindings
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
  $('langSel').addEventListener('change', () => setLang($('langSel').value).catch((e) => toast(e.message, true)));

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
    // default clearance per mode (0.00 for a copy, +0.15 for an outer wall)
    if (m === 'pared_exterior' && Math.abs(parseFloat($('clr').value)) < 1e-9) body.holgura_mm = 0.15;
    if (m === 'replica' && Math.abs(parseFloat($('clr').value) - 0.15) < 1e-9) body.holgura_mm = 0;
    modeUi(); setParam(body);
  });
  $('btnAutoCal').addEventListener('click', () => act(post(`/api/${S.sid}/calibrar/auto`)));
  $('btnDpi').addEventListener('click', () => {
    const v = parseFloat($('dpiIn').value || $('dpiIn').placeholder);
    if (!(v > 0)) { toast(t('ui.toast.need_dpi'), true); return; }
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
      // "Part" on an open outline: the server tries to close it and reports what it did
      if (st && st.mensaje_rol) toast(st.mensaje_rol.ok ? t('ui.toast.piece_marked', { reason: st.mensaje_rol.motivo, clear: t('ui.joins.clear') }) : t('ui.toast.piece_failed', { reason: st.mensaje_rol.motivo }), !st.mensaje_rol.ok, 7000);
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
initI18n();
