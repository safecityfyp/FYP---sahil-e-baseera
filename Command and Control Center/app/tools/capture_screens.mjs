// Captures usage screenshots of every tab at 1920x1080 by driving headless Edge over the
// DevTools protocol (no extra packages). The app server must be running on 127.0.0.1:8770.
//   node capture_screens.mjs <output folder>
// Read-only: it never records a review decision.
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const EDGE = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
const BASE = 'http://127.0.0.1:8770';
const OUT = process.argv[2] || 'screenshots';
const PORT = 9333;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
fs.mkdirSync(OUT, { recursive: true });

const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'sca-capture-'));
const edge = spawn(EDGE, ['--headless=new', `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`, '--window-size=1920,1080',
  '--hide-scrollbars', '--mute-audio', '--autoplay-policy=no-user-gesture-required', '--no-first-run', 'about:blank'], { stdio: 'ignore' });

let ws, id = 0;
const pending = new Map();
const events = [];
async function connect() {
  for (let i = 0; i < 50; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
      const page = list.find((t) => t.type === 'page');
      if (page) { ws = new WebSocket(page.webSocketDebuggerUrl); break; }
    } catch { /* not up yet */ }
    await sleep(200);
  }
  await new Promise((r) => ws.addEventListener('open', r, { once: true }));
  ws.addEventListener('message', (m) => {
    const d = JSON.parse(m.data);
    if (d.id && pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); } else if (d.method) events.push(d.method);
  });
}
const send = (method, params = {}) => new Promise((res, rej) => { const i = ++id; pending.set(i, (d) => (d.error ? rej(new Error(`${method}: ${d.error.message}`)) : res(d.result))); ws.send(JSON.stringify({ id: i, method, params })); });
async function ev(expr) {
  const r = await send('Runtime.evaluate', { expression: `(async () => { ${expr} })()`, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(`eval failed: ${r.exceptionDetails.exception?.description || r.exceptionDetails.text}\n${expr}`);
  return r.result.value;
}
async function waitFor(expr, ms = 20000) {
  const t = Date.now();
  while (Date.now() - t < ms) { if (await ev(`return !!(${expr});`).catch(() => false)) return true; await sleep(250); }
  console.warn('timeout waiting for', expr);
  return false;
}
async function nav(hash, debug = true) {
  events.length = 0;
  await send('Page.navigate', { url: `${BASE}/?mode=demo${debug ? '&debug' : ''}#${hash}` });
  for (let i = 0; i < 100 && !events.includes('Page.loadEventFired'); i++) await sleep(100);
  await waitFor(`document.querySelector('.view:not([hidden])')`);
}
const index = [];
let n = 0;
async function shot(slug, tab, caption) {
  n += 1;
  const name = `${String(n).padStart(2, '0')}-${slug}.png`;
  const { data } = await send('Page.captureScreenshot', { format: 'png' });
  fs.writeFileSync(path.join(OUT, name), Buffer.from(data, 'base64'));
  index.push({ name, tab, caption });
  console.log(name);
}
const mapIdle = `window.__map && __map.loaded() && __map.areTilesLoaded()`;
const videosReady = (sel) => `[...document.querySelectorAll('${sel}')].every((v) => !v.getAttribute('src') || v.readyState >= 2)`;
const setTime = (s) => ev(`const x = document.getElementById('scrub'); x.value = ${s}; x.dispatchEvent(new Event('input'));`);
const T = (h, m, s) => h * 3600 + m * 60 + s;
async function clickAt(x, y) {
  for (const type of ['mouseMoved', 'mousePressed', 'mouseReleased']) await send('Input.dispatchMouseEvent', { type, x, y, button: 'left', clickCount: 1 });
}
async function hover(x, y) { await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y }); }

