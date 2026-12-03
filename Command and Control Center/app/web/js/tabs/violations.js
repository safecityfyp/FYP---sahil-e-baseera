// Tab 3: violations desk. Speed cases (navspeed spot speeds) and no-helmet cases (helmet model on motorcycle
// riders); nothing is fined without human review and a confirmed plate (and, for speed, a trusted calibration).
import { get, isLive } from '../api.js';
import { live } from '../live.js';
import { esc, timeOf, calibTag, CLASS_LABEL } from '../util.js';
import { openEvidence } from '../player.js';

let ctx, all = [], data, filt = { status: 'waiting', calib: 'all', cls: 'all', camera: 'all', kind: 'all' };
const DECISION = { issue: '<span class="tag verified">e-Challan issued</span>', reject: '<span class="tag nodata">Not a violation</span>', needs_evidence: '<span class="tag candidate">Needs more evidence</span>' };

async function load() {
  data = await get('/api/violations', {}, { fresh: true });
  all = data.cases;
  const badge = document.getElementById('nav-viol');
  const n = all.filter((c) => !c.review).length; badge.textContent = n; badge.hidden = !n;
  const cams = [...new Set(all.map((c) => c.short))].sort();
  const sel = ctx.side.querySelector('#v-cam');
  sel.innerHTML = `<option value="all">All cameras</option>${cams.map((c) => `<option ${filt.camera === c ? 'selected' : ''}>${esc(c)}</option>`).join('')}`;
  render();
}

function render() {
  const s = data.settings;
  const rows = all.filter((c) => (filt.status === 'all' || (filt.status === 'waiting' ? !c.review : !!c.review))
    && (filt.calib === 'all' || c.calibration_trusted) && (filt.cls === 'all' || c.cls === filt.cls) && (filt.camera === 'all' || c.short === filt.camera)
    && (filt.kind === 'all' || (c.kind || 'speed') === filt.kind));
  const waiting = all.filter((c) => !c.review).length;
  ctx.view.querySelector('#v-head').innerHTML = `
    <div><h1>Violations${isLive() ? ' <span class="mode-tag" data-mode="live"><i aria-hidden="true"></i>Live</span>' : ''}</h1><p>${esc(data.rule)}</p></div>
    <div class="right figure-row">
      <div class="figure"><div class="v">${waiting}</div><div class="l">waiting for review</div></div>
      <div class="figure"><div class="v">${all.length - waiting}</div><div class="l">reviewed</div></div>
      <div class="figure"><div class="v">${all.filter((c) => c.kind !== 'helmet').length}</div><div class="l">speed cases</div></div>
      <div class="figure"><div class="v">${all.filter((c) => c.kind === 'helmet').length}</div><div class="l">riders without a helmet</div></div>
    </div>`;
  const tb = ctx.view.querySelector('#v-body');
  if (!rows.length) {
    tb.innerHTML = `<tr><td colspan="7"><div class="empty">${all.length ? 'No cases match these filters.' : isLive()
      ? `No candidates yet in this live session. A case opens when a vehicle holds over ${s.fine_above_kmh} km/h for ${s.min_seconds_over} measured seconds on a calibrated camera.`
      : 'No candidates yet. The speed batch may still be running; check Sources and settings.'}</div></td></tr>`;
    return;
  }
  tb.innerHTML = rows.map((c) => {
    const v = c.v_peak2;
    const cls = v == null ? '' : v > s.fine_above_kmh ? 'c2' : v > s.speed_limit_kmh ? 'c1' : '';
    const offence = c.kind === 'helmet'
      ? `<span class="tag fine">No helmet</span><div class="small">bare head in ${c.frames_without} of ${c.checked} checks, ${Math.round((c.helmet_conf || 0) * 100)}% sure</div>`
      : `<span class="speed-cell ${cls}">${v != null ? v.toFixed(1) : '–'}</span> <span class="small">km/h</span><div class="small">${c.pinned ? `GPS ${c.gps_max_kmh?.toFixed(1)} km/h` : `${c.seconds_over} s over ${s.fine_above_kmh}`}</div>`;
    return `<tr class="clickable" tabindex="0" data-id="${esc(c.case_id)}">
      <td><strong>${esc(timeOf(c.time))}</strong><div class="small">${c.clock_basis === 'nvr_overlay' ? 'NVR overlay' : 'File clock'}</div></td>
      <td><strong>${esc(c.short)}</strong><div class="small">${esc(c.site_id ?? 'Off graph')}</div></td>
      <td>${c.crop ? `<img class="v-thumb" src="${esc(c.crop)}" alt="" loading="lazy">` : ''}${esc(CLASS_LABEL[c.cls] || c.cls)}<div class="small">track ${c.track_id % 100000}${c.plate ? ` · <span class="plate sm">${esc(c.plate)}</span>` : c.in_view ? ' · in view' : ''}</div></td>
      <td class="num">${offence}</td>
      <td>${c.kind === 'helmet' ? '<span class="small">Not needed</span>' : calibTag(c.calibration)}</td>
      <td>${c.review ? DECISION[c.review.decision] : '<span class="tag nodata">Waiting</span>'}${c.pinned ? '<div class="small" style="margin-top:4px">GPS reference case</div>' : ''}</td>
      <td class="num"><button class="btn" type="button" data-open>Review</button></td></tr>`;
  }).join('');
}

