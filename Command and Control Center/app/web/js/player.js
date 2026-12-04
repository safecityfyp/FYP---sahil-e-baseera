// Evidence player: original footage cut on demand, with the target vehicle boxed (others faint),
// an Original view without any overlay, frame stepping, a speed trace, crops, plate reading and the
// review decision. Also plays query-conditioned multi-camera montages segment by segment.
import { get, post, videoUrl } from './api.js';
import { $, esc, hms, sod, shortCam, speedClass, calibTag, CLASS_LABEL, css } from './util.js';

const dlg = $('evidence');
const video = $('ev-video');
const canvas = $('ev-canvas');
const ctx = canvas.getContext('2d');
const FPS = 25;
let S = null;          // current session
let rvfc = null;
let settings = null;

export function setSettings(s) { settings = s; }

dlg.addEventListener('click', (e) => { if (e.target.closest('[data-close]') || e.target === dlg) dlg.close(); });
// 'close' fires asynchronously: if a new evidence view opened in the meantime, leave it alone
dlg.addEventListener('close', () => { if (dlg.open) return; video.pause(); video.removeAttribute('src'); video.load(); S = null; });
$('ev-play').addEventListener('click', () => (video.paused ? video.play() : video.pause()));
video.addEventListener('play', () => $('ev-play').classList.add('playing'));
video.addEventListener('pause', () => $('ev-play').classList.remove('playing'));
$('ev-back').addEventListener('click', () => step(-1));
$('ev-fwd').addEventListener('click', () => step(1));
document.querySelectorAll('input[name="ev-rate"]').forEach((r) => r.addEventListener('change', () => { video.playbackRate = +r.value; }));
document.querySelectorAll('input[name="ev-view"]').forEach((r) => r.addEventListener('change', () => { const raw = r.value === 'raw' && r.checked; canvas.hidden = raw; $('ev-hud').hidden = raw; }));
dlg.addEventListener('keydown', (e) => {
  if (e.target.matches('input[type="text"], textarea')) return;
  if (e.key === ' ') { e.preventDefault(); video.paused ? video.play() : video.pause(); }
  else if (e.key === ',') step(-1);
  else if (e.key === '.') step(1);
});
function step(n) { video.pause(); video.currentTime = Math.max(0, Math.min(video.duration || 0, video.currentTime + n / FPS)); }

// ---------- drawing ----------
function nearest(frames, el) {
  let lo = 0, hi = frames.length - 1;
  if (hi < 0) return null;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (frames[m][0] <= el) lo = m; else hi = m; }
  const a = frames[lo], b = frames[hi];
  const f = Math.abs(a[0] - el) <= Math.abs(b[0] - el) ? a : b;
  return Math.abs(f[0] - el) <= 0.12 ? f : null;
}
function targetBox(boxes, el) {
  if (!boxes?.length || el < boxes[0][0] - 0.1 || el > boxes[boxes.length - 1][0] + 0.1) return null;
  let i = boxes.findIndex((b) => b[0] >= el);
  if (i <= 0) return boxes[Math.max(0, i)].slice(1);
  const a = boxes[i - 1], b = boxes[i], f = (el - a[0]) / (b[0] - a[0] || 1);
  return [1, 2, 3, 4].map((k) => a[k] + (b[k] - a[k]) * f);
}

function draw(mediaTime) {
  if (!S || !S.seg) return;
  const seg = S.seg;
  const el = seg.t0 + mediaTime;
  const vw = canvas.clientWidth, vh = canvas.clientHeight, dpr = devicePixelRatio || 1;
  if (canvas.width !== Math.round(vw * dpr)) { canvas.width = Math.round(vw * dpr); canvas.height = Math.round(vh * dpr); }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, vw, vh);
  const W = seg.width || 1920, H = seg.height || 1080;
  const sc = Math.min(vw / W, vh / H), ox = (vw - W * sc) / 2, oy = (vh - H * sc) / 2;
  const R = (x1, y1, x2, y2) => [ox + x1 * sc, oy + y1 * sc, (x2 - x1) * sc, (y2 - y1) * sc];
  const f = nearest(seg.frames, el);
  if (f) {
    ctx.strokeStyle = 'rgba(163,168,171,0.55)'; ctx.lineWidth = 1;
    for (const [tid, , , x1, y1, x2, y2] of f[1]) if (tid !== seg.track) ctx.strokeRect(...R(x1, y1, x2, y2));
  }
  const tb = targetBox(seg.boxes, el);
  if (tb) {
    const [x, y, w, h] = R(...tb);
    const sec = seg.speed?.find((s) => s[0] === Math.floor(el));
    const c = sec ? speedClass(sec[1], settings) : null;
    ctx.lineWidth = 2.5; ctx.strokeStyle = c === 2 ? '#e5484d' : c === 1 ? '#f28b82' : '#ede8dc';
    ctx.strokeRect(x, y, w, h);
    const label = `Track ${seg.track}${sec ? `   ${sec[1].toFixed(0)} km/h` : ''}`;
    ctx.font = '700 12.5px Overpass, sans-serif';
    const tw = ctx.measureText(label).width + 12;
    const ly = y > 22 ? y - 21 : y + h + 3;
    ctx.fillStyle = 'rgba(17,18,20,0.88)'; ctx.fillRect(x, ly, tw, 19);
    ctx.fillStyle = ctx.strokeStyle; ctx.fillText(label, x + 6, ly + 14);
  }
  const wall = seg.clipStart != null ? seg.clipStart + el : null;
  $('ev-hud').innerHTML = `<strong>${esc(seg.short)}</strong>  ${wall != null ? hms(wall) + '.' + String(Math.floor((wall % 1) * 100)).padStart(2, '0') : ''}<br><span style="color:var(--concrete)">${seg.basis === 'nvr_overlay' ? 'NVR overlay time' : 'File clock'}, elapsed ${el.toFixed(2)} s</span>`;
  $('ev-time').textContent = `${el.toFixed(2)} s`;
  drawPlayhead(el);
}
function loop(now, meta) { draw(meta.mediaTime); rvfc = video.requestVideoFrameCallback(loop); }
video.addEventListener('seeked', () => draw(video.currentTime));
video.addEventListener('loadeddata', () => draw(video.currentTime));

