// Tab 5: statistics from data/v1 aggregates and the navspeed results. Every chart has a legend or
// title naming its series, hover tooltips, and a table view.
import { get, isLive } from '../api.js';
import { esc, hm, sod, css, showTip, hideTip, CLASS_LABEL } from '../util.js';

const CLASSES = ['car', 'motorcycle', 'bus', 'truck'];   // fixed order = fixed colours
let ctx, D;
const color = (c) => css(`--c-${c}`);

function legend(items) { return `<div class="legend">${items.map(([c, l]) => `<span><i style="background:${c}"></i>${esc(l)}</span>`).join('')}</div>`; }
function table(head, rows) { return `<details style="margin-top:10px"><summary class="small" style="cursor:pointer">Show as a table</summary><div class="table-wrap" style="margin-top:8px;max-height:280px"><table class="data"><thead><tr>${head.map((h, i) => `<th class="${i ? 'num' : ''}">${esc(h)}</th>`).join('')}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((v, i) => `<td class="${i ? 'num' : ''}">${esc(v)}</td>`).join('')}</tr>`).join('')}</tbody></table></div></details>`; }
function hover(svg) {
  svg.addEventListener('mousemove', (e) => { const t = e.target.closest('[data-tip]'); if (t) showTip(t.dataset.tip, e.clientX, e.clientY); else hideTip(); });
  svg.addEventListener('mouseleave', hideTip);
}

function niceStep(raw) { const p = 10 ** Math.floor(Math.log10(raw)); const f = raw / p; return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * p; }
function roundTop(x, y, w, h, r) { r = Math.max(0, r); return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`; }

function gates() {
  const g = [...D.gates].sort((a, b) => b.tracks_per_covered_hour - a.tracks_per_covered_hour);
  const W = 1100, rowH = 34, L = 190, R = 70, H = g.length * rowH + 10;
  const vmax = Math.max(...g.map((r) => r.tracks_per_covered_hour));
  const x = (v) => L + (W - L - R) * (v / vmax);
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Tracks per covered hour at each gate, by vehicle class">`;
  g.forEach((r, i) => {
    const yy = 6 + i * rowH, hrs = r.covered_seconds / 3600;
    s += `<text x="0" y="${yy + 17}" fill="var(--paint)" style="fill:var(--paint);font-weight:700">${esc(r.site_id)}</text><text x="44" y="${yy + 17}">${esc(r.counting_camera)}</text>`;
    let acc = 0;
    const counts = { car: r.car_count, motorcycle: r.motorcycle_count, bus: r.bus_count, truck: r.truck_count };
    const tipTxt = `<strong>${esc(r.site_id)}</strong> via ${esc(r.counting_camera)}<br>${r.tracks_per_covered_hour.toFixed(0)} tracks per covered hour<br>${CLASSES.map((c) => `<span class="k">${CLASS_LABEL[c]}</span> ${counts[c]}`).join('<br>')}<br><span class="k">Covered</span> ${hrs.toFixed(1)} h`;
    CLASSES.forEach((c, j) => {
      const v = counts[c] / hrs; if (!v) return;
      const x0 = x(acc) + (acc > 0 ? 2 : 0), w = Math.max(1, x(acc + v) - x0);
      s += `<rect x="${x0}" y="${yy + 4}" width="${w}" height="${rowH - 12}" rx="${CLASSES.slice(j + 1).every((cc) => !counts[cc]) ? 3 : 0}" fill="${color(c)}"/>`;
      acc += v;
    });
    s += `<text x="${x(acc) + 8}" y="${yy + 17}" style="fill:var(--paint)">${r.tracks_per_covered_hour.toFixed(0)}/h</text>`;
    s += `<rect x="0" y="${yy}" width="${W}" height="${rowH}" fill="transparent" data-tip="${esc(tipTxt)}"/>`;
  });
  return { svg: s + '</svg>', rows: g.map((r) => [r.site_id, r.counting_camera, r.tracks_per_covered_hour.toFixed(0), r.car_count, r.motorcycle_count, r.bus_count, r.truck_count, (r.covered_seconds / 3600).toFixed(1)]) };
}

