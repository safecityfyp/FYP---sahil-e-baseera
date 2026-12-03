export const $ = (id) => document.getElementById(id);
export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
export const pad = (n) => String(n).padStart(2, '0');
export const hms = (s) => { s = Math.round(s); return `${pad(Math.floor(s / 3600) % 24)}:${pad(Math.floor(s / 60) % 60)}:${pad(((s % 60) + 60) % 60)}`; };
export const hm = (s) => `${pad(Math.floor(s / 3600) % 24)}:${pad(Math.floor(s / 60) % 60)}`;
/** seconds of day from "2026-10-09T16:45:51.542" (camera or file clock, PKT, no zone) */
export const sod = (iso) => { const m = /T(\d\d):(\d\d):(\d\d(?:\.\d+)?)/.exec(iso || ''); return m ? +m[1] * 3600 + +m[2] * 60 + +m[3] : null; };
export const timeOf = (iso) => (iso ? iso.slice(11, 19) : '');
export const shortCam = (c) => String(c || '').replace(/-(D|CH)0*(\d+)$/, (_, a, b) => `-${a}${b}`);
export const CLASS_LABEL = { car: 'Car', motorcycle: 'Motorcycle', bus: 'Bus', truck: 'Truck', vehicle: 'Vehicle' };
export const CLASS_VAR = { car: '--c-car', motorcycle: '--c-motorcycle', bus: '--c-bus', truck: '--c-truck' };
export const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const DIRS = ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW'];
export const compass = (deg) => DIRS[Math.round((((deg % 360) + 360) % 360) / 22.5) % 16];
export const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)');

export function speedClass(v, s) { if (v == null) return null; return v > s.fine_above_kmh ? 2 : v > s.speed_limit_kmh ? 1 : 0; }

const CAL_HELP = {
  none: 'This camera has no speed calibration, so it measures no speeds.',
  notgps: 'Calibrated automatically from the sizes of passing vehicles and never compared with the GPS test drive. Its speeds raise alerts and open cases, but a fine needs a GPS-checked calibration.',
  ok: 'Calibration checked against the GPS test drive. Its speeds can support a fine.',
  low: 'Calibrated from few vehicles: speeds can be off by 10 km/h or more. Alerts only, no fines.',
};
export function calibTag(status) {
  const t = (k, cls, text) => `<span class="tag ${cls}" title="${esc(CAL_HELP[k])}">${text}</span>`;
  if (!status || status === 'unverified') return t('none', 'nodata', 'Not calibrated');
  if (status === 'ok_not_gps_checked') return t('notgps', 'nodata', 'Calibrated, not GPS-checked');
  if (status.startsWith('ok')) return t('ok', 'verified', `Calibrated, GPS-checked${status.includes('clamped') ? ', scale adjusted' : ''}`);
  if (status.startsWith('low_traffic')) return t('low', 'nodata', 'Low-confidence calibration');
  return `<span class="tag nodata">${esc(status)}</span>`;
}

let tipEl;
export function showTip(html, clientX, clientY) {
  if (!tipEl) { tipEl = document.createElement('div'); tipEl.className = 'viz-tip'; document.body.append(tipEl); }
  tipEl.innerHTML = html; tipEl.hidden = false;
  const w = tipEl.offsetWidth, h = tipEl.offsetHeight;
  let x = clientX + 14, y = clientY - h - 10;
  if (x + w > innerWidth - 8) x = clientX - w - 14;
  if (y < 8) y = clientY + 16;
  tipEl.style.left = `${x}px`; tipEl.style.top = `${y}px`;
}
export function hideTip() { if (tipEl) tipEl.hidden = true; }

export function el(tag, attrs = {}, html) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') e.className = v; else if (k === 'dataset') Object.assign(e.dataset, v); else e.setAttribute(k, v);
  }
  if (html != null) e.innerHTML = html;
  return e;
}
