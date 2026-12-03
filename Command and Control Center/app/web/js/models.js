// Models window (header chip button, and the wall's Models button): turn speed, plate reading and Re-ID on or
// off per camera during a live session, and see what each model costs now. Each usage bar shows the model's
// own share in green, everything else in white, and what is free in dark.
import { get, post } from './api.js';
import { esc } from './util.js';
import { openPopup } from './popup.js';
import { live } from './live.js';

const ANPR_CORE_S = 0.33;  // CPU core-seconds per fast plate read on the GPU (onnxruntime-gpu, measured 4 Dec on 60 live vehicles; 1.0 on the CPU)
const PLATE_TEXT = { on: 'Every vehicle', alerts: 'Speed alerts only', off: 'Off' };
const MODELS = [
  { key: 'detect', name: 'Detection, tracking and helmet check', model: 'YOLO26m + TrackTrack + YOLOv8 helmet', res: ['cpu', 'gpu1', 'vram1'] },
  { key: 'decode', name: 'Camera feed decoding', model: 'ffmpeg, NVDEC', res: ['cpu', 'dec0'] },
  { key: 'speed', name: 'Speed estimation', model: 'navspeed', res: ['cpu'] },
  { key: 'anpr', name: 'Plate reading', model: 'Plate ensemble + fast-plate-ocr, GPU', res: ['cpu', 'gpu0'] },
  { key: 'reid', name: 'Re-ID embeddings', model: 'Occurra SigLIP2', res: ['cpu', 'gpu1'] },
];
const RES = { cpu: 'CPU, whole PC', gpu0: 'GPU 0 compute', gpu1: 'GPU 1 compute', vram1: 'GPU 1 memory', dec0: 'GPU 0 video decoder' };

function bar(mine, others, total, label, fmt) {
  const pm = Math.max(0, Math.min(100, (100 * mine) / total)), po = Math.max(0, Math.min(100 - pm, (100 * others) / total));
  return `<div class="use-row"><span class="use-l">${esc(label)}</span><div class="use-bar" role="img" aria-label="${esc(label)}: this model ${fmt(mine)}, everything else ${fmt(others)}, of ${fmt(total)}"><i class="mine" style="width:${pm}%"></i><i class="others" style="width:${po}%"></i></div><span class="use-v"><b>${fmt(mine)}</b> of ${fmt(total)}</span></div>`;
}
function usage(T, L) {
  const comp = Object.fromEntries(T.components.map((c) => [c.key, c]));
  const allCpu = T.cpu_total * T.ncpu;                     // % of one core, whole PC
  const g1 = T.gpus.find((g) => g.index === 1), g0 = T.gpus.find((g) => g.index === 0);
  const detMem = live.stats?.gpu_mem_mb ?? null;
  const cores = (v) => `${(v / 100).toFixed(1)} cores`, pc = (v) => `${Math.round(v)}%`, gb = (v) => `${(v / 1024).toFixed(1)} GB`;
  return MODELS.map((m) => {
    const c = comp[m.key] || { cpu: 0, sm: 0, dec: 0 };
    const rows = m.res.map((r) => {
      if (r === 'cpu') return bar(c.cpu, Math.max(0, allCpu - c.cpu), T.ncpu * 100, RES[r], cores);
      if (r === 'gpu1' && g1) { const other = T.components.filter((x) => x.key !== m.key && x.gpu === 1).reduce((a, x) => a + x.sm, 0); return bar(c.sm, Math.max(other, (g1.util ?? 0) - c.sm), 100, RES[r], pc); }
      if (r === 'gpu0' && g0) { const other = T.components.filter((x) => x.key !== m.key && x.gpu === 0).reduce((a, x) => a + x.sm, 0); return bar(c.sm, Math.max(other, (g0.util ?? 0) - c.sm), 100, RES[r], pc); }
      if (r === 'vram1' && g1 && detMem != null) return bar(detMem, Math.max(0, g1.mem_mb - detMem), g1.mem_total_mb, RES[r], gb);
      if (r === 'dec0' && g0) return bar(c.dec, Math.max(0, (g0.dec ?? 0) - c.dec), 100, RES[r], pc);
      return '';
    }).join('');
    return `<article class="use-card"><header><strong>${esc(m.name)}</strong><span class="small">${esc(m.model)}</span></header>${rows || '<p class="small">Waiting for the first samples…</p>'}</article>`;
  }).join('');
}
/** Extra CPU (cores) a camera's model choice costs, from its traffic so far. */
function plateCores(c, mode) {
  const perMin = mode === 'on' ? c.per_min.big + c.per_min.alerts : mode === 'alerts' ? c.per_min.alerts : 0;
  return (perMin / 60) * ANPR_CORE_S;
}

