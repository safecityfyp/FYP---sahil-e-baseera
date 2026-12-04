// Tab 4: vehicle search. A toolbar at the top (search by vehicle, by plate, the watchlist), the vehicles to
// start from on the left (recent live vehicles, or the verified identities in Demo mode), results on the
// right. Re-ID results are ranked per camera by appearance weighed by the road graph; the operator marks
// each one "Same vehicle" or "Not this one", and the confirmed sightings make a trail on the map.
import { get, post, isLive } from '../api.js';
import { esc, timeOf, CLASS_LABEL } from '../util.js';
import { openEvidence } from '../player.js';
import { prefs, bridgeHops } from '../prefs.js';
const viaTag = (v) => (v ? `<span class="via ${v.kind}" title="${v.kind === 'confirmed' ? 'Found through a sighting you confirmed and marked as a bridge' : `Found through an automatic bridge (${v.hop} hop): a sighting that matched the query at 0.90 or more; this car scored 0.88 or more through it`}">via ${esc(v.short || v.camera)}${v.kind === 'confirmed' ? ' (your bridge)' : ' bridge'}${v.both ? ' + query' : ''}</span>` : '');

let ctx, idents = [], current = null, windowMin = 15, mode = 'vehicle', decisions = {}, lastResult = null, leftMode = 'ranked', resultSort = 'best';
const EXAMPLE = { camera: 'C4-D03', clip: 'D03_20261009164552', track: 714 };
const kOf = (x) => `${x.camera}|${x.clip}|${x.track_id ?? x.track}`;

function toolbar() {
  const ex = isLive() ? { camera: '', clip: '', track: '' } : EXAMPLE;
  return `<div class="search-bar">
    <div class="seg" role="tablist" aria-label="Search by" id="s-mode">
      ${[['vehicle', 'By vehicle'], ['plate', 'By plate'], ['watch', 'Watchlist']].map(([k, t]) => `<button type="button" role="tab" data-mode="${k}" aria-selected="${mode === k}">${t}</button>`).join('')}
    </div>
    <form class="sb-form" id="q-form" data-for="vehicle">
      <label class="sb-f">Camera<input class="text" type="text" name="camera" value="${ex.camera}" autocomplete="off" spellcheck="false" placeholder="Pick a vehicle" size="8"></label>
      <label class="sb-f">Recording<input class="text" type="text" name="clip" value="${ex.clip}" autocomplete="off" spellcheck="false" size="20"></label>
      <label class="sb-f">Track<input class="text" type="number" name="track" value="${ex.track}" min="1" style="width:90px"></label>
      <label class="sb-f">Within<select id="q-window" class="text"><option value="15" selected>15 minutes</option><option value="30">30 minutes</option><option value="0">any time</option></select></label>
      <button class="btn primary" type="submit">Search other cameras</button>
    </form>
    <form class="sb-form" id="p-form" data-for="plate" hidden>
      <label class="sb-f">Plate<input class="text" name="q" placeholder="e.g. LEC6279" autocomplete="off" spellcheck="false" size="12"></label>
      <button class="btn primary" type="submit">Find</button>
      <span class="small">Matches allow one character difference. ${isLive() ? 'Live plate reads.' : 'Plates from the ANPR batch.'}</span>
    </form>
    <div class="sb-form" data-for="watch" hidden>
      <form id="w-form" class="sb-form"><label class="sb-f">Add a plate<input class="text" name="plate" placeholder="e.g. LEC6279" autocomplete="off" spellcheck="false" size="12"></label><button class="btn" type="submit">Add</button></form>
      <div id="w-list" class="w-chips"></div>
    </div>
  </div>`;
}
function wireToolbar() {
  const v = ctx.view;
  v.querySelector('#s-mode').onclick = (e) => {
    const b = e.target.closest('[data-mode]'); if (!b) return;
    mode = b.dataset.mode;
    v.querySelectorAll('#s-mode [role="tab"]').forEach((x) => x.setAttribute('aria-selected', String(x === b)));
    v.querySelectorAll('.search-bar [data-for]').forEach((f) => { f.hidden = f.dataset.for !== mode; });
    if (mode === 'watch') get('/api/watchlist', {}, { fresh: true }).then(renderWatch);
  };
  v.querySelector('#q-form').onsubmit = (e) => { e.preventDefault(); const f = new FormData(e.target); run({ camera: f.get('camera').trim(), clip: f.get('clip').trim(), track: +f.get('track') }); };
  v.querySelector('#q-window').onchange = (e) => { windowMin = +e.target.value; if (current) run(current); };
  v.querySelector('#p-form').onsubmit = (e) => { e.preventDefault(); plateSearch(new FormData(e.target).get('q')); };
  v.querySelector('#w-form').onsubmit = async (e) => { e.preventDefault(); const f = new FormData(e.target); try { renderWatch(await post('/api/watchlist', { plate: f.get('plate') })); e.target.reset(); } catch (err) { alert(err.body?.error || err.message); } };
  v.querySelector('#w-list').onclick = async (e) => {
    const rm = e.target.closest('[data-rm]'); if (rm) { renderWatch(await post('/api/watchlist', { plate: rm.dataset.rm, remove: true })); return; }
    const w = e.target.closest('[data-watch]'); if (w) plateSearch(w.dataset.watch);
  };
}
function fillQuery(q) { const f = ctx.view.querySelector('#q-form'); f.camera.value = q.camera; f.clip.value = q.clip; f.track.value = q.track; }

