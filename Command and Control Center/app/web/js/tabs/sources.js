// Tab 6: sources and settings — ingestion state, per-camera readiness, and the speed rule.
import { get, post, forget, isLive } from '../api.js';
import { esc, calibTag, hm, hms, sod } from '../util.js';
import { live } from '../live.js';

let ctx;

function ruleForm(s) {
  return `<h2 class="panel-h" style="margin-bottom:10px">Speed rule</h2>
    <form class="settings-form" id="rule">
      <label class="field">Speed limit (km/h)<input type="number" name="speed_limit_kmh" value="${s.speed_limit_kmh}" min="10" max="120" step="1"></label>
      <label class="field">Fine above (km/h)<input type="number" name="fine_above_kmh" value="${s.fine_above_kmh}" min="10" max="150" step="1"></label>
      <label class="field">Seconds over before a case opens<input type="number" name="min_seconds_over" value="${s.min_seconds_over}" min="1" max="10" step="1"></label>
      <div style="display:flex;gap:10px;align-items:center"><button class="btn primary" type="submit">Save rule</button><span class="small" id="rule-msg"></span></div>
    </form>`;
}
function wireRule() {
  ctx.view.querySelector('#rule').onsubmit = async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    const msg = ctx.view.querySelector('#rule-msg');
    try {
      const res = await post('/api/settings', { speed_limit_kmh: +f.get('speed_limit_kmh'), fine_above_kmh: +f.get('fine_above_kmh'), min_seconds_over: +f.get('min_seconds_over') });
      Object.assign(ctx.store.settings, res);
      forget('/api/violations');
      msg.textContent = isLive() ? 'Saved. The desk applies it now; the running worker raises alerts with the rule it started with.' : 'Saved. The violation desk uses the new rule.';
    } catch (err) { msg.textContent = err.body?.error || err.message; }
  };
}