async function mapTab() {
  await nav('map');
  await waitFor(mapIdle, 30000); await sleep(1500);
  await shot('map-overview-satellite', 'Map', 'Whole society, west on top as on the master plan. Satellite imagery with everything outside the 13 surveyed blocks dimmed; double roads and main roads highlighted; 97 cameras with fields of view; replay clock at the start of the 9 Oct reference drive.');
  await ev(`document.querySelector('input[name=basemap][value=streets]').click();`);
  await waitFor(mapIdle, 30000); await sleep(1200);
  await shot('map-overview-streets', 'Map', 'Same view on the Streets basemap: block plates with their letters, OSM streets dimmed, main and double roads in road-paint white.');
  await ev(`__map.jumpTo({ center: [73.2005, 33.5715], zoom: 15.8, bearing: 270 });`);
  await waitFor(mapIdle, 30000); await sleep(1200);
  await shot('map-streets-blocks-detail', 'Map', 'Streets basemap closer in: block letters D, E and G painted on the plan, camera sites S40 to S45 with their names, and the fields of view at each junction.');
  await ev(`document.querySelector('input[name=basemap][value=imagery]').click();`);
  await ev(`__map.jumpTo({ center: [73.1925, 33.5745], zoom: 18.3, bearing: 270 });`);
  await waitFor(mapIdle, 30000); await sleep(1500);
  await shot('map-double-road-closeup', 'Map', 'Close-up near the Main Gate: each carriageway of a double road is drawn at true width as a light wash over the real asphalt, with dashed lane lines.');
  const cam = await ev(`const d = await (await fetch('/data/map/cameras.geojson')).json(); const f = d.features.find((x) => x.properties.channels === 'C3-D1'); return f.geometry.coordinates;`);
  await ev(`__map.jumpTo({ center: [${cam}], zoom: 17.2, bearing: 270 });`);
  await waitFor(mapIdle, 30000); await sleep(1200);
  await ev(`const p = __map.project([${cam}]); __map.fire('click', { point: p, lngLat: __map.unproject(p), originalEvent: new MouseEvent('click') });`);
  await sleep(1200);
  await shot('map-camera-inspector', 'Map', 'Clicking a camera (here the one on recorder channel C3-D1): its field of view brightens and the panel shows recorder, direction, camera type, footage and the reference-drive pass, with a button to watch it on the video wall.');
  await ev(`document.getElementById('jump-case').click();`);
  await sleep(2500); await waitFor(mapIdle, 30000); await sleep(800);
  await shot('map-s51-pass', 'Map', 'Jump to the fastest camera pass of the drive: S51 at 53.5 km/h. The site panel lists its camera and the pass; the replay car is on the boulevard and the speed readout turns red above the limit.');
  await ev(`document.getElementById('jump-peak').click();`);
  await sleep(2500); await waitFor(mapIdle, 30000); await sleep(800);
  await shot('map-top-speed-gap', 'Map', 'Jump to the drive\’s top speed: 65.2 km/h at 17:15:56, between S03 and S22, where no camera\’s field of view reaches. The map marks it as a coverage gap.');
  await ev(`document.getElementById('insp-close').click(); document.getElementById('follow').click(); __map.jumpTo({ zoom: 16.4 });`);
  await setTime(T(17, 3, 40));
  await ev(`document.querySelector('input[name=rate][value="16"]').click(); document.getElementById('play').click();`);
  await sleep(3500);
  await ev(`document.getElementById('play').click();`);
  await waitFor(mapIdle, 30000); await sleep(800);
  await shot('map-replay-follow', 'Map', 'Replay at 16× with "Follow car": the map tracks the GPS car, passing sites light up green, and the speed strip under the clock shows the whole drive against the 45 and 50 km/h lines.');
  await ev(`document.getElementById('follow').click(); document.querySelector('[data-layer=links]').click(); document.getElementById('map-fit').click();`);
  await sleep(1500); await waitFor(mapIdle, 30000); await sleep(800);
  await shot('map-reid-graph-layer', 'Map', 'Optional layer: the survey\’s camera-to-camera links (dashed blue), the road graph Re-ID uses between sites.');
  await ev(`document.querySelector('[data-layer=links]').click(); document.querySelector('[data-layer=cones]').click(); document.querySelector('[data-layer=sites]').click();`);
  await sleep(1200);
  await shot('map-layers-toggled', 'Map', 'Layer switches double as the legend: here fields of view and site names are switched off, leaving roads, cameras and blocks.');
  await ev(`document.querySelector('[data-layer=cones]').click(); document.querySelector('[data-layer=sites]').click();`);
}

