// Start screen: choose Demo (replay of 9 Oct with the precomputed analysis) or Live (process camera feeds
// online). Live leads to a setup page: time window, cameras, and a load check against what this PC sustains.
import { get, post } from './api.js';
import { esc, hms, sod } from './util.js';
import { cultusTimes, rerunLast, setupOf } from './live.js';

const FPS = 5;
const SPEED_CAMS = ['C3-D01', 'C3-D02', 'C4-D03', 'A2-D06', 'A2-D08', 'A4-CH2'];
let store, root, cap, cultus, sel, T0 = 17 * 3600, DUR = 1800, RATE = 1, lastSession = null;
const models = new Map();   // camera -> { speed, plates: 'on' | 'alerts' | 'off', reid }

const go = (mode, hash) => {
  const url = `/?mode=${mode}#${hash}`;
  if (location.pathname + location.search === `/?mode=${mode}`) { location.hash = hash; location.reload(); }   // only the hash differs: reload to boot the mode
  else location.href = url;
};
const inWindow = (c) => c.clips.some((k) => { const s = sod(k.start); return s < T0 + DUR && s + k.duration_s > T0 + 2; });
const hasSpeed = (c) => c.calibration?.status && c.calibration.status !== 'unverified';
// best for plates: the main gate's counting camera and every camera the survey rates "High ANPR"
const bestPlates = (c) => /High/.test(c.anpr || '') || c.camera === 'A4-CH2';
const PLATE_TEXT = { on: 'Every vehicle', alerts: 'Speed alerts only', off: 'Off' };
function modelOf(cam) {
  if (!models.has(cam)) { const c = store.camByName.get(cam); models.set(cam, { speed: !!hasSpeed(c), plates: bestPlates(c) ? 'on' : 'alerts', reid: true, helmet: true }); }
  return models.get(cam);
}
const cultusIn = (cam) => { const t = cultus.get(cam); return t != null && t >= T0 && t < T0 + DUR ? t : null; };
const hhmm = (s) => `${String(Math.floor(s / 3600)).padStart(2, '0')}:${String(Math.floor(s / 60) % 60).padStart(2, '0')}`;

export async function showModeScreen(st, { setup = false } = {}) {
  store = st;
  document.getElementById('app').hidden = true;
  root = document.createElement('div');
  root.className = 'mode-screen';
  document.body.append(root);
  const s = await get('/api/live/status', {}, { fresh: true });
  cap = s.capacity;
  lastSession = s.session || s.last_setup;      // the server keeps the last setup across restarts
  sel = new Set(store.cameras.filter((cm) => SPEED_CAMS.includes(cm.camera) && inWindow(cm)).map((cm) => cm.camera));
  if (setup) return renderSetup();
  renderChooser(s.session);
  cultusTimes();             // warm it for the setup page
}