// ---------- timeline: per-second video speed, GPS trace, 45/50 lines ----------
function timeline(seg) {
  const box = $('ev-timeline');
  const W = box.clientWidth || 800, H = 70, pad = 4;
  const t0 = seg.t0, t1 = seg.t0 + seg.dur, vmax = Math.max(70, ...(seg.speed || []).map((s) => s[1] + 5), ...(seg.gps || []).filter(([t]) => t >= t0 && t <= t1).map((g) => g[1] + 5));
  const x = (t) => ((t - t0) / (t1 - t0)) * W, y = (v) => H - pad - (v / vmax) * (H - 2 * pad);
  let s = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Speed through the clip">`;
  if (seg.first != null) s += `<rect x="${x(seg.first)}" y="0" width="${Math.max(2, x(seg.last) - x(seg.first))}" height="${H}" fill="rgba(237,232,220,0.06)"/>`;
  for (const [v, col] of [[settings.speed_limit_kmh, '#f28b82'], [settings.fine_above_kmh, '#e5484d']]) s += `<line x1="0" x2="${W}" y1="${y(v)}" y2="${y(v)}" stroke="${col}" stroke-dasharray="3 3" stroke-width="1"/><text x="${W - 2}" y="${y(v) - 3}" text-anchor="end" fill="${col}" font-size="10.5" font-weight="700">${v}</text>`;
  for (const [sec, v] of seg.speed || []) {
    const c = speedClass(v, settings);
    s += `<rect x="${x(sec) + 1}" y="${y(v)}" width="${Math.max(2, x(sec + 1) - x(sec) - 2)}" height="${H - pad - y(v)}" rx="2" fill="${['#3fbf86', '#f28b82', '#e5484d'][c]}" opacity="0.85"><title>${v.toFixed(1)} km/h at elapsed ${sec}–${sec + 1} s</title></rect>`;
  }
  const gps = (seg.gps || []).filter(([t]) => t >= t0 - 1 && t <= t1 + 1);
  if (gps.length > 1) s += `<polyline fill="none" stroke="#ede8dc" stroke-width="2" points="${gps.map(([t, v]) => `${x(t).toFixed(1)},${y(v).toFixed(1)}`).join(' ')}"><title>GPS speed (ground truth)</title></polyline>`;
  s += `<line id="ev-ph" x1="0" x2="0" y1="0" y2="${H}" stroke="#ede8dc" stroke-width="2"/></svg>`;
  box.innerHTML = s;
  box.onclick = (e) => { const r = box.getBoundingClientRect(); video.currentTime = ((e.clientX - r.left) / r.width) * seg.dur; };
}
function drawPlayhead(el) {
  const ph = document.getElementById('ev-ph');
  if (!ph || !S?.seg) return;
  const W = $('ev-timeline').clientWidth || 800;
  const px = ((el - S.seg.t0) / S.seg.dur) * W;
  ph.setAttribute('x1', px); ph.setAttribute('x2', px);
}

async function loadSegment(seg, autoplay) {
  S.seg = seg;
  $('ev-loading').hidden = false;
  const [bx] = await Promise.all([get('/api/boxes', { camera: seg.camera, clip: seg.clip, t0: seg.t0.toFixed(2), t1: (seg.t0 + seg.dur).toFixed(2) })]);
  if (S?.seg !== seg) return;
  seg.frames = bx.frames; seg.width = seg.width || bx.width; seg.height = seg.height || bx.height;
  video.src = videoUrl(seg.camera, seg.clip, seg.t0, seg.dur);
  video.playbackRate = +document.querySelector('input[name="ev-rate"]:checked').value;
  await new Promise((res) => { video.onloadeddata = res; video.onerror = res; });
  if (S?.seg !== seg) return;          // a newer segment was requested meanwhile
  $('ev-loading').hidden = true;
  if (video.error) { $('ev-loading').hidden = false; $('ev-loading').textContent = 'This footage could not be cut from the recording.'; return; }
  timeline(seg);
  if (seg.seekTo != null) video.currentTime = Math.max(0, seg.seekTo - seg.t0);
  draw(video.currentTime);
  if (rvfc == null && 'requestVideoFrameCallback' in video) rvfc = video.requestVideoFrameCallback(loop);
  if (autoplay) video.play().catch(() => {});
}

