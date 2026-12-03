// App shell: routing, the global replay clock (one clock for every tab), and the shared inspector.
import { get, MODE, isLive } from './api.js';
import { $, esc, hms, hm, reduceMotion } from './util.js';
import { live, attach as attachLive, stopLive } from './live.js';
import { showModeScreen } from './mode.js';
import { showWarmup } from './warmup.js';
import { prefs } from './prefs.js';

const app = $('app');
export const WIN = [16 * 3600 + 30 * 60, 18 * 3600];   // replay window: densest footage on 9 Oct
export const store = {
  t: 16 * 3600 + 53 * 60 + 6, playing: false, rate: 4,
  boot: null, cameras: [], camByName: new Map(), settings: null,
  subs: new Set(),
  setTime(t, src) { this.t = Math.min(Math.max(t, WIN[0]), WIN[1]); for (const f of this.subs) f(this.t, src); },
  mode: MODE,
  on(f) { this.subs.add(f); return () => this.subs.delete(f); },
};

// ---------- inspector (used by the map) ----------
const inspector = $('inspector');
let onInspectorClose = null;
export function openInspector(titleHtml, bodyHtml, onClose) {
  $('insp-title-wrap').innerHTML = titleHtml;
  $('insp-body').innerHTML = bodyHtml;
  onInspectorClose = onClose;
  const was = inspector.hidden;
  inspector.hidden = false;
  app.classList.add('has-inspector');
  if (was) window.dispatchEvent(new Event('layoutchange'));
  return $('insp-body');
}
export function closeInspector() {
  if (inspector.hidden) return;
  inspector.hidden = true;
  app.classList.remove('has-inspector');
  onInspectorClose?.();
  onInspectorClose = null;
  window.dispatchEvent(new Event('layoutchange'));
}
$('insp-close').addEventListener('click', closeInspector);

// ---------- tabs ----------
const TABS = {
  map: () => import('./tabs/map.js'), wall: () => import('./tabs/wall.js'), violations: () => import('./tabs/violations.js'),
  search: () => import('./tabs/search.js'), stats: () => import('./tabs/stats.js'), sources: () => import('./tabs/sources.js'),
  telemetry: () => import('./tabs/telemetry.js'),
};
const loaded = new Map();
let active = null;