function renderChooser(session) {
  const running = session && ['starting', 'running'].includes(session.state);
  const done = session && !running;
  const last = session || lastSession;
  root.innerHTML = `<div class="ms-wrap">
    <header class="ms-head"><p class="wordmark">Safe City Anchorage</p><p class="place">Naval Anchorage, Islamabad</p></header>
    <h1 class="ms-title">How should the system run?</h1>
    <div class="ms-options">
      <section class="ms-opt" aria-labelledby="ms-demo-h">
        <h2 id="ms-demo-h">Demo</h2>
        <p class="lead">Replay of 9 October 2026 with the analysis already done. Opens instantly.</p>
        <ul><li>59 recordings tracked frame by frame, speeds on every calibrated camera</li>
          <li>Re-ID index of 48,822 vehicles and 60 verified identities</li>
          <li>Plates read in batch on the gate and plate cameras</li></ul>
        <p class="small">Every tab works on the stored results; the replay clock can be scrubbed to any moment.</p>
        <button class="btn primary" type="button" data-demo>Open demo</button>
      </section>
      <section class="ms-opt" aria-labelledby="ms-live-h">
        <h2 id="ms-live-h">Live</h2>
        <p class="lead">The cameras you choose are processed as their frames arrive. Nothing is precomputed.</p>
        <ul><li>Vehicles detected and tracked on the GPU, speed measured every second</li>
          <li>Speed alerts, plates read as vehicles leave the frame, Re-ID index built as they pass</li>
          <li>Map, wall, violations, search, statistics and sources all follow the live session</li></ul>
        <p class="small">The 9 Oct recordings stand in for camera streams and arrive at real-time pace. About ${Math.floor(cap.fps_per_gpu / FPS)} cameras keep up on this PC.</p>
        ${running ? `<div class="ms-running"><span class="lv-dot on" aria-hidden="true"></span><span>A live session is running: ${session.cameras.length} cameras, ${hms(session.T0)} window, started ${esc(session.started_at.slice(11, 16))}.</span></div>
          <div class="ms-actions"><button class="btn primary" type="button" data-join>Join the live session</button><button class="btn" type="button" data-setup>Set up a new one</button></div>`
        : `${done ? `<p class="small">The last live session (${session.cameras.length} cameras, ${hms(session.T0)}) has ${esc(session.state)}. Its results stay viewable.</p>` : ''}
          ${!session && last ? `<p class="small">Last setup: ${last.cameras.length} cameras from ${hms(last.T0)} for ${Math.round(last.dur / 60)} min.</p>` : ''}
          <div class="ms-actions">${last ? '<button class="btn primary" type="button" data-rerun>Run the last setup again</button><button class="btn" type="button" data-setup>Set up live</button>' : '<button class="btn primary" type="button" data-setup>Set up live</button>'}${done ? '<button class="btn" type="button" data-join>View the last session</button>' : ''}</div>`}
      </section>
    </div>
    <p class="small ms-foot">You can switch at any time with Demo and Live in the header bar.</p></div>`;
  root.querySelector('[data-demo]').onclick = () => go('demo', 'map');
  root.querySelector('[data-setup]')?.addEventListener('click', renderSetup);
  root.querySelector('[data-join]')?.addEventListener('click', () => go('live', 'wall'));
  root.querySelector('[data-rerun]')?.addEventListener('click', async (e) => { e.target.disabled = true; e.target.textContent = 'Starting…'; await rerunLast(last); });
  lastSession = last;
}

// ---------------------------------------------------------------- live setup
async function renderSetup() {
  cultus = await cultusTimes();
  root.innerHTML = `<div class="ms-wrap ms-setup">
    <header class="ms-head"><button class="btn" type="button" data-back>Back</button><div><p class="wordmark">Set up live analysis</p><p class="place">Choose the time window and the cameras to process</p></div></header>
    <div class="ms-grid">
      <section class="ms-panel" aria-labelledby="ms-w-h">
        <h2 id="ms-w-h" class="panel-h">Window</h2>
        <div class="lv-row"><label for="lv-t0">Start at</label><input class="text" type="time" id="lv-t0" value="${hhmm(T0)}" min="16:00" max="20:00" step="60">
          <label for="lv-dur">for</label><select class="text" id="lv-dur"><option value="600">10 min</option><option value="1200">20 min</option><option value="1800">30 min</option></select></div>
        <fieldset class="seg"><legend class="sr-only">Playback speed</legend><label><input type="radio" name="lv-rate" value="1"> Real time</label><label><input type="radio" name="lv-rate" value="2"> 2×</label><label><input type="radio" name="lv-rate" value="4"> 4×</label></fieldset>
        <p class="small">The test drive (grey Cultus) runs from 16:59 to 17:42.</p>
        <h2 class="panel-h">Cameras</h2>
        <div class="ms-presets">
          <button class="btn" type="button" data-set="cultus">Cultus route, speed cameras</button>
          <button class="btn" type="button" data-set="speed">All speed cameras</button>
          <button class="btn" type="button" data-set="gates">Gates and plate cameras</button>
          <button class="btn" type="button" data-set="route">Whole Cultus route</button>
          <button class="btn" type="button" data-set="none">Clear</button>
          ${lastSession ? '<button class="btn" type="button" data-last>Use the last setup</button>' : ''}
        </div>
        <input class="text" type="search" id="lv-filter" placeholder="Filter by camera or site" aria-label="Filter cameras">
        <div class="lv-cams ms-cams" id="lv-cams"></div>
      </section>
      <section class="ms-panel lv-ready" aria-labelledby="ms-r-h">
        <div class="lv-ready-h"><h2 id="ms-r-h">Ready to start</h2><span class="small" id="lv-when"></span></div>
        <div class="ms-models" id="lv-models"></div>
        <div class="lv-load" id="lv-load" aria-live="polite"></div>
        <p class="small">The worker needs about 10 seconds to load the detector, warm up the GPU and connect to every camera. Then the app opens in Live mode on the video wall.</p>
        <button class="btn primary" type="button" id="lv-start">Start live analysis</button>
      </section>
    </div></div>`;
  root.querySelector('[data-back]').onclick = async () => renderChooser((await get('/api/live/status', {}, { fresh: true })).session);
  root.querySelector('#lv-t0').onchange = (e) => { const [h, m] = e.target.value.split(':').map(Number); T0 = h * 3600 + m * 60; renderCams(); };
  const dur = root.querySelector('#lv-dur'); dur.value = String(DUR); dur.onchange = () => { DUR = +dur.value; renderCams(); };
  root.querySelectorAll('input[name="lv-rate"]').forEach((r) => { r.checked = +r.value === RATE; r.onchange = () => { RATE = +r.value; renderLoad(); }; });
  root.querySelector('#lv-filter').oninput = renderCams;
  root.querySelector('#lv-cams').onchange = (e) => { const i = e.target.closest('input'); if (!i) return; i.checked ? sel.add(i.value) : sel.delete(i.value); renderLoad(); };
  root.querySelectorAll('[data-set]').forEach((b) => b.onclick = () => {
    const cams = store.cameras.filter(inWindow), k = b.dataset.set;
    const pick = { none: () => false, speed: hasSpeed, route: (c) => cultusIn(c.camera) != null, cultus: (c) => cultusIn(c.camera) != null && hasSpeed(c),
      gates: bestPlates }[k];
    sel = new Set(cams.filter(pick).map((c) => c.camera).slice(0, 24));
    renderCams();
  });
  root.querySelector('#lv-start').onclick = start;
  root.querySelector('[data-last]')?.addEventListener('click', () => {
    const L = lastSession.camera_info ? setupOf(lastSession) : lastSession;
    T0 = L.T0; DUR = L.dur; RATE = L.rate; sel = new Set(L.cameras);
    models.clear(); for (const [c, m] of Object.entries(L.models)) models.set(c, { ...m });
    renderSetup();
  });
  renderCams();
}

