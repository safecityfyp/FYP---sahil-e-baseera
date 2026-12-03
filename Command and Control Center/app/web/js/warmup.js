// Warm-up screen for Live mode: shown while the GPU worker starts, driven by its real progress events.
//   import   PyTorch and CUDA start (no progress available: the GPU cells shimmer)
//   load     YOLO26m weights go onto the GPU (cells fill)
//   warm     each batch shape the session will use runs once (a burst per batch, sized by the batch)
//   connect  each camera feed decodes its first frame (its chip lights, road-paint dashes flow to the GPU)
// One cell per streaming multiprocessor of the actual GPU. Fades out to the app when the session is live.
import { esc, hms, reduceMotion } from './util.js';
import { live } from './live.js';

const STEPS = [
  ['import', 'Start PyTorch and CUDA'],
  ['load', 'Load the YOLO26m detector onto the GPU'],
  ['warm', 'Warm up the GPU for every batch size'],
  ['connect', 'Connect to the cameras'],
];
let el, timer, cells = [], lit = 0, off = null;

export function showWarmup(store) {
  const s = live.session;
  el = document.createElement('div');
  el.className = 'warmup';
  el.setAttribute('role', 'dialog');
  el.setAttribute('aria-modal', 'true');
  el.setAttribute('aria-labelledby', 'wu-title');
  const cams = s.cameras.map((c) => store.camByName.get(c)?.short || c);
  el.innerHTML = `<div class="wu-wrap">
    <header class="wu-head"><p class="wordmark">Safe City Anchorage</p>
      <h1 id="wu-title">Starting live analysis</h1>
      <p class="wu-meta">${s.cameras.length} cameras, ${hms(s.T0)} to ${hms(s.T0 + s.dur)}${s.rate > 1 ? `, played at ${s.rate}×` : ', real time'}</p></header>
    <div class="wu-body">
      <section class="wu-gpu" aria-label="GPU">
        <div class="wu-die"><div class="wu-die-head"><span class="wu-gpu-name" id="wu-gpu">GPU 1</span><span class="wu-gpu-spec" id="wu-spec"></span></div>
          <div class="wu-cells" id="wu-cells" data-phase="import"></div>
          <div class="wu-vram"><span>Video memory</span><div class="wu-bar"><i id="wu-vram"></i></div><output id="wu-vram-t">–</output></div></div>
        <div class="wu-lanes" id="wu-lanes">${cams.map((c, i) => `<div class="wu-lane" data-i="${i}"><span class="wu-dash" aria-hidden="true"></span><span class="wu-cam">${esc(c)}</span></div>`).join('')}</div>
      </section>
      <section class="wu-side">
        <ol class="wu-steps" id="wu-steps">${STEPS.map(([k, t]) => `<li data-k="${k}"><span class="wu-mark" aria-hidden="true"></span><span class="wu-t">${esc(t)}</span><span class="wu-sub"></span><span class="wu-time"></span></li>`).join('')}</ol>
        <p class="wu-clock"><output id="wu-elapsed">0:00</output><span>Usually about 10 seconds on this PC, longer while batch jobs share it. The worker runs the same detector and tracker as the batch pipeline.</span></p>
        <p class="wu-live" id="wu-live" aria-live="polite"></p>
      </section>
    </div></div>`;
  document.body.append(el);
  const t0 = performance.now() - (s.elapsed || 0) * 1000;
  timer = setInterval(() => {
    const e = (performance.now() - t0) / 1000;
    el.querySelector('#wu-elapsed').textContent = `${Math.floor(e / 60)}:${String(Math.floor(e % 60)).padStart(2, '0')}`;
  }, 250);
  for (const st of Object.values(s.stages || {})) apply(st, true);
  if (!s.stages || !Object.keys(s.stages).length) apply({ key: 'import' }, true);
  off = live.on((e) => {
    if (e.ev === 'stage') apply(e);
    else if (e.ev === 'started') finish(e);
    else if (e.ev === 'state' && !['starting', 'running'].includes(e.state)) fail(e.state);
  });
}