// ---------- side panel ----------
function speedSummary(tr) {
  if (!tr.speed) return `<p class="note">No speed estimate: ${tr.calibration?.status === 'unverified' ? 'this camera has no calibration.' : 'the track is too short or too poorly fitted.'}</p>`;
  const c = speedClass(tr.speed.v_peak2 ?? tr.speed.v_max, settings);
  return `<dl class="facts">
    <dt>Peak (2nd best second)</dt><dd><strong class="${c === 2 ? 'c2' : c === 1 ? 'c1' : ''}">${tr.speed.v_peak2 != null ? tr.speed.v_peak2.toFixed(1) + ' km/h' : 'n/a'}</strong></dd>
    <dt>Highest second</dt><dd>${tr.speed.v_max.toFixed(1)} km/h</dd>
    <dt>Median</dt><dd>${tr.speed.v_median.toFixed(1)} km/h</dd>
    <dt>Calibration</dt><dd>${calibTag(tr.calibration?.status)}</dd>
    ${tr.gps ? `<dt>GPS reference</dt><dd>${Math.max(...tr.gps.map((g) => g[1])).toFixed(1)} km/h peak (white line)</dd>` : ''}
  </dl>
  <p class="small">Spot speed from navspeed (class-sized 3D box, Kalman smoothing) with this camera's own calibration. Bars: video speed per second. ${tr.gps ? 'The white line is the GPS ground truth for this pass.' : ''}</p>`;
}

function plateBlock(tr, review) {
  const p = tr.plate;
  let read;
  if (p?.plate_text) read = `<div class="plate-row"><span class="plate">${esc(p.plate_text)}</span><span class="what">${p.status === 'confirmed' ? '<span class="tag candidate">Possible / Unverified</span>' : '<span class="tag candidate">Possible / Unverified, low support</span>'}<br>${(p.confidence * 100).toFixed(0)}% fused confidence, ${p.n_reads} reads</span></div>`;
  else if (p) read = `<p class="note"><span class="warn-mark"></span>ANPR found no reliable plate (best guess ${esc(p.best_guess || 'none')}, ${p.n_reads} reads).</p>`;
  else read = '<p class="note">No plate read yet for this track.</p>';
  if (p?.best_plate_png) read += `<figure style="margin-top:10px"><img src="/api/file?path=${encodeURIComponent(p.best_plate_png)}" alt="Best plate crop" style="height:64px;width:auto;border-radius:2px;image-rendering:auto"><figcaption class="small">Sharpest plate crop the model used, ${p.best_plate_px_h} px tall, at elapsed ${p.best_plate_t?.toFixed(2)} s</figcaption></figure>`;
  return `<section class="block"><h3>Number plate</h3>${read}
    <div style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap"><button class="btn" type="button" data-anpr>Read plate (ANPR)</button></div>
    <p class="small" data-anpr-msg style="margin-top:8px"></p></section>`;
}

// ---------- a violation case: the plate (here or found by Re-ID on another camera) and the decision ----------
// The operator picks the plate to use, checks it against its image, and, when it was read on another camera,
// confirms on the footage that it is the same vehicle. Only then can an e-Challan be issued.
let P = null;   // { tr, caseInfo, data, idx, source: { i, r } | null, plate, plateOk, reidOk, manual }
const pct = (v) => `${Math.round((v || 0) * 100)}%`;
const likeWord = (l) => (l >= 0.85 ? 'very likely' : l >= 0.7 ? 'likely' : l >= 0.55 ? 'possibly' : 'unlikely to be');
const gap = (dt) => `${Math.abs(dt) < 60 ? `${Math.round(Math.abs(dt))} s` : `${Math.round(Math.abs(dt) / 60)} min`} ${dt > 0 ? 'later' : 'earlier'}`;
const openCands = () => (P.data?.candidates || []).filter((r) => r.decision !== 'different');