export async function openModels(store) {
  if (!live.session) return;
  const { body, dlg } = openPopup({ title: 'Models', wide: true,
    kicker: 'Detection and tracking run on every camera, because everything else is built on them. Speed, plate reading and Re-ID can be turned on or off per camera; a change applies within a second.' });
  let timer = 0, note = '';
  async function render() {
    if (!dlg.open) { clearInterval(timer); return; }
    let V, T;
    try { [V, T] = await Promise.all([get('/api/live/models', {}, { fresh: true }), get('/api/telemetry', {}, { fresh: true })]); }
    catch (e) { body.innerHTML = `<p class="note">${esc(e.body?.error || e.message)}</p>`; return; }
    if (body.contains(document.activeElement) && document.activeElement.tagName === 'SELECT') return;   // don't redraw under an open menu
    const totalPlates = V.cameras.reduce((a, c) => a + plateCores(c, c.models.plates), 0);
    body.innerHTML = `<section><h3 class="panel-h">What each model costs now</h3>
        <p class="small use-key"><i class="mine"></i>this model <i class="others"></i>everything else <i class="free"></i>free</p>
        <div class="use-grid">${T.ready ? usage(T, V) : '<p class="note">Collecting the first samples…</p>'}</div></section>
      <section><h3 class="panel-h">Models per camera</h3>
        <div class="table-wrap"><table class="data ms-mtable"><thead><tr><th scope="col">Camera</th><th scope="col" class="num">Vehicles a minute</th><th scope="col">Speed</th><th scope="col">Plates (ANPR)</th><th scope="col" class="num">Plate reading cost</th><th scope="col">Re-ID</th><th scope="col">Helmet</th></tr></thead>
        <tbody>${V.cameras.map((c) => `<tr data-cam="${esc(c.camera)}">
          <th scope="row">${esc(c.short)}${c.plates_camera ? ' <span class="ms-tag plate small-tag">Best for plates</span>' : ''}</th>
          <td class="num">${c.per_min.vehicles.toFixed(1)} <span class="small">(${c.per_min.moving.toFixed(1)} moving)</span></td>
          <td><label class="sw"><input type="checkbox" data-m="speed" ${c.models.speed ? 'checked' : ''} ${c.calibration ? '' : 'disabled'}><span>${c.calibration ? (c.models.speed ? 'On' : 'Off') : 'No calibration'}</span></label></td>
          <td><select class="text" data-m="plates" aria-label="Plate reading on ${esc(c.short)}">${Object.entries(PLATE_TEXT).map(([k, t]) => `<option value="${k}" ${c.models.plates === k ? 'selected' : ''} title="about ${plateCores(c, k).toFixed(2)} cores">${t}</option>`).join('')}</select></td>
          <td class="num">${plateCores(c, c.models.plates).toFixed(2)} cores <span class="small">every vehicle: ${plateCores(c, 'on').toFixed(2)}</span></td>
          <td><label class="sw"><input type="checkbox" data-m="reid" ${c.models.reid ? 'checked' : ''}><span>${c.models.reid ? 'On' : 'Off'}</span></label></td>
          <td><label class="sw"><input type="checkbox" data-m="helmet" ${c.models.helmet !== false ? 'checked' : ''}><span>${c.models.helmet !== false ? 'On' : 'Off'}</span></label></td></tr>`).join('')}</tbody></table></div>
        <p class="small">Plate reading, now on GPU 0, costs about ${ANPR_CORE_S} CPU core-seconds per vehicle; the cost column is that times the vehicles this camera would read, from its traffic in the last ${V.minutes.toFixed(1)} minutes. All cameras together: about ${totalPlates.toFixed(2)} cores. Re-ID costs about ${V.costs.embed_ms} ms of GPU 1 per vehicle; speed about 0.02 cores per camera.</p>
        <p class="small" id="mm-note" aria-live="polite">${esc(note)}</p></section>`;
  }
  body.addEventListener('change', async (e) => {
    const i = e.target.closest('[data-m]'); if (!i) return;
    const cam = i.closest('tr').dataset.cam;
    const m = { [i.dataset.m]: i.type === 'checkbox' ? i.checked : i.value };
    try { const r = await post('/api/live/models', { camera: cam, models: m }); note = `${store.camByName.get(cam)?.short || cam}: speed ${r.models.speed ? 'on' : 'off'}, plates ${PLATE_TEXT[r.models.plates].toLowerCase()}, Re-ID ${r.models.reid ? 'on' : 'off'}, helmet ${r.models.helmet !== false ? 'on' : 'off'}. Applied.`; }
    catch (err) { note = err.body?.error || err.message; }
    render();
  });
  await render();
  timer = setInterval(render, 4000);
}
