// Safe City Anchorage: map prototype (Tab 1).
// Everything drawn here comes from real files: survey KML v5 (cameras, view cones, blocks, sites,
// street links), data/v1 from the Codex prep (recorder channels, clips, calibration, plate rating)
// and the 9 Oct 2026 GPS reference drive. Nothing is invented; missing data is shown as missing.
import { Map as MapLibreMap, Marker, NavigationControl, ScaleControl, AttributionControl } from './vendor/maplibre-gl.mjs';

const C = {
  ground: '#131416', land: '#16181b', park: '#151a17', water: '#0d1418',
  building: '#24282c', buildingLine: '#2b3034',
  roadMinor: '#272b2f', roadMid: '#30353a', roadMajor: '#3b4046',
  label: '#80868b', ink: '#111214',
  plate: '#1d2023', plateLine: '#30363b',
  paint: '#ede8dc', concrete: '#a3a8ab', dust: '#6e7478', minor: '#8d918f',
  verified: '#3fbf86', over: '#f28b82', fine: '#e5484d', inferred: '#63aee6',
};
const LIMIT = 45, FINE = 50;                       // universal rule for now: 45 km/h limit, fines above 50
const speedClass = (v) => (v > FINE ? 2 : v > LIMIT ? 1 : 0);
const CLASS_COLOR = [C.verified, C.over, C.fine];
const CLASS_TEXT = ['At or under 45 limit', 'Over 45 limit', 'Over 50, fine threshold'];
const VMAX = 70;                                   // top of the speed strip, km/h

const app = document.getElementById('app');
const $ = (id) => document.getElementById(id);
const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)');
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const pad = (n) => String(n).padStart(2, '0');
const DIRS = ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW'];
const compass = (deg) => DIRS[Math.round(((deg % 360) + 360) % 360 / 22.5) % 16];

// ---------- data ----------
const load = (f) => fetch(`data/${f}`).then((r) => { if (!r.ok) throw new Error(`${f}: HTTP ${r.status}`); return r.json(); });
const [meta, cameras, cones, sites, blocks, streets, roads, drive, clips] = await Promise.all(
  ['meta.json', 'cameras.geojson', 'cones.geojson', 'sites.geojson', 'blocks.geojson', 'streets.geojson', 'roads.geojson', 'drive.json', 'camera_clips.json'].map(load));

const siteById = new Map(sites.features.map((f) => [f.properties.id, f]));
const camById = new Map(cameras.features.map((f) => [f.properties.id, f]));
const camsBySite = new Map();
for (const f of cameras.features) {
  if (!camsBySite.has(f.properties.site)) camsBySite.set(f.properties.site, []);
  camsBySite.get(f.properties.site).push(f);
}
const passesBySite = new Map();
for (const p of drive.passes) {
  if (!passesBySite.has(p.site)) passesBySite.set(p.site, []);
  passesBySite.get(p.site).push(p);
}

const P = drive.points;                            // [t_s, lon, lat, speed_kmh, cum_m]
const T = P[P.length - 1][0];
const [h0, m0, s0] = drive.start.split(':').map(Number);
const START = h0 * 3600 + m0 * 60 + s0;
const clockOf = (t) => { const s = Math.round(START + t); return `${pad(Math.floor(s / 3600) % 24)}:${pad(Math.floor(s / 60) % 60)}:${pad(s % 60)}`; };

function locate(t) {
  let lo = 0, hi = P.length - 1;
  while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (P[mid][0] <= t) lo = mid; else hi = mid; }
  const a = P[lo], b = P[hi];
  if (t <= a[0] || a === b) return { lon: a[1], lat: a[2], speed: a[3], i: lo, gap: false };
  if (t >= b[0]) return { lon: b[1], lat: b[2], speed: b[3], i: hi, gap: false };
  const dt = b[0] - a[0];
  if (dt > 3) return { lon: a[1], lat: a[2], speed: null, i: lo, gap: true };
  const f = (t - a[0]) / dt;
  return { lon: a[1] + (b[1] - a[1]) * f, lat: a[2] + (b[2] - a[2]) * f, speed: a[3] + (b[3] - a[3]) * f, i: lo, gap: false };
}

// passes of camera sites, and the two moments worth jumping to
const nearestSite = (lon, lat) => {
  let best = null, bd = Infinity;
  for (const f of sites.features) {
    const [x, y] = f.geometry.coordinates;
    const d = Math.hypot((x - lon) * Math.cos(lat * Math.PI / 180), y - lat);
    if (d < bd) { bd = d; best = f; }
  }
  return { site: best, metres: bd * 111320 };
};
const fastestPass = drive.passes.reduce((a, b) => (b.speed > a.speed ? b : a));
const peakIdx = P.reduce((bi, p, i) => (p[3] > P[bi][3] ? i : bi), 0);
const peak = P[peakIdx];
const peakNear = nearestSite(peak[1], peak[2]);

// mask: dims everything outside the 13 surveyed blocks, so the society reads as lit ground
const signedArea = (ring) => ring.reduce((s, [x1, y1], i) => { const [x2, y2] = ring[(i + 1) % ring.length]; return s + (x1 * y2 - x2 * y1); }, 0) / 2;
const orient = (ring, ccw) => ((signedArea(ring) > 0) === ccw ? ring : [...ring].reverse());
const [bx0, by0, bx1, by1] = meta.bounds;
const outer = [[bx0 - 0.4, by0 - 0.4], [bx1 + 0.4, by0 - 0.4], [bx1 + 0.4, by1 + 0.4], [bx0 - 0.4, by1 + 0.4], [bx0 - 0.4, by0 - 0.4]];
const mask = { type: 'Feature', properties: {}, geometry: { type: 'Polygon', coordinates: [orient(outer, true), ...blocks.features.map((f) => orient(f.geometry.coordinates[0], false))] } };