async function wallTab() {
  await nav('wall');
  await setTime(T(16, 53, 6));
  await waitFor(videosReady('.tile video'), 30000); await sleep(2500);
  await shot('wall-default', 'Video wall', 'The demo wall: Main Gate (A4-CH2), S51 boulevard (C4-D3), S02 roundabout (A2-D6) and S50 (A2-D8), all on the global replay clock. Burned-in camera clocks agree with the tile clocks; boxes are the dense vehicle tracks.');
  await setTime(T(17, 5, 13));
  await waitFor(videosReady('.tile video'), 30000); await sleep(3000);
  await shot('wall-s51-cultus', 'Video wall', '17:05:13: the grey Cultus (track 714) passing S51 on the C4-D3 tile, the moment of the GPS speed case.');
  await ev(`document.querySelector('input[name=rate][value="4"]').click(); document.getElementById('play').click();`);
  await sleep(4000);
  await ev(`document.getElementById('play').click();`);
  await sleep(2000);
  await shot('wall-playing', 'Video wall', 'Playing at 4×: each tile cuts 20 s chunks from the original recording on demand and preloads the next; the strip shows each tile\’s recording coverage.');
  // open evidence by clicking track 714 on the C4-D3 tile
  await setTime(T(17, 5, 13));
  await waitFor(videosReady('.tile video'), 30000); await sleep(2500);
  const pt = await ev(`
    const tile = document.querySelectorAll('.tile')[1]; const c = tile.querySelector('canvas'); const r = c.getBoundingClientRect();
    const b = await (await fetch('/api/boxes?camera=C4-D03&clip=D03_20261009164552&t0=1161.2&t1=1161.7')).json();
    const f = b.frames.find((x) => x[1].some((y) => y[0] === 714)); const bx = f[1].find((y) => y[0] === 714);
    const sc = Math.min(r.width / b.width, r.height / b.height), ox = (r.width - b.width * sc) / 2, oy = (r.height - b.height * sc) / 2;
    return [r.left + ox + (bx[3] + bx[5]) / 2 * sc, r.top + oy + (bx[4] + bx[6]) / 2 * sc];`);
  await clickAt(pt[0], pt[1]);
  await waitFor(`document.getElementById('evidence').open && document.getElementById('ev-video').readyState >= 2`, 30000); await sleep(2000);
  await ev(`document.getElementById('ev-video').pause();`);
  await shot('wall-click-to-evidence', 'Video wall', 'Clicking a vehicle box on the wall opens its evidence: the target boxed with its speed for that second, the speed bars against 45/50, crops and plate panel.');
  await ev(`document.getElementById('evidence').close();`);
  await ev(`document.querySelector('[data-preset="1"]').click();`);
  await sleep(1000); await waitFor(videosReady('.tile video'), 40000); await sleep(3000);
  await shot('wall-preset-main-gate', 'Video wall', 'Preset "Main Gate S01": every recorded camera at the gate, 3 × 3.');
  await ev(`document.querySelector('[data-preset="3"]').click();`);
  await sleep(1000); await waitFor(videosReady('.tile video'), 40000); await sleep(3000);
  await shot('wall-preset-all-gates', 'Video wall', 'Preset "All five gates": one counting camera per society entrance. Tiles without footage at this time are hatched and say so.');
  await ev(`document.querySelector('[data-preset="2"]').click();`);
  await sleep(1000); await waitFor(videosReady('.tile video'), 40000); await sleep(3000);
  await shot('wall-preset-boulevard', 'Video wall', 'Preset "S51 and the boulevard": consecutive cameras along the main boulevard, useful for following one car.');
  await ev(`const f = document.getElementById('wall-filter'); f.value = 'S0'; f.dispatchEvent(new Event('input'));`);
  await sleep(600);
  await shot('wall-camera-picker', 'Video wall', 'Camera list filtered to sites S0x. It marks which cameras have a recording at the current time; click a tile, then a camera, to swap it in.');
}

