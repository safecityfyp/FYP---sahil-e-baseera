// Live video tile: plays the camera's footage held just behind the newest analysed frame and draws the
// boxes and speeds the GPU worker produced for it. Shows the camera's analysis delay, and a countdown to the
// test car where its pass is known. Clicking a box opens that vehicle's evidence.
import { videoUrl } from './api.js';
import { esc, speedClass, css } from './util.js';
import { live } from './live.js';
import { openEvidence } from './player.js';

const CH = 20;                 // video chunk length, s
const BUFFER = 0.8;            // video is shown this far behind the newest analysed frame
export const fmtDur = (s) => (s >= 60 ? `${Math.floor(s / 60)} min ${String(Math.round(s % 60)).padStart(2, '0')} s` : `${s.toFixed(s < 10 ? 1 : 0)} s`);

export class LiveTile {
  constructor(cam, { store, cultusT = null, onSearch } = {}) {
    this.store = store; this.onSearch = onSearch;
    this.cam = store.camByName.get(cam);
    this.name = cam;
    this.frames = [];
    this.key = null;
    this.cultusT = cultusT;
    this.showBoxes = true;
    const calibrated = this.cam?.calibration?.status && this.cam.calibration.status !== 'unverified';
    this.el = document.createElement('div');
    this.el.className = 'tile lv-tile';
    this.el.innerHTML = `<div class="tile-head"><span class="cam">${esc(this.cam?.short || cam)}</span><span class="site">${esc(this.cam?.site_name || '')}</span>
      <span class="lv-cu" hidden></span><span class="lv-viol" hidden></span><span class="lv-lag" title="How far analysis is behind the camera">Waiting</span></div>
      <div class="tile-body"><video muted playsinline preload="auto"></video><canvas></canvas><div class="state">Waiting for the first analysed frame…</div>
      <div class="lv-foot">${calibrated ? '' : '<span class="tag nodata">Not calibrated: no speeds</span>'}</div></div>`;
    this.video = this.el.querySelector('video'); this.canvas = this.el.querySelector('canvas'); this.state = this.el.querySelector('.state');
    this.g = this.canvas.getContext('2d');
    this.lagEl = this.el.querySelector('.lv-lag'); this.cuEl = this.el.querySelector('.lv-cu');
    if ('requestVideoFrameCallback' in this.video) { const loop = (n, m) => { if (this.dead) return; this.draw(m.mediaTime); this.video.requestVideoFrameCallback(loop); }; this.video.requestVideoFrameCallback(loop); }
    this.timer = setInterval(() => this.sync(), 250);
    this.el.addEventListener('click', (e) => this.pick(e));
  }
  dispose() { this.dead = true; clearInterval(this.timer); this.video.pause(); this.video.removeAttribute('src'); this.video.load(); }
  add(e) {
    this.frames.push(e);
    if (this.frames.length > 900) this.frames.splice(0, 300);
    this.front = e;
  }
  /** A finished session sends no frames: say so instead of waiting forever. */
  ended(state) {
    if (['starting', 'running'].includes(state)) return;
    if (!this.front) { this.state.hidden = false; this.state.textContent = state === 'ended' ? 'This session has finished. Its vehicles, violations and trails stay in the other tabs.' : `This session ${state}.`; }
    this.video.pause();
  }
  violations(n) {
    const el = this.el.querySelector('.lv-viol');
    if (n === this.nViol) return;
    el.hidden = !n;
    el.textContent = `${n} violation${n === 1 ? '' : 's'}`;
    if (this.nViol != null && n > this.nViol) { el.classList.remove('bump'); void el.offsetWidth; el.classList.add('bump'); }
    this.nViol = n;
  }
  status(c) {
    if (!c) return;
    if (c.done) { this.lagEl.textContent = 'Window finished'; this.lagEl.dataset.level = ''; return; }
    if (c.error) { this.lagEl.textContent = 'Feed error'; this.lagEl.dataset.level = 'bad'; return; }
    this.lagEl.textContent = `Delay ${fmtDur(c.lag)}`;
    this.lagEl.dataset.level = c.lag > 10 ? 'bad' : c.lag > 3 ? 'warn' : '';
    if (this.cultusT != null && c.T != null) {
      const d = this.cultusT - c.T;
      this.cuEl.hidden = !(d > -20 && d < 600);
      this.cuEl.textContent = d > 0 ? `Cultus in ${fmtDur(d)}` : 'Cultus passing';
      this.cuEl.dataset.now = d <= 0 ? '1' : '';
    }
  }
  sync() {
    const f = this.front;
    if (!f) return;
    const want = f.el - BUFFER;
    const c0 = Math.max(0, Math.floor(want / CH) * CH);
    const key = `${f.clip}|${c0}`;
    const v = this.video;
    if (key !== this.key) {
      this.key = key; this.c0 = c0; this.clip = f.clip;
      if (this.state.textContent.startsWith('Waiting')) this.state.textContent = 'Analysis running, loading the video…';
      v.src = videoUrl(this.name, f.clip, c0, CH + 0.4);
      v.playbackRate = live.session?.rate || 1;
      v.onloadeddata = () => { this.state.hidden = true; v.currentTime = Math.max(0, want - c0); v.play().catch(() => {}); };
      v.onerror = () => { this.state.hidden = false; this.state.textContent = 'The video for this moment could not be cut. Boxes and speeds still arrive; retrying with the next chunk.'; this.key = null; };
      fetch(videoUrl(this.name, f.clip, c0 + CH, CH + 0.4), { headers: { Range: 'bytes=0-0' } }).catch(() => {});
      return;
    }
    if (v.readyState < 2) return;
    const ahead = c0 + v.currentTime - want;
    if (Math.abs(ahead) > 1.5) v.currentTime = Math.max(0, want - c0);
    else if (ahead > 0.15 && !v.paused) v.pause();                       // analysis is behind: hold the picture
    else if (ahead <= 0 && v.paused && live.state === 'running') v.play().catch(() => {});
    if (!('requestVideoFrameCallback' in v)) this.draw(v.currentTime);
  }
  current(mediaTime) {
    const el = this.c0 + mediaTime;
    let best = null, d = 0.15;
    for (let i = this.frames.length - 1; i >= 0; i--) {
      const f = this.frames[i];
      if (f.clip !== this.clip) continue;
      const dd = Math.abs(f.el - el);
      if (dd <= d) { best = f; d = dd; }
      if (f.el < el - 0.3) break;
    }
    return best;
  }
  draw(mediaTime) {
    const c = this.canvas, g = this.g, dpr = devicePixelRatio || 1;
    const vw = c.clientWidth, vh = c.clientHeight;
    if (c.width !== Math.round(vw * dpr)) { c.width = Math.round(vw * dpr); c.height = Math.round(vh * dpr); }
    g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, vw, vh);
    const f = this.current(mediaTime);
    this.last = f;
    if (!f || !this.showBoxes) return;
    const sc = Math.min(vw / f.w, vh / f.h), ox = (vw - f.w * sc) / 2, oy = (vh - f.h * sc) / 2;
    this.geom = { sc, ox, oy };
    const s = this.store.settings;
    const col = [css('--paint'), css('--over'), css('--fine')];
    g.font = '700 11px Overpass, sans-serif';
    for (const [tid, , x1, y1, x2, y2, kmh] of f.boxes) {
      const k = kmh == null ? null : speedClass(kmh, s);
      g.lineWidth = k ? 2 : 1.2;
      g.strokeStyle = k == null ? 'rgba(237,232,220,0.55)' : col[k];
      const x = ox + x1 * sc, y = oy + y1 * sc, w = (x2 - x1) * sc, h = (y2 - y1) * sc;
      g.strokeRect(x, y, w, h);
      if (w > 30) {
        const label = kmh == null ? `${tid % 100000}` : `${Math.round(kmh)} km/h`;
        const tw = g.measureText(label).width + 8;
        g.fillStyle = 'rgba(17,18,20,0.78)'; g.fillRect(x, y - 15, tw, 15);
        g.fillStyle = k == null ? 'rgba(237,232,220,0.85)' : col[k]; g.fillText(label, x + 4, y - 4);
      }
    }
    this.drawHeads(f, sc, ox, oy);
  }
  /** Riders' heads from the helmet model: green with a helmet, red without. */
  drawHeads(f, sc, ox, oy) {
    const g = this.g;
    for (const [x1, y1, x2, y2, c, conf] of f.heads || []) {
      const col = c === 1 ? css('--fine') : css('--verified');
      g.lineWidth = 2; g.strokeStyle = col;
      g.strokeRect(ox + x1 * sc, oy + y1 * sc, (x2 - x1) * sc, (y2 - y1) * sc);
      if ((x2 - x1) * sc > 14) { g.fillStyle = col; g.font = '700 10px Overpass, sans-serif'; g.fillText(c === 1 ? `no helmet ${Math.round(conf * 100)}` : 'helmet', ox + x1 * sc, oy + y2 * sc + 11); }
    }
  }
  pick(e) {
    const f = this.last, gm = this.geom;
    if (!f || !gm) return;
    const r = this.canvas.getBoundingClientRect();
    const px = (e.clientX - r.left - gm.ox) / gm.sc, py = (e.clientY - r.top - gm.oy) / gm.sc;
    const hit = f.boxes.filter(([, , x1, y1, x2, y2]) => px >= x1 && px <= x2 && py >= y1 && py <= y2).sort((a, b) => (a[4] - a[2]) * (a[5] - a[3]) - (b[4] - b[2]) * (b[5] - b[3]))[0];
    if (hit) openEvidence({ camera: this.name, clip: f.clip, track: hit[0], settings: this.store.settings, onSearch: this.onSearch });
  }
}