function open(id) {
  const c = all.find((x) => x.case_id === id);
  if (!c) return;
  openEvidence({ camera: c.camera, clip: c.clip, track: c.track_id, caseInfo: c, settings: ctx.store.settings,
    onDecision: () => load(), onSearch: (q) => ctx.go('search', q) });
}

export default {
  id: 'violations', title: 'Violations', side: true, deck: false,
  async mount(c) {
    ctx = c;
    ctx.view.classList.add('pad');
    if (isLive()) {
      let t = 0;
      live.on((e) => { if (e.ev === 'alert' || e.ev === 'track' || e.ev === 'plate' || e.ev === 'helmet') { clearTimeout(t); t = setTimeout(() => { if (!ctx.view.hidden) load(); }, 1200); } });
    }
    ctx.view.innerHTML = `<header class="view-head" id="v-head"></header>
      <div class="table-wrap"><table class="data"><thead><tr><th>Time</th><th>Camera</th><th>Vehicle</th><th class="num">Offence</th><th>Calibration</th><th>Status</th><th class="num"><span class="sr-only">Action</span></th></tr></thead><tbody id="v-body"></tbody></table></div>
      <p class="small" style="margin-top:12px">No-helmet cases come from the helmet model on each motorcycle’s rider region; the model’s accuracy on these cameras has not been measured, so every case needs a person to confirm it. Spot speed is the second-highest well-fitted second of the track, so one noisy second cannot raise a case. Camera times are not yet verified against GPS.</p>`;
    ctx.side.innerHTML = `<div style="display:grid;gap:14px">
      <h2 class="panel-h">Show</h2>
      <fieldset class="seg"><legend class="sr-only">Offence</legend><label><input type="radio" name="v-kind" value="all" checked> All</label><label><input type="radio" name="v-kind" value="speed"> Speed</label><label><input type="radio" name="v-kind" value="helmet"> No helmet</label></fieldset>
      <fieldset class="seg"><legend class="sr-only">Review status</legend><label><input type="radio" name="v-status" value="waiting" checked> Waiting</label><label><input type="radio" name="v-status" value="reviewed"> Reviewed</label><label><input type="radio" name="v-status" value="all"> All</label></fieldset>
      <label class="check"><input type="checkbox" id="v-trusted"> Fine-grade calibration only</label>
      <label class="field">Vehicle<select id="v-cls" class="text"><option value="all">All vehicles</option><option value="car">Cars</option><option value="motorcycle">Motorcycles</option><option value="bus">Buses</option><option value="truck">Trucks</option></select></label>
      <label class="field">Camera<select id="v-cam" class="text"></select></label>
      <p class="small">Issuing an e-Challan needs a confirmed plate, and for speed a GPS-checked calibration; for no helmet, the reviewer confirms the bare head on the footage. The reviewer can always reject or ask for more evidence.</p></div>`;
    ctx.side.querySelectorAll('input[name="v-kind"]').forEach((r) => r.onchange = () => { filt.kind = r.value; render(); });
    ctx.side.querySelectorAll('input[name="v-status"]').forEach((r) => r.onchange = () => { filt.status = r.value; render(); });
    ctx.side.querySelector('#v-trusted').onchange = (e) => { filt.calib = e.target.checked ? 'trusted' : 'all'; render(); };
    ctx.side.querySelector('#v-cls').onchange = (e) => { filt.cls = e.target.value; render(); };
    ctx.side.querySelector('#v-cam').onchange = (e) => { filt.camera = e.target.value; render(); };
    const body = ctx.view.querySelector('#v-body');
    body.onclick = (e) => { const tr = e.target.closest('tr[data-id]'); if (tr) open(tr.dataset.id); };
    body.onkeydown = (e) => { if (e.key === 'Enter') { const tr = e.target.closest('tr[data-id]'); if (tr) open(tr.dataset.id); } };
    await load();
  },
  show() { if (data) load(); },
  open(p) { if (p?.case) open(p.case); },
};