async function violationsTab() {
  await nav('violations');
  await sleep(1500);
  await shot('violations-queue', 'Violations', 'The review queue: 389 speed candidates from navspeed on the dense tracks, plus the pinned S51 GPS case. Each row shows camera time and basis, vehicle, spot speed, calibration and status.');
  await ev(`document.getElementById('v-trusted').click();`); await sleep(600);
  await shot('violations-trusted-only', 'Violations', 'Filter: fine-grade calibration only (323 cases), the ones where an e-Challan can be issued once a plate is confirmed.');
  await ev(`const s = document.getElementById('v-cam'); s.value = 'C3-D1'; s.dispatchEvent(new Event('change'));`); await sleep(600);
  await shot('violations-camera-filter', 'Violations', 'Filtered to camera C3-D1, which the GPS drive validated to within 2.4 km/h.');
  await ev(`document.getElementById('v-trusted').click(); const s = document.getElementById('v-cam'); s.value = 'all'; s.dispatchEvent(new Event('change'));`); await sleep(400);
  await ev(`document.querySelector('#v-body tr[data-id="V-014"]').click();`);
  await waitFor(`document.getElementById('ev-video').readyState >= 2`, 30000); await sleep(1500);
  await ev(`const v = document.getElementById('ev-video'); v.pause(); v.currentTime = 1163.3 - 1159.118;`); await sleep(1500);
  await shot('violations-v014-annotated', 'Violations', 'Case V-014 (S51): the grey Cultus boxed at 44 km/h at the second the burned-in clock reads 17:05:15. The timeline shows video speed bars and the GPS line at 50–53 km/h; the panel explains the gap: a low-confidence calibration.');
  await ev(`document.querySelector('input[name=ev-view][value=raw]').click();`); await sleep(800);
  await shot('violations-v014-original', 'Violations', 'The same frame in "Original" view: the untouched recording, for verifying the evidence without overlays.');
  await ev(`document.querySelector('input[name=ev-view][value=annotated]').click(); const s = document.getElementById('ev-side'); s.scrollTo(0, s.scrollHeight);`); await sleep(800);
  await shot('violations-v014-review', 'Violations', 'The review panel: plate field, note, and "Issue e-Challan" locked with the reason (calibration not fine-grade). The reviewer can still ask for more evidence or reject.');
  await ev(`document.getElementById('ev-side').scrollTo(0, 260);`); await sleep(500);
  await shot('violations-v014-anpr', 'Violations', 'ANPR result for track 714: the plate was found on 111 frames but at 59 px and blurred the reads disagree, so the system reports no reliable read and shows the sharpest crop instead of guessing.');
  await ev(`document.getElementById('evidence').close();`);
  await ev(`document.getElementById('v-trusted').click();`); await sleep(400);
  await ev(`document.querySelector('#v-body tr[data-id]').click();`);
  await waitFor(`document.getElementById('ev-video').readyState >= 2`, 30000); await sleep(2500);
  await ev(`const v = document.getElementById('ev-video'); v.pause(); v.currentTime = Math.min(v.duration - 0.2, 2.5);`); await sleep(1500);
  await shot('violations-trusted-case', 'Violations', 'A case on a trusted calibration: spot speed per second above the 50 km/h line, calibration tag green. Issuing still needs a confirmed plate.');
  await ev(`document.getElementById('evidence').close(); document.getElementById('v-trusted').click();`);
  await ev(`const s = document.getElementById('v-cls'); s.value = 'motorcycle'; s.dispatchEvent(new Event('change'));`); await sleep(500);
  await shot('violations-motorcycles', 'Violations', 'Filtered to motorcycles.');
}

async function searchTab() {
  await nav('search');
  await sleep(1500);
  await shot('search-start', 'Vehicle search', 'Vehicle search: verified identities on the left (60 groups, the grey Cultus on 48 cameras first); search by any track on the right.');
  await ev(`document.querySelector('#q-form button[type=submit]').click();`);
  await waitFor(`document.querySelector('.rcard')`, 20000); await sleep(2500);
  await shot('search-track-results', 'Vehicle search', 'Searching from the Cultus at S51 (17:05:15) within 15 minutes: the best match on each camera with crop, cosine and time offset. Top hits are a grey Cultus on C3-D1, A3-CH4 and A4-CH8.');
  await ev(`document.querySelector('.view:not([hidden])').scrollTo(0, 700);`); await sleep(1200);
  await shot('search-track-results-more', 'Vehicle search', 'Further down the ranked cameras. A high cosine is a lead, not an identity: each card opens the footage to confirm.');
  await ev(`const s = document.getElementById('q-window'); s.value = '0'; s.dispatchEvent(new Event('change'));`);
  await sleep(2500); await ev(`document.querySelector('.view:not([hidden])').scrollTo(0, 0);`); await sleep(1500);
  await shot('search-any-time', 'Vehicle search', 'The same search with no time window.');
  await ev(`document.querySelector('.rcard').click();`);
  await waitFor(`document.getElementById('evidence').open && document.getElementById('ev-video').readyState >= 2`, 30000); await sleep(2000);
  await ev(`document.getElementById('ev-video').pause();`);
  await shot('search-result-evidence', 'Vehicle search', 'Opening a search result plays that track on its own camera, boxed, to confirm the match by eye.');
  await ev(`document.getElementById('evidence').close(); document.querySelector('.ident').click();`);
  await waitFor(`document.getElementById('ev-auto')`, 20000); await ev(`document.getElementById('ev-auto').checked = false;`);
  await waitFor(`document.getElementById('ev-video').readyState >= 2 && document.getElementById('ev-loading').hidden`, 30000); await sleep(2500);
  await ev(`document.getElementById('ev-video').pause();`);
  await shot('search-montage-cultus', 'Vehicle search', 'Montage of the verified grey Cultus: 47 sightings on 47 cameras in time order, each from 1 s before to 1 s after the track, with the filmstrip of crops below.');
  await ev(`document.querySelectorAll('.film-item')[6].click();`);
  await sleep(500); await waitFor(`document.getElementById('ev-video').readyState >= 2 && document.getElementById('ev-loading').hidden`, 30000); await sleep(2500);
  await ev(`document.getElementById('ev-video').pause();`);
  await shot('search-montage-later-sighting', 'Vehicle search', 'Jumping to a later sighting in the filmstrip: camera, time basis and Re-ID cosine for that segment.');
  await ev(`document.getElementById('evidence').close(); document.querySelectorAll('.ident')[1].click();`);
  await waitFor(`document.getElementById('ev-auto')`, 20000); await ev(`document.getElementById('ev-auto').checked = false;`);
  await sleep(500); await waitFor(`document.getElementById('ev-video').readyState >= 2 && document.getElementById('ev-loading').hidden`, 30000); await sleep(2500);
  await ev(`document.getElementById('ev-video').pause();`);
  await shot('search-montage-alto', 'Vehicle search', 'Montage of the verified white Suzuki Alto.');
  await ev(`document.getElementById('evidence').close();`);
}