function renderCams() {
  const q = (root.querySelector('#lv-filter')?.value || '').trim().toLowerCase();
  for (const c of [...sel]) if (!inWindow(store.camByName.get(c))) sel.delete(c);
  const list = store.cameras.filter((c) => c.clips.length && (!q || `${c.short} ${c.site_id} ${c.site_name}`.toLowerCase().includes(q)))
    .sort((a, b) => (inWindow(b) - inWindow(a)) || a.camera.localeCompare(b.camera));
  root.querySelector('#lv-cams').innerHTML = list.map((c) => {
    const on = inWindow(c), cu = cultusIn(c.camera);
    const tags = !on ? '<span class="ms-tag none">No footage in this window</span>'
      : [bestPlates(c) ? '<span class="ms-tag plate" title="Main gate or a survey &quot;High ANPR&quot; camera: plates are large and sharp enough to read every passing vehicle">Best for plates</span>' : '',
        hasSpeed(c) ? `<span class="ms-tag speed" title="Calibration ${esc(c.calibration.status)}">Speed${c.calibration.status.startsWith('ok_not') || c.calibration.status.includes('unverified') ? ', not GPS-checked' : ''}</span>` : '<span class="ms-tag none">No speed calibration</span>',
        cu != null ? `<span class="ms-tag cultus">Cultus ${hms(cu)}</span>` : ''].join('');
    return `<label class="lv-cam ${on ? '' : 'off'}"><input type="checkbox" value="${esc(c.camera)}" ${sel.has(c.camera) ? 'checked' : ''} ${on ? '' : 'disabled'}>
      <span class="id">${esc(c.short)}</span><span class="site">${esc(c.site_id ?? '')} ${esc(c.site_name ?? '')}</span><span class="meta">${tags}</span></label>`;
  }).join('');
  renderLoad();
}