function speeds() {
  const s0 = ctx.store.settings;
  const by = new Map();
  for (const [cam, cls, v, cal] of D.speeds) { const a = by.get(cam) ?? by.set(cam, { v: [], cal }).get(cam); a.v.push(v); }
  const cams = [...by.entries()].filter(([, a]) => a.v.length >= (isLive() ? 3 : 15)).map(([c, a]) => ({ c, a, med: a.v.slice().sort((p, q) => p - q)[a.v.length >> 1] })).sort((p, q) => q.med - p.med);
  const W = 1100, rowH = 20, L = 150, R = 20, H = cams.length * rowH + 30, vmax = 90;
  const x = (v) => L + (W - L - R) * Math.min(v, vmax) / vmax;
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Spot speed of every tracked vehicle, by camera">`;
  for (let v = 0; v <= vmax; v += 15) s += `<g class="grid"><line x1="${x(v)}" x2="${x(v)}" y1="0" y2="${H - 22}"/></g><text x="${x(v)}" y="${H - 6}" text-anchor="middle">${v}</text>`;
  for (const [v, col, l] of [[s0.speed_limit_kmh, '#f28b82', 'limit'], [s0.fine_above_kmh, '#e5484d', 'fine']]) s += `<line x1="${x(v)}" x2="${x(v)}" y1="0" y2="${H - 22}" stroke="${col}" stroke-dasharray="3 3"/><text x="${x(v) + 4}" y="10" style="fill:${col};font-weight:700">${v} ${l}</text>`;
  cams.forEach(({ c, a, med }, i) => {
    const yy = 14 + i * rowH;
    s += `<text x="0" y="${yy + 4}" style="fill:var(--paint);font-weight:700">${esc(c)}</text><text x="58" y="${yy + 4}">${a.cal?.startsWith('ok') ? 'calibrated' : 'low confidence'}</text>`;
    for (const v of a.v) { const over = v > s0.fine_above_kmh; s += `<circle cx="${x(v).toFixed(1)}" cy="${(yy + ((v * 7919) % 9) - 4).toFixed(1)}" r="${over ? 2.6 : 2}" fill="${over ? '#e5484d' : '#a3a8ab'}" opacity="${over ? 0.95 : 0.45}"/>`; }
    s += `<line x1="${x(med)}" x2="${x(med)}" y1="${yy - 7}" y2="${yy + 7}" stroke="#ede8dc" stroke-width="2"/>`;
    s += `<rect x="0" y="${yy - 9}" width="${W}" height="${rowH}" fill="transparent" data-tip="${esc(`<strong>${c}</strong><br><span class=k>Tracks</span> ${a.v.length}<br><span class=k>Median</span> ${med.toFixed(1)} km/h<br><span class=k>Over ${s0.fine_above_kmh}</span> ${a.v.filter((v) => v > s0.fine_above_kmh).length}<br><span class=k>Calibration</span> ${a.cal}`)}"/>`;
  });
  return { svg: s + '</svg>', rows: cams.map(({ c, a, med }) => [c, a.v.length, med.toFixed(1), a.v.filter((v) => v > s0.fine_above_kmh).length, a.cal]) };
}

function coverage() {
  const cams = [...new Set(D.coverage.filter((r) => r.on_operator_graph).map((r) => r.camera))].sort();
  const bins = []; for (let s = 13.5 * 3600; s < 21 * 3600; s += 1800) bins.push(s);
  const m = new Map(D.coverage.map((r) => [`${r.camera}|${sod(r.bin_start_local)}`, r]));
  const W = 1100, rowH = 13, L = 70, H = cams.length * rowH + 22, cw = (W - L) / bins.length;
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Share of each half hour with footage, per camera">`;
  cams.forEach((c, i) => {
    const yy = i * rowH;
    s += `<text x="0" y="${yy + 10}" style="font-size:10.5px">${esc(c)}</text>`;
    bins.forEach((b, j) => {
      const r = m.get(`${c}|${b}`); const f = r ? Math.min(1, r.covered_seconds / 1800) : 0;
      s += `<rect x="${L + j * cw + 1}" y="${yy + 1}" width="${cw - 2}" height="${rowH - 2}" rx="1.5" fill="${f ? `rgba(237,232,220,${(0.12 + 0.78 * f).toFixed(2)})` : '#1a1c1f'}" data-tip="${esc(`<strong>${c}</strong> ${hm(b)}–${hm(b + 1800)}<br>${f ? `${Math.round(f * 100)}% covered${r.clock_basis ? `, ${r.clock_basis.replaceAll('_', ' ')}` : ''}` : 'No footage'}`)}"/>`;
    });
  });
  bins.forEach((b, j) => { if (b % 3600 === 0) s += `<text x="${L + j * cw}" y="${H - 6}">${hm(b)}</text>`; });
  return { svg: s + '</svg>' };
}