// Step 1: where the plate comes from — this camera's read, or one suggestion at a time from other cameras, shown next
// to the violation car so the operator can say "same car" or "next"
function step1() {
  const d = P.data, own = d?.own || {}, c = P.caseInfo, tr = P.tr;
  if (!d) return '<p class="note">Looking for the plate on this camera and on other cameras…</p>';
  if (P.source || P.manual) {
    const r = P.source?.r;
    return `<div class="st-done">${P.manual ? 'You are typing the plate yourself.' : P.source.i < 0 ? `This camera’s read: <span class="plate sm">${esc(own.plate)}</span>` : `From ${esc(r.short)} at ${esc(r.time.slice(11, 19))}, you confirmed it is the same car: <span class="plate sm">${esc(r.plate)}</span>`}
      <button class="btn sm" type="button" data-change>Change</button></div>`;
  }
  let html = '';
  if (own.plate) html += `<div class="sugg"><p class="sugg-q">This camera read the plate.</p>
      <div class="sugg-plate">${own.plate_crop ? `<img src="${own.plate_crop}" alt="Plate crop from this camera">` : ''}<span class="plate">${esc(own.plate)}</span><span class="small">read ${pct(own.plate_conf)} sure from ${own.n_reads} frames</span></div>
      <div class="sugg-acts"><button class="btn primary" type="button" data-use-own>Use this plate</button></div></div>
      <p class="small">Or check the same car on other cameras below.</p>`;
  else html += `<p class="note">${own.plate_status ? 'This camera could not read the plate clearly.' : 'This camera did not read a plate for this car.'} Here is the same car as Re-ID found it on other cameras, best first.</p>`;
  const cands = openCands();
  if (d.reid_error) return html + `<p class="note">${esc(d.reid_error)}</p><button class="btn sm" type="button" data-manual>Type the plate yourself</button>`;
  if (!cands.length) return html + `<p class="note">No other sighting with a plate within 15 minutes${(d.candidates || []).length ? ' that you have not ruled out' : ''}.</p><button class="btn sm" type="button" data-manual>Type the plate yourself</button>`;
  const i = Math.min(P.idx, cands.length - 1), r = cands[i], car = c.crop || tr.crops?.[0];
  return html + `<div class="sugg">
    <div class="sugg-nav"><span class="small">Suggestion ${i + 1} of ${cands.length}</span><span><button class="icon-btn sm" type="button" data-prev ${i ? '' : 'disabled'} aria-label="Previous suggestion">‹</button><button class="icon-btn sm" type="button" data-next ${i < cands.length - 1 ? '' : 'disabled'} aria-label="Next suggestion">›</button></span></div>
    <div class="cmp">
      <figure>${car ? `<img src="${car}" alt="The violation car">` : '<div class="noimg"></div>'}<figcaption>The violation, ${esc(tr.short)}</figcaption></figure>
      <figure>${r.crop ? `<img src="${r.crop}" alt="The car on ${esc(r.short)}">` : '<div class="noimg"></div>'}<figcaption>${esc(r.short)}, ${gap(r.dt_s)}</figcaption></figure>
    </div>
    <p class="sugg-re">Re-ID: <strong>${likeWord(r.likelihood)} the same car</strong> (${pct(r.likelihood)})${r.via ? `, found through ${esc(r.via.short || r.via.camera)}${r.via.kind === 'confirmed' ? ', your bridge' : ', a bridge'}` : ''}</p>
    <div class="sugg-plate">${r.plate ? `${r.plate_crop ? `<img src="${r.plate_crop}" alt="Plate crop">` : ''}<span class="plate">${esc(r.plate)}</span><span class="small">plate read ${pct(r.plate_conf)} sure${r.agree?.length > 1 ? `, same plate on ${esc(r.agree.join(', '))}` : ''}</span>`
      : r.read ? `<span class="small">No readable plate here${r.best_guess ? ` (best guess ${esc(r.best_guess)})` : ''}</span>`
        : `<span class="small">${r.read_status === 'queued' || r.read_status === 'reading' ? 'Reading this car’s plate…' : 'Plate not read yet'}</span>${r.read_status === 'queued' || r.read_status === 'reading' ? '' : `<button class="btn sm" type="button" data-readc="${esc(r.camera)}|${r.track_id}">Read it now</button>`}`}</div>
    <p class="sugg-q">Is this the same car as the violation?</p>
    <div class="sugg-acts"><button class="btn primary" type="button" data-yes="${esc(r.camera)}|${r.track_id}" ${r.plate ? '' : 'disabled title="It has no plate read yet"'}>Yes, same car</button>
      <button class="btn" type="button" data-no="${esc(r.camera)}|${r.track_id}">No, next suggestion</button>
      <button class="btn sm" type="button" data-peek="${esc(r.camera)}|${r.track_id}">Watch its footage</button></div>
  </div>
  <button class="link-btn" type="button" data-manual>Type the plate yourself instead</button>`;
}
// Step 2: the operator compares the plate text with the plate image (or types it)
function step2() {
  if (!(P.source || P.manual)) return '<p class="small">Pick the plate first.</p>';
  const crop = P.source ? (P.source.i < 0 ? P.data.own.plate_crop : P.source.r.plate_crop) : null;
  return `${crop ? `<img class="plate-big" src="${crop}" alt="The plate image">` : ''}
    <label class="field">Plate text${P.manual ? ' (type it from the footage)' : ', as read; correct it if needed'}<input type="text" name="plate" value="${esc(P.plate || '')}" autocomplete="off" spellcheck="false" placeholder="e.g. LEC6279"></label>
    <button class="btn ${P.plateOk ? 'ok' : 'primary'}" type="button" data-plate-ok ${P.plate ? '' : 'disabled'} aria-pressed="${P.plateOk}">${P.plateOk ? 'Plate checked ✓' : 'The plate text matches the image'}</button>`;
}
// Step 3: the decision
function step3() {
  const c = P.caseInfo, review = c.review;
  const blockers = [];
  if (c.kind === 'helmet' && !P.helmetOk) blockers.push('Confirm on the footage that the rider has no helmet.');
  if (!c.calibration_trusted) blockers.push(`${esc(c.short)}’s speed calibration is not GPS-checked (${esc(c.calibration || 'missing')}), so its speed cannot support a fine.`);
  if (!P.plate) blockers.push('No number plate yet (step 1).');
  else if (!P.plateOk) blockers.push('Check the plate text against the image (step 2).');
  if (P.source?.i >= 0 && !P.reidOk) blockers.push('Confirm the other camera’s car is the same car (step 1).');
  return `${review ? `<p class="note">Decided ${esc(review.decided_at?.replace('T', ' '))}: <strong>${{ issue: 'e-Challan issued', reject: 'Not a violation', needs_evidence: 'Needs more evidence' }[review.decision]}</strong>${review.decision === 'issue' ? ` <a href="/api/challan?case_id=${encodeURIComponent(c.case_id)}" target="_blank" rel="noopener">Open the e-Challan</a>` : ''}</p>` : ''}
    ${blockers.length ? `<ul class="blockers">${blockers.map((b) => `<li>${b}</li>`).join('')}</ul>` : '<p class="note">Everything is checked. The e-Challan will carry the car’s photo and the plate photo.</p>'}
    ${c.kind === 'helmet' ? `<button class="btn ${P.helmetOk ? 'ok' : ''}" type="button" data-helmet-ok aria-pressed="${!!P.helmetOk}">${P.helmetOk ? 'Bare head confirmed ✓' : 'I checked the footage: the rider has no helmet'}</button>` : ''}
    <label class="field">Note<input type="text" name="notes" value="" autocomplete="off" placeholder="Optional"></label>
    <div class="actions">
      <button class="btn primary" type="button" data-decide="issue" ${blockers.length ? 'disabled' : ''}>Issue e-Challan</button>
      <button class="btn" type="button" data-decide="needs_evidence">Needs more evidence</button>
      <button class="btn danger" type="button" data-decide="reject">Not a violation</button>
    </div>
    <p class="small" data-dec-msg aria-live="polite"></p>`;
}
function renderCase() {
  const el = $('ev-side').querySelector('#ev-case');
  if (!el) return;
  const s1 = !!(P.source || P.manual) && !!P.plate, s2 = s1 && P.plateOk;
  const st = (n, title, done, body, open) => `<section class="step ${done ? 'done' : ''} ${open ? 'open' : ''}"><h4><span class="n">${done ? '✓' : n}</span>${title}</h4>${open || done ? `<div class="step-body">${body}</div>` : ''}</section>`;
  el.innerHTML = `<h3 class="panel-h">Number plate and decision</h3>
    ${st(1, 'Find the plate', s1, step1(), !s1)}
    ${st(2, 'Check the plate', s2, step2(), s1 && !s2)}
    ${st(3, 'Decide', false, step3(), s2 || !!P.caseInfo.review || P.skip)}
    ${!s2 && !P.caseInfo.review && !P.skip ? '<p class="small">You can also decide <button class="link-btn" type="button" data-skip>without a plate</button> (needs more evidence, or not a violation).</p>' : ''}`;
}
async function loadCasePlates(again = 0) {
  const me = P;
  const { bridgeHops } = await import('./prefs.js');
  try { me.data = await get('/api/case/plates', { camera: me.tr.camera, clip: me.tr.clip, track: me.tr.track_id, bridge: bridgeHops() }, { fresh: true }); }
  catch (e) { me.data = { candidates: [], reid_error: e.body?.error || e.message, own: {} }; }
  if (P !== me || !dlg.open) return;
  if (me.source?.i >= 0) {                     // keep the chosen sighting after a refresh
    const i = me.data.candidates.findIndex((r) => r.camera === me.source.r.camera && r.track_id === me.source.r.track_id);
    if (i >= 0) me.source = { i, r: me.data.candidates[i] };
  }
  renderCase();
  const pending = me.data.queued || me.data.candidates.some((r) => r.read_status === 'queued' || r.read_status === 'reading');
  if (pending && again < 15) setTimeout(() => { if (P === me && dlg.open) loadCasePlates(again + 1); }, 4000);
}
const candBy = (key) => { const [cam, t] = key.split('|'); return P.data.candidates.find((r) => r.camera === cam && String(r.track_id) === t); };
async function peek(r) {
  const { openPopup } = await import('./popup.js');
  const { body } = openPopup({ title: `${r.short} at ${r.time.slice(11, 19)}`, kicker: 'The sighting whose plate would go on this case. Compare it with the violation’s car.',
    html: '<div class="peek"><div class="ev-video"><video playsinline muted controls preload="auto"></video><canvas aria-hidden="true"></canvas></div><p class="small" data-m>Cutting the footage…</p></div>' });
  const tr = await get('/api/track', { camera: r.camera, clip: r.clip, track: r.track_id });
  const v = body.querySelector('video'), cv = body.querySelector('canvas'), g = cv.getContext('2d');
  const t0 = Math.max(0, (tr.first_s ?? 0) - 1), dur = Math.min(60, (tr.last_s ?? t0 + 4) - (tr.first_s ?? 0) + 2);
  v.src = videoUrl(r.camera, r.clip, t0, dur);
  v.onloadeddata = () => { body.querySelector('[data-m]').textContent = `${tr.cls || 'vehicle'}, track ${r.track_id}${r.plate ? `, plate read ${r.plate}` : ''}`; v.play().catch(() => {}); };
  const drawPeek = () => {
    const vw = cv.clientWidth, vh = cv.clientHeight, dpr = devicePixelRatio || 1;
    cv.width = Math.round(vw * dpr); cv.height = Math.round(vh * dpr); g.setTransform(dpr, 0, 0, dpr, 0, 0);
    const b = targetBox(tr.boxes, t0 + v.currentTime);
    if (b) { const W = tr.width || 1920, H = tr.height || 1080, sc = Math.min(vw / W, vh / H), ox = (vw - W * sc) / 2, oy = (vh - H * sc) / 2; g.lineWidth = 2.5; g.strokeStyle = '#ede8dc'; g.strokeRect(ox + b[0] * sc, oy + b[1] * sc, (b[2] - b[0]) * sc, (b[3] - b[1]) * sc); }
    if (v.isConnected) requestAnimationFrame(drawPeek);
  };
  requestAnimationFrame(drawPeek);
}
const HELMET_TEXT = { no_helmet: 'No helmet', helmet: 'Helmet worn', unclear: 'Unclear: the checks disagree', no_head: 'Rider’s head not found' };
/** The helmet model's check of a motorcycle: the clearest rider photo with the heads it found boxed. */
function helmetBlock(tr) {
  const h = tr.helmet;
  if (!h) return tr.cls === 'motorcycle' ? '<section class="block"><h3>Helmet check</h3><p class="note">Not checked: the motorcycle was too small in this view for the rider’s head to be judged.</p></section>' : '';
  const ev = h.evidence, [rx1, ry1, rx2, ry2] = ev?.roi || [0, 0, 1, 1], W = rx2 - rx1, H = ry2 - ry1;
  const boxes = (ev?.heads || []).map(([x1, y1, x2, y2, c, conf]) => `<i class="hb ${c === 1 ? 'bare' : 'ok'}" style="left:${(100 * x1) / W}%;top:${(100 * y1) / H}%;width:${(100 * (x2 - x1)) / W}%;height:${(100 * (y2 - y1)) / H}%"><span>${c === 1 ? 'no helmet' : 'helmet'} ${Math.round(conf * 100)}%</span></i>`).join('');
  return `<section class="block"><h3>Helmet check</h3>
    <p><span class="tag ${h.state === 'no_helmet' ? 'fine' : h.state === 'helmet' ? 'verified' : 'nodata'}">${HELMET_TEXT[h.state] || esc(h.state)}</span></p>
    ${ev?.url ? `<div class="helmet-ev"><img src="${ev.url}" alt="The rider, as the helmet model saw it">${boxes}</div>` : ''}
    <p class="small">${h.checked} checks of the rider; a head found in ${h.with_head}, bare in ${h.frames_without}, with a helmet in ${h.frames_with}. Model: YOLOv8 helmet detector on the motorcycle’s rider region. A model’s verdict is a lead: watch the footage.</p></section>`;
}