async function statsTab() {
  await nav('stats');
  await waitFor(`document.getElementById('ch-bins')`, 20000); await sleep(1500);
  await shot('stats-overview', 'Statistics', 'Statistics: 124,229 vehicle tracks, 74 cameras, 663 camera-hours; tracks per five minutes by vehicle class, peaking around 17:00.');
  const p = await ev(`const r = document.querySelector('#ch-bins svg').getBoundingClientRect(); return [r.left + r.width * 0.56, r.top + r.height * 0.6];`);
  await hover(p[0], p[1]); await sleep(500);
  await shot('stats-tooltip', 'Statistics', 'Hovering a bar shows that five minutes broken down by class.');
  await hover(5, 5);
  await ev(`document.getElementById('ch-gates').scrollIntoView({ block: 'start' });`); await sleep(800);
  await shot('stats-gates', 'Statistics', 'Gate traffic: tracks per covered hour at each gate\’s counting camera, by class. Labelled as upper bounds because track splits can double-count.');
  await ev(`document.getElementById('ch-speed').scrollIntoView({ block: 'start' });`); await sleep(800);
  await shot('stats-speeds', 'Statistics', 'Spot speeds by camera: every tracked vehicle as a dot, the camera median as a tick, red dots over the 50 km/h fine threshold, calibration confidence beside each camera.');
  await ev(`document.getElementById('ch-cov').scrollIntoView({ block: 'start' });`); await sleep(800);
  await shot('stats-coverage', 'Statistics', 'Footage coverage per camera per half hour; brighter is more complete.');
  await ev(`const d = document.querySelectorAll('.card details')[0]; d.open = true; d.scrollIntoView({ block: 'center' });`); await sleep(800);
  await shot('stats-table-view', 'Statistics', 'Every chart has a table view for exact values and accessibility.');
}

async function sourcesTab() {
  await nav('sources');
  await sleep(1500);
  await shot('sources-status', 'Sources and settings', 'Pipeline state: dense tracking 59/59, speed estimates 51/59 (8 recordings have no calibration), video cut on demand, ANPR ready. Below, the speed rule the desk applies.');
  await ev(`document.querySelector('.view:not([hidden]) .table-wrap').scrollIntoView({ block: 'start' });`); await sleep(800);
  await shot('sources-cameras', 'Sources and settings', 'Per-camera readiness: site, recordings and dense tracking, footage span and codec, clock alignment, speed calibration and plate-reading quality.');
  await ev(`document.querySelector('.view:not([hidden])').scrollBy(0, 900);`); await sleep(600);
  await shot('sources-cameras-more', 'Sources and settings', 'More cameras: the clock column shows which recordings have an overlay-aligned clock and which only have the file clock.');
}

try {
  await connect();
  await send('Page.enable'); await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride', { width: 1920, height: 1080, deviceScaleFactor: 1, mobile: false });
  for (const f of [mapTab, wallTab, violationsTab, searchTab, statsTab, sourcesTab]) {
    try { await f(); } catch (e) { console.error(`${f.name} failed:`, e.message); }
  }
  const md = ['# Safe City Anchorage: usage screenshots', '', `Captured ${new Date().toISOString().slice(0, 16).replace('T', ' ')} at 1920×1080 from the running app by \`app/tools/capture_screens.mjs\` (headless Edge). Real 9 Oct 2026 data throughout.`, ''];
  let tab = null;
  for (const s of index) { if (s.tab !== tab) { tab = s.tab; md.push(`## ${tab}`, ''); } md.push(`**${s.name}**  `, s.caption, '', `![${s.caption}](${s.name})`, ''); }
  fs.writeFileSync(path.join(OUT, 'README.md'), md.join('\n'));
  console.log(`${index.length} screenshots written to ${OUT}`);
} finally {
  try { ws?.close(); } catch { /* ignore */ }
  edge.kill();
}