// ---------- traffic history: day, week or custom range, from the batch archive; CSV export ----------
const DAY0 = '2026-10-09';
let RG = { mode: 'day', day: DAY0, from: `${DAY0}T13:30`, to: `${DAY0}T21:00` };
const pad2 = (n) => String(n).padStart(2, '0');
const isoDay = (d) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
function rangeOf() {
  if (RG.mode === 'day') { const a = new Date(`${RG.day}T00:00`); const b = new Date(a); b.setDate(a.getDate() + 1); return [`${RG.day}T00:00`, `${isoDay(b)}T00:00`]; }
  if (RG.mode === 'week') { const d = new Date(`${RG.day}T00:00`); const a = new Date(d); a.setDate(d.getDate() - ((d.getDay() + 6) % 7)); const b = new Date(a); b.setDate(a.getDate() + 7); return [`${isoDay(a)}T00:00`, `${isoDay(b)}T00:00`]; }
  return [RG.from, RG.to];
}
const WD = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
function binLabel(t, binS) {
  const d = new Date(t);
  if (binS >= 86400) return `${WD[d.getDay()]} ${d.getDate()}`;
  return `${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
}
function rangeChart(R) {
  const W = 1100, H = 240, L = 44, B = 22, top = 8, n = R.bins.length;
  const tot = R.bins.map((b) => CLASSES.reduce((a, c) => a + (b[c] || 0), 0));
  const step = niceStep(Math.max(4, ...tot) / 4), vmax = Math.ceil(Math.max(4, ...tot) / step) * step;
  const bw = (W - L) / n, y = (v) => top + (H - top - B) * (1 - v / vmax);
  const multiDay = R.bins.length && R.bins[0].t.slice(0, 10) !== R.bins[n - 1].t.slice(0, 10);
  const every = Math.max(1, Math.round(n / 12));
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Vehicle tracks per ${R.bin_s / 60} minutes by class, ${esc(R.from)} to ${esc(R.to)}">`;
  for (let v = 0; v <= vmax; v += step) s += `<g class="grid"><line x1="${L}" x2="${W}" y1="${y(v)}" y2="${y(v)}"/></g><text x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${v.toLocaleString()}</text>`;
  R.bins.forEach((b, i) => {
    const x = L + i * bw, total = tot[i];
    const when = `${multiDay ? `${WD[new Date(b.t).getDay()]} ${b.t.slice(5, 10)} ` : ''}${binLabel(b.t, R.bin_s)}${R.bin_s < 86400 ? `–${binLabel(new Date(new Date(b.t).getTime() + R.bin_s * 1000), R.bin_s)}` : ''}`;
    if (!b.covered_s) {
      s += `<rect x="${x + 0.5}" y="${top}" width="${Math.max(0.5, bw - 1)}" height="${H - top - B}" fill="url(#rg-hatch)" opacity="0.55" data-tip="${esc(`<strong>${when}</strong><br>No footage recorded`)}"/>`;
    } else {
      let acc = 0;
      CLASSES.forEach((c, j) => {
        const v = b[c] || 0; if (!v) return;
        const isTop = CLASSES.slice(j + 1).every((cc) => !(b[cc] > 0)), h = Math.max(0, y(acc) - y(acc + v) - (acc > 0 ? 2 : 0));
        s += isTop ? `<path d="${roundTop(x + 0.5, y(acc + v), Math.max(1, bw - 1), h, Math.min(4, bw / 2 - 1, h))}" fill="${color(c)}"/>` : `<rect x="${x + 0.5}" y="${y(acc + v)}" width="${Math.max(1, bw - 1)}" height="${h}" fill="${color(c)}"/>`;
        acc += v;
      });
      s += `<rect x="${x}" y="${top}" width="${bw}" height="${H - top - B}" fill="transparent" data-tip="${esc(`<strong>${when}</strong><br>${CLASSES.map((c) => `<span class="k">${CLASS_LABEL[c]}</span> ${b[c] || 0}`).join('<br>')}<br><span class="k">Footage</span> ${(b.covered_s / 3600).toFixed(1)} camera-hours`)}"/>`;
    }
    const lab = multiDay && R.bin_s < 86400 ? (b.t.slice(11, 16) === '00:00' ? `${WD[new Date(b.t).getDay()]} ${new Date(b.t).getDate()}` : null) : (i % every === 0 ? binLabel(b.t, R.bin_s) : null);
    if (lab) s += `<text x="${x}" y="${H - 6}">${lab}</text>`;
  });
  s += `<defs><pattern id="rg-hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="6" height="6" fill="#16181b"/><line x1="0" y1="0" x2="0" y2="6" stroke="#3a3f44" stroke-width="2"/></pattern></defs></svg>`;
  return s;
}
async function renderRange(box) {
  const [from, to] = rangeOf();
  box.querySelector('#rg-body').innerHTML = '<p class="note">Loading…</p>';
  let R;
  try { R = await get('/api/stats/range', { from, to }, { fresh: true }); }
  catch (e) { box.querySelector('#rg-body').innerHTML = `<div class="empty">${esc(e.body?.error || e.message)}</div>`; return; }
  const exp = box.querySelector('#rg-export');
  exp.href = `/api/stats/export?${new URLSearchParams({ from, to, bin: String(R.bin_s) })}`;
  const covered = R.bins.filter((b) => b.covered_s).length;
  const binTxt = R.bin_s >= 86400 ? 'day' : R.bin_s >= 3600 ? 'hour' : `${R.bin_s / 60} minutes`;
  box.querySelector('#rg-body').innerHTML = `
    <div class="figure-row rg-figs">
      <div class="figure"><div class="v">${R.total.toLocaleString()}</div><div class="l">vehicle tracks</div></div>
      <div class="figure"><div class="v">${R.by_camera.length}</div><div class="l">cameras with tracks</div></div>
      <div class="figure"><div class="v">${R.camera_hours.toLocaleString()} h</div><div class="l">camera-hours of footage</div></div>
      <div class="figure"><div class="v">${covered ? `${Math.round((100 * covered) / R.bins.length)}%` : '0%'}</div><div class="l">of the range has any footage</div></div>
    </div>
    ${R.total || covered ? '' : `<p class="note">No recordings in this range. The archive holds ${esc(R.archive.first.replace('T', ' ').slice(0, 16))} to ${esc(R.archive.last.replace('T', ' ').slice(0, 16))}.</p>`}
    ${legend([...CLASSES.map((c) => [color(c), CLASS_LABEL[c]]), ['repeating-linear-gradient(45deg,#3a3f44 0 2px,#16181b 2px 5px)', 'No footage']])}
    <div class="chart">${rangeChart(R)}</div>
    <p class="small">Tracks per ${binTxt}, all cameras on the road graph. One vehicle seen by three cameras counts three times. Clock: ${esc(R.clock_basis)}.</p>
    ${R.days.length > 1 ? table(['Day', 'Tracks', 'Camera-hours of footage'], R.days.map((d) => [`${WD[new Date(`${d.day}T00:00`).getDay()]} ${d.day}`, d.tracks.toLocaleString(), d.covered_h.toFixed(1)])) : ''}
    ${table(['Camera', 'Site', 'Tracks', 'Hours of footage'], R.by_camera.map((r) => [r.short, r.site_id ?? 'off graph', r.tracks.toLocaleString(), r.covered_h.toFixed(1)]))}`;
  box.querySelectorAll('.chart svg').forEach(hover);
}
function rangeSection(liveMode) {
  return `<section class="card rg-card" id="rg"><div class="rg-head"><div><h2>Traffic history</h2><p class="sub">${liveMode ? 'The batch archive, separate from this live session.' : 'Counts from the batch archive for any period.'} Periods with no recordings are hatched, not counted as zero.</p></div>
    <div class="rg-bar">
      <fieldset class="seg"><legend class="sr-only">Period</legend>${[['day', 'Day'], ['week', 'Week'], ['custom', 'Custom']].map(([v, t]) => `<label><input type="radio" name="rg-mode" value="${v}" ${RG.mode === v ? 'checked' : ''}> ${t}</label>`).join('')}</fieldset>
      <label class="rg-f" data-for="day week">${RG.mode === 'week' ? 'Week of' : 'Day'} <input class="text" type="date" id="rg-day" value="${RG.day}"></label>
      <label class="rg-f" data-for="custom">From <input class="text" type="datetime-local" id="rg-from" value="${RG.from}" step="300"></label>
      <label class="rg-f" data-for="custom">To <input class="text" type="datetime-local" id="rg-to" value="${RG.to}" step="300"></label>
      <a class="btn" id="rg-export" href="#" download>Export CSV</a>
    </div></div>
    <div id="rg-body"></div></section>`;
}
function wireRange(box) {
  const sync = () => {
    box.querySelectorAll('.rg-f').forEach((l) => { l.hidden = !l.dataset.for.split(' ').includes(RG.mode); });
    const dl = box.querySelector('label[data-for="day week"]'); dl.firstChild.textContent = RG.mode === 'week' ? 'Week of ' : 'Day ';
  };
  box.querySelector('.rg-bar').addEventListener('change', (e) => {
    const t = e.target;
    if (t.name === 'rg-mode') RG.mode = t.value;
    else if (t.id === 'rg-day' && t.value) RG.day = t.value;
    else if (t.id === 'rg-from' && t.value) RG.from = t.value;
    else if (t.id === 'rg-to' && t.value) RG.to = t.value;
    else return;
    sync(); renderRange(box);
  });
  sync(); renderRange(box);
}