function trackSide(tr, caseInfo) {
  const site = tr.site_id ? `${esc(tr.site_id)}` : 'off the road graph';
  return `
    <div class="plate-row"><span class="plate">${esc(tr.short)}</span><span class="what">Site ${site}<br>${esc(CLASS_LABEL[tr.cls] || 'Vehicle')}, track ${tr.track_id}</span></div>
    <dl class="facts">
      <dt>Seen</dt><dd>${tr.clip_start ? hms(sod(tr.clip_start) + tr.first_s) + ' to ' + hms(sod(tr.clip_start) + tr.last_s) : ''}</dd>
      <dt>Time basis</dt><dd>${tr.clock_basis === 'nvr_overlay' ? 'NVR overlay (aligned to the burned-in clock)' : '<span class="warn">File clock, not aligned</span>'}</dd>
      <dt>Recording</dt><dd class="small">${esc(tr.clip)}</dd>
    </dl>
    ${caseInfo?.kind === 'helmet' ? helmetBlock(tr) : ''}
    ${caseInfo ? '<section class="block case-steps" id="ev-case"></section>' : ''}
    ${caseInfo?.kind === 'helmet' ? '' : `<section class="block"><h3>Speed</h3>${speedSummary(tr)}</section>${helmetBlock(tr)}`}
    ${caseInfo ? '' : plateBlock(tr)}
    <section class="block"><h3>Vehicle crops</h3>${tr.crops?.length ? `<div class="crops">${tr.crops.map((u) => `<img src="${u}" alt="" loading="lazy">`).join('')}</div>` : '<p class="note">No saved crops for this track.</p>'}</section>
    <section class="block"><h3>Find this vehicle elsewhere</h3><div style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn primary" type="button" data-trail>Show its trail on the map</button><button class="btn" type="button" data-search>Search other cameras</button></div>
      <p class="small" style="margin-top:8px">The trail links its sightings at other cameras by appearance and the road graph: only drives a car could make in the time between them.</p></section>`;
}