// ---------- map style ----------
const byClass = (list) => ['match', ['get', 'class'], list, true, false];
const style = {
  version: 8,
  glyphs: 'https://tiles.openfreemap.org/fonts/{fontstack}/{range}.pbf',
  sources: {
    omt: { type: 'vector', url: 'https://tiles.openfreemap.org/planet' },
    imagery: {
      type: 'raster', tileSize: 256, maxzoom: 19,
      tiles: ['https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}'],
      attribution: 'Imagery © Esri, Maxar, Earthstar Geographics',
    },
    blocks: { type: 'geojson', data: blocks },
    mask: { type: 'geojson', data: mask },
    streets: { type: 'geojson', data: streets },
    roads: { type: 'geojson', data: roads },
    cones: { type: 'geojson', data: cones },
    cameras: { type: 'geojson', data: cameras },
    sites: { type: 'geojson', data: sites },
    car: { type: 'geojson', data: { type: 'FeatureCollection', features: [] } },
    peak: {
      type: 'geojson',
      data: { type: 'Feature', properties: { label: `Top speed ${peak[3].toFixed(1)} km/h\nno camera sees this stretch` }, geometry: { type: 'Point', coordinates: [peak[1], peak[2]] } },
    },
  },
  layers: [
    { id: 'b-bg', type: 'background', paint: { 'background-color': C.ground } },
    { id: 'b-landcover', type: 'fill', source: 'omt', 'source-layer': 'landcover', filter: byClass(['grass', 'wood', 'farmland', 'scrub']), paint: { 'fill-color': C.park, 'fill-opacity': 0.8 } },
    { id: 'b-landuse', type: 'fill', source: 'omt', 'source-layer': 'landuse', filter: byClass(['residential', 'suburb', 'neighbourhood', 'commercial', 'retail', 'industrial', 'school', 'hospital']), paint: { 'fill-color': C.land } },
    { id: 'b-park', type: 'fill', source: 'omt', 'source-layer': 'park', paint: { 'fill-color': C.park } },
    { id: 'b-water', type: 'fill', source: 'omt', 'source-layer': 'water', paint: { 'fill-color': C.water } },
    { id: 'b-waterway', type: 'line', source: 'omt', 'source-layer': 'waterway', paint: { 'line-color': C.water, 'line-width': 1.2 } },
    { id: 'blocks-fill', type: 'fill', source: 'blocks', paint: { 'fill-color': C.plate, 'fill-opacity': 0.92 } },
    { id: 'imagery', type: 'raster', source: 'imagery', layout: { visibility: 'none' }, paint: { 'raster-saturation': -0.45, 'raster-brightness-max': 0.6, 'raster-contrast': 0.08, 'raster-fade-duration': 0 } },
    { id: 'imagery-mask', type: 'fill', source: 'mask', layout: { visibility: 'none' }, paint: { 'fill-color': C.ink, 'fill-opacity': 0.62, 'fill-antialias': false } },
    { id: 'b-building', type: 'fill', source: 'omt', 'source-layer': 'building', minzoom: 14, paint: { 'fill-color': C.building, 'fill-outline-color': C.buildingLine, 'fill-opacity': ['interpolate', ['linear'], ['zoom'], 14, 0, 15.5, 1] } },
    { id: 'b-road-minor', type: 'line', source: 'omt', 'source-layer': 'transportation', filter: byClass(['minor', 'service', 'track']), layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': C.roadMinor, 'line-width': ['interpolate', ['exponential', 1.6], ['zoom'], 13, 0.4, 16, 2.6, 19, 12] } },
    { id: 'b-road-mid', type: 'line', source: 'omt', 'source-layer': 'transportation', filter: byClass(['tertiary', 'secondary', 'primary']), layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': C.roadMid, 'line-width': ['interpolate', ['exponential', 1.6], ['zoom'], 12, 0.6, 16, 4, 19, 16] } },
    { id: 'b-road-major', type: 'line', source: 'omt', 'source-layer': 'transportation', filter: byClass(['motorway', 'trunk']), layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': C.roadMajor, 'line-width': ['interpolate', ['exponential', 1.6], ['zoom'], 10, 0.8, 14, 3, 19, 20] } },
    { id: 'b-path', type: 'line', source: 'omt', 'source-layer': 'transportation', minzoom: 16, filter: byClass(['path']), paint: { 'line-color': C.roadMid, 'line-width': 1, 'line-dasharray': [1, 2] } },
    { id: 'b-rail', type: 'line', source: 'omt', 'source-layer': 'transportation', filter: byClass(['rail', 'transit']), paint: { 'line-color': '#2c3034', 'line-width': 1.2, 'line-dasharray': [3, 3] } },
    { id: 'blocks-line', type: 'line', source: 'blocks', paint: { 'line-color': C.plateLine, 'line-width': 1 } },
    { id: 'l-road', type: 'symbol', source: 'omt', 'source-layer': 'transportation_name', minzoom: 16, layout: { 'symbol-placement': 'line', 'text-field': ['coalesce', ['get', 'name:en'], ['get', 'name']], 'text-font': ['Noto Sans Regular'], 'text-size': 11 }, paint: { 'text-color': C.label, 'text-halo-color': C.ink, 'text-halo-width': 1.2 } },
    { id: 'l-place', type: 'symbol', source: 'omt', 'source-layer': 'place', maxzoom: 14.5, filter: byClass(['suburb', 'neighbourhood', 'quarter', 'village', 'town', 'city', 'hamlet']), layout: { 'text-field': ['coalesce', ['get', 'name:en'], ['get', 'name']], 'text-font': ['Noto Sans Regular'], 'text-size': ['interpolate', ['linear'], ['zoom'], 11, 11, 14, 12.5], 'text-max-width': 8 }, paint: { 'text-color': C.label, 'text-halo-color': C.ink, 'text-halo-width': 1.4 } },

    // main roads: real carriageways from OpenStreetMap, drawn at true width (7 m per carriageway, 8 m single road)
    // once zoomed in, with a floor so they stay visible across the whole society
    { id: 'rd-casing', type: 'line', source: 'roads', layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': C.ink, 'line-opacity': ['interpolate', ['linear'], ['zoom'], 15, 0.85, 17, 0.3, 18, 0], 'line-width': ['interpolate', ['exponential', 2], ['zoom'], 12, 3.4, 15, 4.6, 16, 6.4, 20, 66] } },
    { id: 'rd-main', type: 'line', source: 'roads', filter: ['==', ['get', 'kind'], 'main'], layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': C.paint, 'line-opacity': ['interpolate', ['linear'], ['zoom'], 15, 0.72, 16.5, 0.55, 18, 0.3], 'line-width': ['interpolate', ['exponential', 2], ['zoom'], 12, 1.5, 15, 2.4, 16, 4, 20, 64.3] } },
    { id: 'rd-double', type: 'line', source: 'roads', filter: ['==', ['get', 'kind'], 'double'], layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': C.paint, 'line-opacity': ['interpolate', ['linear'], ['zoom'], 15, 1, 16.5, 0.72, 18, 0.38], 'line-width': ['interpolate', ['exponential', 2], ['zoom'], 12, 1.6, 15, 2.2, 16, 3.5, 20, 56.3] } },
    { id: 'rd-lane', type: 'line', source: 'roads', minzoom: 17.5, filter: ['==', ['get', 'kind'], 'double'], paint: { 'line-color': C.paint, 'line-opacity': 0.7, 'line-width': 1.2, 'line-dasharray': [5, 7] } },

    // optional: the survey's camera-to-camera links (the Re-ID road graph), off by default
    { id: 'st-links', type: 'line', source: 'streets', layout: { 'line-cap': 'round', 'line-join': 'round', visibility: 'none' }, paint: { 'line-color': C.inferred, 'line-opacity': 0.85, 'line-width': ['interpolate', ['linear'], ['zoom'], 13, 1, 17, 2.5], 'line-dasharray': [2, 1.5] } },

    // fields of view and cameras
    { id: 'cones-fill', type: 'fill', source: 'cones', minzoom: 14.6, filter: ['!=', ['get', 'mapping'], 'none'], paint: { 'fill-color': C.paint, 'fill-opacity': ['case', ['boolean', ['feature-state', 'sel'], false], 0.34, ['==', ['get', 'mapping'], 'camera'], 0.13, 0.07] } },
    { id: 'cones-hatch', type: 'fill', source: 'cones', minzoom: 14.6, filter: ['==', ['get', 'mapping'], 'none'], paint: { 'fill-pattern': 'hatch', 'fill-opacity': ['case', ['boolean', ['feature-state', 'sel'], false], 1, 0.65] } },
    { id: 'cones-line', type: 'line', source: 'cones', minzoom: 15.4, paint: { 'line-color': C.paint, 'line-width': 0.8, 'line-opacity': ['case', ['boolean', ['feature-state', 'sel'], false], 0.75, 0.13] } },
    { id: 'cams-halo', type: 'circle', source: 'cameras', paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 12, 5, 15, 8, 17, 11, 19, 14], 'circle-color': 'rgba(0,0,0,0)', 'circle-stroke-color': C.paint, 'circle-stroke-width': 1.5, 'circle-stroke-opacity': ['case', ['boolean', ['feature-state', 'sel'], false], 1, ['boolean', ['feature-state', 'hl'], false], 0.45, 0] } },
    { id: 'cams', type: 'circle', source: 'cameras', paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 12, 1.8, 15, 3.4, 17, 5.5, 19, 8],
      'circle-color': ['match', ['get', 'mapping'], 'camera', C.paint, 'site', C.concrete, C.ink],
      'circle-stroke-color': ['case', ['boolean', ['feature-state', 'hover'], false], C.paint, ['==', ['get', 'mapping'], 'none'], C.dust, C.ink],
      'circle-stroke-width': ['case', ['boolean', ['feature-state', 'hover'], false], 2, ['==', ['get', 'mapping'], 'none'], 1.4, 1.1],
    } },

    // site names
    { id: 'sites', type: 'symbol', source: 'sites', minzoom: 13.6, layout: {
      'text-field': ['format', ['get', 'id'], { 'text-font': ['literal', ['Noto Sans Bold']] }, '\n', {}, ['get', 'name'], { 'font-scale': 0.9 }],
      'text-font': ['Noto Sans Regular'],
      'text-size': ['interpolate', ['linear'], ['zoom'], 14, 10.5, 17, 13],
      'text-line-height': 1.15, 'text-max-width': 10,
      'text-variable-anchor': ['left', 'right', 'top', 'bottom'], 'text-radial-offset': 0.95, 'text-justify': 'auto',
      'symbol-sort-key': ['case', ['get', 'in_graph'], 0, 1],
    }, paint: {
      'text-color': ['case', ['boolean', ['feature-state', 'pass'], false], C.verified, ['boolean', ['feature-state', 'sel'], false], '#ffffff', ['get', 'in_graph'], C.paint, C.concrete],
      'text-halo-color': C.ink, 'text-halo-width': 1.6, 'text-halo-blur': 0.3,
    } },

    // top speed of the drive, and the car
    { id: 'peak-ring', type: 'circle', source: 'peak', paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 13, 5, 17, 9], 'circle-color': 'rgba(0,0,0,0)', 'circle-stroke-color': C.fine, 'circle-stroke-width': 2 } },
    { id: 'peak-label', type: 'symbol', source: 'peak', minzoom: 14, layout: { 'text-field': ['get', 'label'], 'text-font': ['Noto Sans Bold'], 'text-size': 12, 'text-anchor': 'left', 'text-offset': [1.2, 0], 'text-justify': 'left', 'text-allow-overlap': true }, paint: { 'text-color': C.fine, 'text-halo-color': C.ink, 'text-halo-width': 2.2 } },
    { id: 'car', type: 'circle', source: 'car', paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 13, 4.5, 17, 7.5], 'circle-color': C.paint, 'circle-stroke-color': ['match', ['get', 'c'], 0, C.verified, 1, C.over, C.fine], 'circle-stroke-width': 3 } },
  ],
};