// ---------- Re-ID results with the operator's verdicts ----------
async function run(q) {
  current = q;
  const out = ctx.view.querySelector('#s-results');
  out.innerHTML = `<p class="note">${isLive() ? 'Searching the live Re-ID index…' : 'Searching 48,822 in-scope tracks…'}</p>`;
  let r;
  try {
    [r, decisions] = await Promise.all([get('/api/search/track', { camera: q.camera, clip: q.clip, track: q.track, k: 3, window_min: windowMin, bridge: bridgeHops() }),
      get('/api/reid/links', { camera: q.camera, clip: q.clip, track: q.track }, { fresh: true }).then((d) => d.decisions).catch(() => ({}))]);
  } catch (e) { out.innerHTML = `<div class="empty">${esc(e.body?.error || e.message)}</div>`; return; }
  lastResult = r;
  renderResults();
}
function renderResults() {
  const r = lastResult, q = current, out = ctx.view.querySelector('#s-results');
  const same = Object.values(decisions).filter((d) => d === 'same' || d === 'bridge').length;
  const br = r.bridging || { auto_hops: 0, confirmed: [] };
  const hopKey = isLive() ? 'bridgeLive' : 'bridgeDemo';
  const verdict = (x) => decisions[kOf(x)];
  const camsSorted = [...r.cameras].sort(resultSort === 'time' ? (a, b) => a.results[0].dt_s - b.results[0].dt_s : (a, b) => (b.results[0].adj ?? b.results[0].cos) - (a.results[0].adj ?? a.results[0].cos));
  out.innerHTML = `
    <div class="query-card">${r.query.crop ? `<img src="${r.query.crop}" alt="Query vehicle">` : ''}
      <div><div class="panel-h">Query</div><div><strong>${esc(r.query.short)}</strong>, track ${r.query.track_id}, ${esc(timeOf(r.query.time))}</div>
      <div class="small">${esc(r.model)}. Ranked per camera by appearance weighed by the road graph. Mark each candidate you check: confirmed sightings are always on its trail, rejected ones never.</div></div>
      <div class="qc-acts"><button class="btn primary" type="button" data-trail="model">Show its trail on the map</button>
        <button class="btn" type="button" data-trail="confirmed" ${same ? '' : 'disabled'} title="${same ? '' : 'Confirm at least one sighting first'}">Trail of confirmed sightings (${same})</button>
        <button class="btn" type="button" data-play-query>Play query</button></div></div>
    <div class="bridge-bar"><span class="small"><strong>Bridge search</strong>: a sighting seen from a different side can find views the query cannot. ${br.confirmed.length ? `${br.confirmed.length} of your bridges in use.` : 'Mark a result “Same + bridge” to search from it too.'}</span>
      <div class="seg" role="group" aria-label="Automatic bridges"><span class="small" style="align-self:center;padding:0 6px">Automatic</span>${[0, 1, 2].map((h) => `<button type="button" data-hops="${h}" aria-pressed="${br.auto_hops === h}">${h ? `${h} hop${h > 1 ? 's' : ''}` : 'Off'}</button>`).join('')}</div></div>
    <div class="res-sort"><span class="small">${r.cameras.length} cameras with a likely match${r.cameras.some((c) => c.results.some((x) => x.via)) ? ', some found through a bridge' : ''}.</span>
      <div class="seg" role="group" aria-label="Order the cameras"><button type="button" data-sort="best" aria-pressed="${resultSort === 'best'}">Best match first</button><button type="button" data-sort="time" aria-pressed="${resultSort === 'time'}">In time order</button></div></div>
    ${camsSorted.map((c) => `<div class="result-cam"><div class="who"><div class="id">${esc(c.short)}</div><div class="site">${esc(c.site_id ?? 'off graph')}</div></div>
      <div class="result-cards">${c.results.map((x) => { const d = verdict(x); return `<div class="rcard" data-v="${d || ''}">
        <button class="rc-open" type="button" data-cam="${esc(x.camera)}" data-clip="${esc(x.clip)}" data-track="${x.track_id}" aria-label="Open ${esc(c.short)} track ${x.track_id}">
        ${x.crop ? `<img src="${x.crop}" alt="" loading="lazy">` : '<div class="hatch" style="height:96px"></div>'}
        <div class="row"><span class="cos" title="Appearance ${x.cos.toFixed(3)}${x.adj < x.cos ? `, ${(x.cos - x.adj).toFixed(3)} off for the time gap` : ''}">${(x.adj ?? x.cos).toFixed(3)}</span><span class="dt">${x.dt_s > 0 ? '+' : ''}${Math.abs(x.dt_s) < 60 ? `${Math.round(x.dt_s)} s` : `${Math.round(x.dt_s / 60)} min`}</span></div>
        <div class="bar-cos"><i style="width:${Math.max(0, ((x.adj ?? x.cos) - 0.6) / 0.4) * 100}%"></i></div>
        <div class="small">${esc(timeOf(x.time))}, track ${x.track_id}</div>${viaTag(x.via)}</button>
        <div class="rc-verdict" role="group" aria-label="Is this the same vehicle?">
          <button type="button" class="vd yes" data-d="same" aria-pressed="${d === 'same'}" data-k="${esc(kOf(x))}">Same vehicle</button>
          <button type="button" class="vd yes" data-d="bridge" aria-pressed="${d === 'bridge'}" data-k="${esc(kOf(x))}" title="Same vehicle, and search from this sighting too: it can find this car from sides the query cannot">Same + bridge</button>
          <button type="button" class="vd no" data-d="different" aria-pressed="${d === 'different'}" data-k="${esc(kOf(x))}">Not this one</button></div></div>`; }).join('')}</div></div>`).join('') || '<div class="empty">No candidates in this time window.</div>'}`;
  out.onclick = async (e) => {
    const so = e.target.closest('[data-sort]'); if (so) { resultSort = so.dataset.sort; renderResults(); return; }
    const hp = e.target.closest('[data-hops]'); if (hp) { prefs.set(hopKey, +hp.dataset.hops); run(q); return; }
    const vd = e.target.closest('.vd');
    if (vd) {
      const [camera, clip, track] = vd.dataset.k.split('|');
      const d = vd.getAttribute('aria-pressed') === 'true' ? 'clear' : vd.dataset.d;
      await post('/api/reid/confirm', { query: q, match: { camera, clip, track: +track }, decision: d });
      if (d === 'clear') delete decisions[vd.dataset.k]; else decisions[vd.dataset.k] = d;
      if (d === 'bridge' || (d === 'clear' && vd.dataset.d === 'bridge')) run(q);   // search again with the new bridge
      else renderResults();
      return;
    }
    const b = e.target.closest('.rc-open');
    if (b) return openEvidence({ camera: b.dataset.cam, clip: b.dataset.clip, track: +b.dataset.track, settings: ctx.store.settings, onSearch: run });
    if (e.target.closest('[data-play-query]')) openEvidence({ ...q, settings: ctx.store.settings, onSearch: run });
    const t = e.target.closest('[data-trail]');
    if (t) ctx.go('map', { trail: { camera: q.camera, clip: q.clip, track: q.track, ...(t.dataset.trail === 'confirmed' ? { confirmed: '1' } : {}) } });
  };
}