function wireSide(tr, caseInfo, opts) {
  const side = $('ev-side');
  if (caseInfo) { P = { tr, caseInfo, data: null, idx: 0, source: null, plate: caseInfo.review?.plate_text || '', plateOk: false, reidOk: false, manual: false }; renderCase(); loadCasePlates(); }
  const verdict = (r, d) => post('/api/reid/confirm', { query: { camera: tr.camera, clip: tr.clip, track: tr.track_id }, match: { camera: r.camera, clip: r.clip, track: r.track_id }, decision: d });
  side.oninput = (e) => {
    if (!P || P.tr !== tr || e.target.name !== 'plate') return;
    const v = e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, '');
    if (v !== P.plate) { P.plate = v; P.plateOk = false; const b = side.querySelector('[data-plate-ok]'); if (b) { b.disabled = !v; b.textContent = 'The plate text matches the image'; b.className = 'btn primary'; } }
  };
  side.onclick = async (e) => {
    if (P && P.tr === tr) {
      const t = e.target;
      if (t.closest('[data-use-own]')) { P.source = { i: -1, r: null }; P.plate = P.data.own.plate; P.plateOk = false; renderCase(); return; }
      if (t.closest('[data-manual]')) { P.manual = true; P.source = null; P.plate = ''; P.plateOk = false; renderCase(); side.querySelector('input[name="plate"]')?.focus(); return; }
      if (t.closest('[data-change]')) { P.source = null; P.manual = false; P.plate = ''; P.plateOk = false; P.reidOk = false; renderCase(); return; }
      if (t.closest('[data-prev]')) { P.idx = Math.max(0, P.idx - 1); renderCase(); return; }
      if (t.closest('[data-next]')) { P.idx += 1; renderCase(); return; }
      if (t.closest('[data-skip]')) { P.skip = true; renderCase(); return; }
      if (t.closest('[data-helmet-ok]')) { P.helmetOk = !P.helmetOk; renderCase(); return; }
      if (t.closest('[data-plate-ok]')) { P.plate = side.querySelector('input[name="plate"]').value.toUpperCase().replace(/[^A-Z0-9]/g, ''); P.plateOk = !!P.plate; renderCase(); return; }
      const pk = t.closest('[data-peek]'); if (pk) { peek(candBy(pk.dataset.peek)); return; }
      const rd = t.closest('[data-readc]');
      if (rd) { const r = candBy(rd.dataset.readc); rd.disabled = true; rd.textContent = 'Reading…'; try { await post('/api/anpr', { camera: r.camera, clip: r.clip, track: r.track_id }); } catch { /* shown on refresh */ } loadCasePlates(); return; }
      const y = t.closest('[data-yes]');
      if (y) { const r = candBy(y.dataset.yes); await verdict(r, 'same'); r.decision = 'same'; P.source = { i: P.data.candidates.indexOf(r), r }; P.plate = r.plate; P.reidOk = true; P.plateOk = false; renderCase(); return; }
      const n = t.closest('[data-no]');
      if (n) { const r = candBy(n.dataset.no); await verdict(r, 'different'); r.decision = 'different'; renderCase(); return; }
    }
    if (e.target.closest('[data-search]')) { dlg.close(); opts.onSearch?.({ camera: tr.camera, clip: tr.clip, track: tr.track_id }); return; }
    if (e.target.closest('[data-trail]')) {   // handled by the app shell (main.js), which opens the map with the trail
      dlg.close();
      window.dispatchEvent(new CustomEvent('app:go', { detail: { tab: 'map', params: { trail: { camera: tr.camera, clip: tr.clip, track: tr.track_id } } } }));
      return;
    }
    if (e.target.closest('[data-anpr]')) {
      const msg = side.querySelector('[data-anpr-msg]');
      msg.textContent = 'Reading the plate on every frame of this track…';
      try {
        const res = await post('/api/anpr', { camera: tr.camera, clip: tr.clip, track: tr.track_id });
        tr.plate = res;
        side.innerHTML = trackSide(tr, caseInfo);
      } catch (err) {
        msg.textContent = err.status === 503 ? `ANPR is not installed on this machine yet. ${err.body?.reason || ''}` : (err.body?.error || err.message);
      }
      return;
    }
    const d = e.target.closest('[data-decide]');
    if (d) {
      const msg = side.querySelector('[data-dec-msg]');
      try {
        const ch = P?.source, r = ch?.r;
        const res = await post('/api/review', { case_id: caseInfo.case_id, decision: d.dataset.decide, plate_text: P?.plate || side.querySelector('input[name="plate"]').value, notes: side.querySelector('input[name="notes"]').value,
          plate_verified: !!P?.plateOk, reid_confirmed: !!P?.reidOk, helmet_confirmed: !!P?.helmetOk, vehicle_crop: caseInfo.crop || tr.crops?.[0] || null,
          plate_source: ch ? (ch.i < 0 ? { camera: tr.camera, clip: tr.clip, track: tr.track_id, short: tr.short, plate_crop: P.data.own.plate_crop } : { camera: r.camera, clip: r.clip, track: r.track_id, short: r.short, time: r.time, plate_crop: r.plate_crop }) : null,
          notes_plate_typed: !!P?.manual });
        msg.innerHTML = d.dataset.decide === 'issue' ? `e-Challan issued. <a href="${res.challan}" target="_blank" rel="noopener">Open the e-Challan</a>` : { reject: 'Marked as not a violation.', needs_evidence: 'Marked as needing more evidence.' }[d.dataset.decide];
        opts.onDecision?.();
      } catch (err) {
        msg.textContent = err.body?.blockers ? `Not issued: ${err.body.blockers.join(' ')}` : (err.body?.error || err.message);
      }
    }
  };
}