const GROUPS = {
  roads: ['rd-casing', 'rd-main', 'rd-double', 'rd-lane'],
  links: ['st-links'],
  cameras: ['cams', 'cams-halo'],
  cones: ['cones-fill', 'cones-hatch', 'cones-line'],
  blocks: ['blocks-line'],               // blocks-fill follows the basemap too, handled in applyVisibility
  sites: ['sites'],
  drive: ['car', 'peak-ring', 'peak-label'],
};
const BASE_VECTOR = ['b-landcover', 'b-landuse', 'b-park', 'b-water', 'b-waterway', 'b-building', 'b-road-minor', 'b-road-mid', 'b-road-major', 'b-path', 'b-rail'];
const layerOn = { roads: true, links: false, cameras: true, cones: true, blocks: true, sites: true, drive: true };
let basemap = document.querySelector('input[name="basemap"]:checked')?.value ?? 'imagery';

// ---------- map ----------
const map = new MapLibreMap({
  container: 'map', style,
  bounds: meta.bounds, fitBoundsOptions: { padding: 36 },
  minZoom: 11, maxZoom: 19.5,
  attributionControl: false,
  fadeDuration: reduceMotion.matches ? 0 : 180,
});
if (new URLSearchParams(location.search).has('debug')) window.__map = map;   // dev aid for design checks
map.addControl(new AttributionControl({ compact: true, customAttribution: 'Streets © OpenStreetMap contributors, OpenFreeMap, OpenMapTiles' }), 'bottom-right');
map.addControl(new NavigationControl({ visualizePitch: false }), 'top-right');
map.addControl(new ScaleControl({ unit: 'metric' }), 'bottom-left');

