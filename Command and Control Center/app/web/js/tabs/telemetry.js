// Telemetry: what each part of the app costs right now (CPU, memory, GPU per component, sampled every 2 s
// for the last 10 minutes) and, in Live mode, what each model has done in the session.
import { get, isLive } from '../api.js';
import { esc } from '../util.js';

let ctx, timer = 0, busy = false;
const pct = (v) => (v == null ? '–' : `${Math.round(v)}%`);
const cores = (v) => (v == null ? '–' : v >= 100 ? `${(v / 100).toFixed(1)} cores` : `${Math.round(v)}% of a core`);
const num = (v, d = 0) => (v == null ? '–' : Number(v).toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: d }));
const ms = (v) => (v == null ? '–' : v >= 1000 ? `${(v / 1000).toFixed(1)} s` : `${num(v, v < 10 ? 1 : 0)} ms`);

/** 10-minute sparkline; y from 0 to max (fixed max keeps rows comparable). */
function spark(vals, max, cls = '') {
  const W = 160, H = 30, n = vals.length;
  if (n < 2) return `<svg class="spark ${cls}" viewBox="0 0 ${W} ${H}" aria-hidden="true"></svg>`;
  const top = Math.max(max, ...vals.map((v) => v ?? 0)) || 1;
  const pts = vals.map((v, i) => `${((i / (n - 1)) * W).toFixed(1)},${(H - 1 - ((v ?? 0) / top) * (H - 3)).toFixed(1)}`).join(' ');
  return `<svg class="spark ${cls}" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true"><polyline points="${pts}" vector-effect="non-scaling-stroke"/></svg>`;
}

function gpuCard(g, util, dec) {
  const mem = g.mem_total_mb ? (100 * g.mem_mb) / g.mem_total_mb : null;
  return `<section class="tm-gpu card"><h2>GPU ${g.index}</h2><p class="sub">${esc(g.name)}${g.index === 1 ? ', runs detection and Re-ID' : ', decodes the camera feeds and cuts browser video'}</p>
    <dl class="tm-dl">
      <div><dt>Compute</dt><dd>${pct(g.util)}</dd>${spark(util, 100, 'gpu')}</div>
      <div><dt>Video decoder</dt><dd>${pct(g.dec)}</dd>${spark(dec, 100, 'dec')}</div>
      <div><dt>Video encoder</dt><dd>${pct(g.enc)}</dd></div>
      <div><dt>Memory</dt><dd>${num(g.mem_mb / 1024, 1)} of ${num(g.mem_total_mb / 1024, 0)} GB</dd><div class="tm-bar"><i style="width:${Math.min(100, mem ?? 0)}%"></i></div></div>
      <div><dt>Temperature, power</dt><dd>${num(g.temp_c)} °C, ${num(g.power_w)} W</dd></div>
    </dl></section>`;
}

function componentsCard(T) {
  const maxCpu = Math.max(100, ...T.components.map((c) => Math.max(c.cpu, ...c.cpu_hist)));
  return `<section class="card tm-comps"><h2>Components</h2>
    <p class="sub">CPU is per component in cores (100% is one of this PC's ${T.ncpu} logical cores). GPU compute and decoder are each process's share, from nvidia-smi${T.gpu_per_process ? '' : ' (starting, shown within a few seconds)'}. Lines: the last 10 minutes.</p>
    <div class="table-wrap"><table class="data tm-table"><thead><tr><th scope="col">Component</th><th scope="col" class="num">CPU</th><th scope="col">CPU, 10 min</th><th scope="col" class="num">Memory</th><th scope="col" class="num">GPU compute</th><th scope="col">GPU, 10 min</th><th scope="col" class="num">Decoder</th><th scope="col" class="num">Processes</th></tr></thead>
    <tbody>${T.components.map((c) => `<tr class="${c.procs ? '' : 'idle'}">
      <th scope="row"><strong>${esc(c.label)}</strong><span class="small">${esc(c.what)}</span></th>
      <td class="num">${c.procs ? cores(c.cpu) : '–'}<div class="tm-bar cpu"><i style="width:${Math.min(100, (100 * c.cpu) / maxCpu)}%"></i></div></td>
      <td>${spark(c.cpu_hist, 100)}</td>
      <td class="num">${c.procs ? `${num(c.rss_mb)} MB` : '–'}</td>
      <td class="num">${c.procs && T.gpu_per_process ? (c.sm ? `${pct(c.sm)}${c.gpu != null ? ` <span class="small">GPU ${c.gpu}</span>` : ''}` : '0%') : '–'}</td>
      <td>${spark(c.sm_hist, 25, 'gpu')}</td>
      <td class="num">${c.procs && T.gpu_per_process && c.dec ? pct(c.dec) : '–'}</td>
      <td class="num">${c.procs || '<span class="small">not running</span>'}</td></tr>`).join('')}</tbody></table></div></section>`;
}

const MODEL_INVENTORY = [
  ['YOLO26m', 'Vehicle detector', 'GPU, FP16, 960 px', 'Live: every camera. Demo: precomputed tracks.'],
  ['TrackTrack', 'Multi-object tracker', 'CPU, in the GPU worker', 'Live: every camera. Demo: precomputed tracks.'],
  ['navspeed', 'Speed from calibrated camera geometry', 'CPU helper processes', 'Live: calibrated cameras. Demo: precomputed per recording.'],
  ['Plate ensemble + fast-plate-ocr', 'Number plate reading (anpr_core v2)', 'CPU, onnxruntime', 'Live: plate cameras and speed alerts. Demo: batch and on request.'],
  ['Occurra (SigLIP2 NaFlex, 512-d)', 'Re-ID appearance embedding', 'GPU, ONNX', 'Live: built as vehicles pass. Demo: index of 48,822 tracks.'],
];