// ---------- public ----------
export async function openEvidence(opts) {
  settings = settings || opts.settings;
  S = { opts };
  $('ev-film').hidden = true;
  $('ev-side').innerHTML = '<p class="note">Loading…</p>';
  $('ev-timeline').innerHTML = '';
  $('ev-loading').textContent = 'Cutting footage from the recording…';
  dlg.showModal();
  if (opts.montage) return openMontage(opts);
  const tr = await get('/api/track', { camera: opts.camera, clip: opts.clip, track: opts.track });
  const c = opts.caseInfo;
  $('ev-title').textContent = c ? (c.case_id === 'V-014' ? 'Case V-014, S51 speed check' : `${c.kind === 'helmet' ? 'No-helmet case' : 'Speed case'}, ${tr.short} track ${tr.track_id}`) : `${tr.short}, track ${tr.track_id}`;
  $('ev-kicker').textContent = c?.note || (tr.first_s != null ? `${CLASS_LABEL[tr.cls] || 'Vehicle'} seen for ${(tr.last_s - tr.first_s).toFixed(1)} s` : 'Track not found in the dense replay');
  $('ev-side').innerHTML = trackSide(tr, c);
  wireSide(tr, c, opts);
  if (tr.first_s == null) { $('ev-loading').textContent = 'No dense track data for this vehicle.'; return; }
  const pre = 1.5;
  const t0 = Math.max(0, tr.first_s - pre);
  const dur = Math.min(120, tr.last_s - tr.first_s + 2 * pre);
  await loadSegment({ camera: tr.camera, clip: tr.clip, short: tr.short, track: tr.track_id, t0, dur, first: tr.first_s, last: tr.last_s,
    boxes: tr.boxes, width: tr.width, height: tr.height, speed: tr.speed?.seconds, gps: tr.gps,
    clipStart: tr.clip_start ? sod(tr.clip_start) : null, basis: tr.clock_basis }, true);
}

