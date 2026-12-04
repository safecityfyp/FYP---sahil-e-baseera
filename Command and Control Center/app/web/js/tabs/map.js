// Tab 1: the real Naval Anchorage map (survey KML cameras, OSM main and double roads, satellite).
import { Map as MapLibreMap, Marker, NavigationControl, ScaleControl, AttributionControl } from '/vendor/maplibre-gl.mjs';
import { esc, hms, compass, reduceMotion, sod, showTip, hideTip } from '../util.js';
import { get, isLive } from '../api.js';
import { live } from '../live.js';
import { openEvidence } from '../player.js';
import { prefs, bridgeHops } from '../prefs.js';
import { post } from '../api.js';

const C = {
  ground: '#131416', land: '#16181b', park: '#151a17', water: '#0d1418', building: '#24282c', buildingLine: '#2b3034',
  roadMinor: '#272b2f', roadMid: '#30353a', roadMajor: '#3b4046', label: '#80868b', ink: '#111214',
  plate: '#1d2023', plateLine: '#30363b', paint: '#ede8dc', concrete: '#a3a8ab', dust: '#6e7478',
  verified: '#3fbf86', over: '#f28b82', fine: '#e5484d', inferred: '#63aee6',
};
// West on top, as on the society's master plan: the long north arm then runs across a wide monitor.
const BEARING = 270;
const TIER_TEXT = { main_boulevard_spine: 'Main boulevard', main_perimeter_ring: 'Perimeter ring', secondary_branch: 'Branch road' };
const TYPE_TEXT = { fixed: 'Fixed, 90° view', wifi180: 'Wi-Fi camera, 180° view', ptz: 'PTZ, turns 360°' };

let map, ctx, data, P, START, T, peak, appEl, settings;
const layerOn = { roads: true, links: false, cameras: true, cones: true, blocks: true, sites: true };
let basemap = prefs.get('basemap'), passFid = null, sel = null, hoverCam = null;

const speedClass = (v) => (v == null ? null : v > settings.fine_above_kmh ? 2 : v > settings.speed_limit_kmh ? 1 : 0);
function locate(t) {
  let lo = 0, hi = P.length - 1;
  if (t <= P[0][0]) return { lon: P[0][1], lat: P[0][2], speed: P[0][3], i: 0, out: t < 0 };
  if (t >= P[hi][0]) return { lon: P[hi][1], lat: P[hi][2], speed: P[hi][3], i: hi, out: t > P[hi][0] };
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (P[m][0] <= t) lo = m; else hi = m; }
  const a = P[lo], b = P[hi], dt = b[0] - a[0];
  if (dt > 3) return { lon: a[1], lat: a[2], speed: null, i: lo, gap: true };
  const f = (t - a[0]) / dt;
  return { lon: a[1] + (b[1] - a[1]) * f, lat: a[2] + (b[2] - a[2]) * f, speed: a[3] + (b[3] - a[3]) * f, i: lo };
}