function modelsCard(T) {
  if (!T.models?.length) {
    return `<section class="card"><h2>Models</h2><p class="sub">${isLive() ? 'No live session yet.' : 'Demo mode uses stored results, so no model is running. Start a live session to see each model at work.'}</p>
      <div class="table-wrap"><table class="data"><thead><tr><th scope="col">Model</th><th scope="col">Does</th><th scope="col">Runs on</th><th scope="col">Used</th></tr></thead>
      <tbody>${MODEL_INVENTORY.map((r) => `<tr>${r.map((v, i) => (i ? `<td>${esc(v)}</td>` : `<th scope="row">${esc(v)}</th>`)).join('')}</tr>`).join('')}</tbody></table></div></section>`;
  }
  const row = (m) => {
    const facts = [
      ['Calls', `${num(m.calls)}${m.items_label ? ` <span class="small">(${num(m.items)} ${esc(m.items_label)})</span>` : ''}`],
      m.per_call_ms != null ? ['Time per call', ms(m.per_call_ms)] : null,
      m.per_item_ms != null ? [`Time per ${m.items_label === 'frames' ? 'frame' : 'item'}`, ms(m.per_item_ms)] : null,
      m.rate != null ? ['Rate', `${num(m.rate, 1)} <span class="small">${esc(m.rate_label)}</span>`] : null,
      m.busy != null ? ['GPU busy', pct(100 * m.busy)] : null,
      m.found != null ? ['Plates found', `${num(m.found)} of ${num(m.calls)}${m.calls ? ` <span class="small">(${Math.round((100 * m.found) / m.calls)}%)</span>` : ''}`] : null,
      m.queued != null ? ['Waiting', num(m.queued)] : null,
      m.skipped ? ['Skipped', `${num(m.skipped)} <span class="small">${m.key === 'anpr' ? 'reader busy' : 'helper behind'}</span>`] : null,
      m.ondemand ? ['Read on request', num(m.ondemand)] : null,
      m.index != null ? ['In the index', num(m.index)] : null,
    ].filter(Boolean);
    const cams = m.cameras?.length ?? 0;
    return `<article class="tm-model" data-k="${esc(m.key)}"><header><h3>${esc(m.model)}</h3><p class="small">${esc(m.role)}. ${esc(m.runs_on)}.</p>
      <p class="small">${cams ? `On ${cams} camera${cams === 1 ? '' : 's'}` : 'On no camera'}${m.cameras_alerts_only?.length ? `, plus speed alerts on ${m.cameras_alerts_only.length} more` : ''}.</p></header>
      <dl class="tm-facts">${facts.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${v}</dd></div>`).join('')}</dl>
      ${m.note ? `<p class="small">${esc(m.note)}</p>` : ''}</article>`;
  };
  return `<section class="card"><h2>Models in this session</h2><p class="sub">Counted since the session started${T.session ? ` (${esc(T.session.id.replace('_', ' '))}, ${esc(T.session.state)})` : ''}. Times are wall-clock per call, including any wait in a queue.</p>
    <div class="tm-models">${T.models.map(row).join('')}</div></section>`;
}

async function render() {
  if (ctx.view.hidden || busy) return;
  busy = true;
  try {
    const T = await get('/api/telemetry', {}, { fresh: true });
    if (!T.ready) { ctx.view.innerHTML = '<p class="note">Collecting the first samples…</p>'; return; }
    const total = T.components.reduce((a, c) => a + c.cpu, 0);
    const top = [...T.components].sort((a, b) => b.cpu - a.cpu)[0];
    ctx.view.innerHTML = `<header class="view-head"><div><h1>Telemetry${isLive() ? ' <span class="mode-tag" data-mode="live"><i aria-hidden="true"></i>Live</span>' : ''}</h1>
      <p>What each part of the system costs right now. Sampled every ${T.interval_s} s; lines show the last 10 minutes.</p></div></header>
      <div class="figure-row" style="margin-bottom:18px">
        <div class="figure"><div class="v">${pct(T.cpu_total)}</div><div class="l">CPU, whole PC (${T.ncpu} logical cores)</div>${spark(T.cpu_hist, 100)}</div>
        <div class="figure"><div class="v">${cores(total)}</div><div class="l">CPU used by Safe City components</div></div>
        <div class="figure"><div class="v">${esc(top && top.cpu > 0 ? top.label : '–')}</div><div class="l">largest CPU user now</div></div>
        <div class="figure"><div class="v">${num(T.mem_used_mb / 1024, 1)} GB</div><div class="l">memory in use, of ${num(T.mem_total_mb / 1024, 0)} GB</div></div>
      </div>
      <div class="tm-gpus">${T.gpus.map((g, i) => gpuCard(g, T.gpu_hist.map((h) => h[i]), T.dec_hist.map((h) => h[i]))).join('')}</div>
      ${componentsCard(T)}
      ${modelsCard(T)}`;
  } catch (e) {
    ctx.view.innerHTML = `<div class="empty">${esc(e.body?.error || e.message)}</div>`;
  } finally { busy = false; }
}

export default {
  id: 'telemetry', title: 'Telemetry', deck: false,
  async mount(c) {
    ctx = c;
    ctx.view.classList.add('pad');
    ctx.side.innerHTML = `<p class="small">Components are found by their process: the GPU worker (detection and tracking), ffmpeg decoders, speed helpers, plate readers, the Re-ID helper and this server.</p>
      <p class="small">Per-process GPU figures come from nvidia-smi, which only samples while this screen is open.</p>`;
    ctx.view.innerHTML = '<p class="note">Loading telemetry…</p>';
    await render();
  },
  show() { clearInterval(timer); render(); timer = setInterval(render, 2000); },
  hide() { clearInterval(timer); },
};