const STATE = { starting: 'Starting', running: 'Running', stopping: 'Stopping', ended: 'Window finished', stopped: 'Stopped', failed: 'Failed' };
async function renderLive() {
  if (ctx.view.hidden) return;
  const r = await get('/api/status');
  const L = r.live.session, cap = r.live.capacity, st = L.stats;
  const lags = st ? Object.values(st.cams).filter((c) => !c.done).map((c) => c.lag) : [];
  const worst = lags.length ? Math.max(...lags) : 0;
  const focus = ctx.view.querySelector('#rule') && document.activeElement?.closest?.('#rule');
  if (focus) return;                      // don't redraw under someone editing the rule
  ctx.view.innerHTML = `<header class="view-head"><div><h1>Sources and settings <span class="mode-tag" data-mode="live"><i aria-hidden="true"></i>Live</span></h1><p>The live pipeline: what is running, how fast, and what each camera feeds into.</p></div></header>
    <div class="status-grid">
      <div class="status-card"><span class="h">Session</span><span class="v">${esc(STATE[L.state] || L.state)}</span><span class="small">${L.cameras.length} cameras, ${hms(L.T0)} to ${hms(L.T0 + L.dur)}${L.rate > 1 ? ` at ${L.rate}×` : ', real time'}. Started ${esc(L.started_at.replace('T', ' '))}.${L.stage ? ` ${esc(L.stage)}.` : ''}${L.error ? ` <span class="warn">${esc(L.error.split('\n').slice(-2).join(' '))}</span>` : ''}</span></div>
      <div class="status-card"><span class="h">Detection and tracking</span><span class="v">${st ? `${st.fps} / ${st.demand_fps}` : '–'}</span><span class="small">frames per second analysed of those arriving. GPU ${st ? Math.round(st.gpu_busy * 100) : 0} % busy, worst delay ${worst.toFixed(1)} s. YOLO26m and TrackTrack, as in the batch pipeline.</span></div>
      <div class="status-card"><span class="h">Capacity</span><span class="v">${Math.round(cap.fps_per_gpu)} fps</span><span class="small">about ${Math.floor(cap.fps_per_gpu / 5)} cameras at 5 fps on one GPU, ${esc(cap.basis || '')}.</span></div>
      <div class="status-card"><span class="h">Vehicles</span><span class="v">${L.vehicles}</span><span class="small">summarised as they left a view, with ${live.alerts.size} speed alert${live.alerts.size === 1 ? '' : 's'}.</span></div>
      <div class="status-card"><span class="h">Number plates (ANPR)</span><span class="v">${L.plates_read}</span><span class="small">read on the CPU${L.plates_queued ? `, ${L.plates_queued} waiting` : ''}. ${r.anpr.available ? 'Gate and plate cameras, plus every speed alert.' : esc(r.anpr.reason || 'ANPR not installed.')}</span></div>
      <div class="status-card"><span class="h">Re-ID index</span><span class="v">${L.reid_indexed}</span><span class="small">vehicles embedded with Occurra on the GPU, searchable in Vehicle search.</span></div>
    </div>
    ${ruleForm(ctx.store.settings)}
    <h2 class="panel-h" style="margin:22px 0 10px">Live cameras</h2>
    <div class="table-wrap"><table class="data"><thead><tr><th>Camera</th><th>Site</th><th>Recording</th><th class="num">In view</th><th class="num">Delay</th><th>Speed calibration</th><th>Plates</th></tr></thead>
    <tbody>${L.camera_info.map((c) => {
      const cam = ctx.store.camByName.get(c.camera), x = st?.cams?.[c.camera];
      return `<tr><td><strong>${esc(c.short)}</strong></td><td>${esc(cam?.site_id ?? '')}<div class="small">${esc(cam?.site_name ?? '')}</div></td>
        <td>${c.segments.map((g) => `${esc(g.clip)}<div class="small">${g.width}×${g.height}, ${g.basis === 'nvr_overlay' ? 'NVR overlay clock' : 'file clock'}</div>`).join('')}</td>
        <td class="num">${x ? (x.done ? 'done' : x.n) : '–'}</td><td class="num">${x && !x.done ? `${x.lag.toFixed(1)} s` : '–'}</td>
        <td>${calibTag(c.calibration)}</td><td>${c.plates ? 'Every vehicle' : 'Speed alerts only'}</td></tr>`;
    }).join('')}</tbody></table></div>`;
  wireRule();
}

