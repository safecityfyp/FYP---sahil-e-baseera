// Tab 2: video wall. A bar of views across the top (camera tabs in Live mode, presets in Demo mode), the
// tiles, and a panel on the right inside the view (alerts in Live mode, the camera list in Demo mode).
// Demo tiles follow the global replay clock; footage is cut from the original recordings in 20 s chunks.
import { get, videoUrl, isLive } from '../api.js';
import { esc, hms, sod, shortCam, speedClass, calibTag } from '../util.js';
import { openEvidence } from '../player.js';
import { live, cultusTimes, rerunLast } from '../live.js';
import { LiveTile } from '../livewall.js';

const CH = 20;
const DEFAULT = ['A4-CH2', 'C4-D03', 'A2-D06', 'A2-D08'];
const PRESETS = [
  { name: 'Demo wall', cams: DEFAULT },
  { name: 'Main Gate S01', sites: ['S01'] },
  { name: 'S51 and the boulevard', cams: ['C4-D03', 'C4-D04', 'C3-D07', 'C3-D06'] },
  { name: 'All five gates', sites: ['S01', 'S14', 'S35', 'S44', 'S47'], one: true },
];
let ctx, wallEl, tiles = [], layout = 2, boxesOn = true, focus = 0;

class Tile {
  constructor(i) {
    this.i = i;
    this.el = document.createElement('div');
    this.el.className = 'tile'; this.el.tabIndex = 0;
    this.el.innerHTML = `<div class="tile-head"><span class="cam"></span><span class="site"></span><span class="t"></span></div>
      <div class="tile-body"><video muted playsinline preload="auto"></video><canvas></canvas><div class="state"></div></div>`;
    this.video = this.el.querySelector('video'); this.canvas = this.el.querySelector('canvas'); this.state = this.el.querySelector('.state');
    this.g = this.canvas.getContext('2d');
    this.key = null; this.frames = []; this.c0 = 0;
    this.el.addEventListener('click', (e) => { setFocus(this.i); this.pick(e); });
    this.el.addEventListener('focus', () => setFocus(this.i));
    if ('requestVideoFrameCallback' in this.video) { const loop = (n, m) => { this.draw(m.mediaTime); this.video.requestVideoFrameCallback(loop); }; this.video.requestVideoFrameCallback(loop); }
    this.video.addEventListener('seeked', () => this.draw(this.video.currentTime));
  }
  setCamera(name) {
    this.cam = ctx.store.camByName.get(name) || null;
    this.key = null;
    this.el.querySelector('.cam').textContent = this.cam ? this.cam.short : 'Empty';
    this.el.querySelector('.site').textContent = this.cam ? `${this.cam.site_id ?? ''} ${this.cam.site_name ?? ''}` : 'Pick a camera from the list';
    this.update(ctx.store.t, true);
  }
  clipAt(t) {
    if (!this.cam) return null;
    for (const k of this.cam.clips) { const s = sod(k.start); if (t >= s && t < s + k.duration_s) return { k, el: t - s, s }; }
    return null;
  }
  update(t, force) {
    const hit = this.clipAt(t);
    const head = this.el.querySelector('.t');
    if (!hit) {
      this.video.pause(); if (this.video.src) { this.video.removeAttribute('src'); this.video.load(); }
      this.key = null; this.frames = []; this.g.clearRect(0, 0, this.canvas.width, this.canvas.height);
      this.state.hidden = false; this.state.className = 'state hatch';
      this.state.textContent = this.cam ? 'No recording at this time' : 'Click this tile, then pick a camera';
      head.textContent = ''; return;
    }
    head.textContent = `${hms(t)} ${hit.k.basis === 'nvr_overlay' ? 'NVR' : 'file clock'}`;
    const c0 = Math.floor(hit.el / CH) * CH;
    const key = `${hit.k.clip}|${c0}`;
    if (key !== this.key) {
      this.key = key; this.c0 = c0; this.clip = hit.k.clip; this.size = [hit.k.width, hit.k.height];
      this.state.hidden = false; this.state.className = 'state'; this.state.textContent = 'Loading footage…';
      this.video.src = videoUrl(this.cam.camera, hit.k.clip, c0, CH + 0.4);
      this.video.onloadeddata = () => { this.state.hidden = true; this.sync(hit.el, true); };
      this.video.onerror = () => { this.state.hidden = false; this.state.textContent = 'This footage could not be cut from the recording.'; };
      if (boxesOn && hit.k.dense) get('/api/boxes', { camera: this.cam.camera, clip: hit.k.clip, t0: c0, t1: c0 + CH + 0.4 }).then((b) => { if (this.key === key) { this.frames = b.frames; this.size = [b.width, b.height]; } }).catch(() => {});
      else this.frames = [];
      // warm the next chunk on the server
      if (hit.el + CH < hit.k.duration_s) fetch(videoUrl(this.cam.camera, hit.k.clip, c0 + CH, CH + 0.4), { headers: { Range: 'bytes=0-0' } }).catch(() => {});
      return;
    }
    if (this.video.readyState >= 2) this.sync(hit.el, force);
  }
  sync(el, force) {
    const want = el - this.c0;
    const v = this.video;
    if (ctx.store.playing) {
      v.playbackRate = Math.min(16, ctx.store.rate);
      if (Math.abs(v.currentTime - want) > 0.6 || force) v.currentTime = want;
      if (v.paused) v.play().catch(() => {});
    } else {
      if (!v.paused) v.pause();
      if (Math.abs(v.currentTime - want) > 0.05 || force) v.currentTime = want;
    }
  }
  draw(mediaTime) {
    const c = this.canvas, g = this.g, dpr = devicePixelRatio || 1;
    const vw = c.clientWidth, vh = c.clientHeight;
    if (c.width !== Math.round(vw * dpr)) { c.width = Math.round(vw * dpr); c.height = Math.round(vh * dpr); }
    g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, vw, vh);
    if (!boxesOn || !this.frames.length) return;
    const el = this.c0 + mediaTime;
    const f = nearest(this.frames, el);
    this.last = f;
    if (!f) return;
    const [W, H] = this.size;
    const sc = Math.min(vw / W, vh / H), ox = (vw - W * sc) / 2, oy = (vh - H * sc) / 2;
    this.geom = { sc, ox, oy };
    g.lineWidth = 1.2; g.strokeStyle = 'rgba(237,232,220,0.7)'; g.font = '600 10.5px Overpass, sans-serif'; g.fillStyle = 'rgba(237,232,220,0.85)';
    for (const [tid, , , x1, y1, x2, y2] of f[1]) {
      g.strokeRect(ox + x1 * sc, oy + y1 * sc, (x2 - x1) * sc, (y2 - y1) * sc);
      if ((x2 - x1) * sc > 34) g.fillText(String(tid), ox + x1 * sc + 3, oy + y1 * sc - 3);
    }
  }
  pick(e) {
    if (!this.last || !this.geom || !this.cam) return;
    const r = this.canvas.getBoundingClientRect();
    const px = (e.clientX - r.left - this.geom.ox) / this.geom.sc, py = (e.clientY - r.top - this.geom.oy) / this.geom.sc;
    const hit = this.last[1].filter(([, , , x1, y1, x2, y2]) => px >= x1 && px <= x2 && py >= y1 && py <= y2).sort((a, b) => (a[5] - a[3]) * (a[6] - a[4]) - (b[5] - b[3]) * (b[6] - b[4]))[0];
    if (hit) openEvidence({ camera: this.cam.camera, clip: this.clip, track: hit[0], settings: ctx.store.settings, onSearch: (q) => ctx.go('search', q) });
  }
}
function nearest(frames, el) {
  let lo = 0, hi = frames.length - 1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (frames[m][0] <= el) lo = m; else hi = m; }
  const a = frames[lo], b = frames[hi];
  const f = Math.abs(a[0] - el) <= Math.abs(b[0] - el) ? a : b;
  return f && Math.abs(f[0] - el) <= 0.15 ? f : null;
}
function setFocus(i) { focus = i; tiles.forEach((t, j) => t.el.setAttribute('aria-current', j === i ? 'true' : 'false')); }