function buildCells(n) {
  const box = el.querySelector('#wu-cells');
  if (cells.length === n) return;
  box.innerHTML = Array.from({ length: n }, () => '<i></i>').join('');
  box.style.setProperty('--cols', String(Math.ceil(Math.sqrt(n * 2.6))));
  cells = [...box.children];
}
function fill(frac) {
  const want = Math.round(cells.length * Math.min(1, frac));
  for (let i = lit; i < want; i++) { const c = cells[i]; c.classList.add('on'); c.style.transitionDelay = reduceMotion.matches ? '0ms' : `${(i - lit) * 12}ms`; }
  lit = Math.max(lit, want);
}
function burst(size) {
  if (reduceMotion.matches || !cells.length) return;
  const k = Math.max(4, Math.round(cells.length * size / 16));
  for (let j = 0; j < k; j++) {
    const c = cells[Math.floor(Math.random() * cells.length)];
    c.classList.remove('hot'); void c.offsetWidth; c.classList.add('hot');
  }
}
function stepState(key, state, sub, t) {
  const li = el.querySelector(`li[data-k="${key}"]`);
  if (!li) return;
  const order = STEPS.findIndex(([k]) => k === key);
  el.querySelectorAll('#wu-steps li').forEach((x, i) => { if (i < order && x.dataset.state !== 'done') x.dataset.state = 'done'; });
  li.dataset.state = state;
  if (sub != null) li.querySelector('.wu-sub').textContent = sub;
  if (t != null) li.querySelector('.wu-time').textContent = `${t.toFixed(0)} s`;
}

function apply(e, initial = false) {
  if (!el) return;
  const box = el.querySelector('#wu-cells');
  if (e.sms) {
    if (cells.length !== e.sms) { cells = []; lit = 0; buildCells(e.sms); }
    el.querySelector('#wu-gpu').textContent = e.gpu;
    el.querySelector('#wu-spec').textContent = `GPU 1, ${e.sms} streaming multiprocessors, ${(e.vram_mb / 1024).toFixed(0)} GB`;
  }
  if (e.mem_mb != null && e.vram_mb) {
    el.querySelector('#wu-vram').style.width = `${Math.min(100, (100 * e.mem_mb) / e.vram_mb)}%`;
    el.querySelector('#wu-vram-t').textContent = `${(e.mem_mb / 1024).toFixed(1)} of ${(e.vram_mb / 1024).toFixed(0)} GB`;
  }
  switch (e.key) {
    case 'import':
      if (!cells.length) buildCells(70);
      box.dataset.phase = 'import';
      stepState('import', 'active', 'Python, PyTorch and the CUDA runtime load in the worker process');
      break;
    case 'load':
      box.dataset.phase = 'load';
      stepState('import', 'done', null, e.t);
      stepState('load', 'active', `${e.gpu}`);
      fill(0.35);
      break;
    case 'warm':
      box.dataset.phase = 'warm';
      if (e.i === 0) stepState('load', 'done', null, e.t);
      stepState('warm', e.i >= e.n ? 'done' : 'active', e.i >= e.n ? `${e.n} batch shapes ready` : `Batch of ${e.batch} frames, ${e.i + 1} of ${e.n}`, e.i >= e.n ? e.t : null);
      fill(0.35 + 0.65 * (e.i / e.n));
      if (!initial && e.batch) burst(e.batch);
      break;
    case 'connect': {
      box.dataset.phase = 'connect';
      stepState('warm', 'done');
      stepState('connect', 'active', `${e.i} of ${e.n} feeds decoding`);
      fill(1);
      const ready = new Set(e.ready || []);
      const names = live.session.cameras;
      el.querySelectorAll('.wu-lane').forEach((ln) => ln.classList.toggle('on', ready.has(names[+ln.dataset.i])));
      break;
    }
    default: break;
  }
}

function finish(e) {
  if (!el) return;
  stepState('connect', 'done', 'All feeds connected', e.ready_after);
  el.querySelectorAll('.wu-lane').forEach((ln) => ln.classList.add('on'));
  fill(1);
  el.querySelector('#wu-cells').dataset.phase = 'live';
  el.querySelector('#wu-live').textContent = `Live after ${e.ready_after != null ? `${e.ready_after.toFixed(0)} s` : 'start-up'}. Opening the cameras…`;
  setTimeout(close, reduceMotion.matches ? 300 : 1400);
}
function fail(state) {
  if (!el) return;
  el.querySelector('#wu-live').textContent = state === 'failed' ? 'The worker failed to start. Sources and settings shows its log.' : `The session ${state}.`;
  setTimeout(close, 2500);
}
function close() {
  if (!el) return;
  clearInterval(timer);
  off?.();
  const node = el;
  el = null;
  node.classList.add('out');
  setTimeout(() => node.remove(), reduceMotion.matches ? 0 : 450);
}