async function render() {
  if (isLive()) return renderLive();
  const st = await get('/api/status', {}, { fresh: true });
  const s = ctx.store.settings;
  const prox = st.proxies;
  const failure = prox.failures?.[0];
  ctx.view.innerHTML = `<header class="view-head"><div><h1>Sources and settings</h1><p>What has been ingested, what each camera can do, and the rule the violation desk applies.</p></div></header>
    <div class="status-grid">
      <div class="status-card"><span class="h">Dense tracking</span><span class="v">${st.dense.completed_count ?? 0} / ${st.dense.planned_count ?? 0}</span><span class="small">recordings with per-frame vehicle boxes (${esc(st.dense.status ?? 'unknown')})</span></div>
      <div class="status-card"><span class="h">Speed estimates</span><span class="v">${st.speed.clips_done} / ${st.speed.clips_with_dense}</span><span class="small">recordings run through navspeed with their camera's calibration</span></div>
      <div class="status-card"><span class="h">Browser video</span><span class="v">On demand</span><span class="small">Footage is cut from the originals as needed (${st.chunks_cached} chunks cached). Full proxies: ${prox.completed ?? 0} of ${prox.planned ?? 0}${failure ? `, batch stopped on ${esc(failure.camera)}: ${esc(failure.error)}` : ''}.</span></div>
      <div class="status-card"><span class="h">Number plates (ANPR)</span><span class="v">${st.anpr.available ? 'Ready' : 'Not installed'}</span><span class="small">${st.anpr.available ? 'anpr_core v2 runs per track on request.' : esc(st.anpr.reason || '')}</span></div>
    </div>
    <h2 class="panel-h" style="margin-bottom:10px">Speed rule</h2>
    <form class="settings-form" id="rule">
      <label class="field">Speed limit (km/h)<input type="number" name="speed_limit_kmh" value="${s.speed_limit_kmh}" min="10" max="120" step="1"></label>
      <label class="field">Fine above (km/h)<input type="number" name="fine_above_kmh" value="${s.fine_above_kmh}" min="10" max="150" step="1"></label>
      <label class="field">Seconds over before a case opens<input type="number" name="min_seconds_over" value="${s.min_seconds_over}" min="1" max="10" step="1"></label>
      <div style="display:flex;gap:10px;align-items:center"><button class="btn primary" type="submit">Save rule</button><span class="small" id="rule-msg"></span></div>
    </form>
    <p class="small" style="margin:-10px 0 22px">One universal rule for now. Per-road limits (main boulevard, side streets) come later.</p>
    <h2 class="panel-h" style="margin-bottom:10px">Cameras (${ctx.store.cameras.length} in scope)</h2>
    <div class="table-wrap"><table class="data"><thead><tr><th>Camera</th><th>Site</th><th>Recordings</th><th>Footage</th><th>Clock</th><th>Speed calibration</th><th>Plates</th></tr></thead>
    <tbody>${ctx.store.cameras.map((c) => {
      const k = c.clips;
      const span = k.length ? `${hm(Math.min(...k.map((x) => sod(x.start))))}–${hm(Math.max(...k.map((x) => sod(x.start) + x.duration_s)))}` : '';
      const dense = k.filter((x) => x.dense).length;
      const ov = k.filter((x) => x.basis === 'nvr_overlay').length;
      return `<tr><td><strong>${esc(c.short)}</strong><div class="small">${esc(c.kml_id ?? 'no survey position')}</div></td>
        <td>${esc(c.site_id ?? '')}<div class="small">${esc(c.site_name ?? '')}</div></td>
        <td>${k.length}<div class="small">${dense ? `${dense} dense-tracked` : 'not tracked yet'}</div></td>
        <td>${span}<div class="small">${k[0] ? `${esc(k[0].codec)}, ${k[0].width}×${k[0].height}` : ''}</div></td>
        <td>${ov ? `<span class="tag verified">Overlay aligned</span><div class="small">${ov} of ${k.length} recordings</div>` : '<span class="tag nodata">File clock only</span>'}</td>
        <td>${calibTag(c.calibration.status)}</td>
        <td>${esc(c.anpr ?? '')}</td></tr>`;
    }).join('')}</tbody></table></div>`;
  ctx.view.querySelector('#rule').onsubmit = async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    const msg = ctx.view.querySelector('#rule-msg');
    try {
      const res = await post('/api/settings', { speed_limit_kmh: +f.get('speed_limit_kmh'), fine_above_kmh: +f.get('fine_above_kmh'), min_seconds_over: +f.get('min_seconds_over') });
      Object.assign(ctx.store.settings, res);
      forget('/api/violations');
      msg.textContent = 'Saved. The violation desk uses the new rule.';
    } catch (err) { msg.textContent = err.body?.error || err.message; }
  };
}

export default {
  id: 'sources', title: 'Sources and settings', deck: false,
  async mount(c) {
    ctx = c; ctx.view.classList.add('pad');
    ctx.side.innerHTML = isLive() ? '<p class="small">Live mode reads the original 9 Oct recordings as camera streams. Results are written under app/data/live/&lt;session&gt;.</p>'
      : '<p class="small">Data roots: data/v1 (Codex prep), the Occurra Re-ID index, SpeedEstimation calibrations, and the original NVR footage, all read-only.</p>';
    await render();
    if (isLive()) setInterval(renderLive, 5000);
  },
  show() { if (ctx) render(); },
};