map.on('styleimagemissing', (e) => {
  if (e.id !== 'hatch' || map.hasImage('hatch')) return;
  const s = 16, cv = document.createElement('canvas');
  cv.width = cv.height = s;
  const g = cv.getContext('2d');
  g.strokeStyle = 'rgba(163,168,171,0.6)';
  g.lineWidth = 1.4;
  g.beginPath();
  for (const o of [-s, 0, s]) { g.moveTo(o, s); g.lineTo(o + s, 0); }
  g.stroke();
  map.addImage('hatch', g.getImageData(0, 0, s, s), { pixelRatio: 2 });
});

const fitSociety = () => map.fitBounds(meta.bounds, { padding: 36, duration: reduceMotion.matches ? 0 : 600 });
$('fit').addEventListener('click', fitSociety);

// block letters, set like the block names painted on a survey plan
for (const f of blocks.features) {
  const el = document.createElement('div');
  el.className = 'block-letter';
  el.innerHTML = `${esc(f.properties.letter)}${f.properties.sub ? `<small>${esc(f.properties.sub)}</small>` : ''}`;
  el.setAttribute('aria-hidden', 'true');
  new Marker({ element: el, anchor: 'center' }).setLngLat([f.properties.lx, f.properties.ly]).addTo(map);
}
function sizeLetters() {
  const z = map.getZoom();
  document.documentElement.style.setProperty('--letter', `${Math.min(240, 58 * 2 ** (z - 15)).toFixed(1)}px`);
  app.classList.toggle('letters-off', z < 13.4 || !layerOn.blocks);
}
map.on('zoom', sizeLetters);
sizeLetters();

function setVis(id, on) { if (map.getLayer(id)) map.setLayoutProperty(id, 'visibility', on ? 'visible' : 'none'); }
function applyVisibility() {
  for (const [g, ids] of Object.entries(GROUPS)) ids.forEach((id) => setVis(id, layerOn[g]));
  const streetsMode = basemap === 'streets';
  BASE_VECTOR.forEach((id) => setVis(id, streetsMode));
  setVis('imagery', !streetsMode);
  setVis('imagery-mask', !streetsMode);
  setVis('blocks-fill', streetsMode && layerOn.blocks);
  map.setPaintProperty('blocks-line', 'line-color', streetsMode ? C.plateLine : 'rgba(237,232,220,0.45)');
  app.classList.toggle('imagery', !streetsMode);
  sizeLetters();
}
document.querySelectorAll('[data-layer]').forEach((cb) => cb.addEventListener('change', () => {
  layerOn[cb.dataset.layer] = cb.checked;
  applyVisibility();
  if (cb.dataset.layer === 'drive') renderTime();
}));
document.querySelectorAll('input[name="basemap"]').forEach((r) => r.addEventListener('change', () => { basemap = r.value; applyVisibility(); }));

// counts in the key, straight from meta.json
const cnt = meta.counts;
const counts = {
  double: `${meta.roads.double_road_km.toFixed(1)} km`, main: `${meta.roads.main_road_km.toFixed(1)} km`,
  links: cnt.street_links,
  camera: cnt.cameras_by_mapping.camera, site: cnt.cameras_by_mapping.site, none: cnt.cameras_by_mapping.none,
};
document.querySelectorAll('[data-count]').forEach((b) => { b.textContent = counts[b.dataset.count]; });

