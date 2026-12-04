// Settings popup (header gear button): the speed rule, map display preferences, and what the time and
// calibration labels mean.
import { post, forget, isLive } from './api.js';
import { openPopup } from './popup.js';
import { prefs } from './prefs.js';

export function openSettings(store) {
  const s = store.settings;
  const sw = (k, label, help) => `<label class="sw-row"><input type="checkbox" data-pref="${k}" ${prefs.get(k) ? 'checked' : ''}><span><strong>${label}</strong><span class="small">${help}</span></span></label>`;
  const { body } = openPopup({
    title: 'Settings', kicker: 'Saved in this browser, except the speed rule, which the server keeps for everyone.',
    html: `<div class="pp-grid">
      <section><h3 class="panel-h">Speed rule</h3>
        <form class="settings-form" id="pp-rule">
          <label class="field">Speed limit (km/h)<input type="number" name="speed_limit_kmh" value="${s.speed_limit_kmh}" min="10" max="120" step="1"></label>
          <label class="field">Fine above (km/h)<input type="number" name="fine_above_kmh" value="${s.fine_above_kmh}" min="10" max="150" step="1"></label>
          <label class="field">Seconds over before a case opens<input type="number" name="min_seconds_over" value="${s.min_seconds_over}" min="1" max="10" step="1"></label>
          <div style="display:flex;gap:10px;align-items:center"><button class="btn primary" type="submit">Save rule</button><span class="small" id="pp-rule-msg"></span></div>
        </form></section>
      <section><h3 class="panel-h">Layout</h3>
        <fieldset class="seg"><legend class="small" style="margin-bottom:6px">Section tabs</legend>
          <label><input type="radio" name="pp-nav" value="side" ${prefs.get('nav') !== 'top' ? 'checked' : ''}> In the side bar</label>
          <label><input type="radio" name="pp-nav" value="top" ${prefs.get('nav') === 'top' ? 'checked' : ''}> In the top bar</label></fieldset></section>
      <section><h3 class="panel-h">Bridge search (Re-ID)</h3>
        <p class="small" style="margin-bottom:8px">A sighting that matches very strongly (0.90 or more) is searched from too, so a car seen from the front can be found from the side or rear; what it finds counts only at 0.88 or more. Your “Same + bridge” sightings always count, up to 3 bridges deep.</p>
        ${[['bridgeLive', 'Live'], ['bridgeDemo', 'Demo']].map(([k, t]) => `<fieldset class="seg" style="margin-bottom:6px"><legend class="small" style="margin-bottom:4px">Automatic bridges, ${t}</legend>${[0, 1, 2].map((h) => `<label><input type="radio" name="pp-${k}" value="${h}" ${prefs.get(k) === h ? 'checked' : ''}> ${h ? `${h} hop${h > 1 ? 's' : ''}` : 'Off'}</label>`).join('')}</fieldset>`).join('')}
        <p class="small">Measured: automatic hops lift the right match where the car really went (live 96.7% → 98.9%) but add look-alikes at cameras it never visited (in a review, 8 of 29 changed results were right), so they are off by default. Your confirmed bridges are the reliable way: live 100%, demo 75.5% → 77.9%.</p></section>
      <section><h3 class="panel-h">Map</h3>
        <div class="sw-list">
          ${sw('linkFlash', 'Flash Re-ID links', 'In Live mode, a green road path flashes for about 1.5 s when Re-ID links a vehicle seen at two cameras.')}
          ${sw('blockColors', 'Colour the blocks', 'A light tint per block, to tell them apart.')}
        </div>
        <fieldset class="seg" style="margin-top:10px"><legend class="small" style="margin-bottom:6px">Basemap</legend>
          <label><input type="radio" name="pp-base" value="streets" ${prefs.get('basemap') === 'streets' ? 'checked' : ''}> Streets</label>
          <label><input type="radio" name="pp-base" value="imagery" ${prefs.get('basemap') === 'imagery' ? 'checked' : ''}> Satellite</label></fieldset></section>
      <section class="pp-wide"><h3 class="panel-h">What the labels mean</h3>
        <dl class="facts">
          <dt>Calibrated</dt><dd>The camera's speed calibration was checked against the GPS test drive. Its speeds can support a fine.</dd>
          <dt>Not GPS-checked</dt><dd>Calibrated automatically from the sizes of passing vehicles, never compared with GPS. Its speeds raise alerts and open cases, but a fine needs a GPS-checked camera.</dd>
          <dt>Speed alert</dt><dd>Any vehicle over the ${s.speed_limit_kmh} km/h limit for ${s.min_seconds_over} measured seconds, raised while it is still in view.</dd>
          <dt>Violation</dt><dd>Over the ${s.fine_above_kmh} km/h fine threshold for ${s.min_seconds_over} seconds on its final speeds, after it has left the view. Only these become cases.</dd>
          <dt>Camera time</dt><dd>The NVR's burned-in clock where a recording is aligned to it, else the file clock. Not yet verified against GPS.</dd>
        </dl></section></div>`,
  });
  body.querySelectorAll('[data-pref]').forEach((i) => i.onchange = () => prefs.set(i.dataset.pref, i.checked));
  for (const k of ['bridgeLive', 'bridgeDemo']) body.querySelectorAll(`input[name="pp-${k}"]`).forEach((r) => r.onchange = () => prefs.set(k, +r.value));
  body.querySelectorAll('input[name="pp-nav"]').forEach((r) => r.onchange = () => prefs.set('nav', r.value));
  body.querySelectorAll('input[name="pp-base"]').forEach((r) => r.onchange = () => prefs.set('basemap', r.value));
  body.querySelector('#pp-rule').onsubmit = async (e) => {
    e.preventDefault();
    const f = new FormData(e.target), msg = body.querySelector('#pp-rule-msg');
    try {
      const res = await post('/api/settings', { speed_limit_kmh: +f.get('speed_limit_kmh'), fine_above_kmh: +f.get('fine_above_kmh'), min_seconds_over: +f.get('min_seconds_over') });
      Object.assign(store.settings, res);
      forget('/api/violations');
      msg.textContent = isLive() ? 'Saved. Cases use it now; the running worker raises alerts with the rule it started with.' : 'Saved. The violation desk uses the new rule.';
    } catch (err) { msg.textContent = err.body?.error || err.message; }
  };
}