function presetCams(p) {
  if (p.cams) return p.cams;
  const out = [];
  for (const s of p.sites) {
    const cams = ctx.store.cameras.filter((c) => c.site_id === s && c.clips.some((k) => k.dense));
    out.push(...(p.one ? cams.slice(0, 1) : cams).map((c) => c.camera));
  }
  return out;
}
function build(cams) {
  const n = layout * layout;
  wallEl.className = `wall g${layout}`;
  wallEl.innerHTML = '';
  tiles = Array.from({ length: n }, (_, i) => new Tile(i));
  tiles.forEach((t, i) => { wallEl.append(t.el); t.setCamera(cams[i]); });
  setFocus(0);
  ctx.store.subs.size && ctx.store.setTime(ctx.store.t);
}

function renderList(filter = '') {
  const list = ctx.view.querySelector('#wall-cams');
  if (!list) return;
  const t = ctx.store.t;
  const q = filter.trim().toLowerCase();
  list.innerHTML = ctx.store.cameras.filter((c) => c.clips.length && (!q || `${c.short} ${c.site_id} ${c.site_name}`.toLowerCase().includes(q)))
    .map((c) => { const on = c.clips.some((k) => t >= sod(k.start) && t < sod(k.start) + k.duration_s); return `<button class="cam-btn ${on ? 'on' : ''}" type="button" data-cam="${esc(c.camera)}"><span class="id">${esc(c.short)}</span><span class="site">${esc(c.site_id ?? '')} ${esc(c.site_name ?? '')}</span><span class="live">${on ? 'recording' : 'no footage'}</span></button>`; }).join('');
}