// ---------- hover ----------
const tip = $('tip');
let hoverCam = null;
function setHover(id) {
  if (hoverCam !== null) map.setFeatureState({ source: 'cameras', id: hoverCam }, { hover: false });
  hoverCam = id;
  if (id !== null) map.setFeatureState({ source: 'cameras', id }, { hover: true });
}
function showTip(html, x, y) {
  tip.innerHTML = html;
  tip.hidden = false;
  const r = map.getContainer().getBoundingClientRect();
  const w = tip.offsetWidth, h = tip.offsetHeight;
  const left = x + 14 + w > r.width ? x - w - 14 : x + 14;
  const top = Math.min(Math.max(8, y - h / 2), r.height - h - 8);
  tip.style.translate = `${left}px ${top}px`;
}
const hideTip = () => { tip.hidden = true; };
const feedText = (p) => (p.mapping === 'camera' ? p.channels : p.mapping === 'site' ? 'Recorder known, channel not' : (p.note || 'No recorder'));

const PICK = ['cams', 'sites', 'peak-ring'];
const PICK_ROADS = ['rd-double', 'rd-main'];
map.on('mousemove', (e) => {
  const f = map.queryRenderedFeatures(e.point, { layers: PICK.filter((id) => map.getLayer(id)) })[0];
  map.getCanvas().style.cursor = f ? 'pointer' : '';
  if (!f) {
    setHover(null);
    const r = layerOn.roads && map.queryRenderedFeatures(e.point, { layers: PICK_ROADS })[0];
    if (!r) { hideTip(); return; }
    const rp = r.properties;
    showTip(`<strong>${esc(rp.name || 'Unnamed road')}</strong><br><span class="sub">${rp.kind === 'double' ? 'Double road, one of two carriageways' : 'Main road'}</span>`, e.point.x, e.point.y);
    return;
  }
  if (f.layer.id === 'cams') {
    setHover(f.id);
    const p = f.properties;
    showTip(`<strong>${esc(p.id)}</strong> <span class="sub">${esc(feedText(p))}</span>`, e.point.x, e.point.y);
  } else if (f.layer.id === 'sites') {
    setHover(null);
    const p = f.properties;
    showTip(`<strong>${esc(p.id)}</strong> ${esc(p.name)}<br><span class="sub">${p.n_cameras} camera${p.n_cameras === 1 ? '' : 's'}${p.in_graph ? '' : ', not on the road graph'}</span>`, e.point.x, e.point.y);
  } else {
    setHover(null);
    showTip(`<strong>${peak[3].toFixed(1)} km/h</strong> at ${clockOf(peak[0])}<br><span class="sub">Top speed of the drive. No camera's view covers this point.</span>`, e.point.x, e.point.y);
  }
});
map.getCanvas().addEventListener('mouseleave', () => { setHover(null); hideTip(); });

// ---------- selection and inspector ----------
const inspector = $('inspector');
let sel = null;                                    // { kind: 'camera' | 'site' | 'peak', fid, id }
function clearSelState() {
  if (!sel) return;
  if (sel.kind === 'camera') {
    map.setFeatureState({ source: 'cameras', id: sel.fid }, { sel: false });
    map.setFeatureState({ source: 'cones', id: sel.fid }, { sel: false });
  } else if (sel.kind === 'site') {
    map.setFeatureState({ source: 'sites', id: sel.fid }, { sel: false });
    for (const c of camsBySite.get(sel.id) ?? []) map.setFeatureState({ source: 'cameras', id: c.id }, { hl: false });
  }
}
function openInspector(titleHtml, bodyHtml) {
  $('insp-title-wrap').innerHTML = titleHtml;
  $('insp-body').innerHTML = bodyHtml;
  const wasHidden = inspector.hidden;
  inspector.hidden = false;
  app.classList.add('has-inspector');
  if (wasHidden) requestAnimationFrame(() => map.resize());
}
function closeInspector() {
  clearSelState();
  sel = null;
  if (inspector.hidden) return;
  inspector.hidden = true;
  app.classList.remove('has-inspector');
  requestAnimationFrame(() => map.resize());
}
$('insp-close').addEventListener('click', closeInspector);

const TIER_TEXT = { main_boulevard_spine: 'Main boulevard', main_perimeter_ring: 'Perimeter ring', secondary_branch: 'Branch road' };
const TYPE_TEXT = { fixed: 'Fixed, 90° view', wifi180: 'Wi-Fi camera, 180° view', ptz: 'PTZ, turns 360°' };
const ANPR_TEXT = { 'High ANPR': 'Good plate view', 'Possible ANPR': 'Plates readable at times', 'Low ANPR': 'Plates rarely readable', 'Not Applicable': 'Not a plate camera' };
function calibText(s) {
  if (!s) return { text: 'No recorder, nothing to calibrate', warn: false };
  const parts = s.split(', ');
  if (parts.length > 1 && new Set(parts).size > 1) return { text: 'Differs by channel at this site', warn: true };
  const v = parts[0];
  if (v === 'unverified') return { text: 'Not calibrated yet', warn: true };
  let t = v.startsWith('ok') ? 'Calibrated automatically' : v.startsWith('low_traffic') ? 'Calibrated from few vehicles, low confidence' : v;
  if (v.includes('scale_failed')) t += ', default scale used';
  else if (v.includes('scale_clamped')) t += ', scale adjusted';
  return { text: t, warn: !v.startsWith('ok') };
}
const sod = (iso) => { const m = /T(\d\d):(\d\d):(\d\d)/.exec(iso || ''); return m ? +m[1] * 3600 + +m[2] * 60 + +m[3] : null; };
const hm = (s) => `${pad(Math.floor(s / 3600))}:${pad(Math.floor(s / 60) % 60)}`;