function buildStyle() {
  const byClass = (list) => ['match', ['get', 'class'], list, true, false];
  const signedArea = (ring) => ring.reduce((s, [x1, y1], i) => { const [x2, y2] = ring[(i + 1) % ring.length]; return s + (x1 * y2 - x2 * y1); }, 0) / 2;
  const orient = (ring, ccw) => ((signedArea(ring) > 0) === ccw ? ring : [...ring].reverse());
  const [bx0, by0, bx1, by1] = data.meta.bounds;
  const outer = [[bx0 - 0.4, by0 - 0.4], [bx1 + 0.4, by0 - 0.4], [bx1 + 0.4, by1 + 0.4], [bx0 - 0.4, by1 + 0.4], [bx0 - 0.4, by0 - 0.4]];
  const mask = { type: 'Feature', properties: {}, geometry: { type: 'Polygon', coordinates: [orient(outer, true), ...data.blocks.features.map((f) => orient(f.geometry.coordinates[0], false))] } };
  const w = (a) => ['interpolate', ['exponential', 2], ['zoom'], ...a];
  return {
    version: 8, glyphs: 'https://tiles.openfreemap.org/fonts/{fontstack}/{range}.pbf',
    sources: {
      omt: { type: 'vector', url: 'https://tiles.openfreemap.org/planet' },
      imagery: { type: 'raster', tileSize: 256, maxzoom: 19, tiles: ['https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}'], attribution: 'Imagery © Esri, Maxar, Earthstar Geographics' },
      blocks: { type: 'geojson', data: data.blocks }, mask: { type: 'geojson', data: mask }, roads: { type: 'geojson', data: data.roads },
      streets: { type: 'geojson', data: data.streets }, cones: { type: 'geojson', data: data.cones }, cameras: { type: 'geojson', data: data.cameras },
      sites: { type: 'geojson', data: data.sites }, heat: { type: 'geojson', data: { type: 'FeatureCollection', features: [] } },
    },
    layers: [
      { id: 'b-bg', type: 'background', paint: { 'background-color': C.ground } },
      { id: 'b-landcover', type: 'fill', source: 'omt', 'source-layer': 'landcover', filter: byClass(['grass', 'wood', 'farmland', 'scrub']), paint: { 'fill-color': C.park, 'fill-opacity': 0.8 } },
      { id: 'b-landuse', type: 'fill', source: 'omt', 'source-layer': 'landuse', filter: byClass(['residential', 'suburb', 'neighbourhood', 'commercial', 'retail', 'industrial', 'school', 'hospital']), paint: { 'fill-color': C.land } },
      { id: 'b-park', type: 'fill', source: 'omt', 'source-layer': 'park', paint: { 'fill-color': C.park } },
      { id: 'b-water', type: 'fill', source: 'omt', 'source-layer': 'water', paint: { 'fill-color': C.water } },
      { id: 'blocks-fill', type: 'fill', source: 'blocks', paint: { 'fill-color': C.plate, 'fill-opacity': 0.92 } },
      { id: 'imagery', type: 'raster', source: 'imagery', layout: { visibility: 'none' }, paint: { 'raster-saturation': -0.45, 'raster-brightness-max': 0.6, 'raster-contrast': 0.08, 'raster-fade-duration': 0 } },
      { id: 'imagery-mask', type: 'fill', source: 'mask', layout: { visibility: 'none' }, paint: { 'fill-color': C.ink, 'fill-opacity': 0.62, 'fill-antialias': false } },
      { id: 'b-building', type: 'fill', source: 'omt', 'source-layer': 'building', minzoom: 14, paint: { 'fill-color': C.building, 'fill-outline-color': C.buildingLine, 'fill-opacity': ['interpolate', ['linear'], ['zoom'], 14, 0, 15.5, 1] } },
      { id: 'b-road-minor', type: 'line', source: 'omt', 'source-layer': 'transportation', filter: byClass(['minor', 'service', 'track']), layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': C.roadMinor, 'line-width': ['interpolate', ['exponential', 1.6], ['zoom'], 13, 0.4, 16, 2.6, 19, 12] } },
      { id: 'b-road-mid', type: 'line', source: 'omt', 'source-layer': 'transportation', filter: byClass(['tertiary', 'secondary', 'primary']), layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': C.roadMid, 'line-width': ['interpolate', ['exponential', 1.6], ['zoom'], 12, 0.6, 16, 4, 19, 16] } },
      { id: 'b-road-major', type: 'line', source: 'omt', 'source-layer': 'transportation', filter: byClass(['motorway', 'trunk']), layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': C.roadMajor, 'line-width': ['interpolate', ['exponential', 1.6], ['zoom'], 10, 0.8, 14, 3, 19, 20] } },
      { id: 'blocks-tint', type: 'fill', source: 'blocks', layout: { visibility: 'none' }, paint: { 'fill-color': ['get', 'tint'], 'fill-opacity': 0.16 } },
      { id: 'heat', type: 'heatmap', source: 'heat', layout: { visibility: 'none' }, paint: {
        'heatmap-weight': ['get', 'w'], 'heatmap-intensity': ['interpolate', ['linear'], ['zoom'], 12, 1.6, 17, 2.6],
        'heatmap-radius': ['interpolate', ['exponential', 1.6], ['zoom'], 12, 32, 15, 90, 18, 260], 'heatmap-opacity': 0.8,
        'heatmap-color': ['interpolate', ['linear'], ['heatmap-density'], 0, 'rgba(0,0,0,0)', 0.15, 'rgba(99,174,230,0.25)', 0.45, 'rgba(99,174,230,0.7)', 0.8, '#9fd0f2', 1, '#ede8dc'] } },
      { id: 'blocks-line', type: 'line', source: 'blocks', paint: { 'line-color': C.plateLine, 'line-width': 1 } },
      { id: 'l-place', type: 'symbol', source: 'omt', 'source-layer': 'place', maxzoom: 14.5, filter: byClass(['suburb', 'neighbourhood', 'quarter', 'village', 'town', 'city', 'hamlet']), layout: { 'text-field': ['coalesce', ['get', 'name:en'], ['get', 'name']], 'text-font': ['Noto Sans Regular'], 'text-size': 12, 'text-max-width': 8 }, paint: { 'text-color': C.label, 'text-halo-color': C.ink, 'text-halo-width': 1.4 } },
      { id: 'rd-casing', type: 'line', source: 'roads', layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': C.ink, 'line-opacity': ['interpolate', ['linear'], ['zoom'], 15, 0.85, 17, 0.3, 18, 0], 'line-width': w([12, 3.4, 15, 4.6, 16, 6.4, 20, 66]) } },
      { id: 'rd-main', type: 'line', source: 'roads', filter: ['==', ['get', 'kind'], 'main'], layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': C.paint, 'line-opacity': ['interpolate', ['linear'], ['zoom'], 15, 0.72, 16.5, 0.55, 18, 0.3], 'line-width': w([12, 1.5, 15, 2.4, 16, 4, 20, 64.3]) } },
      { id: 'rd-double', type: 'line', source: 'roads', filter: ['==', ['get', 'kind'], 'double'], layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': C.paint, 'line-opacity': ['interpolate', ['linear'], ['zoom'], 15, 1, 16.5, 0.72, 18, 0.38], 'line-width': w([12, 1.6, 15, 2.2, 16, 3.5, 20, 56.3]) } },
      { id: 'rd-lane', type: 'line', source: 'roads', minzoom: 17.5, filter: ['==', ['get', 'kind'], 'double'], paint: { 'line-color': C.paint, 'line-opacity': 0.7, 'line-width': 1.2, 'line-dasharray': [5, 7] } },
      { id: 'st-links', type: 'line', source: 'streets', layout: { 'line-cap': 'round', 'line-join': 'round', visibility: 'none' }, paint: { 'line-color': C.inferred, 'line-opacity': 0.85, 'line-width': ['interpolate', ['linear'], ['zoom'], 13, 1, 17, 2.5], 'line-dasharray': [2, 1.5] } },
      { id: 'cones-fill', type: 'fill', source: 'cones', minzoom: 14.6, filter: ['!=', ['get', 'mapping'], 'none'], paint: { 'fill-color': C.paint, 'fill-opacity': ['case', ['boolean', ['feature-state', 'sel'], false], 0.34, ['==', ['get', 'mapping'], 'camera'], 0.13, 0.07] } },
      { id: 'cones-hatch', type: 'fill', source: 'cones', minzoom: 14.6, filter: ['==', ['get', 'mapping'], 'none'], paint: { 'fill-pattern': 'hatch', 'fill-opacity': ['case', ['boolean', ['feature-state', 'sel'], false], 1, 0.65] } },
      { id: 'cones-line', type: 'line', source: 'cones', minzoom: 15.4, paint: { 'line-color': C.paint, 'line-width': 0.8, 'line-opacity': ['case', ['boolean', ['feature-state', 'sel'], false], 0.75, 0.13] } },
      { id: 'cams-halo', type: 'circle', source: 'cameras', paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 12, 5, 15, 8, 17, 11, 19, 14], 'circle-color': 'rgba(0,0,0,0)', 'circle-stroke-color': C.paint, 'circle-stroke-width': 1.5, 'circle-stroke-opacity': ['case', ['boolean', ['feature-state', 'sel'], false], 1, ['boolean', ['feature-state', 'hl'], false], 0.45, 0] } },
      { id: 'cams', type: 'circle', source: 'cameras', paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 12, 1.8, 15, 3.4, 17, 5.5, 19, 8], 'circle-color': ['match', ['get', 'mapping'], 'camera', C.paint, 'site', C.concrete, C.ink], 'circle-stroke-color': ['case', ['boolean', ['feature-state', 'hover'], false], C.paint, ['==', ['get', 'mapping'], 'none'], C.dust, C.ink], 'circle-stroke-width': ['case', ['boolean', ['feature-state', 'hover'], false], 2, ['==', ['get', 'mapping'], 'none'], 1.4, 1.1] } },
      { id: 'sites', type: 'symbol', source: 'sites', minzoom: 13.6, layout: { 'text-field': ['format', ['get', 'id'], { 'text-font': ['literal', ['Noto Sans Bold']] }, '\n', {}, ['get', 'name'], { 'font-scale': 0.9 }], 'text-font': ['Noto Sans Regular'], 'text-size': ['interpolate', ['linear'], ['zoom'], 14, 10.5, 17, 13], 'text-line-height': 1.15, 'text-max-width': 10, 'text-variable-anchor': ['left', 'right', 'top', 'bottom'], 'text-radial-offset': 0.95, 'text-justify': 'auto', 'symbol-sort-key': ['case', ['get', 'in_graph'], 0, 1] }, paint: { 'text-color': ['case', ['boolean', ['feature-state', 'pass'], false], C.verified, ['boolean', ['feature-state', 'sel'], false], '#ffffff', ['get', 'in_graph'], C.paint, C.concrete], 'text-halo-color': C.ink, 'text-halo-width': 1.6, 'text-halo-blur': 0.3 } },
    ],
  };
}

const GROUPS = { roads: ['rd-casing', 'rd-main', 'rd-double', 'rd-lane'], links: ['st-links'], cameras: ['cams', 'cams-halo'], cones: ['cones-fill', 'cones-hatch', 'cones-line'], blocks: ['blocks-line'], sites: ['sites'] };
const BASE_VECTOR = ['b-landcover', 'b-landuse', 'b-park', 'b-water', 'b-building', 'b-road-minor', 'b-road-mid', 'b-road-major'];
const setVis = (id, on) => map.getLayer(id) && map.setLayoutProperty(id, 'visibility', on ? 'visible' : 'none');
function applyVisibility() {
  for (const [g, ids] of Object.entries(GROUPS)) ids.forEach((id) => setVis(id, layerOn[g]));
  const streets = basemap === 'streets';
  BASE_VECTOR.forEach((id) => setVis(id, streets));
  setVis('imagery', !streets); setVis('imagery-mask', !streets);
  setVis('blocks-fill', streets && layerOn.blocks);
  setVis('blocks-tint', prefs.get('blockColors'));
  setVis('heat', prefs.get('heat') !== 'none');
  map.setPaintProperty('blocks-line', 'line-color', streets ? C.plateLine : 'rgba(237,232,220,0.45)');
  appEl.classList.toggle('imagery', !streets);
  sizeLetters();
}
function sizeLetters() {
  const z = map.getZoom();
  document.documentElement.style.setProperty('--letter', `${Math.min(240, 58 * 2 ** (z - 15)).toFixed(1)}px`);
  appEl.classList.toggle('letters-off', z < 13.4 || !layerOn.blocks || ctx.view.hidden);
}

function sidebar(side) {
  const m = data.meta, heat = prefs.get('heat');
  side.innerHTML = `
    <section class="layers" aria-labelledby="layers-h" style="display:grid;gap:14px">
      ${isLive() ? `<div class="layer live-key"><strong>Live cameras</strong>
        <ul class="key"><li><i class="sw-live"></i>Vehicles in view now</li><li><i class="sw-live alert"></i>Speed alert in the last 15 s</li><li><i class="sw-viol">3</i>Violations at the camera this session</li><li><i class="sw-line sw-link"></i>Re-ID link just made between two cameras</li></ul>
        <p class="small">Click a live camera to watch it on the wall. Click a vehicle there, then Show its trail on the map.</p></div>` : ''}
      <h2 id="layers-h" class="panel-h">Map</h2>
      <fieldset class="seg"><legend class="sr-only">Basemap</legend>
        <label><input type="radio" name="basemap" value="streets" ${basemap === 'streets' ? 'checked' : ''}> Streets</label>
        <label><input type="radio" name="basemap" value="imagery" ${basemap === 'imagery' ? 'checked' : ''}> Satellite</label></fieldset>
      <div class="layer"><strong>Heat map</strong>
        <fieldset class="seg" style="margin-top:6px"><legend class="sr-only">Heat map</legend>
          ${[['none', 'Off'], ['traffic', 'Traffic'], ['speeding', 'Speeding']].map(([k, t]) => `<label><input type="radio" name="heat" value="${k}" ${heat === k ? 'checked' : ''}> ${t}</label>`).join('')}</fieldset>
        <p class="small" id="heat-note" style="margin-top:6px"></p></div>
      <div class="layer"><label><input type="checkbox" data-layer="roads" checked> Main roads</label>
        <ul class="key"><li><i class="sw-double"></i>Double roads <b>${m.roads.double_road_km.toFixed(1)} km</b></li><li><i class="sw-line sw-main"></i>Other main roads <b>${m.roads.main_road_km.toFixed(1)} km</b></li></ul></div>
      <div class="layer"><label><input type="checkbox" data-layer="cameras" checked> Cameras</label>
        <ul class="key"><li><i class="sw-dot sw-cam-linked"></i>Linked to a recorder channel <b>${m.counts.cameras_by_mapping.camera}</b></li><li><i class="sw-dot sw-cam-site"></i>Recorder known, channel not <b>${m.counts.cameras_by_mapping.site}</b></li><li><i class="sw-dot sw-cam-none"></i>No recorder <b>${m.counts.cameras_by_mapping.none}</b></li></ul></div>
      <div class="layer"><label><input type="checkbox" data-layer="cones" checked> Fields of view</label></div>
      <div class="layer"><label><input type="checkbox" data-layer="blocks" checked> Blocks</label>
        <label class="sub-check"><input type="checkbox" id="block-tint" ${prefs.get('blockColors') ? 'checked' : ''}> Colour each block</label></div>
      <div class="layer"><label><input type="checkbox" data-layer="sites" checked> Site names</label></div>
      <div class="layer"><label><input type="checkbox" data-layer="links"> Camera-to-camera links</label>
        <ul class="key"><li><i class="sw-line sw-links"></i>Survey road graph used by Re-ID <b>${m.counts.street_links}</b></li></ul></div>
      <div class="layer"><strong>Vehicle trail</strong>
        <ul class="key"><li><i class="sw-line sw-trail"></i>Route along the roads between sightings, brighter later</li><li><i class="sw-line sw-links"></i>Sightings with no road link</li></ul>
        <p class="small">Open any vehicle's footage and choose Show its trail on the map.</p></div>
    </section>`;
  side.querySelectorAll('[data-layer]').forEach((cb) => cb.addEventListener('change', () => { layerOn[cb.dataset.layer] = cb.checked; applyVisibility(); }));
  side.querySelectorAll('input[name="basemap"]').forEach((r) => r.addEventListener('change', () => prefs.set('basemap', r.value)));
  side.querySelectorAll('input[name="heat"]').forEach((r) => r.addEventListener('change', () => prefs.set('heat', r.value)));
  side.querySelector('#block-tint').onchange = (e) => prefs.set('blockColors', e.target.checked);
}

// ---------- heat maps: traffic (vehicles per camera) and speeding (alerts and violations per camera) ----------
let heatTimer = 0;
async function updateHeat() {
  const kind = prefs.get('heat');
  const note = ctx.side.querySelector('#heat-note');
  if (kind === 'none' || !map?.getSource('heat')) { if (note) note.textContent = ''; return; }
  const w = new Map();
  let what;
  if (isLive()) {
    if (kind === 'traffic') { const st = await get('/api/stats', {}, { fresh: true }); for (const r of st.by_camera) w.set(r.camera, r.n); what = 'Vehicles seen per live camera this session.'; }
    else { for (const a of live.alerts.values()) w.set(a.cam, (w.get(a.cam) || 0) + (a.violation ?? a.level >= 2 ? 3 : 1)); what = 'Speed alerts per live camera this session; violations count three times.'; }
  } else if (kind === 'traffic') {
    const r = await get('/api/stats/range', { from: '2026-10-09T00:00', to: '2026-10-10T00:00' });
    for (const c of r.by_camera) w.set(c.camera, c.tracks / Math.max(0.25, c.covered_h));
    what = 'Vehicle tracks per hour of footage at each camera, 9 Oct.';
  } else {
    const v = await get('/api/violations');
    for (const c of v.cases) w.set(c.camera, (w.get(c.camera) || 0) + 1);
    what = `Speed cases (over ${settings.fine_above_kmh} km/h) per camera, 9 Oct.`;
  }
  const max = Math.max(1, ...w.values());
  const feats = [...w].map(([cam, n]) => { const p = camPos(cam); return p ? { type: 'Feature', properties: { w: n / max }, geometry: { type: 'Point', coordinates: p } } : null; }).filter(Boolean);
  map.getSource('heat').setData({ type: 'FeatureCollection', features: feats });
  const ramp = kind === 'traffic'
    ? ['interpolate', ['linear'], ['heatmap-density'], 0, 'rgba(0,0,0,0)', 0.15, 'rgba(99,174,230,0.25)', 0.45, 'rgba(99,174,230,0.7)', 0.8, '#9fd0f2', 1, '#ede8dc']
    : ['interpolate', ['linear'], ['heatmap-density'], 0, 'rgba(0,0,0,0)', 0.15, 'rgba(242,139,130,0.25)', 0.45, 'rgba(242,139,130,0.7)', 0.8, '#e5484d', 1, '#ffd2cf'];
  map.setPaintProperty('heat', 'heatmap-color', ramp);
  if (note) note.textContent = `${what} ${feats.length} cameras.`;
}

// ---------- inspector ----------
const feedText = (p) => (p.mapping === 'camera' ? p.channels : p.mapping === 'site' ? 'Recorder known, channel not' : (p.note || 'No recorder'));
function clearSel() {
  if (!sel) return;
  if (sel.kind === 'camera') { map.setFeatureState({ source: 'cameras', id: sel.fid }, { sel: false }); map.setFeatureState({ source: 'cones', id: sel.fid }, { sel: false }); }
  if (sel.kind === 'site') { map.setFeatureState({ source: 'sites', id: sel.fid }, { sel: false }); for (const c of data.camsBySite.get(sel.id) ?? []) map.setFeatureState({ source: 'cameras', id: c.id }, { hl: false }); }
  sel = null;
}
function passesHtml(siteId) {
  const list = data.passesBySite.get(siteId) ?? [];
  if (!list.length) return '<p class="note">The reference drive did not pass within 40 m of this site.</p>';
  return `<div class="rows">${list.map((p) => { const c = speedClass(p.speed); return `<div class="pass-row"><span class="t">${hms(START + p.t)}</span><span class="v ${c === 2 ? 'fine' : c === 1 ? 'over' : ''}">${p.speed.toFixed(1)} km/h</span><button class="btn" type="button" data-replay="${p.t}">Replay pass</button></div>`; }).join('')}</div>`;
}
function wallCams(chans) { return chans.map((c) => ctx.store.camByName.get(c)).filter(Boolean).map((c) => c.camera); }
function selectCamera(fid, fly) {
  const f = data.cameras.features[fid];
  clearSel();
  sel = { kind: 'camera', fid };
  map.setFeatureState({ source: 'cameras', id: fid }, { sel: true }); map.setFeatureState({ source: 'cones', id: fid }, { sel: true });
  const p = f.properties, site = data.siteById.get(p.site)?.properties, chans = p.channels ? p.channels.split(', ') : [];
  const live = wallCams(chans);
  const plate = p.mapping === 'camera' ? `<span class="plate">${esc(chans[0])}</span><span class="what">Recorder ${esc(chans[0].split('-')[0])}<br>channel ${esc(chans[0].split('-')[1])}</span>`
    : p.mapping === 'site' ? `<span class="plate dim">Site recorder</span><span class="what">Feeds here: ${esc(chans.join(', '))}. Which one is this camera is not mapped yet.</span>`
      : `<span class="plate dim">No recorder</span><span class="what">${esc(p.note || 'Not connected to any NVR.')}</span>`;
  const facts = [['Site', site ? `${esc(p.site)} ${esc(site.name)}` : esc(p.site)], ['Road', site?.tier ? TIER_TEXT[site.tier] ?? esc(site.tier) : 'Not on the road graph'],
    ['Points', p.heading != null ? `${p.heading}° ${compass(p.heading)}${p.looks_toward ? `, toward ${esc(p.looks_toward)}` : ''}` : '<span class="warn">Direction not surveyed</span>'],
    ['Camera', TYPE_TEXT[p.type] ?? esc(p.type)], ['Footage', p.n_clips ? `${p.n_clips} recording${p.n_clips === 1 ? '' : 's'}` : '<span class="warn">None on file</span>']];
  const body = ctx.openInspector(`<h2 id="insp-title">Camera ${esc(p.id)}</h2><p class="kicker">${site ? esc(site.name) : ''}</p>`,
    `<div class="plate-row">${plate}</div><dl class="facts">${facts.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join('')}</dl>
     ${live.length ? `<div style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn primary" type="button" data-wall="${esc(live.join(','))}">Watch on the video wall</button></div>` : ''}
     <section class="block"><h3>Reference drive past ${esc(p.site)}</h3>${passesHtml(p.site)}</section>`, clearSel);
  wire(body);
  if (fly) map.easeTo({ center: f.geometry.coordinates, zoom: Math.max(map.getZoom(), 17), duration: reduceMotion.matches ? 0 : 500 });
}
function selectSite(fid, fly) {
  const f = data.sites.features[fid];
  clearSel();
  const p = f.properties;
  sel = { kind: 'site', fid, id: p.id };
  map.setFeatureState({ source: 'sites', id: fid }, { sel: true });
  const cams = data.camsBySite.get(p.id) ?? [];
  for (const c of cams) map.setFeatureState({ source: 'cameras', id: c.id }, { hl: true });
  const live = wallCams(cams.flatMap((c) => (c.properties.channels ? c.properties.channels.split(', ') : []))).filter((v, i, a) => a.indexOf(v) === i);
  const dot = (m) => `<i class="sw-dot ${m === 'camera' ? 'sw-cam-linked' : m === 'site' ? 'sw-cam-site' : 'sw-cam-none'}" style="margin:0"></i>`;
  const body = ctx.openInspector(`<h2 id="insp-title">${esc(p.name)}</h2><p class="kicker">Site ${esc(p.id)}${p.is_gate ? ', society entrance' : ''}</p>`,
    `<div class="plate-row"><span class="plate">${esc(p.id)}</span><span class="what">${cams.length} camera${cams.length === 1 ? '' : 's'}<br>${p.tier ? TIER_TEXT[p.tier] ?? '' : 'Not on the road graph'}</span></div>
     ${live.length ? `<div><button class="btn primary" type="button" data-wall="${esc(live.slice(0, 9).join(','))}">Watch this site on the video wall</button></div>` : ''}
     <section class="block"><h3>Cameras</h3><div class="rows">${cams.map((c) => `<button class="row-btn" type="button" data-cam="${c.id}">${dot(c.properties.mapping)}<span class="id">${esc(c.properties.id)}</span><span class="val">${esc(feedText(c.properties))}</span></button>`).join('')}</div></section>
     <section class="block"><h3>Reference drive past this site</h3>${passesHtml(p.id)}</section>`, clearSel);
  wire(body);
  if (fly) map.easeTo({ center: f.geometry.coordinates, zoom: Math.max(map.getZoom(), 16.5), duration: reduceMotion.matches ? 0 : 500 });
}
function wire(body) {
  body.onclick = (e) => {
    const c = e.target.closest('[data-cam]'); if (c) return selectCamera(+c.dataset.cam, true);
    const r = e.target.closest('[data-replay]'); if (r) { ctx.store.setTime(START + +r.dataset.replay - 8); return; }
    const w = e.target.closest('[data-wall]'); if (w) ctx.go('wall', { cameras: w.dataset.wall.split(',') });
  };
}

// ---------- view controls: reset, and a compass that switches between the plan view (west up) and north up ----------
function viewControl() {
  const el = document.createElement('div');
  el.className = 'maplibregl-ctrl maplibregl-ctrl-group';
  el.innerHTML = `<button type="button" class="ctl-reset" title="Reset the view to the whole society (F)" aria-label="Reset view"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 11.5 12 4.5l8 7"/><path d="M6.5 10v9.5h11V10"/></svg></button>
    <button type="button" class="ctl-compass" title="Switch between the society plan (west up) and north up" aria-label="Rotate the map"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3.5 15 12h-6z" fill="#e5484d" stroke="#e5484d"/><path d="M12 20.5 9 12h6z"/><text x="12" y="2.6" font-size="0" fill="none">N</text></svg></button>`;
  const comp = el.querySelector('.ctl-compass svg');
  const spin = () => { comp.style.transform = `rotate(${-map.getBearing()}deg)`; el.querySelector('.ctl-compass').setAttribute('aria-label', Math.abs(((map.getBearing() + 360) % 360) - BEARING) < 1 ? 'Rotate to north up' : 'Rotate to the society plan, west up'); };
  el.querySelector('.ctl-reset').onclick = () => map.fitBounds(data.meta.bounds, { padding: 28, bearing: BEARING, duration: reduceMotion.matches ? 0 : 600 });
  el.querySelector('.ctl-compass').onclick = () => {
    const b = (map.getBearing() + 360) % 360;
    map.easeTo({ bearing: Math.abs(b - BEARING) < 1 ? 0 : BEARING, duration: reduceMotion.matches ? 0 : 500 });
  };
  return { onAdd() { map.on('rotate', spin); spin(); return el; }, onRemove() { el.remove(); } };
}

// ---------- module ----------
export default {
  id: 'map', title: 'Map', deck: true, side: true, clockLabel: '9 Oct 2026, PKT',
  async mount(c) {
    ctx = c; appEl = document.getElementById('app'); settings = ctx.store.settings;
    const L = (f) => fetch(`/data/map/${f}`).then((r) => r.json());
    const [meta, cameras, cones, sites, blocks, streets, roads, drive] = await Promise.all(['meta.json', 'cameras.geojson', 'cones.geojson', 'sites.geojson', 'blocks.geojson', 'streets.geojson', 'roads.geojson', 'drive.json'].map(L));
    blocks.features.forEach((f, i) => { f.properties.tint = `hsl(${Math.round((i * 360) / blocks.features.length)}, 55%, 62%)`; });
    data = { meta, cameras, cones, sites, blocks, streets, roads, drive };
    data.siteById = new Map(sites.features.map((f) => [f.properties.id, f]));
    data.camsBySite = new Map(); for (const f of cameras.features) { (data.camsBySite.get(f.properties.site) ?? data.camsBySite.set(f.properties.site, []).get(f.properties.site)).push(f); }
    data.passesBySite = new Map(); for (const p of drive.passes) { (data.passesBySite.get(p.site) ?? data.passesBySite.set(p.site, []).get(p.site)).push(p); }
    P = drive.points; T = P[P.length - 1][0]; START = sod(`T${drive.start}`);
    peak = P.reduce((b, p) => (p[3] > b[3] ? p : b), P[0]);
    data.fastest = drive.passes.reduce((a, b) => (b.speed > a.speed ? b : a));
    sidebar(ctx.side);
    ctx.view.innerHTML = '<div class="map" id="map" role="region" aria-label="Map of Naval Anchorage with cameras, main roads and double roads"></div><div class="tip" id="map-tip" hidden></div>';
    map = new MapLibreMap({ container: 'map', style: buildStyle(), bounds: meta.bounds, bearing: BEARING, fitBoundsOptions: { padding: 28, bearing: BEARING }, minZoom: 11, maxZoom: 19.5, attributionControl: false, fadeDuration: reduceMotion.matches ? 0 : 180 });
    if (new URLSearchParams(location.search).has('debug')) window.__map = map;   // dev aid for scripted captures
    map.addControl(new AttributionControl({ compact: true, customAttribution: 'Streets © OpenStreetMap contributors, OpenFreeMap, OpenMapTiles' }), 'bottom-right');
    map.addControl(new NavigationControl({ showCompass: false }), 'top-right');
    map.addControl(viewControl(), 'top-right');
    map.addControl(new ScaleControl({ unit: 'metric' }), 'bottom-left');
    map.on('styleimagemissing', (e) => {
      if (e.id !== 'hatch' || map.hasImage('hatch')) return;
      const s = 16, cv = document.createElement('canvas'); cv.width = cv.height = s; const g = cv.getContext('2d');
      g.strokeStyle = 'rgba(163,168,171,0.6)'; g.lineWidth = 1.4; g.beginPath(); for (const o of [-s, 0, s]) { g.moveTo(o, s); g.lineTo(o + s, 0); } g.stroke();
      map.addImage('hatch', g.getImageData(0, 0, s, s), { pixelRatio: 2 });
    });
    for (const f of blocks.features) {
      const el = document.createElement('div'); el.className = 'block-letter'; el.setAttribute('aria-hidden', 'true');
      el.innerHTML = `${esc(f.properties.letter)}${f.properties.sub ? `<small>${esc(f.properties.sub)}</small>` : ''}`;
      new Marker({ element: el, anchor: 'center' }).setLngLat([f.properties.lx, f.properties.ly]).addTo(map);
    }
    map.on('zoom', sizeLetters);
    const tip = document.getElementById('map-tip');
    const show = (html, x, y) => { tip.innerHTML = html; tip.hidden = false; const r = map.getContainer().getBoundingClientRect(); const w = tip.offsetWidth, h = tip.offsetHeight; tip.style.translate = `${x + 14 + w > r.width ? x - w - 14 : x + 14}px ${Math.min(Math.max(8, y - h / 2), r.height - h - 8)}px`; };
    const setHover = (id) => { if (hoverCam !== null) map.setFeatureState({ source: 'cameras', id: hoverCam }, { hover: false }); hoverCam = id; if (id !== null) map.setFeatureState({ source: 'cameras', id }, { hover: true }); };
    map.on('mousemove', (e) => {
      const f = map.queryRenderedFeatures(e.point, { layers: ['trail-stops', 'live-ring', 'cams', 'sites'].filter((id) => map.getLayer(id)) })[0];
      map.getCanvas().style.cursor = f ? 'pointer' : '';
      if (!f) {
        setHover(null);
        const r = layerOn.roads && map.queryRenderedFeatures(e.point, { layers: ['rd-double', 'rd-main'] })[0];
        if (!r) { tip.hidden = true; return; }
        return show(`<strong>${esc(r.properties.name || 'Unnamed road')}</strong><br><span class="sub">${r.properties.kind === 'double' ? 'Double road, one of two carriageways' : 'Main road'}</span>`, e.point.x, e.point.y);
      }
      if (f.layer.id === 'trail-stops') { setHover(null); const s = trail?.r.stops.find((x) => x.camera === f.properties.cam); show(`<strong>${esc(f.properties.short)}</strong>, trail stop ${esc(f.properties.label)}<br><span class="sub">${s ? `${hms(sod(s.time))}${s.is_query ? ', the chosen vehicle' : `, ${Math.round((s.score ?? s.cos) * 100)} match`}` : ''}. Click to open the footage.</span>`, e.point.x, e.point.y); return; }
      if (f.layer.id === 'live-ring') { setHover(null); const x = live.stats?.cams?.[f.properties.cam]; const p = f.properties; show(`<strong>${esc(p.short)}</strong> live<br><span class="sub">${x ? `${x.n} vehicles in view, delay ${x.lag.toFixed(1)} s` : 'Waiting for the first frame'}<br>${p.viol} violation${p.viol === 1 ? '' : 's'} over ${settings.fine_above_kmh} km/h, ${p.over} more over the ${settings.speed_limit_kmh} km/h limit</span>`, e.point.x, e.point.y); return; }
      if (f.layer.id === 'cams') { setHover(f.id); show(`<strong>${esc(f.properties.id)}</strong> <span class="sub">${esc(feedText(f.properties))}</span>`, e.point.x, e.point.y); }
      else if (f.layer.id === 'sites') { setHover(null); show(`<strong>${esc(f.properties.id)}</strong> ${esc(f.properties.name)}<br><span class="sub">${f.properties.n_cameras} cameras</span>`, e.point.x, e.point.y); }

    });
    map.getCanvas().addEventListener('mouseleave', () => { setHover(null); tip.hidden = true; });
    map.on('click', (e) => {
      const f = map.queryRenderedFeatures(e.point, { layers: ['trail-stops', 'live-ring', 'cams', 'sites'].filter((id) => map.getLayer(id)) })[0];
      if (!f) return trail ? null : ctx.closeInspector();
      if (f.layer.id === 'trail-stops') { const s = trail?.r.stops.find((x) => x.camera === f.properties.cam); if (s) openEvidence({ camera: s.camera, clip: s.clip, track: s.track_id, settings: ctx.store.settings, onSearch: (q) => ctx.go('search', q) }); return; }
      if (f.layer.id === 'live-ring') return ctx.go('wall', { cameras: [f.properties.cam] });
      if (f.layer.id === 'cams') selectCamera(f.id); else selectSite(f.id);
    });
    window.addEventListener('layoutchange', () => requestAnimationFrame(() => map.resize()));
    await new Promise((r) => map.on('load', r));
    applyVisibility();
    if (isLive()) addLive();
    updateHeat();
    heatTimer = setInterval(() => { if (isLive() && prefs.get('heat') !== 'none' && !ctx.view.hidden) updateHeat(); }, 10000);
    window.addEventListener('prefs', (e) => {
      const k = e.detail.key;
      if (k === 'basemap') { basemap = e.detail.value; const r = ctx.side.querySelector(`input[name="basemap"][value="${basemap}"]`); if (r) r.checked = true; }
      if (k === 'blockColors') { const c = ctx.side.querySelector('#block-tint'); if (c) c.checked = e.detail.value; }
      if (k === 'heat') updateHeat();
      applyVisibility();
    });
    map.on('moveend', declutterAll);
  },
  show() { requestAnimationFrame(() => { map?.resize(); sizeLetters(); }); if (trail) trailPanel(trail.r, trail.r.stops.filter((s) => camPos(s.camera))); },
  open(params) { if (params?.trail) showTrail(params.trail); },
  hide() { appEl.classList.add('letters-off'); },
  deckUi(readout, extra) {
    if (isLive()) return;
    extra.innerHTML = `<button class="btn jump" type="button" id="jump-case">${esc(data.fastest.site)} camera pass of the test drive, <b class="c${speedClass(data.fastest.speed)}">${data.fastest.speed.toFixed(1)} km/h</b></button>`;
    extra.querySelector('#jump-case').onclick = () => { ctx.store.setTime(START + data.fastest.t - 8); const s = data.siteById.get(data.fastest.site); if (s) selectSite(s.id, true); };
  },
  onTime,
  drawStrip(g, W, H, x) {
    const VMAX = 70, y = (v) => H - (v / VMAX) * H, bw = Math.max(1, x(START + 1) - x(START) + 0.4), t = ctx.store.t;
    for (const p of P) { const c = speedClass(p[3]); g.globalAlpha = START + p[0] <= t ? (c === 0 ? 0.55 : 1) : (c === 0 ? 0.2 : 0.4); g.fillStyle = [C.verified, C.over, C.fine][c]; g.fillRect(x(START + p[0]), y(p[3]), bw, H - y(p[3])); }
    g.globalAlpha = 1; g.setLineDash([3, 3]);
    for (const [v, col] of [[settings.speed_limit_kmh, C.over], [settings.fine_above_kmh, C.fine]]) { g.strokeStyle = col; g.beginPath(); g.moveTo(0, Math.round(y(v)) + 0.5); g.lineTo(W, Math.round(y(v)) + 0.5); g.stroke(); }
    g.setLineDash([]);
  },
  stripMarks(elm, pct) {
    for (const p of data.drive.passes) {
      const i = document.createElement('i'); i.style.left = `${pct(START + p.t)}%`; i.dataset.c = speedClass(p.speed);
      i.title = `${p.site} ${hms(START + p.t)}, ${p.speed.toFixed(1)} km/h`;
      i.onclick = () => { ctx.store.setTime(START + p.t - 6); const s = data.siteById.get(p.site); if (s) selectSite(s.id, true); };
      elm.append(i);
    }
  },
  onKey(e) { if (e.key === 'f' || e.key === 'F') map.fitBounds(data.meta.bounds, { padding: 28, bearing: BEARING, duration: reduceMotion.matches ? 0 : 600 }); },
};

function onTime(t) {
  if (!map || !map.getSource('sites')) return;
  // the test drive's camera passes: the site lights up for 6 s around each pass
  const rel = t - START;
  let fid = null;
  for (const p of data.drive.passes) if (Math.abs(p.t - rel) <= 6) { fid = data.siteById.get(p.site)?.id ?? null; break; }
  if (fid !== passFid) { if (passFid !== null) map.setFeatureState({ source: 'sites', id: passFid }, { pass: false }); passFid = fid; if (fid !== null) map.setFeatureState({ source: 'sites', id: fid }, { pass: true }); }
}

// ---------- live mode: session cameras with vehicles in view and alerts ----------
// ---------- declutter: rings at one spot (several cameras of a site) spread around it instead of stacking ----------
const SPREAD_PX = 26;
function declutter(features) {
  const pts = features.map((f) => ({ f, p: map.project(f.properties._pos || f.geometry.coordinates) }));
  const used = new Set();
  for (let i = 0; i < pts.length; i++) {
    if (used.has(i)) continue;
    const grp = [i];
    for (let j = i + 1; j < pts.length; j++) if (!used.has(j) && Math.hypot(pts[i].p.x - pts[j].p.x, pts[i].p.y - pts[j].p.y) < SPREAD_PX) grp.push(j);
    grp.forEach((k) => used.add(k));
    const cx = grp.reduce((a, k) => a + pts[k].p.x, 0) / grp.length, cy = grp.reduce((a, k) => a + pts[k].p.y, 0) / grp.length;
    grp.forEach((k, n) => {
      const f = pts[k].f;
      f.properties._pos ??= f.geometry.coordinates;
      if (grp.length === 1) { f.geometry = { ...f.geometry, coordinates: f.properties._pos }; return; }
      const a = (2 * Math.PI * n) / grp.length - Math.PI / 2, r = SPREAD_PX * 0.62 / Math.sin(Math.PI / Math.max(2, grp.length)) / 2 + 6;
      const ll = map.unproject([cx + r * Math.cos(a), cy + r * Math.sin(a)]);
      f.geometry = { ...f.geometry, coordinates: [ll.lng, ll.lat] };
    });
  }
  return features;
}
let liveFeats = null;
function declutterAll() {
  if (map.getSource('livecams') && liveFeats) map.getSource('livecams').setData({ type: 'FeatureCollection', features: declutter(liveFeats.features) });
  if (map.getSource('trail-stops') && trailFeats.length) map.getSource('trail-stops').setData({ type: 'FeatureCollection', features: declutter(trailFeats) });
}

function alertCounts() {
  const n = new Map();
  // a violation: over the fine threshold for the rule's seconds; provisional while in view, final once the vehicle has left
  for (const a of live.alerts.values()) { const x = n.get(a.cam) ?? n.set(a.cam, { viol: 0, over: 0 }).get(a.cam); if (a.violation ?? a.level >= 2) x.viol++; else x.over++; }
  return n;
}
function liveFeatures() {
  const st = live.stats?.cams || {}, al = alertCounts();
  return { type: 'FeatureCollection', features: live.session.cameras.map((cam, i) => {
    const c = ctx.store.camByName.get(cam), a = al.get(cam) || { viol: 0, over: 0 }, pos = camPos(cam);
    return pos ? { type: 'Feature', id: i, properties: { cam, short: c?.short ?? cam, n: st[cam]?.n ?? 0, viol: a.viol, over: a.over }, geometry: { type: 'Point', coordinates: pos } } : null;
  }).filter(Boolean) };
}
function setLive() { liveFeats = liveFeatures(); map.getSource('livecams')?.setData({ type: 'FeatureCollection', features: declutter(liveFeats.features) }); }
function addLive() {
  liveFeats = liveFeatures();
  map.addSource('livecams', { type: 'geojson', data: { type: 'FeatureCollection', features: declutter(liveFeats.features) } });
  const alert = ['boolean', ['feature-state', 'alert'], false];
  map.addLayer({ id: 'live-ring', type: 'circle', source: 'livecams', paint: {
    'circle-radius': ['interpolate', ['linear'], ['zoom'], 12, 8, 16, 13, 19, 18],
    'circle-color': ['case', alert, 'rgba(229,72,77,0.42)', 'rgba(17,18,20,0.88)'],
    'circle-stroke-color': ['case', alert, C.fine, ['>', ['get', 'viol'], 0], 'rgba(229,72,77,0.75)', C.paint],
    'circle-stroke-width': ['case', alert, 3.5, 1.6] } });
  map.addLayer({ id: 'live-n', type: 'symbol', source: 'livecams', layout: { 'text-field': ['to-string', ['get', 'n']], 'text-font': ['Noto Sans Bold'], 'text-size': 12, 'text-allow-overlap': true, 'text-ignore-placement': true }, paint: { 'text-color': C.paint } });
  // violations at the camera this session: a red badge at the ring's upper right that counts up
  map.addLayer({ id: 'live-viol', type: 'circle', source: 'livecams', filter: ['>', ['get', 'viol'], 0], paint: {
    'circle-radius': 8.5, 'circle-color': C.fine, 'circle-stroke-color': C.ink, 'circle-stroke-width': 1.5,
    'circle-translate': [13, -13], 'circle-translate-anchor': 'viewport' } });
  map.addLayer({ id: 'live-viol-n', type: 'symbol', source: 'livecams', filter: ['>', ['get', 'viol'], 0], layout: { 'text-field': ['to-string', ['get', 'viol']], 'text-font': ['Noto Sans Bold'], 'text-size': 11, 'text-allow-overlap': true, 'text-ignore-placement': true },
    paint: { 'text-color': '#ffffff', 'text-translate': [13, -13], 'text-translate-anchor': 'viewport' } });
  const idx = new Map(live.session.cameras.map((c, i) => [c, i]));
  const timers = new Map();
  live.on((e) => {
    if (e.ev === 'stats') setLive();
    else if (e.ev === 'link') flashLink(e);
    else if (e.ev === 'alert' && idx.has(e.cam)) {
      setLive();
      const id = idx.get(e.cam);
      map.setFeatureState({ source: 'livecams', id }, { alert: true });
      clearTimeout(timers.get(id));
      timers.set(id, setTimeout(() => map.setFeatureState({ source: 'livecams', id }, { alert: false }), 15000));
    } else if (e.ev === 'track' && trail) refreshTrailSoon();
  });
}

// ---------- live Re-ID links: a green path along the road flashes for about 1.5 s ----------
const FLASH_MS = 1500;
let flashes = [], flashId = 0, flashRaf = 0;
function flashLink(e) {
  if (!prefs.get('linkFlash') || ctx.view.hidden) return;
  const a = camPos(e.from.camera), b = camPos(e.to.camera);
  if (!a || !b) return;
  if (!map.getSource('reid-links')) {
    map.addSource('reid-links', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
    map.addLayer({ id: 'reid-links-glow', type: 'line', source: 'reid-links', layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': C.verified, 'line-width': 9, 'line-blur': 6, 'line-opacity': ['*', 0.45, ['coalesce', ['feature-state', 'o'], 0]] } }, map.getLayer('live-ring') ? 'live-ring' : undefined);
    map.addLayer({ id: 'reid-links', type: 'line', source: 'reid-links', layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': C.verified, 'line-width': 3.5, 'line-opacity': ['coalesce', ['feature-state', 'o'], 0] } }, map.getLayer('live-ring') ? 'live-ring' : undefined);
  }
  const coords = roadRoute(a, b) || [a, b];
  flashes.push({ id: ++flashId, born: performance.now(), f: { type: 'Feature', id: flashId, properties: {}, geometry: { type: 'LineString', coordinates: coords } } });
  map.getSource('reid-links').setData({ type: 'FeatureCollection', features: flashes.map((x) => x.f) });
  if (!flashRaf) flashRaf = requestAnimationFrame(stepFlash);
}
function stepFlash(now) {
  flashRaf = 0;
  const alive = flashes.filter((x) => now - x.born < FLASH_MS);
  for (const x of alive) {
    const t = (now - x.born) / FLASH_MS;
    const o = reduceMotion.matches ? 1 : t < 0.15 ? t / 0.15 : 1 - (t - 0.15) / 0.85;      // quick rise, slow fade
    map.setFeatureState({ source: 'reid-links', id: x.id }, { o });
  }
  if (alive.length !== flashes.length) { flashes = alive; map.getSource('reid-links').setData({ type: 'FeatureCollection', features: flashes.map((x) => x.f) }); }
  if (flashes.length) flashRaf = requestAnimationFrame(stepFlash);
}

// ---------- Re-ID trail: where one vehicle went, linked by appearance and the road graph ----------
let trail = null, trailTimer = 0, pulse = null, trailFeats = [];
// Routing on the roads drawn on the map (data.roads: OSM main and double roads). Points along each road line are
// joined; a road end that meets another road mid-segment (within 15 m) is joined to it; a camera is snapped onto its
// nearest road. Shortest path by length (Dijkstra).
const M_LAT = 110540, M_LON = 111320 * Math.cos((33.57 * Math.PI) / 180);
const dm = (a, b) => Math.hypot((a[0] - b[0]) * M_LON, (a[1] - b[1]) * M_LAT);
function project(p, a, b) {
  const ax = (b[0] - a[0]) * M_LON, ay = (b[1] - a[1]) * M_LAT, px = (p[0] - a[0]) * M_LON, py = (p[1] - a[1]) * M_LAT;
  const L = ax * ax + ay * ay, t = L ? Math.max(0, Math.min(1, (px * ax + py * ay) / L)) : 0;
  const q = [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
  return { q, t, d: dm(p, q) };
}
let RN = null;
function roadNet() {
  if (RN) return RN;
  const pts = [], key = new Map(), adj = [];
  const node = (c) => { const k = `${c[0].toFixed(6)},${c[1].toFixed(6)}`; let i = key.get(k); if (i == null) { i = pts.length; key.set(k, i); pts.push(c); adj.push([]); } return i; };
  const link = (i, j) => { if (i === j) return; const d = dm(pts[i], pts[j]); adj[i].push([j, d]); adj[j].push([i, d]); };
  const lines = data.roads.features.filter((f) => f.geometry.type === 'LineString').map((f) => f.geometry.coordinates.map(node));
  for (const ids of lines) for (let k = 1; k < ids.length; k++) link(ids[k - 1], ids[k]);
  const segs = lines.flatMap((ids) => ids.slice(1).map((b, k) => [ids[k], b]));
  for (const ids of lines) {
    for (const e of [ids[0], ids[ids.length - 1]]) {
      let best = null;
      for (const [a, b] of segs) {
        if (a === e || b === e) continue;
        const r = project(pts[e], pts[a], pts[b]);
        if (r.d < 15 && (!best || r.d < best.r.d)) best = { a, b, r };
      }
      if (best) { const n = node(best.r.q); link(n, best.a); link(n, best.b); link(e, n); }
    }
  }
  RN = { pts, adj, segs };
  return RN;
}
function snap(p) {
  const { pts, segs } = roadNet();
  let best = null;
  for (const [a, b] of segs) { const r = project(p, pts[a], pts[b]); if (!best || r.d < best.r.d) best = { a, b, r }; }
  return best && best.r.d < 150 ? best : null;
}
/** Coordinates from point p to point q along the drawn roads, or null when they are not connected on them. */
function roadRoute(p, q) {
  const N = roadNet(), sp = snap(p), sq = snap(q);
  if (!sp || !sq) return null;
  if (sp.a === sq.a && sp.b === sq.b) return [p, sp.r.q, sq.r.q, q];
  const n = N.pts.length, S = n, T = n + 1, dist = new Float64Array(n + 2).fill(Infinity), prev = new Int32Array(n + 2).fill(-1), done = new Uint8Array(n + 2);
  const startEdges = [[sp.a, dm(sp.r.q, N.pts[sp.a])], [sp.b, dm(sp.r.q, N.pts[sp.b])]];
  const endCost = new Map([[sq.a, dm(sq.r.q, N.pts[sq.a])], [sq.b, dm(sq.r.q, N.pts[sq.b])]]);
  const heap = [];
  const push = (d, i) => { heap.push([d, i]); let k = heap.length - 1; while (k) { const pa = (k - 1) >> 1; if (heap[pa][0] <= heap[k][0]) break; [heap[pa], heap[k]] = [heap[k], heap[pa]]; k = pa; } };
  const pop = () => { const top = heap[0], last = heap.pop(); if (heap.length) { heap[0] = last; let k = 0; for (;;) { const l = 2 * k + 1, r = l + 1; let m = k; if (l < heap.length && heap[l][0] < heap[m][0]) m = l; if (r < heap.length && heap[r][0] < heap[m][0]) m = r; if (m === k) break; [heap[m], heap[k]] = [heap[k], heap[m]]; k = m; } } return top; };
  dist[S] = 0;
  for (const [i, d] of startEdges) if (d < dist[i]) { dist[i] = d; prev[i] = S; push(d, i); }
  while (heap.length) {
    const [d, u] = pop();
    if (done[u]) continue;
    done[u] = 1;
    if (u === T) break;
    if (endCost.has(u) && d + endCost.get(u) < dist[T]) { dist[T] = d + endCost.get(u); prev[T] = u; push(dist[T], T); }
    for (const [v, w] of N.adj[u]) if (d + w < dist[v]) { dist[v] = d + w; prev[v] = u; push(dist[v], v); }
  }
  if (!Number.isFinite(dist[T]) || dist[T] > 4 * dm(p, q) + 400) return null;   // not joined on the drawn roads: no made-up detour
  const path = [];
  for (let v = prev[T]; v !== S && v !== -1; v = prev[v]) path.unshift(N.pts[v]);
  return [p, sp.r.q, ...path, sq.r.q, q];
}
function ensureTrailLayers() {
  if (map.getSource('trail-road')) return;
  const empty = { type: 'FeatureCollection', features: [] };
  map.addSource('trail-road', { type: 'geojson', data: empty, lineMetrics: true });
  map.addSource('trail-gap', { type: 'geojson', data: empty });
  map.addSource('trail-stops', { type: 'geojson', data: empty });
  map.addLayer({ id: 'trail-casing', type: 'line', source: 'trail-road', layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': C.ink, 'line-width': 7, 'line-opacity': 0.8 } });
  // brightness grows along the trip, so the direction reads without arrows: dim at the first sighting, bright at the last
  map.addLayer({ id: 'trail-line', type: 'line', source: 'trail-road', layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: { 'line-width': 3.5, 'line-gradient': ['interpolate', ['linear'], ['line-progress'], 0, 'rgba(99,174,230,0.35)', 1, C.inferred] } });
  map.addLayer({ id: 'trail-gap', type: 'line', source: 'trail-gap', paint: { 'line-color': C.inferred, 'line-width': 2, 'line-dasharray': [1.5, 2], 'line-opacity': 0.8 } });
  map.addLayer({ id: 'trail-stops', type: 'circle', source: 'trail-stops', paint: {
    'circle-radius': ['case', ['get', 'q'], 11, 9.5], 'circle-color': ['case', ['get', 'q'], C.paint, C.ink],
    'circle-stroke-color': ['case', ['boolean', ['feature-state', 'hl'], false], '#ffffff', ['get', 'q'], C.ink, C.inferred],
    'circle-stroke-width': ['case', ['boolean', ['feature-state', 'hl'], false], 3, 2] } });
  map.addLayer({ id: 'trail-num', type: 'symbol', source: 'trail-stops', layout: { 'text-field': ['get', 'label'], 'text-font': ['Noto Sans Bold'], 'text-size': 11.5, 'text-allow-overlap': true, 'text-ignore-placement': true },
    paint: { 'text-color': ['case', ['get', 'q'], C.ink, C.paint] } });
}
function clearTrail() {
  trail = null; trailFeats = []; hlStop = null; clearTimeout(trailTimer); pulse?.remove(); pulse = null;
  if (!map.getSource('trail-road')) return;
  const empty = { type: 'FeatureCollection', features: [] };
  for (const s of ['trail-road', 'trail-gap', 'trail-stops']) map.getSource(s).setData(empty);
}
function refreshTrailSoon() { clearTimeout(trailTimer); trailTimer = setTimeout(() => trail && showTrail(trail.q, { refresh: true }), 6000); }
/** A camera's surveyed position, else its site's (some recorder channels are not matched to a surveyed camera yet). */
function camPos(cam) {
  const c = ctx.store.camByName.get(cam);
  if (c?.lon != null) return [c.lon, c.lat];
  const site = c?.site_id && data.siteById.get(c.site_id);
  return site ? site.geometry.coordinates : null;
}
const fmtGap = (s) => (Math.abs(s) >= 60 ? `${Math.floor(Math.abs(s) / 60)} min ${String(Math.round(Math.abs(s) % 60)).padStart(2, '0')} s` : `${Math.round(Math.abs(s))} s`);

async function showTrail(q, { refresh = false } = {}) {
  ensureTrailLayers();
  if (!refresh) {
    clearTrail();
    ctx.openInspector('<h2 id="insp-title">Trail</h2><p class="kicker">Linking sightings…</p>', '<p class="note">Comparing this vehicle with every indexed vehicle, then keeping only drives the road graph allows.</p>', clearTrail);
  }
  let r;
  try { r = await get('/api/reid/trail', { ...q, bridge: bridgeHops() }, { fresh: true }); } catch (err) {
    if (!refresh) ctx.openInspector('<h2 id="insp-title">Trail</h2>', `<p class="note">${esc(err.body?.error || err.message)}</p>`, clearTrail);
    return;
  }
  trail = { q, r };
  const stops = r.stops.filter((s) => camPos(s.camera));
  const road = [], gaps = [];
  let line = [];
  stops.forEach((s, i) => {
    const p = camPos(s.camera);
    if (i === 0) { line.push(p); return; }
    const a = stops[i - 1], path = roadRoute(camPos(a.camera), p);
    if (path) line.push(...path.slice(1));
    else { if (line.length > 1) road.push(line); gaps.push([camPos(a.camera), p]); line = [p]; }
  });
  if (line.length > 1) road.push(line);
  map.getSource('trail-road').setData({ type: 'FeatureCollection', features: road.map((cs) => ({ type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: cs } })) });
  map.getSource('trail-gap').setData({ type: 'FeatureCollection', features: gaps.map((cs) => ({ type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: cs } })) });
  // stops at one camera spot share a marker; its label lists their numbers
  const at = new Map();
  stops.forEach((s, i) => { const k = s.camera; const x = at.get(k) ?? at.set(k, { s, nums: [], q: false }).get(k); x.nums.push(i + 1); x.q ||= s.is_query; });
  trailFeats = [...at.values()].map((x, i) => ({ type: 'Feature', id: i, properties: { label: x.nums.join(','), q: x.q, cam: x.s.camera, short: x.s.short, first: stops.indexOf(x.s) }, geometry: { type: 'Point', coordinates: camPos(x.s.camera) } }));
  map.getSource('trail-stops').setData({ type: 'FeatureCollection', features: declutter(trailFeats) });
  pulse?.remove(); pulse = null;
  if (isLive() && live.running() && stops.length) {
    const el = document.createElement('div'); el.className = 'trail-pulse'; el.setAttribute('aria-hidden', 'true');
    pulse = new Marker({ element: el, anchor: 'center' }).setLngLat(camPos(stops[stops.length - 1].camera)).addTo(map);
  }
  if (!refresh && stops.length) {
    const xs = stops.map((s) => camPos(s.camera));
    const b = xs.reduce((m, [x, y]) => [Math.min(m[0], x), Math.min(m[1], y), Math.max(m[2], x), Math.max(m[3], y)], [180, 90, -180, -90]);
    map.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: 90, bearing: BEARING, maxZoom: 17, duration: reduceMotion.matches ? 0 : 700 });
  }
  trailPanel(r, stops);
}

function trailPanel(r, stops) {
  const qi = stops.findIndex((s) => s.is_query), others = stops.length - 1;
  const cams = new Set(stops.map((s) => s.camera)).size;
  const leg = (i) => r.legs.find((l, j) => j === i - 1);
  const head = `<h2 id="insp-title">Trail of the ${esc(r.stops.find((x) => x.is_query)?.short || '')} vehicle</h2><p class="kicker">${others ? `${others} more sighting${others === 1 ? '' : 's'} at ${cams - 1} other camera${cams === 2 ? '' : 's'}, ${hms(sod(stops[0].time))} to ${hms(sod(stops[stops.length - 1].time))}` : 'No other sighting fits yet'}</p>`;
  const rows = stops.map((s, i) => {
    const l = i ? leg(i) : null;
    const legTxt = l ? `<div class="trail-leg">${l.distance_m != null ? `${l.distance_m >= 1000 ? (l.distance_m / 1000).toFixed(1) + ' km' : Math.round(l.distance_m) + ' m'} by road in ${fmtGap(l.dt_s)}${l.kmh ? (l.kmh > r.rules.v_max_kmh ? ', faster than possible: these two camera clocks probably disagree by a few seconds' : `, about ${Math.round(l.kmh)} km/h`) : ''}` : `No road link on the graph, ${fmtGap(l.dt_s)}`}</div>` : '';
    return `${legTxt}<button class="trail-stop ${s.is_query ? 'is-q' : ''}" type="button" data-i="${i}">
      <span class="n">${i + 1}</span>${s.crop ? `<img src="${s.crop}" alt="" loading="lazy">` : '<span class="noimg"></span>'}
      <span class="who"><strong>${esc(s.short)}</strong> <span class="site">${esc(s.site ?? 'off graph')}</span><br><span class="t">${hms(sod(s.time))}</span></span>
      <span class="sc">${s.is_query ? 'Chosen vehicle' : s.decision === 'same' || s.decision === 'bridge' ? `<span class="tag verified">${s.decision === 'bridge' ? 'Your bridge' : 'You confirmed'}</span>` : `${Math.round((s.score ?? s.cos) * 100)}<small> match</small>`}${s.via ? `<small>via ${esc(s.via.short || s.via.camera)}</small>` : ''}</span></button>
      ${s.is_query ? '' : `<div class="rc-verdict trail-vd" role="group" aria-label="Is stop ${i + 1} the same vehicle?"><button type="button" class="vd yes" data-vd="same" data-i="${i}" aria-pressed="${s.decision === 'same'}">Same vehicle</button><button type="button" class="vd yes" data-vd="bridge" data-i="${i}" aria-pressed="${s.decision === 'bridge'}" title="Same vehicle, and search from it too">Same + bridge</button><button type="button" class="vd no" data-vd="different" data-i="${i}" aria-pressed="${s.decision === 'different'}">Not this one</button></div>`}`;
  }).join('');
  const body = ctx.openInspector(head, `
    <div class="trail-list">${rows}</div>
    <section class="block"><h3>How the trail is made</h3><p class="small">Each stop looks like the chosen vehicle (Occurra Re-ID) and is a drive the road graph allows: not faster than ${r.rules.v_max_kmh} km/h between the two sites, and part of one trip. A stop is dropped when another vehicle at that camera looked almost as alike. ${r.bridging ? `Bridge search: ${r.bridging.auto_hops ? `${r.bridging.auto_hops} automatic hop${r.bridging.auto_hops > 1 ? 's' : ''} at ${r.bridging.threshold} or more` : 'automatic bridges off'}${r.bridging.confirmed.length ? `, ${r.bridging.confirmed.length} of your bridges` : ''}; stops marked “via” were found through one. ` : ''}${esc(r.rules.measured)} Open a stop to confirm it on the footage.</p>
    <p class="small">${esc(r.model)}. Times are ${esc(r.time_basis)}.${r.live ? ' The trail updates as new vehicles are indexed.' : ''}</p></section>
    <div style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn" type="button" data-confirmed="${r.confirmed_only ? '0' : '1'}">${r.confirmed_only ? 'Show the model’s trail' : 'Only the sightings I confirmed'}</button><button class="btn" type="button" data-clear>Clear trail</button></div>`, clearTrail);
  body.onclick = async (e) => {
    if (e.target.closest('[data-clear]')) { ctx.closeInspector(); return; }
    const vd = e.target.closest('[data-vd]');
    if (vd) {
      const s = stops[+vd.dataset.i], q = trail.q;
      await post('/api/reid/confirm', { query: { camera: q.camera, clip: q.clip, track: q.track }, match: { camera: s.camera, clip: s.clip, track: s.track_id }, decision: vd.getAttribute('aria-pressed') === 'true' ? 'clear' : vd.dataset.vd });
      showTrail(trail.q, { refresh: true });
      return;
    }
    const conf = e.target.closest('[data-confirmed]');
    if (conf) { showTrail({ ...trail.q, confirmed: conf.dataset.confirmed === '1' ? '1' : undefined }); return; }
    const b = e.target.closest('.trail-stop');
    if (b) { const s = stops[+b.dataset.i]; openEvidence({ camera: s.camera, clip: s.clip, track: s.track_id, settings: ctx.store.settings, onSearch: (q) => ctx.go('search', q) }); }
  };
  body.onmouseover = (e) => { const b = e.target.closest('.trail-stop'); highlightStop(b ? stops[+b.dataset.i].camera : null); };
  body.onmouseleave = () => highlightStop(null);
}
let hlStop = null;
function highlightStop(cam) {
  if (!map.getSource('trail-stops')) return;
  const f = cam ? trailFeats.find((x) => x.properties.cam === cam) : null;
  if (hlStop !== null) map.setFeatureState({ source: 'trail-stops', id: hlStop }, { hl: false });
  hlStop = f ? f.id : null;
  if (hlStop !== null) map.setFeatureState({ source: 'trail-stops', id: hlStop }, { hl: true });
}