const BOX_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="6" width="16" height="12" rx="1.5"/><path d="M8 10h4"/></svg>';
const MODELS_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 3v3M15 3v3M9 18v3M15 18v3M3 9h3M3 15h3M18 9h3M18 15h3"/></svg>';

// ---------------------------------------------------------------- live mode
let liveTiles = new Map(), solo = null, railTab = 'viol';
async function mountLive() {
  const s = live.session;
  if (!s) { ctx.view.innerHTML = '<div class="empty" style="margin:24px">No live session. Start one from the Live button in the header.</div>'; return; }
  const cultus = await cultusTimes();
  ctx.view.innerHTML = `<div class="wall-shell">
    <div class="wall-bar">
      <div class="view-tabs" role="tablist" aria-label="Cameras on the wall" id="lw-tabs"></div>
      <div class="wall-tools">
        <label class="check"><input type="checkbox" id="lw-boxes" checked> Boxes</label>
        <button class="btn sm" type="button" id="lw-models">${MODELS_ICON}Models</button>
      </div>
    </div>
    <div class="wall-body">
      <div class="wall" id="wall" role="region" aria-label="Live video wall"></div>
      <aside class="wall-rail" aria-label="Alerts">
        <div class="seg rail-tabs" role="tablist" id="lw-rail-tabs"></div>
        <p class="small rail-help" id="lw-help"></p>
        <div class="lv-alerts" id="lw-alerts"></div>
      </aside>
    </div></div>`;
  wallEl = ctx.view.querySelector('#wall');
  const n = s.cameras.length, cols = n <= 1 ? 1 : n <= 4 ? 2 : n <= 9 ? 3 : n <= 16 ? 4 : 5;
  wallEl.style.gridTemplateColumns = `repeat(${cols}, minmax(0, 1fr))`;
  wallEl.style.gridTemplateRows = `repeat(${Math.ceil(n / cols)}, minmax(0, 1fr))`;
  for (const cam of s.cameras) {
    const t = new LiveTile(cam, { store: ctx.store, cultusT: cultus.get(cam) ?? null, onSearch: (q) => ctx.go('search', q) });
    t.el.addEventListener('dblclick', () => setSolo(solo === cam ? null : cam));
    liveTiles.set(cam, t); wallEl.append(t.el);
  }
  const v = ctx.view;
  v.querySelector('#lw-boxes').onchange = (e) => { for (const t of liveTiles.values()) t.showBoxes = e.target.checked; };
  v.querySelector('#lw-models').onclick = () => import('../models.js').then((m) => m.openModels(ctx.store));
  v.querySelector('#lw-tabs').onclick = (e) => { const b = e.target.closest('[data-cam]'); if (b) setSolo(b.dataset.cam || null); };
  v.querySelector('#lw-tabs').onkeydown = (e) => {
    if (!['ArrowLeft', 'ArrowRight'].includes(e.key)) return;
    const bs = [...v.querySelectorAll('#lw-tabs [role="tab"]')], i = bs.indexOf(document.activeElement);
    const j = (i + (e.key === 'ArrowRight' ? 1 : -1) + bs.length) % bs.length; bs[j].focus(); bs[j].click();
  };
  v.querySelector('#lw-rail-tabs').onclick = (e) => { const b = e.target.closest('[data-rail]'); if (b) { railTab = b.dataset.rail; renderAlerts(); } };
  v.querySelector('#lw-alerts').onclick = (e) => {
    const r = e.target.closest('[data-rerun]'); if (r) { r.disabled = true; rerunLast(); return; }
    const a = e.target.closest('[data-cam]');
    if (a && a.dataset.clip) openEvidence({ camera: a.dataset.cam, clip: a.dataset.clip, track: +a.dataset.track, settings: ctx.store.settings, onSearch: (q) => ctx.go('search', q) });
  };
  live.on((e) => {
    if (e.ev === 'frame') liveTiles.get(e.cam)?.add(e);
    else if (e.ev === 'stats') { for (const [cam, c] of Object.entries(e.cams)) liveTiles.get(cam)?.status(c); renderTabs(); }
    else if (e.ev === 'alert' || e.ev === 'watch' || e.ev === 'plate') { renderAlerts(); renderTabs(); tileViolations(); }
    else if (e.ev === 'state') { for (const t of liveTiles.values()) t.ended(live.state); renderAlerts(); }
  });
  for (const t of liveTiles.values()) t.ended(live.state);
  renderTabs(); renderAlerts(); tileViolations();
}
const isViolation = (a) => a.violation ?? a.level >= 2;
function violCounts() {
  const n = new Map();
  for (const a of live.alerts.values()) if (isViolation(a)) n.set(a.cam, (n.get(a.cam) || 0) + 1);
  return n;
}
/** Each tile's head counts its camera's violations this session, like the map's badge. */
function tileViolations() {
  const n = violCounts();
  for (const [cam, t] of liveTiles) t.violations(n.get(cam) || 0);
}
function setSolo(cam) {
  solo = cam;
  wallEl.classList.toggle('solo', !!cam);
  for (const [c, t] of liveTiles) t.el.classList.toggle('solo', c === cam);
  renderTabs();
}
function renderTabs() {
  const st = live.stats?.cams || {}, vn = violCounts();
  const tab = (cam, label, sub, badge) => `<button type="button" role="tab" data-cam="${esc(cam)}" aria-selected="${(solo || '') === cam}" tabindex="${(solo || '') === cam ? 0 : -1}">
    <span class="vt-l">${esc(label)}</span>${sub ? `<span class="vt-s">${esc(sub)}</span>` : ''}${badge ? `<span class="vt-b" title="${badge} violation${badge === 1 ? '' : 's'} this session">${badge}</span>` : ''}</button>`;
  const total = [...vn.values()].reduce((a, b) => a + b, 0);
  ctx.view.querySelector('#lw-tabs').innerHTML = tab('', 'All cameras', `${live.session.cameras.length}`, total) + live.session.cameras.map((cam) => {
    const c = ctx.store.camByName.get(cam), x = st[cam];
    return tab(cam, c?.short || cam, x ? (x.done ? 'finished' : `${x.n} in view`) : '', vn.get(cam) || 0);
  }).join('');
}
function alertCard(a, s) {
  const cam = ctx.store.camByName.get(a.cam)?.short || a.cam;
  const c = speedClass(a.kmh, s);
  const plate = a.plate ? `<span class="plate">${esc(a.plate)}</span> <span class="small">read here</span>`
    : a.plate_status === 'reading' || a.plate_status === 'queued' ? '<span class="small">Reading the plate…</span>'
      : isViolation(a) ? '<span class="small">No plate read here. Open it to find the plate on another camera.</span>' : '<span class="small">No plate read here</span>';
  const fin = a.finished ? '' : '<span class="tag candidate" title="Still in view: its speeds can change until it leaves">In view</span>';
  return `<article class="lv-alert" data-c="${c}" data-cam="${esc(a.cam)}" data-clip="${esc(a.clip)}" data-track="${a.track}" tabindex="0" role="button" aria-label="${esc(cam)}, ${Math.round(a.kmh)} km/h, open evidence">
    ${a.crop_url ? `<img src="${esc(a.crop_url)}" alt="" loading="lazy">` : '<div class="noimg"></div>'}
    <div><div class="kmh">${Math.round(a.kmh)} km/h <span class="small">${a.seconds_over} s over ${a.level === 2 ? s.fine_above_kmh : s.speed_limit_kmh}</span></div>
    <div class="small">${esc(cam)} at ${hms(a.T)}, ${esc(a.cls || 'vehicle')}</div><div>${plate}</div><div class="tags">${calibTag(a.calibration)}${fin}</div></div></article>`;
}
function renderAlerts() {
  const el = ctx.view.querySelector('#lw-alerts');
  if (!el) return;
  const s = ctx.store.settings;
  const all = [...live.alerts.values()].sort((p, q) => q.T - p.T);
  const viol = all.filter(isViolation);
  const watch = [...live.watch].sort((p, q) => q.T - p.T);
  const tabs = [['viol', 'Violations', viol.length], ['speed', 'Speed alerts', all.length], ['watch', 'Watchlist', watch.length]];
  ctx.view.querySelector('#lw-rail-tabs').innerHTML = tabs.map(([k, t, n]) => `<button type="button" role="tab" data-rail="${k}" aria-selected="${railTab === k}">${t} <b>${n}</b></button>`).join('');
  ctx.view.querySelector('#lw-help').textContent = {
    viol: `Over ${s.fine_above_kmh} km/h for ${s.min_seconds_over} measured seconds, judged on the final speeds once the vehicle has left. Only these become cases in Violations.`,
    speed: `Every vehicle over the ${s.speed_limit_kmh} km/h limit for ${s.min_seconds_over} seconds, raised while it is still in view. Most are under the ${s.fine_above_kmh} km/h fine threshold, so there are more alerts than violations.`,
    watch: 'Plates read live that match the watchlist within one character.',
  }[railTab];
  const ended = !live.running() ? `<div class="rail-ended"><p class="small">This session has ${live.state === 'ended' ? 'finished' : esc(live.state)}. Its results stay in every tab.</p><button class="btn sm" type="button" data-rerun>Run this setup again</button></div>` : '';
  let items;
  if (railTab === 'watch') items = watch.map((w) => `<article class="lv-alert" data-c="2" data-cam="${esc(w.cam)}" data-clip="${esc(live.alerts.get(`${w.cam}|${w.track}`)?.clip || '')}" data-track="${w.track}">
      ${w.crop ? `<img src="${esc(w.crop)}" alt="">` : '<div class="noimg"></div>'}<div><div class="kmh">Watchlist: <span class="plate">${esc(w.plate)}</span></div>
      <div class="small">${esc(ctx.store.camByName.get(w.cam)?.short || w.cam)} at ${hms(w.T)}, listed as ${esc(w.listed)}${w.note ? `, ${esc(w.note)}` : ''}</div></div></article>`);
  else items = (railTab === 'viol' ? viol : all).slice(0, 60).map((a) => alertCard(a, s));
  el.innerHTML = ended + (items.length ? items.join('') : `<p class="small">${railTab === 'viol' ? 'No violations yet.' : railTab === 'speed' ? 'No speed alerts yet.' : 'No watchlist sightings.'}</p>`);
}