function coverageHtml(list, channels) {
  if (!list.length) return `<p class="note">No footage on file for ${channels ? esc(channels) : 'this camera'}.</p>`;
  const D0 = 13 * 3600, D1 = 21.5 * 3600, pct = (s) => ((Math.min(Math.max(s, D0), D1) - D0) / (D1 - D0) * 100).toFixed(2);
  const bars = list.map((c) => { const a = sod(c.start), b = sod(c.end); return a == null || b == null ? '' : `<i style="left:${pct(a)}%;width:${(pct(b) - pct(a)).toFixed(2)}%" title="${esc(c.channel)} ${hm(a)}–${hm(b)}"></i>`; }).join('');
  const win = `<span class="win" style="left:${pct(START)}%;width:${(pct(START + T) - pct(START)).toFixed(2)}%"></span>`;
  const first = Math.min(...list.map((c) => sod(c.start) ?? Infinity)), last = Math.max(...list.map((c) => sod(c.end) ?? 0));
  const b2 = list.some((c) => c.channel.startsWith('B2-'));
  return `<div class="cover" role="img" aria-label="Footage from ${hm(first)} to ${hm(last)} by file clock">${win}${bars}</div>
    <div class="cover-axis"><span>13:00</span><span>17:00</span><span>21:30</span></div>
    <p class="cover-note">${list.length} clip${list.length === 1 ? '' : 's'}, ${hm(first)} to ${hm(last)} by file clock. The green band is the reference drive.${b2 ? ' B2 file clocks run about 3 hours ahead.' : ''}</p>`;
}

function passesHtml(siteId) {
  const list = passesBySite.get(siteId) ?? [];
  if (!list.length) return '<p class="note">The reference drive did not pass within 40 m of this site.</p>';
  return `<div class="rows">${list.map((p) => {
    const c = speedClass(p.speed);
    return `<div class="pass-row"><span class="t">${clockOf(p.t)}</span><span class="v ${c === 2 ? 'fine' : c === 1 ? 'over' : ''}">${p.speed.toFixed(1)} km/h</span><button class="btn" type="button" data-replay="${p.t}">Replay pass</button></div>`;
  }).join('')}</div>`;
}

function selectCamera(fid, { fly = false } = {}) {
  const f = cameras.features[fid];
  if (!f) return;
  clearSelState();
  sel = { kind: 'camera', fid, id: f.properties.id };
  map.setFeatureState({ source: 'cameras', id: fid }, { sel: true });
  map.setFeatureState({ source: 'cones', id: fid }, { sel: true });
  const p = f.properties;
  const site = siteById.get(p.site)?.properties;
  const chans = p.channels ? p.channels.split(', ') : [];
  const plate = p.mapping === 'camera'
    ? `<span class="plate">${esc(chans[0])}</span><span class="what">Recorder ${esc(chans[0].split('-')[0])}<br>channel ${esc(chans[0].split('-')[1])}</span>`
    : p.mapping === 'site'
      ? `<span class="plate dim">Site recorder</span><span class="what">Feeds here: ${esc(chans.join(', '))}. Which one is this camera is not mapped yet.</span>`
      : `<span class="plate dim">No recorder</span><span class="what">${esc(p.note || 'Not connected to any NVR.')}</span>`;
  const cal = calibText(p.calibration);
  const facts = [
    ['Site', site ? `${esc(p.site)} ${esc(site.name)}` : esc(p.site)],
    ['Road', site?.tier ? TIER_TEXT[site.tier] ?? esc(site.tier) : 'Not on the road graph'],
    ['Points', p.heading != null ? `${p.heading}° ${compass(p.heading)}${p.looks_toward ? `, toward ${esc(p.looks_toward)}` : ''}` : '<span class="warn">Direction not surveyed, so no field of view is drawn</span>'],
    ['Camera', TYPE_TEXT[p.type] ?? esc(p.type)],
    ['Position', `${p.confidence ? `${esc(p.confidence.replace(/^./, (c) => c.toUpperCase()))} confidence, from survey` : 'Confidence not stated in survey'}${p.status && p.status !== 'active' ? `<br><span class="warn">Status: ${esc(p.status)}</span>` : ''}`],
    ['Speed calibration', cal.warn ? `<span class="warn">${esc(cal.text)}</span>` : esc(cal.text)],
    ['Plate reading', p.anpr ? p.anpr.split(', ').map((a) => ANPR_TEXT[a] ?? a).join(' / ') : 'Unknown'],
  ];
  openInspector(
    `<h2 id="insp-title">Camera ${esc(p.id)}</h2><p class="kicker">${site ? esc(site.name) : ''}</p>`,
    `<div class="plate-row">${plate}</div>
     <dl class="facts">${facts.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join('')}</dl>
     <section class="block"><h3>Footage</h3>${coverageHtml(clips[p.id] ?? [], p.channels)}</section>
     <section class="block"><h3>Reference drive past ${esc(p.site)}</h3>${passesHtml(p.site)}</section>`);
  if (fly) map.easeTo({ center: f.geometry.coordinates, zoom: Math.max(map.getZoom(), 17), duration: reduceMotion.matches ? 0 : 500 });
}