async function show(id) {
  if (!TABS[id]) id = 'map';
  const ev = document.getElementById('evidence');
  if (ev.open) ev.close();
  document.querySelectorAll('.tabs a').forEach((a) => (a.dataset.tab === id ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current')));
  if (active && active.id !== id) {
    active.view.hidden = true; active.side.hidden = true; active.mod.hide?.();
    if (id !== 'map') closeInspector();
  }
  let t = loaded.get(id);
  if (!t) {
    const mod = (await TABS[id]()).default;
    const view = document.createElement('section');
    view.className = 'view'; view.dataset.view = id;
    $('stage').append(view);
    const side = document.createElement('div');
    $('side-slot').append(side);
    t = { id, mod, view, side };
    loaded.set(id, t);
    await mod.mount({ view, side, store, openInspector, closeInspector, go });
  }
  active = t;
  t.view.hidden = false; t.side.hidden = false;
  app.classList.toggle('with-deck', !!t.mod.deck);
  app.classList.toggle('no-side', !t.mod.side);
  document.title = `${t.mod.title} · Safe City Anchorage`;
  t.mod.show?.();
  if (t.mod.deck) { $('clock-sub').textContent = isLive() ? 'Live camera time, 9 Oct recordings' : (t.mod.clockLabel ?? '9 Oct 2026, PKT'); $('deck-readout').innerHTML = ''; $('deck-extra').innerHTML = ''; t.mod.deckUi?.($('deck-readout'), $('deck-extra')); layoutStrip(); }
  onTime(store.t);
}
export function go(id, params) {
  pendingParams = params;
  if (location.hash.slice(1) === id) show(id).then(() => active?.mod.open?.(params));
  else location.hash = id;
}
let pendingParams = null;
window.addEventListener('hashchange', async () => { await show(location.hash.slice(1)); if (pendingParams) { active?.mod.open?.(pendingParams); pendingParams = null; } });
window.addEventListener('app:go', (e) => go(e.detail.tab, e.detail.params));   // from modules that cannot import main.js (the evidence player)

// ---------- deck ----------
const scrub = $('scrub');
scrub.min = WIN[0]; scrub.max = WIN[1];
const canvas = $('strip-canvas');
const ctx = canvas.getContext('2d');
let lastStrip = 0, lastNow = 0;

function onTime(t, src) {
  $('clock').textContent = hms(t);
  if (src !== 'scrub') scrub.value = String(Math.round(t));
  scrub.setAttribute('aria-valuetext', hms(t));
  active?.mod.onTime?.(t);
  const now = performance.now();
  if (active?.mod.deck && (!store.playing || now - lastStrip > 80)) { lastStrip = now; drawStrip(); }
}
store.on(onTime);

export function drawStrip() {
  const W = canvas.clientWidth, H = canvas.clientHeight, dpr = devicePixelRatio || 1;
  if (!W || !H) return;
  if (canvas.width !== Math.round(W * dpr) || canvas.height !== Math.round(H * dpr)) { canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr); }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, W, H);
  const x = (s) => ((s - WIN[0]) / (WIN[1] - WIN[0])) * W;
  ctx.fillStyle = '#1d2023';
  ctx.fillRect(0, H - 1, W, 1);
  active?.mod.drawStrip?.(ctx, W, H, x, store.t);
}
function layoutStrip() {
  const axis = $('axis');
  axis.innerHTML = '';
  for (let s = WIN[0]; s <= WIN[1]; s += 600) {
    const sp = document.createElement('span');
    sp.style.left = `${((s - WIN[0]) / (WIN[1] - WIN[0])) * 100}%`;
    sp.textContent = hm(s);
    axis.append(sp);
  }
  $('strip-marks').innerHTML = '';
  active?.mod.stripMarks?.($('strip-marks'), (s) => ((s - WIN[0]) / (WIN[1] - WIN[0])) * 100);
  drawStrip();
}
new ResizeObserver(() => drawStrip()).observe(canvas);
window.addEventListener('layoutchange', () => requestAnimationFrame(drawStrip));

function play() {
  if (isLive()) return;
  if (store.t >= WIN[1]) store.setTime(WIN[0]);
  store.playing = true; app.classList.add('playing'); $('play-label').textContent = 'Pause replay';
  lastNow = performance.now();
  active?.mod.onPlay?.(true);
  requestAnimationFrame(tick);
}
export function pause() {
  store.playing = false; app.classList.remove('playing'); $('play-label').textContent = 'Play replay';
  active?.mod.onPlay?.(false);
  store.setTime(store.t);
}
export const togglePlay = () => (store.playing ? pause() : play());
function tick(now) {
  if (!store.playing) return;
  const dt = Math.min((now - lastNow) / 1000, 0.25);
  lastNow = now;
  const t = store.t + dt * store.rate;
  if (t >= WIN[1]) { store.setTime(WIN[1]); pause(); return; }
  store.setTime(t, 'tick');
  requestAnimationFrame(tick);
}
$('play').addEventListener('click', togglePlay);
scrub.addEventListener('input', () => { if (!isLive()) store.setTime(+scrub.value, 'scrub'); });
document.querySelectorAll('input[name="rate"]').forEach((r) => r.addEventListener('change', () => { store.rate = +r.value; active?.mod.onPlay?.(store.playing); }));

document.addEventListener('keydown', (e) => {
  if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || document.querySelector('dialog[open]')) return;
  const elx = e.target;
  const typing = elx instanceof HTMLElement && (elx.isContentEditable || ['TEXTAREA', 'SELECT', 'BUTTON'].includes(elx.tagName) || (elx.tagName === 'INPUT' && elx.type !== 'range'));
  if (e.key === ' ' && !typing && active?.mod.deck) { e.preventDefault(); togglePlay(); }
  else if (e.key === 'Escape') closeInspector();
  else if (!typing) active?.mod.onKey?.(e);
});