// ---------------------------------------------------------------- demo mode
export default {
  id: 'wall', title: 'Video wall', deck: true, clockLabel: 'Camera time: NVR overlay where aligned, else file clock',
  async mount(c) {
    ctx = c;
    if (isLive()) return mountLive();
    ctx.view.innerHTML = `<div class="wall-shell">
      <div class="wall-bar">
        <div class="view-tabs" role="tablist" aria-label="Wall presets" id="wall-presets">${PRESETS.map((p, i) => `<button type="button" role="tab" data-preset="${i}" aria-selected="${i === 0}" tabindex="${i ? -1 : 0}"><span class="vt-l">${esc(p.name)}</span></button>`).join('')}</div>
        <div class="wall-tools">
          <fieldset class="seg"><legend class="sr-only">Grid size</legend><label><input type="radio" name="wall-grid" value="2" checked> 2 × 2</label><label><input type="radio" name="wall-grid" value="3"> 3 × 3</label></fieldset>
          <label class="check"><input type="checkbox" id="wall-boxes" checked> Boxes</label>
        </div>
      </div>
      <div class="wall-body">
        <div class="wall g2" id="wall" role="region" aria-label="Video wall"></div>
        <aside class="wall-rail" aria-label="Cameras">
          <h2 class="panel-h">Cameras</h2>
          <p class="small">Click a tile, then a camera, to change what it shows. Click a vehicle box for its evidence.</p>
          <input class="text" type="search" id="wall-filter" placeholder="Filter by camera or site" aria-label="Filter cameras">
          <div class="tile-pick" id="wall-cams"></div>
        </aside>
      </div></div>`;
    wallEl = ctx.view.querySelector('#wall');
    const v = ctx.view;
    v.querySelectorAll('input[name="wall-grid"]').forEach((r) => r.onchange = () => { layout = +r.value; build(tiles.map((t) => t.cam?.camera)); });
    v.querySelector('#wall-presets').onclick = (e) => {
      const b = e.target.closest('[data-preset]'); if (!b) return;
      v.querySelectorAll('#wall-presets [role="tab"]').forEach((x) => { x.setAttribute('aria-selected', String(x === b)); x.tabIndex = x === b ? 0 : -1; });
      const cams = presetCams(PRESETS[+b.dataset.preset]); layout = cams.length > 4 ? 3 : layout;
      v.querySelector(`input[name="wall-grid"][value="${layout}"]`).checked = true; build(cams);
    };
    v.querySelector('#wall-boxes').onchange = (e) => { boxesOn = e.target.checked; tiles.forEach((t) => { t.key = null; t.update(ctx.store.t, true); }); };
    v.querySelector('#wall-filter').oninput = (e) => renderList(e.target.value);
    v.querySelector('#wall-cams').onclick = (e) => { const b = e.target.closest('[data-cam]'); if (b) { tiles[focus]?.setCamera(b.dataset.cam); ctx.store.setTime(ctx.store.t); } };
    build(DEFAULT);
    renderList();
  },
  open(params) { if (isLive()) { if (params?.cameras?.length === 1 && liveTiles.has(params.cameras[0])) setSolo(params.cameras[0]); return; } if (params?.cameras) { const cams = params.cameras; layout = cams.length > 4 ? 3 : 2; ctx.view.querySelector(`input[name="wall-grid"][value="${layout}"]`).checked = true; build(cams); } },
  show() { if (isLive()) return; tiles.forEach((t) => t.update(ctx.store.t, true)); },
  hide() { tiles.forEach((t) => t.video.pause()); },
  onTime(t) { if (isLive()) return; tiles.forEach((tile) => tile.update(t)); if (!ctx.store.playing) renderList(ctx.view.querySelector('#wall-filter')?.value || ''); },
  onPlay() { if (isLive()) return; tiles.forEach((t) => t.update(ctx.store.t, true)); },
  drawStrip(g, W, H, x) {
    if (isLive()) return drawLiveStrip(g, W, H, x);
    const rows = tiles.filter((t) => t.cam);
    const rh = Math.max(3, Math.min(8, (H - 6) / Math.max(1, rows.length) - 2));
    rows.forEach((t, i) => {
      for (const k of t.cam.clips) {
        const s = sod(k.start), e = s + k.duration_s;
        g.fillStyle = k.basis === 'nvr_overlay' ? 'rgba(237,232,220,0.75)' : 'rgba(237,232,220,0.4)';
        g.fillRect(x(s), 4 + i * (rh + 2), Math.max(1, x(e) - x(s)), rh);
      }
    });
  },
};

function drawLiveStrip(g, W, H, x) {
  // analysed so far (bright) and the alerts on the session window
  const s = live.session, now = live.now() ?? s.T0;
  g.fillStyle = 'rgba(237,232,220,0.16)'; g.fillRect(x(s.T0), 4, Math.max(0, x(now) - x(s.T0)), H - 8);
  for (const a of live.alerts.values()) { g.fillStyle = a.level === 2 ? '#e5484d' : '#f28b82'; g.fillRect(x(a.T) - 1, 2, 3, H - 4); }
}