function selectSite(fid, { fly = false } = {}) {
  const f = sites.features[fid];
  if (!f) return;
  clearSelState();
  const p = f.properties;
  sel = { kind: 'site', fid, id: p.id };
  map.setFeatureState({ source: 'sites', id: fid }, { sel: true });
  const cams = camsBySite.get(p.id) ?? [];
  for (const c of cams) map.setFeatureState({ source: 'cameras', id: c.id }, { hl: true });
  const dot = (m) => `<i class="sw-dot ${m === 'camera' ? 'sw-cam-linked' : m === 'site' ? 'sw-cam-site' : 'sw-cam-none'}" style="margin:0"></i>`;
  const facts = [
    ['Road', p.tier ? TIER_TEXT[p.tier] ?? esc(p.tier) : 'Not on the road graph'],
    ['Kind of place', p.site_type ? esc(p.site_type[0].toUpperCase() + p.site_type.slice(1)) : 'Unknown'],
    ...(p.is_gate ? [['Gate', 'Society entrance']] : []),
  ];
  openInspector(
    `<h2 id="insp-title">${esc(p.name)}</h2><p class="kicker">Site ${esc(p.id)}</p>`,
    `<div class="plate-row"><span class="plate">${esc(p.id)}</span><span class="what">${cams.length} camera${cams.length === 1 ? '' : 's'} at this site</span></div>
     <dl class="facts">${facts.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join('')}</dl>
     <section class="block"><h3>Cameras</h3><div class="rows">${cams.map((c) => `<button class="row-btn" type="button" data-cam="${c.id}">${dot(c.properties.mapping)}<span class="id">${esc(c.properties.id)}</span><span class="val">${esc(feedText(c.properties))}</span></button>`).join('') || '<p class="note">No cameras surveyed here.</p>'}</div></section>
     <section class="block"><h3>Reference drive past this site</h3>${passesHtml(p.id)}</section>`);
  if (fly) map.easeTo({ center: f.geometry.coordinates, zoom: Math.max(map.getZoom(), 16.5), duration: reduceMotion.matches ? 0 : 500 });
}

function selectPeak() {
  clearSelState();
  sel = { kind: 'peak' };
  const near = cameras.features
    .map((f) => ({ f, d: Math.hypot((f.geometry.coordinates[0] - peak[1]) * Math.cos(peak[2] * Math.PI / 180), f.geometry.coordinates[1] - peak[2]) * 111320 }))
    .sort((a, b) => a.d - b.d).slice(0, 3);
  openInspector(
    `<h2 id="insp-title">Top speed of the drive</h2><p class="kicker">${clockOf(peak[0])}, 9 Oct 2026</p>`,
    `<div class="plate-row"><span class="plate" style="border-color:var(--fine);color:var(--fine)">${peak[3].toFixed(1)}</span><span class="what">km/h by GPS<br>${(peak[3] - FINE).toFixed(1)} over the fine threshold</span></div>
     <p class="note">No camera's field of view covers this point. The nearest cameras are ${near.map(({ f, d }) => `${esc(f.properties.id)} (${Math.round(d)} m, ${esc(feedText(f.properties))})`).join(', ')}.</p>
     <p class="note">A spot-speed camera could not catch this. An average speed between two cameras on either side could, once their clocks are checked.</p>
     <button class="btn" type="button" data-replay="${Math.max(0, peak[0] - 10)}">Replay the moment</button>`);
}

map.on('click', (e) => {
  const f = map.queryRenderedFeatures(e.point, { layers: PICK.filter((id) => map.getLayer(id)) })[0];
  if (!f) { closeInspector(); return; }
  if (f.layer.id === 'cams') selectCamera(f.id);
  else if (f.layer.id === 'sites') selectSite(f.id);
  else selectPeak();
});
$('insp-body').addEventListener('click', (e) => {
  const cam = e.target.closest('[data-cam]');
  if (cam) { selectCamera(+cam.dataset.cam, { fly: true }); return; }
  const rp = e.target.closest('[data-replay]');
  if (rp) { setTime(Math.max(0, +rp.dataset.replay - 8)); play(); }
});

// ---------- replay ----------
let t = 0, playing = false, rate = 4, follow = false, lastNow = 0, lastStrip = 0, passFid = null;
const scrub = $('scrub');
scrub.max = String(T);
const canvas = $('strip-canvas');
const ctx = canvas.getContext('2d');

function setPassing() {
  let fid = null;
  for (const p of drive.passes) if (Math.abs(p.t - t) <= 6) { fid = siteById.get(p.site)?.id ?? null; break; }
  if (fid === passFid) return;
  if (passFid !== null) map.setFeatureState({ source: 'sites', id: passFid }, { pass: false });
  passFid = fid;
  if (fid !== null) map.setFeatureState({ source: 'sites', id: fid }, { pass: true });
}

function drawStrip() {
  const W = canvas.clientWidth, H = canvas.clientHeight, dpr = devicePixelRatio || 1;
  if (!W || !H) return;
  if (canvas.width !== Math.round(W * dpr) || canvas.height !== Math.round(H * dpr)) {
    canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
  }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, W, H);
  const x = (s) => (s / T) * W, y = (v) => H - (v / VMAX) * H;
  const bw = Math.max(1, W / T + 0.4);
  for (let i = 0; i < P.length; i++) {
    const p = P[i], c = speedClass(p[3]);
    ctx.globalAlpha = p[0] <= t ? (c === 0 ? 0.55 : 1) : (c === 0 ? 0.2 : 0.4);
    ctx.fillStyle = CLASS_COLOR[c];
    ctx.fillRect(x(p[0]), y(p[3]), bw, H - y(p[3]));
  }
  ctx.globalAlpha = 1;
  ctx.setLineDash([3, 3]);
  ctx.lineWidth = 1;
  for (const [v, col] of [[LIMIT, C.over], [FINE, C.fine]]) {
    ctx.strokeStyle = col;
    ctx.beginPath(); ctx.moveTo(0, Math.round(y(v)) + 0.5); ctx.lineTo(W, Math.round(y(v)) + 0.5); ctx.stroke();
  }
  ctx.setLineDash([]);
}

function layoutStrip() {
  const H = canvas.clientHeight;
  document.querySelector('.line-45').style.top = `${H - (LIMIT / VMAX) * H}px`;
  document.querySelector('.line-50').style.top = `${H - (FINE / VMAX) * H}px`;
  const axis = $('axis');
  axis.innerHTML = '';
  const first = Math.ceil(START / 300) * 300;
  for (let s = first; s <= START + T; s += 300) {
    const span = document.createElement('span');
    span.style.left = `${((s - START) / T) * 100}%`;
    span.textContent = hm(s);
    axis.append(span);
  }
  drawStrip();
}