function renderLoad() {
  const n = sel.size, demand = n * FPS * RATE, capacity = cap.fps_per_gpu, load = demand / capacity;
  let level = 'ok', msg;
  if (!n) msg = 'Pick the cameras to process.';
  else if (load <= 0.7) msg = 'Keeps up. Expect about 1 s from frame to boxes on screen.';
  else if (load <= 1) msg = 'Close to the limit. In busy traffic the delay may build by a few seconds, then recover.';
  else { level = 'behind'; msg = `More than this PC can keep up with. The delay grows by about ${Math.round(60 * (1 - capacity / demand))} s for every minute of video. Remove ${Math.ceil(n - capacity / (FPS * RATE))} camera(s) or lower the speed to stay live.`; }
  const el = root.querySelector('#lv-load');
  el.dataset.level = level;
  el.innerHTML = `<div class="lv-meter" role="meter" aria-valuemin="0" aria-valuemax="${capacity}" aria-valuenow="${demand}" aria-label="Processing load"><span style="width:${Math.min(100, load * 100)}%"></span></div>
    <p><strong>${n} camera${n === 1 ? '' : 's'} × ${FPS * RATE} frames/s = ${demand} frames/s</strong> of about ${Math.round(capacity)} this PC sustains.</p>
    <p class="lv-msg">${esc(msg)}</p><p class="small">Capacity ${esc(cap.basis || '')}. Batch jobs running on this PC lower it.</p>`;
  renderModels();
  root.querySelector('#lv-when').textContent = `${hms(T0)} to ${hms(T0 + DUR)}${RATE > 1 ? `, played at ${RATE}×` : ', real time'}`;
  root.querySelector('#lv-start').disabled = !n;
}

// Which models run on which camera. Detection and tracking always run; they feed everything else.
function renderModels() {
  const cams = [...sel].map((c) => store.camByName.get(c)).filter(Boolean);
  const el = root.querySelector('#lv-models');
  if (!cams.length) { el.innerHTML = '<p class="small">No cameras picked yet.</p>'; return; }
  const every = cams.filter((c) => modelOf(c.camera).plates === 'on').length;
  el.innerHTML = `<table class="data ms-mtable"><caption class="sr-only">Models per camera</caption>
    <thead><tr><th scope="col">Camera</th><th scope="col">Speed</th><th scope="col">Plates (ANPR)</th><th scope="col">Re-ID</th><th scope="col">Helmet</th></tr></thead>
    <tbody>${cams.map((c) => { const m = modelOf(c.camera), sp = hasSpeed(c); return `<tr data-cam="${esc(c.camera)}">
      <th scope="row">${esc(c.short)}${bestPlates(c) ? ' <span class="ms-tag plate small-tag">Best for plates</span>' : ''}</th>
      <td><label class="sw"><input type="checkbox" data-m="speed" ${m.speed ? 'checked' : ''} ${sp ? '' : 'disabled'}><span>${sp ? (m.speed ? 'On' : 'Off') : 'No calibration'}</span></label></td>
      <td><select class="text" data-m="plates" aria-label="Plate reading on ${esc(c.short)}">${Object.entries(PLATE_TEXT).map(([k, t]) => `<option value="${k}" ${m.plates === k ? 'selected' : ''}>${t}</option>`).join('')}</select></td>
      <td><label class="sw"><input type="checkbox" data-m="reid" ${m.reid ? 'checked' : ''}><span>${m.reid ? 'On' : 'Off'}</span></label></td>
      <td><label class="sw"><input type="checkbox" data-m="helmet" ${m.helmet !== false ? 'checked' : ''}><span>${m.helmet !== false ? 'On' : 'Off'}</span></label></td></tr>`; }).join('')}</tbody></table>
    <p class="small">Detection and tracking (YOLO26m, TrackTrack) run on every camera. Helmet checks run on motorcycles only, on the GPU, and cost little. Plate reading costs about 1 CPU core-second per vehicle; ${every ? `${every} camera${every === 1 ? '' : 's'} read every passing vehicle, the rest only vehicles with a speed alert` : 'only vehicles with a speed alert are read'}. An operator can still read any vehicle's plate from its evidence.</p>`;
  el.onchange = (e) => {
    const i = e.target.closest('[data-m]'); if (!i) return;
    const m = modelOf(i.closest('tr').dataset.cam);
    m[i.dataset.m] = i.type === 'checkbox' ? i.checked : i.value;
    renderModels();
  };
}

async function start() {
  const btn = root.querySelector('#lv-start');
  btn.disabled = true; btn.textContent = 'Starting…';
  try {
    await post('/api/live/start', { cameras: [...sel], T0, dur: DUR, rate: RATE, models: Object.fromEntries([...sel].map((c) => [c, modelOf(c)])) });
    go('live', 'wall');
  } catch (e) {
    btn.disabled = false; btn.textContent = 'Start live analysis';
    root.querySelector('#lv-load .lv-msg').textContent = e.message;
  }
}