// ---------- live mode ----------
function perMinute(L) {
  const bins = new Map();
  for (const r of L.by_minute) { const b = bins.get(r.t) ?? bins.set(r.t, {}).get(r.t); b[r.class] = (b[r.class] || 0) + r.n; }
  const t0 = Math.floor(L.T0 / 60) * 60, n = Math.ceil(L.dur / 60);
  const keys = Array.from({ length: n }, (_, i) => t0 + i * 60);
  const W = 1100, H = 220, Lm = 36, B = 22, top = 8;
  const tot = keys.map((k) => CLASSES.reduce((a, c) => a + ((bins.get(k) || {})[c] || 0), 0));
  const step = niceStep(Math.max(4, ...tot) / 4), vmax = Math.ceil(Math.max(4, ...tot) / step) * step;
  const bw = (W - Lm) / keys.length, y = (v) => top + (H - top - B) * (1 - v / vmax);
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Vehicles per minute by class, live session">`;
  for (let v = 0; v <= vmax; v += step) s += `<g class="grid"><line x1="${Lm}" x2="${W}" y1="${y(v)}" y2="${y(v)}"/></g><text x="${Lm - 6}" y="${y(v) + 4}" text-anchor="end">${v}</text>`;
  keys.forEach((k, i) => {
    const b = bins.get(k) || {}; let acc = 0; const x = Lm + i * bw;
    CLASSES.forEach((c, j) => {
      const v = b[c] || 0; if (!v) return;
      const isTop = CLASSES.slice(j + 1).every((cc) => !(b[cc] > 0)), h = Math.max(0, y(acc) - y(acc + v) - (acc > 0 ? 2 : 0));
      s += isTop ? `<path d="${roundTop(x + 1, y(acc + v), Math.max(1, bw - 2), h, Math.min(4, bw / 2 - 1, h))}" fill="${color(c)}"/>` : `<rect x="${x + 1}" y="${y(acc + v)}" width="${Math.max(1, bw - 2)}" height="${h}" fill="${color(c)}"/>`;
      acc += v;
    });
    s += `<rect x="${x}" y="${top}" width="${bw}" height="${H - top - B}" fill="transparent" data-tip="${esc(`<strong>${hm(k)}</strong><br>${CLASSES.map((c) => `<span class="k">${CLASS_LABEL[c]}</span> ${b[c] || 0}`).join('<br>')}`)}"/>`;
    if (k % 300 === 0) s += `<text x="${x}" y="${H - 6}">${hm(k)}</text>`;
  });
  return { svg: s + '</svg>', rows: keys.filter((k) => bins.has(k)).map((k) => [hm(k), ...CLASSES.map((c) => bins.get(k)[c] || 0)]) };
}
function perCamera(L) {
  const rows = [...L.by_camera].sort((a, b) => b.n - a.n);
  const W = 1100, rowH = 26, Lm = 90, R = 60, H = rows.length * rowH + 6, vmax = Math.max(1, ...rows.map((r) => r.n));
  const x = (v) => Lm + (W - Lm - R) * (v / vmax);
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Vehicles per live camera">`;
  rows.forEach((r, i) => {
    const yy = 4 + i * rowH;
    s += `<text x="0" y="${yy + 15}" style="fill:var(--paint);font-weight:700">${esc(r.short)}</text>`;
    s += `<rect x="${Lm}" y="${yy + 3}" width="${Math.max(1, x(r.n) - Lm)}" height="${rowH - 10}" rx="3" fill="#a3a8ab" opacity="0.45"/>`;
    s += `<rect x="${Lm}" y="${yy + 3}" width="${Math.max(r.moving ? 1 : 0, x(r.moving) - Lm)}" height="${rowH - 10}" rx="3" fill="var(--paint)"/>`;
    s += `<text x="${x(r.n) + 8}" y="${yy + 15}" style="fill:var(--paint)">${r.n}</text>`;
    s += `<rect x="0" y="${yy}" width="${W}" height="${rowH}" fill="transparent" data-tip="${esc(`<strong>${r.short}</strong><br><span class=k>Vehicles</span> ${r.n}<br><span class=k>Moving</span> ${r.moving}`)}"/>`;
  });
  return { svg: s + '</svg>', rows: rows.map((r) => [r.short, r.n, r.moving]) };
}
let liveTimer = 0;
async function renderLive() {
  if (ctx.view.hidden) return;
  const L = await get('/api/stats');
  D = { speeds: L.speeds };
  const s0 = ctx.store.settings, a = perMinute(L), b = perCamera(L), sp = speeds();
  const open = [...ctx.view.querySelectorAll('details')].map((d) => d.open);
  const hist = ctx.view.querySelector('#rg');
  ctx.view.innerHTML = `<header class="view-head"><div><h1>Statistics <span class="mode-tag" data-mode="live"><i aria-hidden="true"></i>Live</span></h1><p>Counted from the live session as vehicles leave each camera's view. Updates every 10 seconds.</p></div>
    <a class="btn" href="/api/stats/export?what=live_vehicles" download>Export session vehicles (CSV)</a></header>
    <div class="figure-row" style="margin-bottom:20px">
      <div class="figure"><div class="v">${L.vehicles.toLocaleString()}</div><div class="l">vehicles seen</div></div>
      <div class="figure"><div class="v">${L.moving.toLocaleString()}</div><div class="l">moving through</div></div>
      <div class="figure"><div class="v">${L.alerts}</div><div class="l">speed alerts</div></div>
      <div class="figure"><div class="v">${L.over_fine}</div><div class="l">over ${s0.fine_above_kmh} km/h (estimated)</div></div>
      <div class="figure"><div class="v">${L.plates}</div><div class="l">plates read</div></div>
    </div>
    <div class="stat-grid">
      <section class="card"><h2>Vehicles per minute</h2><p class="sub">All live cameras, by vehicle class, at the minute each vehicle entered the view.</p>${legend(CLASSES.map((c) => [color(c), CLASS_LABEL[c]]))}<div class="chart">${a.svg}</div>${table(['Minute', ...CLASSES.map((c) => CLASS_LABEL[c])], a.rows)}</section>
      <section class="card"><h2>Vehicles per camera</h2><p class="sub">Bright: moving through the view. Grey: all vehicles, including parked and waiting ones.</p>${legend([['var(--paint)', 'Moving'], ['#a3a8ab', 'All']])}<div class="chart">${b.svg}</div>${table(['Camera', 'Vehicles', 'Moving'], b.rows)}</section>
      <section class="card"><h2>Spot speeds by camera</h2><p class="sub">Each dot is one vehicle (its second-highest measured second). Red dots are over ${s0.fine_above_kmh} km/h. Only calibrated cameras measure speed.</p><div class="chart">${sp.svg || ''}</div>${table(['Camera', 'Vehicles', 'Median km/h', `Over ${s0.fine_above_kmh}`, 'Calibration'], sp.rows)}</section>
    </div><div id="rg-slot"></div>`;
  ctx.view.querySelectorAll('details').forEach((d, i) => { d.open = !!open[i]; });
  ctx.view.querySelectorAll('.chart svg').forEach(hover);
  const slot = ctx.view.querySelector('#rg-slot');
  if (hist) slot.replaceWith(hist);
  else { slot.outerHTML = rangeSection(true); wireRange(ctx.view.querySelector('#rg')); }
}

