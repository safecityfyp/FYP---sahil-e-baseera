"""Write docs/review/bridge_<date>/index.html: the bridge-search review sheet (open it straight from disk).

Each row: the query, the bridge and the car found through it (and what was best before), the scores, the known
answer where ground truth exists, Codex's opinion, and buttons for yours. Answers are kept in the browser
(localStorage) and exported as CSV. Run: bridge_sheet.py <review dir>
"""
import json
import sys
from pathlib import Path

d = Path(sys.argv[1])
rows = json.loads((d / "sheet_rows.json").read_text())
allrows = json.loads((d / "rows.json").read_text())
codex = json.loads((d / "codex.json").read_text()) if (d / "codex.json").exists() else {}
known = {}
for s in "ABC":
    rs = [r for r in allrows if r["section"] == s]
    known[s] = {"rows": len(rs), "right": sum(r["known"] == "right" for r in rs), "wrong": sum(r["known"] == "wrong" for r in rs)}
data = {"rows": rows, "codex": codex, "known": known}

HTML = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Bridge search review</title>
<style>
:root { color-scheme: dark; --ink:#111214; --ground:#16181b; --plate:#1d2023; --kerb:#32373c; --paint:#ede8dc; --concrete:#a3a8ab; --muted:#8e9497; --ok:#3fbf86; --bad:#e5484d; --mid:#e6a23c; --blue:#63aee6; }
* { box-sizing: border-box; } body { margin: 0; background: var(--ink); color: var(--paint); font: 14px/1.45 system-ui, sans-serif; }
main { max-width: 1240px; margin: 0 auto; padding: 24px 20px 60px; }
h1 { font-size: 22px; margin: 0 0 6px; } h2 { font-size: 16px; margin: 28px 0 8px; } p { color: var(--concrete); max-width: 90ch; margin: 6px 0; }
table { border-collapse: collapse; margin: 10px 0; font-size: 13px; } td, th { padding: 6px 10px; border-bottom: 1px solid var(--kerb); text-align: left; } th { color: var(--concrete); font-weight: 600; }
.bar { position: sticky; top: 0; z-index: 2; display: flex; flex-wrap: wrap; gap: 10px; align-items: center; padding: 10px 0; background: var(--ink); border-bottom: 1px solid var(--kerb); }
button { font: inherit; color: var(--paint); background: var(--plate); border: 1px solid var(--kerb); border-radius: 4px; padding: 4px 10px; cursor: pointer; }
button[aria-pressed="true"] { background: var(--paint); color: var(--ink); font-weight: 700; }
.row { display: grid; grid-template-columns: repeat(4, 170px) minmax(0, 1fr); gap: 12px; padding: 14px 0; border-bottom: 1px solid var(--kerb); align-items: start; }
figure { margin: 0; } figure img { width: 170px; height: 128px; object-fit: cover; border-radius: 3px; background: #000; display: block; }
figcaption { font-size: 12px; color: var(--concrete); margin-top: 4px; } figcaption b { color: var(--paint); }
.side { display: grid; gap: 8px; font-size: 13px; } .tag { display: inline-block; padding: 1px 7px; border-radius: 9px; font-size: 12px; font-weight: 700; border: 1px solid var(--kerb); }
.tag.right { color: var(--ok); border-color: var(--ok); } .tag.wrong { color: var(--bad); border-color: var(--bad); } .tag.sec { color: var(--blue); }
.q { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; } .q span { min-width: 150px; color: var(--concrete); }
.codex { color: var(--concrete); } .codex b.yes { color: var(--ok); } .codex b.no { color: var(--bad); } .codex b.unsure { color: var(--mid); }
.replaced { opacity: .55; } .stats { font-size: 13px; color: var(--concrete); }
@media (max-width: 900px) { .row { grid-template-columns: repeat(2, 1fr); } figure img { width: 100%; } }
</style></head><body><main>
<h1>Bridge search review</h1>
<p><strong>What this checks.</strong> The Re-ID model scores the same car low between opposite views (front only, rear only) but high between overlapping ones. <em>Viewpoint-bridging query expansion</em> uses a sighting that matches the query very strongly (an automatic bridge, score ≥ 0.90) or that you confirmed (“Same + bridge”) as a second query, and adds what it finds. Each row below is a camera where a bridge changed the best match.</p>
<p>For every row, say whether the <b>bridge</b> is the query’s car and whether the <b>found</b> car is the query’s car. Codex’s opinion is shown beside yours; it is a second reviewer, not the answer. Your answers stay in this browser until you export them.</p>
<h2>Measured before this sheet</h2>
<table><tr><th>Method</th><th>Right match first</th><th>Note</th></tr>
<tr><td>Live, no bridging</td><td>96.7% (87/90)</td><td>test car, 10 cameras</td></tr>
<tr><td>Live, 1 automatic hop ≥ 0.90</td><td>98.9% (89/90)</td><td>at the test car's own cameras; 2 hops added nothing; ≥ 0.95 never fired</td></tr>
<tr><td>Live, operator-confirmed bridges</td><td>100% (90/90)</td><td></td></tr>
<tr><td>Demo, no bridging</td><td>75.5%</td><td>204 verified steps, whole-day index</td></tr>
<tr><td>Demo, 1 automatic hop ≥ 0.90</td><td>72.5%</td><td>8 right steps made wrong: off by default in Demo</td></tr>
<tr><td>Demo, operator-confirmed bridges</td><td>77.9%</td><td>hard (front/rear) steps 44% → 53%; 4 made wrong</td></tr></table>
<p><strong>Result of Codex’s pass (before your review).</strong> On rows with a known answer Codex agreed 18 of 21 times. In section A, where an automatic bridge changed a live result, Codex judged the found car right in 8 of 29 (15 wrong, 6 unsure): automatic bridges also pull look-alikes in at cameras the car never visited. Automatic bridging is therefore off by default; confirmed bridges stay on. Your answers below decide whether that holds.</p>
<p class="stats" id="known"></p>
<div class="bar"><span>Show:</span><button data-f="all" aria-pressed="true">All</button><button data-f="A">A. Live, automatic</button><button data-f="B">B. Demo, automatic</button><button data-f="C">C. Demo, confirmed</button>
  <span class="stats" id="count"></span><span style="margin-left:auto"></span><button id="export">Export my answers (CSV)</button></div>
<div id="rows"></div>
</main>
<script>
const DATA = __DATA__;
const SEC = { A: 'A. Live, automatic bridge', B: 'B. Demo, automatic bridge', C: 'C. Demo, confirmed bridge' };
const KEY = 'bridge-review-' + location.pathname;
let ans = JSON.parse(localStorage.getItem(KEY) || '{}'), filt = 'all';
const hms = (s) => { s = Math.round(s); return [s / 3600 | 0, (s / 60 | 0) % 60, s % 60].map((x) => String(x).padStart(2, '0')).join(':'); };
const fig = (o, label, extra = '') => `<figure>${o.img ? `<img src="${o.img}" alt="${label}" loading="lazy">` : '<div style="width:170px;height:128px;background:#222"></div>'}<figcaption><b>${label}</b> ${o.cam} ${o.time != null ? hms(o.time) : ''}${extra}</figcaption></figure>`;
function render() {
  const k = DATA.known;
  document.getElementById('known').innerHTML = 'Known answers over every changed match (not just this sheet): ' + Object.entries(k).map(([s, v]) => `${SEC[s]}: ${v.rows} rows, ${v.right} known right, ${v.wrong} known wrong`).join(' · ') + '. Rows without ground truth need your eye.';
  const rs = DATA.rows.filter((r) => filt === 'all' || r.section === filt);
  const done = rs.filter((r) => ans[r.id]?.found).length;
  document.getElementById('count').textContent = `${rs.length} rows, ${done} answered`;
  document.getElementById('rows').innerHTML = rs.map((r) => {
    const c = DATA.codex[r.id] || {}, a = ans[r.id] || {};
    const btn = (f, v) => `<button data-id="${r.id}" data-k="${f}" data-v="${v}" aria-pressed="${a[f] === v}">${v}</button>`;
    return `<div class="row">
      ${fig(r.query, 'Query')}
      ${fig(r.bridge, 'Bridge', `<br>query→bridge ${r.bridge.score.toFixed(3)} (${r.bridge.kind})`)}
      ${fig(r.found, 'Found', `<br>through bridge ${r.found.score_via.toFixed(3)}, direct ${r.found.direct.toFixed(3)}`)}
      ${r.replaced ? `<div class="replaced">${fig(r.replaced, 'Best before', `<br>score ${r.replaced.score.toFixed(3)}`)}</div>` : '<figure><figcaption>No match at this camera before the bridge</figcaption></figure>'}
      <div class="side"><div><span class="tag sec">${SEC[r.section]}</span> ${r.known ? `<span class="tag ${r.known}">known ${r.known}</span>` : ''}</div>
        <div class="codex">${c.error ? 'Codex: no answer' : c.found_same ? `Codex: bridge <b class="${c.bridge_same}">${c.bridge_same}</b>, found <b class="${c.found_same}">${c.found_same}</b>. ${c.why || ''}` : 'Codex: not asked yet'}</div>
        <div class="q"><span>Bridge is the query’s car?</span>${btn('bridge', 'yes')}${btn('bridge', 'no')}${btn('bridge', 'unsure')}</div>
        <div class="q"><span>Found is the query’s car?</span>${btn('found', 'yes')}${btn('found', 'no')}${btn('found', 'unsure')}</div></div></div>`;
  }).join('');
}
document.addEventListener('click', (e) => {
  const f = e.target.closest('[data-f]');
  if (f) { filt = f.dataset.f; document.querySelectorAll('[data-f]').forEach((b) => b.setAttribute('aria-pressed', String(b === f))); render(); return; }
  const b = e.target.closest('[data-id]');
  if (b) { const a = ans[b.dataset.id] ||= {}; a[b.dataset.k] = a[b.dataset.k] === b.dataset.v ? undefined : b.dataset.v; localStorage.setItem(KEY, JSON.stringify(ans)); render(); }
});
document.getElementById('export').onclick = () => {
  const head = ['row', 'section', 'query', 'bridge', 'bridge_score', 'bridge_kind', 'found', 'found_via_score', 'found_direct', 'known', 'codex_bridge', 'codex_found', 'you_bridge', 'you_found'];
  const lines = [head.join(',')].concat(DATA.rows.map((r) => { const c = DATA.codex[r.id] || {}, a = ans[r.id] || {};
    return [r.id, r.section, r.query.cam, r.bridge.cam, r.bridge.score, r.bridge.kind, r.found.cam, r.found.score_via, r.found.direct, r.known || '', c.bridge_same || '', c.found_same || '', a.bridge || '', a.found || ''].join(','); }));
  const url = URL.createObjectURL(new Blob([lines.join('\n')], { type: 'text/csv' }));
  Object.assign(document.createElement('a'), { href: url, download: 'bridge_review_answers.csv' }).click();
};
render();
</script></body></html>"""
(d / "index.html").write_text(HTML.replace("__DATA__", json.dumps(data)), encoding="utf-8")
print("wrote", d / "index.html")