const passesEl = $('passes');
for (const p of drive.passes) {
  const i = document.createElement('i');
  i.style.left = `${(p.t / T) * 100}%`;
  i.dataset.c = speedClass(p.speed);
  i.dataset.t = p.t;
  i.dataset.site = p.site;
  passesEl.append(i);
}
passesEl.addEventListener('mousemove', (e) => {
  const i = e.target.closest('i');
  if (!i) { hideTip(); return; }
  const s = siteById.get(i.dataset.site)?.properties;
  const p = drive.passes.find((q) => q.t === +i.dataset.t);
  const r = map.getContainer().getBoundingClientRect();
  showTip(`<strong>${esc(i.dataset.site)}</strong> ${esc(s?.name ?? '')}<br><span class="sub">${clockOf(p.t)}, ${p.speed.toFixed(1)} km/h, ${p.dist_m} m from the site</span>`, e.clientX - r.left, r.height - 40);
});
passesEl.addEventListener('mouseleave', hideTip);
passesEl.addEventListener('click', (e) => {
  const i = e.target.closest('i');
  if (!i) return;
  setTime(Math.max(0, +i.dataset.t - 6));
  const s = siteById.get(i.dataset.site);
  if (s) selectSite(s.id, { fly: true });
});

function renderTime({ fromScrub = false } = {}) {
  const loc = locate(t);
  if (!fromScrub) scrub.value = String(Math.round(t));
  const c = loc.gap ? null : speedClass(loc.speed);
  $('clock').textContent = clockOf(t);
  $('speed').textContent = loc.gap ? '–' : loc.speed.toFixed(1);
  $('speed').parentElement.dataset.c = c ?? '';
  $('speed-state').textContent = loc.gap ? 'No GPS fix here' : CLASS_TEXT[c];
  scrub.setAttribute('aria-valuetext', `${clockOf(t)}, ${loc.gap ? 'no GPS fix' : `${loc.speed.toFixed(1)} km/h`}`);
  if (layerOn.drive) {
    map.getSource('car')?.setData(loc.gap ? { type: 'FeatureCollection', features: [] } : { type: 'Feature', properties: { c }, geometry: { type: 'Point', coordinates: [loc.lon, loc.lat] } });
  }
  if (follow && !loc.gap) map.jumpTo({ center: [loc.lon, loc.lat] });
  setPassing();
  const now = performance.now();
  if (!playing || now - lastStrip > 60) { lastStrip = now; drawStrip(); }
}

function setTime(nt) { t = Math.min(Math.max(nt, 0), T); renderTime(); }
function play() {
  if (t >= T) t = 0;
  playing = true;
  app.classList.add('playing');
  $('play-label').textContent = 'Pause replay';
  lastNow = performance.now();
  requestAnimationFrame(tick);
}
function pause() {
  playing = false;
  app.classList.remove('playing');
  $('play-label').textContent = 'Play replay';
  renderTime();
}
function tick(now) {
  if (!playing) return;
  const dt = Math.min((now - lastNow) / 1000, 0.25);
  lastNow = now;
  t += dt * rate;
  if (t >= T) { t = T; renderTime(); pause(); return; }
  renderTime();
  requestAnimationFrame(tick);
}
$('play').addEventListener('click', () => (playing ? pause() : play()));
scrub.addEventListener('input', () => { t = +scrub.value; renderTime({ fromScrub: true }); });
document.querySelectorAll('input[name="rate"]').forEach((r) => r.addEventListener('change', () => { rate = +r.value; }));
$('follow').addEventListener('change', (e) => { follow = e.target.checked; renderTime(); });
map.on('dragstart', (e) => { if (e.originalEvent && follow) { follow = false; $('follow').checked = false; } });

const fp = siteById.get(fastestPass.site)?.properties;
$('jump-case').innerHTML = `${esc(fastestPass.site)} camera pass, <b class="c${speedClass(fastestPass.speed)}">${fastestPass.speed.toFixed(1)} km/h</b>`;
$('jump-case').title = `${fp?.name ?? ''}, ${clockOf(fastestPass.t)}`;
$('jump-case').addEventListener('click', () => {
  setTime(fastestPass.t - 8);
  const s = siteById.get(fastestPass.site);
  if (s) selectSite(s.id, { fly: true });
});
$('jump-peak').innerHTML = `Top speed, <b class="c2">${peak[3].toFixed(1)} km/h</b>`;
$('jump-peak').title = `${clockOf(peak[0])}, near ${peakNear.site.properties.id} ${peakNear.site.properties.name}`;
$('jump-peak').addEventListener('click', () => {
  setTime(peak[0] - 10);
  selectPeak();
  map.easeTo({ center: [peak[1], peak[2]], zoom: Math.max(map.getZoom(), 16.5), duration: reduceMotion.matches ? 0 : 500 });
});

document.addEventListener('keydown', (e) => {
  if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey) return;
  const el = e.target;
  const typing = el instanceof HTMLElement && (el.isContentEditable || ['TEXTAREA', 'SELECT', 'BUTTON'].includes(el.tagName) || (el.tagName === 'INPUT' && el.type !== 'range'));
  if (e.key === ' ' && !typing) { e.preventDefault(); playing ? pause() : play(); }
  else if (e.key === 'Escape') closeInspector();
  else if ((e.key === 'f' || e.key === 'F') && !typing) fitSociety();
});

new ResizeObserver(() => layoutStrip()).observe(canvas);
layoutStrip();
renderTime();
map.on('load', () => { applyVisibility(); renderTime(); });
