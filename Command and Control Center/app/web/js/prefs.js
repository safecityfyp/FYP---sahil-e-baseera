// Operator display preferences, kept in this browser (localStorage). Changes are announced with a
// "prefs" window event so open tabs can react without a reload.
const KEY = 'sca-prefs';
const DEFAULTS = {
  linkFlash: true,        // map: flash a green road path when Re-ID links a vehicle between two live cameras
  blockColors: false,     // map: tint each block a light colour
  basemap: 'streets',     // map: 'streets' or 'imagery'
  heat: 'none',           // map: 'none' | 'traffic' | 'speeding'
  nav: 'side',            // section tabs: 'side' (side bar) or 'top' (header bar)
  bridgeLive: 0,          // Re-ID: automatic bridge hops in Live mode (off: they add look-alikes; your confirmed bridges apply)
  bridgeDemo: 0,          // ... in Demo mode
};
let cur = { ...DEFAULTS, ...(() => { try { return JSON.parse(localStorage.getItem(KEY) || '{}'); } catch { return {}; } })() };

export const bridgeHops = () => (new URLSearchParams(location.search).get('mode') === 'live' ? cur.bridgeLive : cur.bridgeDemo);
export const prefs = {
  get: (k) => cur[k],
  set(k, v) {
    cur = { ...cur, [k]: v };
    try { localStorage.setItem(KEY, JSON.stringify(cur)); } catch { /* private mode: keep it for this page */ }
    window.dispatchEvent(new CustomEvent('prefs', { detail: { key: k, value: v } }));
  },
};