async function openMontage(opts) {
  const m = await get('/api/montage', { id: opts.montage });
  const segs = [...m.segments].sort((a, b) => (a.ordering_time || '').localeCompare(b.ordering_time || ''));
  $('ev-title').textContent = `${m.identity.name}: ${segs.length} sightings on ${new Set(segs.map((s) => s.camera)).size} cameras`;
  $('ev-kicker').textContent = 'Each sighting plays from 1 s before the track starts to 1 s after it ends, in time order.';
  const film = $('ev-film');
  film.hidden = false;
  film.innerHTML = segs.map((s, i) => `<button class="film-item" type="button" data-i="${i}">
      ${s.crop ? `<img src="${s.crop}" alt="" loading="lazy">` : '<div class="hatch" style="height:70px"></div>'}
      <span class="l1">${esc(s.short)}</span><span class="l2">${esc((s.ordering_time || '').slice(11, 19))}, cosine ${s.occura_cosine != null ? s.occura_cosine.toFixed(3) : 'n/a'}</span></button>`).join('');
  const trs = m.transitions || [];
  $('ev-side').innerHTML = `
    <div><span class="tag verified">${m.identity.status === 'verified' ? 'Verified identity' : esc(m.identity.status)}</span></div>
    <dl class="facts"><dt>Sightings</dt><dd>${segs.length}</dd><dt>Cameras</dt><dd>${new Set(segs.map((s) => s.camera)).size}</dd>
      <dt>Ordering</dt><dd>${segs.every((s) => s.clock_verified) ? 'Verified clocks' : '<span class="warn">Camera clocks, not verified against GPS</span>'}</dd></dl>
    <p class="note">Bright box: this vehicle. Faint boxes: other vehicles. Cosine is the Re-ID similarity of each sighting to the query track.</p>
    <section class="block"><h3>Between sightings</h3>${trs.length ? `<p class="small">${trs.filter((t) => t.survey_distance_m).length} transitions have a surveyed road distance. Average speeds are not shown until camera clocks are verified.</p>` : '<p class="small">No transitions recorded.</p>'}</section>
    <section class="block"><label class="check"><input type="checkbox" id="ev-auto" checked> Play sightings back to back</label></section>`;
  let i = 0;
  const playAt = async (k) => {
    i = k;
    film.querySelectorAll('.film-item').forEach((b, j) => b.setAttribute('aria-current', j === k ? 'true' : 'false'));
    film.children[k]?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    const s = segs[k];
    let tr = null;
    try { tr = await get('/api/track', { camera: s.camera, clip: s.clip_stem, track: s.track_id }); } catch { /* boxes only */ }
    await loadSegment({ camera: s.camera, clip: s.clip_stem, short: s.short, track: s.track_id, t0: s.in, dur: Math.min(120, s.out - s.in),
      first: s.first_s, last: s.last_s, boxes: tr?.boxes, width: tr?.width, height: tr?.height, speed: tr?.speed?.seconds,
      clipStart: s.clip_start ? sod(s.clip_start) : null, basis: s.clock_basis === 'aligned_overlay' ? 'nvr_overlay' : 'file_clock' }, true);
  };
  film.onclick = (e) => { const b = e.target.closest('.film-item'); if (b) playAt(+b.dataset.i); };
  video.onended = () => { if (S?.opts?.montage && $('ev-auto')?.checked && i + 1 < segs.length) playAt(i + 1); };
  await playAt(0);
}