function renderWatch(d) {
  ctx.view.querySelector('#w-list').innerHTML = d.items.length ? d.items.map((w) => `<span class="w-chip"><button class="btn sm" type="button" data-watch="${esc(w.plate)}"><span class="plate sm">${esc(w.plate)}</span><span class="${w.hits.length ? 'c2' : 'small'}">${w.hits.length ? `${w.hits.length} sighting${w.hits.length === 1 ? '' : 's'}` : 'not seen'}</span></button><button class="icon-btn" type="button" data-rm="${esc(w.plate)}" aria-label="Remove ${esc(w.plate)}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg></button></span>`).join('') : '<span class="small">No plates on the watchlist.</span>';
}

async function plateSearch(q) {
  const out = ctx.view.querySelector('#s-results');
  out.innerHTML = '<p class="note">Searching plate reads…</p>';
  const r = await get('/api/plates', { q }, { fresh: true });
  out.innerHTML = `<div class="query-card"><div><div class="panel-h">Plate ${esc(r.query || '(all)')}</div><div class="small">${r.tracks_read} vehicles read so far, ${r.with_plate} with a plate, ${r.confirmed} good reads. A plate match is a lead: open the footage to confirm it.</div></div></div>
    ${r.results.length ? `<div class="result-cards">${r.results.map((x) => `<div class="rcard"><button class="rc-open" type="button" data-cam="${esc(x.camera)}" data-clip="${esc(x.clip)}" data-track="${x.track_id}">
      ${x.crop ? `<img src="${x.crop}" alt="" loading="lazy" style="object-fit:contain;background:#000">` : '<div class="hatch" style="height:96px"></div>'}
      <div class="row"><span class="plate sm">${esc(x.plate)}</span><span class="dt">${Math.round((x.confidence || 0) * 100)}%</span></div>
      <div class="small">${esc(x.short)}, ${esc(timeOf(x.time))}, ${x.status === 'confirmed' ? 'good read' : 'check read'}</div></button></div>`).join('')}</div>` : `<div class="empty">${isLive() ? 'No plate reads match yet in this live session.' : 'No plate reads match yet.'}</div>`}`;
  out.onclick = (e) => { const b = e.target.closest('.rc-open'); if (b) openEvidence({ camera: b.dataset.cam, clip: b.dataset.clip, track: +b.dataset.track, settings: ctx.store.settings, onSearch: run }); };
}