// ---------- header: Demo / Live switch, live status, quick buttons ----------
const STATE_TEXT = { starting: 'starting', running: 'live', stopping: 'stopping', ended: 'window finished', stopped: 'stopped', failed: 'failed' };
function modeChip() {
  const el = $('mode-area');
  const seg = `<div class="seg mode-seg" role="group" aria-label="Mode"><a href="/?mode=demo#${location.hash.slice(1) || 'map'}" data-mode="demo" aria-current="${!isLive()}">Demo</a><a href="/?mode=live" data-mode="live" aria-current="${isLive()}"><i aria-hidden="true"></i>Live</a></div>`;
  if (!isLive()) { el.dataset.state = ''; el.innerHTML = `${seg}<span class="mode-status">Replay of 9 Oct</span>`; return; }
  const s = live.session, st = live.stats;
  const lags = st ? Object.values(st.cams).filter((c) => !c.done).map((c) => c.lag) : [];
  const worst = lags.length ? Math.max(...lags) : null;
  const running = live.running();
  el.dataset.state = live.state;
  el.innerHTML = `${seg}<span class="mode-status">${s.cameras.length} cameras, ${esc(running && s.stage ? s.stage.toLowerCase() : STATE_TEXT[live.state] || live.state)}${running && worst != null && live.state === 'running' ? `, delay ${worst.toFixed(1)} s` : ''}${running ? '<button class="btn sm" type="button" data-stop>Stop</button>' : ''}</span>`;
  el.querySelector('[data-stop]')?.addEventListener('click', async (e) => { e.target.disabled = true; await stopLive(); });
}
// section tabs in the side bar (default) or in the header bar (Settings)
function placeNav() {
  const nav = document.querySelector('.tabs'), side = prefs.get('nav') !== 'top';
  app.classList.toggle('nav-side', side);
  if (side) document.querySelector('aside.side').prepend(nav);
  else document.querySelector('.topbar .brand').after(nav);
  window.dispatchEvent(new Event('layoutchange'));
}
placeNav();
window.addEventListener('prefs', (e) => { if (e.detail.key === 'nav') placeNav(); });
$('qb-settings').addEventListener('click', () => import('./settings.js').then((m) => m.openSettings(store)));
$('qb-models').addEventListener('click', () => import('./models.js').then((m) => m.openModels(store)));
let violTimer = 0;
function violBadge() {
  get('/api/violations').then((v) => { const n = v.cases.filter((c) => !c.review).length; const b = $('nav-viol'); b.textContent = n; b.hidden = !n; b.title = `${n} cases waiting for review`; }).catch(() => {});
}

// ---------- boot ----------
const [boot, cams] = await Promise.all([get('/api/bootstrap'), get('/api/cameras')]);
store.boot = boot; store.settings = boot.settings; store.cameras = cams.cameras;
for (const c of cams.cameras) { store.camByName.set(c.camera, c); store.camByName.set(c.short, c); }
if (reduceMotion.matches) store.rate = 1;
if (!MODE) {
  await showModeScreen(store);
} else if (isLive() && !(await attachLive(store))) {
  await showModeScreen(store, { setup: true });
} else {
  if (isLive()) {
    const s = live.session;
    WIN[0] = Math.floor(s.T0 / 60) * 60; WIN[1] = Math.ceil((s.T0 + s.dur) / 60) * 60;
    scrub.min = WIN[0]; scrub.max = WIN[1];
    store.t = live.now() ?? s.T0;
    app.classList.add('live');
    if (live.state === 'starting') showWarmup(store);
    scrub.disabled = true;
    $('qb-models').hidden = false;
    live.on((e) => {
      if (e.ev === 'stats' || e.ev === 'state' || e.ev === 'stage' || e.ev === 'started') modeChip();
      if (e.ev === 'alert' || e.ev === 'track') { clearTimeout(violTimer); violTimer = setTimeout(violBadge, 1500); }
    });
  }
  modeChip();
  violBadge();
  await show(location.hash.slice(1) || (isLive() ? 'wall' : 'map'));
}
