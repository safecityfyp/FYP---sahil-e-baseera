// Fetch helpers. In Live mode every data request carries live=1 and is never cached, so each tab reads
// the live session through the same endpoints it uses in Demo mode.
const cache = new Map();
const LIVE_AWARE = new Set(['/api/boxes', '/api/track', '/api/violations', '/api/stats', '/api/plates', '/api/watchlist', '/api/search/track', '/api/status', '/api/reid/trail', '/api/reid/links', '/api/case/plates']);
export const MODE = new URLSearchParams(location.search).get('mode') === 'live' ? 'live' : (new URLSearchParams(location.search).get('mode') === 'demo' ? 'demo' : null);
export const isLive = () => MODE === 'live';

export async function get(path, params = {}, { fresh = false } = {}) {
  if (isLive() && LIVE_AWARE.has(path)) { params = { ...params, live: 1 }; fresh = true; }
  const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v != null && v !== '')).toString();
  const url = qs ? `${path}?${qs}` : path;
  if (!fresh && cache.has(url)) return cache.get(url);
  const p = fetch(url).then(async (r) => {
    const body = await r.json().catch(() => ({}));
    if (!r.ok) { const e = new Error(body.error || `HTTP ${r.status}`); e.status = r.status; e.body = body; throw e; }
    return body;
  });
  if (!fresh) { cache.set(url, p); p.catch(() => cache.delete(url)); }
  return p;
}

export async function post(path, body) {
  if (isLive() && ['/api/review', '/api/anpr', '/api/watchlist', '/api/reid/confirm', '/api/plate/verify'].includes(path)) body = { ...body, live: 1 };
  const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const res = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(res.error || `HTTP ${r.status}`); e.status = r.status; e.body = res; throw e; }
  return res;
}

export const videoUrl = (camera, clip, t0, dur) => `/api/video?${new URLSearchParams({ camera, clip, t0: t0.toFixed(3), dur: dur.toFixed(3) })}`;
export const frameUrl = (camera, clip, t, w = 640) => `/api/frame.jpg?${new URLSearchParams({ camera, clip, t: t.toFixed(3), w })}`;
export const forget = (prefix) => { for (const k of cache.keys()) if (k.startsWith(prefix)) cache.delete(k); };