function renderIdents() {
  const list = ctx.view.querySelector('#s-idents');
  list.innerHTML = `<div class="ident-list">${idents.map((g) => `<button class="ident" type="button" data-id="${esc(g.id)}"><span class="n">${esc(g.name)}</span><span class="k">${g.cameras.length} cams</span><span class="c">${esc(g.cameras.slice(0, 6).join(', '))}${g.cameras.length > 6 ? '…' : ''}</span></button>`).join('')}</div>`;
  list.onclick = (e) => { const b = e.target.closest('.ident'); if (b) openEvidence({ montage: b.dataset.id, settings: ctx.store.settings }); };
}

// ---------- vehicles seen on the most cameras with a clear Re-ID match (default list) ----------
let rankedTimer = 0;
async function renderRanked() {
  const list = ctx.view.querySelector('#s-idents');
  if (!list || leftMode !== 'ranked') return;
  const r = await get('/api/reid/ranked', {}, { fresh: true }).catch((e) => ({ status: 'error', error: e.message, vehicles: [] }));
  if (leftMode !== 'ranked') return;
  if (r.status === 'computing') { list.innerHTML = '<p class="note">Ranking every vehicle by how many cameras saw it, the first time only. A few seconds…</p>'; clearTimeout(rankedTimer); rankedTimer = setTimeout(renderRanked, 3000); return; }
  if (!r.vehicles.length) { list.innerHTML = `<p class="small">${isLive() ? 'No vehicle has a clear match on another camera yet. They appear as vehicles pass more cameras.' : 'No ranked vehicles.'}</p>`; return; }
  list.innerHTML = `<p class="small rank-help">Vehicles with a clear Re-ID match on the most other cameras, then the strongest matches. Pick one to see where it went.</p>
    <div class="ranked">${r.vehicles.slice(0, 120).map((v, i) => `<button class="rk" type="button" data-cam="${esc(v.camera)}" data-clip="${esc(v.clip)}" data-track="${v.track_id}">
      ${v.crop ? `<img src="${esc(v.crop)}" alt="" loading="lazy">` : '<span class="noimg"></span>'}
      <span class="rk-main"><span class="rk-n"><b>${v.n_cams + 1}</b> cameras</span><span class="small">${esc(v.short)} ${esc(timeOf(v.time))}</span>
        <span class="rk-bar" title="Average match ${Math.round(v.conf * 100)}%"><i style="width:${Math.max(4, Math.min(100, (v.conf - 0.6) / 0.4 * 100))}%"></i></span>
        <span class="rk-cams small">${esc(v.cams.slice(0, 5).map((c) => c.short).join(', '))}${v.cams.length > 5 ? ` +${v.cams.length - 5}` : ''}</span></span>
      <span class="rk-rank">${i + 1}</span></button>`).join('')}</div>`;
  if (isLive()) { clearTimeout(rankedTimer); rankedTimer = setTimeout(() => { if (!ctx.view.hidden && !list.matches(':hover')) renderRanked(); }, 15000); }
}
function setLeft(m) {
  leftMode = m;
  ctx.view.querySelectorAll('#s-left [data-left]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.left === m)));
  ctx.view.querySelector('#s-more')?.setAttribute('hidden', '');
  shownKeys = null;
  if (m === 'ranked') renderRanked();
  else if (m === 'recent') renderRecent(true);
  else renderIdents();
}

// ---------- live mode: recent vehicles instead of the verified identities ----------
let recentTimer = 0, shownKeys = null;
const vkey = (v) => `${v.camera}|${v.track_id}`;
async function renderRecent(force) {
  const list = ctx.view.querySelector('#s-idents');
  if (!list || ctx.view.hidden || leftMode !== 'recent') return;
  const r = await get('/api/live/recent', {}, { fresh: true }).catch(() => ({ vehicles: [] }));
  const fresh = shownKeys ? r.vehicles.filter((v) => !shownKeys.has(vkey(v))) : [];
  // new vehicles wait behind a button, so the gallery never moves under the pointer
  if (shownKeys && !force && shownKeys.size) {
    const btn = ctx.view.querySelector('#s-more');
    btn.hidden = !fresh.length;
    btn.textContent = `Show ${fresh.length} new`;
    return;
  }
  shownKeys = new Set(r.vehicles.map(vkey));
  ctx.view.querySelector('#s-more').hidden = true;
  list.innerHTML = r.vehicles.length ? `<div class="recent-grid">${r.vehicles.map((v) => `<button class="recent" type="button" data-cam="${esc(v.camera)}" data-clip="${esc(v.clip)}" data-track="${v.track_id}" ${v.indexed ? '' : 'aria-disabled="true"'}>
      <img src="${esc(v.crop)}" alt="" loading="lazy"><span class="l1">${esc(v.short)} ${esc(timeOf(v.time))}</span><span class="l2">${esc(CLASS_LABEL[v.cls] || v.cls)}${v.indexed ? '' : ', indexing'}</span></button>`).join('')}</div>`
    : '<p class="small">Vehicles appear here a few seconds after they leave a camera’s view.</p>';
}

export default {
  id: 'search', title: 'Vehicle search', deck: false,
  async mount(c) {
    ctx = c;
    ctx.view.classList.add('pad');
    const live = isLive();
    ctx.view.innerHTML = `<header class="view-head"><div><h1>Vehicle search${live ? ' <span class="mode-tag" data-mode="live"><i aria-hidden="true"></i>Live</span>' : ''}</h1>
        <p>${live ? 'Every vehicle that passes a live camera is embedded with the Occurra Re-ID model as it leaves the view. Pick one to find it on the other cameras.' : 'Find one vehicle across the society. Verified identities replay as a montage; any track can be searched across all cameras.'}</p></div></header>
      ${toolbar()}
      <div class="search-layout">
        <section class="s-start" aria-label="Vehicles to start from"><div class="recent-h"><div class="seg" role="group" aria-label="List" id="s-left">
            <button type="button" data-left="ranked" aria-pressed="true">Seen on most cameras</button>${live ? '<button type="button" data-left="recent" aria-pressed="false">Most recent</button>' : '<button type="button" data-left="idents" aria-pressed="false">Verified identities</button>'}</div>
          ${live ? '<button class="btn sm" type="button" id="s-more" hidden></button>' : ''}</div><div id="s-idents"></div></section>
        <section aria-label="Search results" id="s-results"><div class="empty">${live ? 'Pick a recent vehicle, or search a plate above.' : 'Search a track above, or pick a verified identity to watch its montage.'}</div></section>
      </div>`;
    wireToolbar();
    ctx.view.querySelector('#s-left').onclick = (e) => { const b = e.target.closest('[data-left]'); if (b) setLeft(b.dataset.left); };
    ctx.view.querySelector('#s-idents').addEventListener('click', (e) => { const b = e.target.closest('.recent, .rk'); if (b) { const q = { camera: b.dataset.cam, clip: b.dataset.clip, track: +b.dataset.track }; fillQuery(q); run(q); } });
    if (live) {
      ctx.view.querySelector('#s-more').onclick = () => renderRecent(true);
      recentTimer = setInterval(() => renderRecent(false), 8000);
    } else idents = (await get('/api/identities')).groups;
    setLeft('ranked');
  },
  show() { if (leftMode === 'recent') renderRecent(false); else if (leftMode === 'ranked' && isLive()) renderRanked(); },
  open(q) { if (q?.camera) { fillQuery(q); run(q); } },
};
