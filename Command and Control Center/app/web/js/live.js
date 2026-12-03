// Live mode client: one poller for the whole app. It keeps the session summary, drives the app clock from
// the worker's camera time, and hands every event to the tabs that subscribed (wall tiles, map, desk...).
import { get, post } from './api.js';

export const live = {
  session: null, stats: null, alerts: new Map(), watch: [], state: 'none',
  subs: new Set(),
  on(fn) { this.subs.add(fn); return () => this.subs.delete(fn); },
  emit(e) { for (const f of this.subs) { try { f(e); } catch (err) { console.error(err); } } },
  /** camera time now, extrapolated from the last stats event (received time, so remote clocks don't matter) */
  now() {
    if (!this.stats) return this.session?.T0 ?? null;
    if (this.state !== 'running') return this.stats.T;
    return this.stats.T + Math.min(1.5, (performance.now() - this.statsAt) / 1000) * (this.session?.rate || 1);
  },
  running() { return ['starting', 'running', 'stopping'].includes(this.state); },
};
let seq = 0, polling = false, store = null;

export async function attach(st) {
  store = st;
  const s = await get('/api/live/status', {}, { fresh: true });
  if (!s.session) return null;
  setSession(s.session);
  if (!polling) poll();
  requestAnimationFrame(clock);
  return live.session;
}

function setSession(s) {
  live.session = s; live.state = s.state; live.stats = s.stats; live.statsAt = performance.now();
  live.alerts = new Map((s.alerts || []).map((a) => [a.id, a]));
  live.watch = s.watch_hits || [];
}

async function poll() {
  polling = true;
  while (live.session) {
    let r;
    try { r = await get('/api/live/poll', { since: seq, session: live.session.id }, { fresh: true }); }
    catch { await new Promise((ok) => setTimeout(ok, 1500)); continue; }
    if (r.state === 'replaced') { location.reload(); return; }
    seq = r.seq;
    for (const e of r.events) handle(e);
    if (r.state !== live.state) { live.state = r.state; live.emit({ ev: 'state', state: r.state }); }
    if (!live.running()) { await new Promise((ok) => setTimeout(ok, 5000)); }   // session over: keep its data, poll slowly
  }
  polling = false;
}

function handle(e) {
  switch (e.ev) {
    case 'stats': live.stats = e; live.statsAt = performance.now(); break;
    case 'alert': live.alerts.set(e.id, { ...(live.alerts.get(e.id) || {}), ...e }); break;
    case 'watch': live.watch.push(e); break;
    case 'stage': live.session.stage = e.text; live.session.stages = { ...(live.session.stages || {}), [e.key || 'other']: e }; break;
    case 'started': live.state = 'running'; live.session.stage = null; break;
    case 'state': live.state = e.state; live.session.error = e.error; break;
    default: break;
  }
  live.emit(e);
}

let lastSet = 0;
function clock(now) {
  if (store && now - lastSet > 200) {
    lastSet = now;
    const t = live.now();
    if (t != null) store.setTime(t, 'live');
  }
  requestAnimationFrame(clock);
}

export async function stopLive() { await post('/api/live/stop', {}); }

/** The setup a session was started with, to start it again (same cameras, window, speed and models). */
export function setupOf(s) {
  return { cameras: s.cameras, T0: s.T0, dur: s.dur, rate: s.rate, models: Object.fromEntries((s.camera_info || []).map((c) => [c.camera, c.models]).filter(([, m]) => m)) };
}
/** Start a session's setup (or a saved setup) again and reload into Live mode, so the warm-up screen shows. */
export async function rerunLast(session = live.session) {
  await post('/api/live/start', session?.cameras && session.camera_info ? setupOf(session) : session);
  location.href = '/?mode=live#wall';
  if (location.search === '?mode=live') location.reload();
}

/** When the 9 Oct test car (verified identity M00, grey Cultus) passes each camera, camera time. */
let cultusP = null;
export function cultusTimes() {
  cultusP ??= get('/api/montage', { id: 'M00' }).then((m) => {
    const out = new Map();
    for (const s of m.segments || []) {
      const x = /T(\d\d):(\d\d):(\d\d(?:\.\d+)?)/.exec(s.ordering_time || '');
      if (x && s.clock_basis === 'aligned_overlay' && !out.has(s.camera)) out.set(s.camera, +x[1] * 3600 + +x[2] * 60 + +x[3]);
    }
    return out;
  }).catch(() => new Map());
  return cultusP;
}