export default {
  id: 'stats', title: 'Statistics', deck: false,
  show() { if (isLive()) renderLive(); },
  async mount(c) {
    ctx = c;
    ctx.view.classList.add('pad');
    if (isLive()) {
      ctx.side.innerHTML = '<p class="small">Live counts: one vehicle seen by three cameras counts three times. Linking them into one vehicle is what Vehicle search does.</p>';
      ctx.view.innerHTML = '<p class="note">Loading live statistics…</p>';
      await renderLive();
      liveTimer = setInterval(renderLive, 10000);
      return;
    }
    ctx.view.innerHTML = '<p class="note">Loading statistics…</p>';
    ctx.side.innerHTML = '<p class="small">All counts are tracks from the 9 Oct recordings on the operator road graph, on the file clock. One vehicle seen by three cameras counts three times; unique vehicles need Re-ID linking.</p>';
    D = await get('/api/stats');
    const total = D.tracks_by_camera.reduce((a, r) => a + r.track_count, 0);
    const hours = D.tracks_by_camera.reduce((a, r) => a + r.covered_seconds, 0) / 3600;
    const over = D.speeds.filter((r) => r[2] > ctx.store.settings.fine_above_kmh).length;
    const g = gates(), sp = speeds(), cv = coverage();
    ctx.view.innerHTML = `<header class="view-head"><div><h1>Statistics</h1><p>Traffic for any period, then gate activity, spot speeds and footage coverage for 9 October 2026, the day on file. ${total.toLocaleString()} tracks, ${hours.toFixed(0)} camera-hours, ${over} tracks over ${ctx.store.settings.fine_above_kmh} km/h (estimated).</p></div></header>
      <div class="stat-grid">
        ${rangeSection(false)}
        <section class="card"><h2>Gate traffic</h2><p class="sub">Tracks per hour of footage on one counting camera per gate. Track splits can double-count a passage, so these are upper bounds.</p>${legend(CLASSES.map((c) => [color(c), CLASS_LABEL[c]]))}<div class="chart" id="ch-gates">${g.svg}</div>${table(['Gate', 'Camera', 'Per hour', 'Cars', 'Motorcycles', 'Buses', 'Trucks', 'Hours'], g.rows)}</section>
        <section class="card"><h2>Spot speeds by camera</h2><p class="sub">Each dot is one tracked vehicle (its second-highest well-fitted second); the white tick is the camera's median. Red dots are over the ${ctx.store.settings.fine_above_kmh} km/h fine threshold. Cameras on a low-confidence calibration can be off by 10 km/h or more.</p><div class="chart" id="ch-speed">${sp.svg}</div>${table(['Camera', 'Tracks', 'Median km/h', `Over ${ctx.store.settings.fine_above_kmh}`, 'Calibration'], sp.rows)}</section>
        <section class="card"><h2>Footage coverage</h2><p class="sub">Share of each half hour with recorded footage. Brighter is more complete.</p><div class="chart" id="ch-cov">${cv.svg}</div></section>
      </div>`;
    ctx.view.querySelectorAll('.chart svg').forEach(hover);
    wireRange(ctx.view.querySelector('#rg'));
  },
};
