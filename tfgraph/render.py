"""Emit a single self-contained HTML file.

No CDN, no build step, no external assets: the graph JSON is inlined and the
renderer is hand-written SVG, so the file works offline, from a file:// URL,
and behind a strict CSP.
"""

from __future__ import annotations

import json

TEMPLATE = r"""<title>__TITLE__</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root{
  --bg:#f6f7f9; --panel:#fff; --ink:#14181f; --muted:#5c6672; --line:#dfe3e8;
  --accent:#3563e9; --accent-soft:#e8eeff; --edge:#b7bfc9;
  --shadow:0 1px 2px rgba(16,24,40,.06),0 4px 12px rgba(16,24,40,.05);
  --compute:#3563e9; --network:#0d9488; --data:#7c3aed; --database:#c2410c;
  --storage:#0369a1; --security:#b91c1c; --platform:#4b5563; --observability:#a16207;
  --utility:#7d8590; --other:#64748b;
}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){
  --bg:#0f1216; --panel:#161b22; --ink:#e6edf3; --muted:#96a0ab; --line:#2a313a;
  --accent:#6b8afd; --accent-soft:#1d2740; --edge:#3b444f;
  --shadow:0 1px 2px rgba(0,0,0,.4);
  --compute:#7aa2ff; --network:#2dd4bf; --data:#a78bfa; --database:#fb923c;
  --storage:#38bdf8; --security:#f87171; --platform:#9ca3af; --observability:#fbbf24;
  --utility:#8b949e; --other:#94a3b8;
}}
:root[data-theme="dark"]{
  --bg:#0f1216; --panel:#161b22; --ink:#e6edf3; --muted:#96a0ab; --line:#2a313a;
  --accent:#6b8afd; --accent-soft:#1d2740; --edge:#3b444f;
  --shadow:0 1px 2px rgba(0,0,0,.4);
  --compute:#7aa2ff; --network:#2dd4bf; --data:#a78bfa; --database:#fb923c;
  --storage:#38bdf8; --security:#f87171; --platform:#9ca3af; --observability:#fbbf24;
  --utility:#8b949e; --other:#94a3b8;
}
*{box-sizing:border-box}
html,body{height:100%}
body{margin:0;background:var(--bg);color:var(--ink);
  font:13px/1.5 ui-sans-serif,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
#app{display:flex;flex-direction:column;height:100vh}
header{display:flex;gap:12px;align-items:center;padding:10px 14px;background:var(--panel);
  border-bottom:1px solid var(--line);flex-wrap:wrap}
h1{font-size:14px;margin:0;font-weight:650;letter-spacing:-.01em}
h1 span{color:var(--muted);font-weight:400;margin-left:8px;font-size:12px}
#search{flex:1;min-width:180px;max-width:420px;padding:6px 10px;border:1px solid var(--line);
  border-radius:7px;background:var(--bg);color:var(--ink);font:inherit}
#search:focus{outline:2px solid var(--accent-soft);border-color:var(--accent)}
.chips{display:flex;gap:5px;flex-wrap:wrap}
.chip{font-size:11px;padding:3px 9px;border-radius:20px;border:1px solid var(--line);
  background:var(--panel);color:var(--muted);cursor:pointer;user-select:none;white-space:nowrap}
.chip.on{background:var(--accent-soft);border-color:var(--accent);color:var(--accent);font-weight:600}
main{flex:1;display:flex;min-height:0}
aside{background:var(--panel);overflow:auto;flex-shrink:0}
#tree{width:290px;border-right:1px solid var(--line);padding:8px 0}
#detail{width:330px;border-left:1px solid var(--line);padding:14px}
#canvas{flex:1;display:flex;flex-direction:column;min-width:0;position:relative}
#crumbs{display:flex;gap:6px;align-items:center;padding:8px 14px;border-bottom:1px solid var(--line);
  background:var(--panel);font-size:12px;flex-wrap:wrap}
#crumbs a{color:var(--accent);cursor:pointer;text-decoration:none}
#crumbs a:hover{text-decoration:underline}
#crumbs .sep{color:var(--muted)}
#crumbs .cur{font-weight:650}
svg{flex:1;width:100%;display:block;cursor:grab;touch-action:none}
svg.drag{cursor:grabbing}
.row{display:flex;align-items:center;gap:5px;padding:2px 8px;cursor:pointer;
  white-space:nowrap;border-radius:5px;margin:0 4px}
.row:hover{background:var(--bg)}
.row.sel{background:var(--accent-soft);color:var(--accent);font-weight:600}
.row .tw{width:12px;color:var(--muted);font-size:9px;flex-shrink:0;text-align:center}
.row .nm{overflow:hidden;text-overflow:ellipsis}
.row .ct{color:var(--muted);font-size:10px;font-weight:400}
.dot{width:7px;height:7px;border-radius:2px;flex-shrink:0}
.node rect{stroke-width:1.25px}
.node text{pointer-events:none}
.node{cursor:pointer}
.node .bg{fill:var(--panel);stroke:var(--line)}
.node.sel .bg{stroke:var(--accent);stroke-width:2.25px}
.node.dim{opacity:.22}
.node .t1{fill:var(--ink);font-size:12px;font-weight:600}
.node .t2{fill:var(--muted);font-size:10.5px}
.node .badge{fill:var(--muted);font-size:9.5px}
.sechead{fill:var(--muted);font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase}
.edge{fill:none;stroke:var(--edge);stroke-width:1.4px}
.edge.hot{stroke:var(--accent);stroke-width:2.2px}
.edge.dim{opacity:.12}
.edge.faint{opacity:.42}
.edge.remote_state{stroke-dasharray:5 4;stroke:var(--database)}
.edge.runs{stroke-dasharray:2 3;stroke:var(--observability)}
.edge.instantiates{stroke-dasharray:5 4;stroke:var(--data)}
h2{font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);
  margin:0 0 8px;font-weight:650}
#detail h3{font-size:14px;margin:0 0 2px;word-break:break-word}
#detail .addr{font:11px ui-monospace,SFMono-Regular,Menlo,monospace;color:var(--muted);
  word-break:break-all;margin-bottom:12px}
.kv{display:grid;grid-template-columns:80px 1fr;gap:4px 10px;font-size:12px;margin-bottom:14px}
.kv dt{color:var(--muted)}
.kv dd{margin:0;word-break:break-word}
.lst{list-style:none;padding:0;margin:0 0 14px}
.lst li{padding:3px 0;border-bottom:1px solid var(--line);font-size:11.5px;
  cursor:pointer;display:flex;gap:6px;align-items:baseline}
.lst li:hover{color:var(--accent)}
.lst li .k{color:var(--muted);font-size:10px;flex-shrink:0;min-width:64px}
.mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace}
.empty{color:var(--muted);font-size:12px;padding:20px}
.hint{position:absolute;bottom:10px;left:14px;font-size:11px;color:var(--muted);
  background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:4px 9px;
  pointer-events:none;opacity:.9}
#results{position:absolute;z-index:20;background:var(--panel);border:1px solid var(--line);
  border-radius:8px;box-shadow:var(--shadow);max-height:60vh;overflow:auto;min-width:340px;display:none}
#results div.hit{padding:6px 11px;cursor:pointer;font-size:12px;border-bottom:1px solid var(--line)}
#results div.hit:hover{background:var(--accent-soft)}
#results .sub{color:var(--muted);font-size:10.5px;font-family:ui-monospace,Menlo,monospace}
@media (max-width:1100px){#tree{width:220px}#detail{width:260px}}
</style>

<div id="app">
  <header>
    <h1>__TITLE__ <span id="stat"></span></h1>
    <input id="search" placeholder="Search resources, modules, scripts..." autocomplete="off">
    <div class="chips" id="filters"></div>
  </header>
  <main>
    <aside id="tree"></aside>
    <section id="canvas">
      <nav id="crumbs"></nav>
      <svg id="svg"><g id="vp"><g id="eg"></g><g id="ng"></g></g></svg>
      <div class="hint">drag to pan / scroll to zoom / double-click a module to drill in / Esc to go up</div>
    </section>
    <aside id="detail"></aside>
  </main>
</div>
<div id="results"></div>

<script id="data" type="application/json">__DATA__</script>
<script>
const DATA = JSON.parse(document.getElementById('data').textContent);
const N = new Map(DATA.nodes.map(n => [n.id, n]));
const HIER = ['contains'];

/* ---------- indexes ---------- */
const kids = new Map(), parent = new Map(), out = new Map(), inn = new Map();
for (const e of DATA.edges) {
  if (HIER.includes(e.kind)) {
    if (!kids.has(e.source)) kids.set(e.source, []);
    kids.get(e.source).push(e.target);
    parent.set(e.target, e.source);
  } else {
    if (!out.has(e.source)) out.set(e.source, []);
    out.get(e.source).push(e);
    if (!inn.has(e.target)) inn.set(e.target, []);
    inn.get(e.target).push(e);
  }
}
const ROOTS = DATA.nodes.filter(n => n.kind === 'project');
const MODDEFS = DATA.nodes.filter(n => n.kind === 'moduledef');
const SCRIPTS = DATA.nodes.filter(n => n.kind === 'script');

const _desc = new Map();
function descendants(id) {
  if (_desc.has(id)) return _desc.get(id);
  const s = new Set([id]);
  _desc.set(id, s);
  for (const k of (kids.get(id) || [])) for (const d of descendants(k)) s.add(d);
  return s;
}
/* map any node onto the visible ancestor inside the current scope */
function liftTo(id, scopeSet) {
  let cur = id;
  while (cur != null) { if (scopeSet.has(cur)) return cur; cur = parent.get(cur); }
  return null;
}

/* ---------- state ---------- */
let scope = null;              /* null = estate overview */
let selected = null;
let hidden = new Set();
let positions = new Map();
let view = {x:60, y:40, k:1};
const open = new Set();

const CATS = ['compute','network','data','database','storage','security','platform','observability','utility','other'];
const KIND_LABEL = {project:'project', module:'module', resource:'resource', data:'data source',
  variable:'input', output:'output', local:'local', moduledef:'shared module', script:'script'};
const PLUMBING = ['variable','output','local'];

/* ---------- scope contents ---------- */
function scopeChildren() {
  if (scope === null) {
    return ROOTS.map(n => n.id).concat(MODDEFS.map(n => n.id), SCRIPTS.map(n => n.id));
  }
  return (kids.get(scope) || []).filter(id => {
    const n = N.get(id);
    return n && !PLUMBING.includes(n.kind);
  });
}
function visibleNodes() {
  return scopeChildren().filter(id => {
    const n = N.get(id);
    return n && !(n.category && hidden.has(n.category));
  });
}
/* roll dependency edges up to the current level, keeping a multiplicity count */
function visibleEdges(ids) {
  const set = new Set(ids), agg = new Map();
  for (const e of DATA.edges) {
    if (HIER.includes(e.kind)) continue;
    const a = liftTo(e.source, set), b = liftTo(e.target, set);
    if (!a || !b || a === b) continue;
    const key = a + ' ' + b;
    const cur = agg.get(key);
    if (cur) { cur.n++; if (e.kind !== 'ref') cur.kind = e.kind; }
    else agg.set(key, {source:a, target:b, kind:e.kind, n:1});
  }
  return [...agg.values()];
}

/* ---------- layout ---------- */
const BW = 250, BH = 46, GX = 96, GY = 20;

/* The estate is a set of peers, not a pipeline: a layered DAG would stack
   independent projects into one column. Lay each kind out as its own grid. */
const SECTIONS = [
  ['project',   'Projects'],
  ['moduledef', 'Shared modules'],
  ['script',    'Scripts'],
];
function layoutSections(ids) {
  const pos = new Map(), headings = [];
  const perRow = Math.max(2, Math.min(4, Math.ceil(Math.sqrt(ids.length))));
  let y = 0;
  for (const [kind, title] of SECTIONS) {
    const group = ids.filter(id => N.get(id).kind === kind);
    if (!group.length) continue;
    headings.push({x: 0, y: y - 14, text: title + '  (' + group.length + ')'});
    group.forEach((id, i) => {
      pos.set(id, {x: (i % perRow) * (BW + GX), y: y + Math.floor(i / perRow) * (BH + GY)});
    });
    y += Math.ceil(group.length / perRow) * (BH + GY) + 60;
  }
  return {pos, headings};
}

function layoutLayered(ids, edges) {
  const has = new Set(ids);
  const eo = new Map(ids.map(id => [id, []]));
  for (const e of edges) if (has.has(e.source) && has.has(e.target)) eo.get(e.source).push(e);

  /* drop back edges so layering terminates on cyclic graphs */
  const keep = [], color = new Map(ids.map(id => [id, 0]));
  function dfs(u) {
    color.set(u, 1);
    for (const e of eo.get(u)) {
      const c = color.get(e.target);
      if (c === 1) continue;
      keep.push(e);
      if (c === 0) dfs(e.target);
    }
    color.set(u, 2);
  }
  for (const id of ids) if (color.get(id) === 0) dfs(id);

  const adj = new Map(ids.map(id => [id, []])), indeg = new Map(ids.map(id => [id, 0]));
  for (const e of keep) { adj.get(e.source).push(e.target); indeg.set(e.target, indeg.get(e.target) + 1); }

  /* longest-path layering: a node sits left of everything it depends on */
  const layer = new Map(ids.map(id => [id, 0])), deg = new Map(indeg);
  const q = ids.filter(id => indeg.get(id) === 0);
  while (q.length) {
    const u = q.shift();
    for (const v of adj.get(u)) {
      layer.set(v, Math.max(layer.get(v), layer.get(u) + 1));
      deg.set(v, deg.get(v) - 1);
      if (deg.get(v) === 0) q.push(v);
    }
  }
  const cols = new Map();
  for (const id of ids) {
    const L = layer.get(id);
    if (!cols.has(L)) cols.set(L, []);
    cols.get(L).push(id);
  }
  const colKeys = [...cols.keys()].sort((a, b) => a - b);
  const order = new Map();
  for (const L of colKeys) cols.get(L).forEach((id, i) => order.set(id, i));
  /* barycentre passes to cut edge crossings */
  for (let pass = 0; pass < 4; pass++) {
    for (const L of colKeys) {
      const arr = cols.get(L);
      const bc = new Map(arr.map(id => {
        const nb = [];
        for (const e of keep) {
          if (e.target === id && layer.get(e.source) < L) nb.push(order.get(e.source));
          if (e.source === id && layer.get(e.target) > L) nb.push(order.get(e.target));
        }
        return [id, nb.length ? nb.reduce((a, b) => a + b, 0) / nb.length : order.get(id)];
      }));
      arr.sort((a, b) => (bc.get(a) - bc.get(b)) || a.localeCompare(b));
      arr.forEach((id, i) => order.set(id, i));
    }
  }
  const pos = new Map();
  const maxRows = Math.max(1, ...colKeys.map(L => cols.get(L).length));
  for (const L of colKeys) {
    const arr = cols.get(L);
    const off = (maxRows - arr.length) * (BH + GY) / 2;
    arr.forEach((id, i) => pos.set(id, {x: L * (BW + GX), y: off + i * (BH + GY)}));
  }
  return {pos, headings: []};
}

function layout(ids, edges) {
  return scope === null ? layoutSections(ids) : layoutLayered(ids, edges);
}

/* ---------- render ---------- */
const svg = document.getElementById('svg'), vp = document.getElementById('vp');
const eg = document.getElementById('eg'), ng = document.getElementById('ng');
const SVGNS = 'http://www.w3.org/2000/svg';
function el(t, a) { const e = document.createElementNS(SVGNS, t); for (const k in (a||{})) e.setAttribute(k, a[k]); return e; }
function trunc(s, n) { s = String(s == null ? '' : s); return s.length > n ? s.slice(0, n - 1) + '…' : s; }

/* Drop the provider prefix so "google_compute_health_check.this" reads as
   "compute_health_check.this" and still fits the card. Full type stays in
   the tooltip and the detail panel. */
const PREFIXES = ['google-beta_','google_','azurerm_','azuread_','aws_','kubernetes_',
  'helm_','random_','null_','tls_','time_','local_','external_','archive_','docker_'];
function shortLabel(n) {
  if ((n.kind === 'resource' || n.kind === 'data') && n.rname) {
    let t = n.rtype;
    for (const p of PREFIXES) if (t.startsWith(p)) { t = t.slice(p.length); break; }
    return t + '.' + n.rname;
  }
  return n.label;
}
function subLabel(n) {
  if (n.kind === 'resource' || n.kind === 'data') return n.service || n.rtype;
  if (n.kind === 'project') return (descendants(n.id).size - 1) + ' objects';
  if (n.kind === 'module') {
    const rc = [...descendants(n.id)].filter(i => N.get(i).kind === 'resource').length;
    return rc + ' resource' + (rc === 1 ? '' : 's') + (n.repeated ? ' / repeated' : '');
  }
  if (n.kind === 'moduledef') return n.resources + ' res, ' + n.inputs + ' in, ' + n.outputs + ' out';
  if (n.kind === 'script') return n.ext;
  return KIND_LABEL[n.kind] || n.kind;
}
function catColor(n) {
  if (n.kind === 'project') return 'var(--accent)';
  if (n.kind === 'moduledef') return 'var(--data)';
  if (n.kind === 'script') return 'var(--observability)';
  if (n.kind === 'module') return 'var(--platform)';
  return 'var(--' + (n.category || 'other') + ')';
}
function hasKids(id) {
  return (kids.get(id) || []).some(k => !PLUMBING.includes(N.get(k).kind));
}

function draw() {
  eg.textContent = ''; ng.textContent = '';
  const ids = visibleNodes();
  const idSet = new Set(ids);
  const edges = visibleEdges(ids);
  const lay = layout(ids, edges);
  positions = lay.pos;
  for (const h of lay.headings) {
    const t = el('text', {x: h.x, y: h.y, class: 'sechead'});
    t.textContent = h.text;
    ng.appendChild(t);
  }

  const anchor = selected ? liftTo(selected, idSet) : null;
  const hotN = new Set(), hotE = new Set();
  if (anchor) {
    hotN.add(anchor);
    for (const e of edges) if (e.source === anchor || e.target === anchor) {
      hotE.add(e); hotN.add(e.source); hotN.add(e.target);
    }
  }
  for (const e of edges) {
    const a = positions.get(e.source), b = positions.get(e.target);
    if (!a || !b) continue;
    const x1 = a.x + BW, y1 = a.y + BH / 2, x2 = b.x, y2 = b.y + BH / 2, mx = (x1 + x2) / 2;
    const cls = 'edge ' + e.kind +
      (anchor ? (hotE.has(e) ? ' hot' : ' dim') : (scope === null ? ' faint' : ''));
    const p = el('path', {d: 'M' + x1 + ',' + y1 + ' C' + mx + ',' + y1 + ' ' + mx + ',' + y2 + ' ' + x2 + ',' + y2, class: cls});
    const t = el('title'); t.textContent = e.kind + ' x' + e.n; p.appendChild(t);
    eg.appendChild(p);
  }
  for (const id of ids) {
    const n = N.get(id), p = positions.get(id);
    const isSel = anchor === id;
    let cls = 'node';
    if (isSel) cls += ' sel';
    else if (anchor && !hotN.has(id)) cls += ' dim';
    const g = el('g', {class: cls, transform: 'translate(' + p.x + ',' + p.y + ')'});
    g.appendChild(el('rect', {class: 'bg', width: BW, height: BH, rx: 8}));
    g.appendChild(el('rect', {width: 4, height: BH, rx: 2, fill: catColor(n)}));
    const t1 = el('text', {class: 't1', x: 14, y: 20}); t1.textContent = trunc(shortLabel(n), 26);
    const t2 = el('text', {class: 't2', x: 14, y: 35}); t2.textContent = trunc(subLabel(n), 30);
    g.appendChild(t1); g.appendChild(t2);
    if (hasKids(id)) {
      const b = el('text', {class: 'badge', x: BW - 12, y: 20, 'text-anchor': 'end'});
      b.textContent = '▸'; g.appendChild(b);
    }
    const tt = el('title'); tt.textContent = n.path || id; g.appendChild(tt);
    g.onclick = ev => { ev.stopPropagation(); select(id); };
    g.ondblclick = ev => { ev.stopPropagation(); if (hasKids(id)) enter(id); };
    ng.appendChild(g);
  }
  if (!ids.length) {
    const t = el('text', {x: 20, y: 40, fill: 'var(--muted)', 'font-size': 13});
    t.textContent = 'Nothing at this level (check the category filters).';
    ng.appendChild(t);
  }
  apply();
  document.getElementById('stat').textContent =
    ROOTS.length + ' projects / ' +
    DATA.nodes.filter(n => n.kind === 'resource').length + ' resources / ' +
    MODDEFS.length + ' shared modules';
}
function apply() { vp.setAttribute('transform', 'translate(' + view.x + ',' + view.y + ') scale(' + view.k + ')'); }

function fit() {
  const ids = visibleNodes();
  if (!ids.length) { view = {x: 60, y: 40, k: 1}; apply(); return; }
  let X = Infinity, Y = Infinity, X2 = -Infinity, Y2 = -Infinity;
  for (const id of ids) {
    const p = positions.get(id); if (!p) continue;
    X = Math.min(X, p.x); Y = Math.min(Y, p.y - 24);
    X2 = Math.max(X2, p.x + BW); Y2 = Math.max(Y2, p.y + BH);
  }
  const r = svg.getBoundingClientRect();
  const k = Math.min(1.05, (r.width - 70) / Math.max(1, X2 - X), (r.height - 70) / Math.max(1, Y2 - Y));
  view.k = Math.max(0.12, k);
  view.x = (r.width - (X2 - X) * view.k) / 2 - X * view.k;
  view.y = (r.height - (Y2 - Y) * view.k) / 2 - Y * view.k;
  apply();
}

/* ---------- navigation ---------- */
function enter(id) { scope = id; selected = null; draw(); fit(); crumbs(); tree(); detail(); }
function select(id) { selected = id; draw(); detail(); tree(); }
function reveal(id) {
  const chain = []; let c = parent.get(id);
  while (c != null) { chain.unshift(c); c = parent.get(c); }
  scope = chain.length ? chain[chain.length - 1] : null;
  selected = id;
  for (const a of chain) open.add(a);
  draw(); fit(); crumbs(); tree(); detail();
}
function crumbs() {
  const c = document.getElementById('crumbs'); c.textContent = '';
  const chain = []; let cur = scope;
  while (cur != null) { chain.unshift(cur); cur = parent.get(cur); }
  const mk = (label, fn, isCur) => {
    const a = document.createElement(isCur ? 'span' : 'a');
    a.textContent = label;
    if (isCur) a.className = 'cur'; else a.onclick = fn;
    return a;
  };
  c.appendChild(mk('Estate', () => enter(null), scope === null));
  for (let i = 0; i < chain.length; i++) {
    const s = document.createElement('span'); s.className = 'sep'; s.textContent = '/';
    c.appendChild(s);
    const id = chain[i];
    c.appendChild(mk(N.get(id).label, () => enter(id), i === chain.length - 1));
  }
}

/* ---------- tree ---------- */
function tree() {
  const t = document.getElementById('tree'); t.textContent = '';
  const section = (title) => { const h = document.createElement('h2'); h.textContent = title;
    h.style.padding = '10px 12px 2px'; t.appendChild(h); };
  section('Projects');
  for (const r of ROOTS) row(t, r.id, 0);
  if (MODDEFS.length) {
    section('Shared modules');
    for (const m of MODDEFS.slice().sort((a, b) => a.path.localeCompare(b.path))) row(t, m.id, 0);
  }
  if (SCRIPTS.length) {
    section('Scripts');
    for (const s of SCRIPTS.slice().sort((a, b) => a.path.localeCompare(b.path))) row(t, s.id, 0);
  }
}
function row(host, id, d) {
  const n = N.get(id);
  const kk = (kids.get(id) || []).filter(k => !PLUMBING.includes(N.get(k).kind));
  const r = document.createElement('div');
  r.className = 'row' + (selected === id ? ' sel' : '');
  r.style.paddingLeft = (8 + d * 13) + 'px';
  const tw = document.createElement('span'); tw.className = 'tw';
  tw.textContent = kk.length ? (open.has(id) ? '▾' : '▸') : '';
  tw.onclick = ev => { ev.stopPropagation(); open.has(id) ? open.delete(id) : open.add(id); tree(); };
  const dot = document.createElement('span'); dot.className = 'dot'; dot.style.background = catColor(n);
  const nm = document.createElement('span'); nm.className = 'nm'; nm.textContent = shortLabel(n);
  const ct = document.createElement('span'); ct.className = 'ct';
  if (kk.length) ct.textContent = kk.length;
  r.appendChild(tw); r.appendChild(dot); r.appendChild(nm); r.appendChild(ct);
  r.onclick = () => reveal(id);
  r.ondblclick = () => { if (kk.length) enter(id); };
  host.appendChild(r);
  if (open.has(id)) for (const k of kk) row(host, k, d + 1);
}

/* ---------- detail ---------- */
function detail() {
  const d = document.getElementById('detail'); d.textContent = '';
  const h2 = (txt) => { const h = document.createElement('h2'); h.textContent = txt; d.appendChild(h); };
  if (!selected) {
    h2('Details');
    const p = document.createElement('div'); p.className = 'empty';
    p.textContent = 'Select a node to inspect it. Double-click a project or module to drill in.';
    d.appendChild(p);
    if (DATA.diagnostics && DATA.diagnostics.length) {
      h2('Parse diagnostics');
      const ul = document.createElement('ul'); ul.className = 'lst';
      DATA.diagnostics.forEach(x => { const li = document.createElement('li'); li.textContent = x; ul.appendChild(li); });
      d.appendChild(ul);
    }
    return;
  }
  const n = N.get(selected);
  const h3 = document.createElement('h3'); h3.textContent = shortLabel(n);
  const ad = document.createElement('div'); ad.className = 'addr';
  ad.textContent = n.path || (selected.indexOf('|') >= 0 ? selected.split('|')[1] : selected);
  d.appendChild(h3); d.appendChild(ad);

  const kv = document.createElement('dl'); kv.className = 'kv';
  const add = (k, v) => {
    if (v === null || v === undefined || v === '') return;
    const a = document.createElement('dt'); a.textContent = k;
    const b = document.createElement('dd'); b.textContent = v;
    if (k === 'Source' || k === 'Module') b.className = 'mono';
    kv.appendChild(a); kv.appendChild(b);
  };
  add('Kind', KIND_LABEL[n.kind] || n.kind);
  add('Service', n.service);
  add('Type', n.rtype);
  add('Source', n.file);
  add('Module', n.source);
  add('Backend', n.backend ? n.backend + ' (' + (n.backend_key || '-') + ')' : null);
  if (n.kind === 'moduledef') {
    add('Inputs', n.inputs); add('Outputs', n.outputs);
    add('Resources', n.resources); add('Submodules', n.submodules || 0);
  }
  if (n.repeated) add('Repeated', 'count / for_each');
  d.appendChild(kv);

  const list = (title, edges, dir) => {
    if (!edges || !edges.length) return;
    h2(title + ' (' + edges.length + ')');
    const ul = document.createElement('ul'); ul.className = 'lst';
    for (const e of edges) {
      const other = dir === 'out' ? e.target : e.source;
      const on = N.get(other); if (!on) continue;
      const li = document.createElement('li');
      const k = document.createElement('span'); k.className = 'k'; k.textContent = e.kind;
      const s = document.createElement('span');
      s.textContent = on.path || other.split('|').pop();
      li.appendChild(k); li.appendChild(s);
      li.onclick = () => reveal(other);
      ul.appendChild(li);
    }
    d.appendChild(ul);
  };
  list('Depends on', out.get(selected), 'out');
  list('Used by', inn.get(selected), 'in');

  if (n.kind === 'moduledef') {
    const users = (out.get(selected) || []).filter(e => e.kind === 'instantiates')
      .map(e => (N.get(e.target) || {}).project).filter(Boolean);
    const uniq = [...new Set(users)];
    if (uniq.length) {
      h2('Blast radius (' + uniq.length + ' project' + (uniq.length === 1 ? '' : 's') + ')');
      const ul = document.createElement('ul'); ul.className = 'lst';
      uniq.forEach(p => {
        const li = document.createElement('li'); li.textContent = N.get(p).label;
        li.onclick = () => reveal(p); ul.appendChild(li);
      });
      d.appendChild(ul);
    }
  }
}

/* ---------- filters, search, pan/zoom ---------- */
function filters() {
  const f = document.getElementById('filters');
  const present = new Set(DATA.nodes.map(n => n.category).filter(Boolean));
  for (const c of CATS) {
    if (!present.has(c)) continue;
    const b = document.createElement('span');
    b.className = 'chip on'; b.textContent = c;
    b.style.borderLeft = '3px solid var(--' + c + ')';
    b.onclick = () => {
      hidden.has(c) ? hidden.delete(c) : hidden.add(c);
      b.classList.toggle('on', !hidden.has(c));
      draw();
    };
    f.appendChild(b);
  }
}
const results = document.getElementById('results');
const searchBox = document.getElementById('search');
searchBox.addEventListener('input', () => {
  const q = searchBox.value.trim().toLowerCase();
  results.textContent = '';
  if (q.length < 2) { results.style.display = 'none'; return; }
  const hits = DATA.nodes.filter(n =>
    (n.label || '').toLowerCase().indexOf(q) >= 0 ||
    (n.path || '').toLowerCase().indexOf(q) >= 0 ||
    (n.service || '').toLowerCase().indexOf(q) >= 0 ||
    n.id.toLowerCase().indexOf(q) >= 0).slice(0, 60);
  for (const n of hits) {
    const div = document.createElement('div'); div.className = 'hit';
    const a = document.createElement('div');
    a.textContent = shortLabel(n) + '  ';
    const badge = document.createElement('span'); badge.className = 'sub';
    badge.textContent = KIND_LABEL[n.kind] || n.kind;
    a.appendChild(badge);
    const b = document.createElement('div'); b.className = 'sub';
    b.textContent = n.path || n.id.split('|').pop();
    div.appendChild(a); div.appendChild(b);
    div.onclick = () => { results.style.display = 'none'; searchBox.value = ''; reveal(n.id); };
    results.appendChild(div);
  }
  const r = searchBox.getBoundingClientRect();
  results.style.left = r.left + 'px';
  results.style.top = (r.bottom + 4) + 'px';
  results.style.display = hits.length ? 'block' : 'none';
});
document.addEventListener('click', e => {
  if (!results.contains(e.target) && e.target !== searchBox) results.style.display = 'none';
});

let drag = null;
svg.addEventListener('pointerdown', e => {
  drag = {x: e.clientX, y: e.clientY, vx: view.x, vy: view.y};
  svg.classList.add('drag'); svg.setPointerCapture(e.pointerId);
});
svg.addEventListener('pointermove', e => {
  if (!drag) return;
  view.x = drag.vx + (e.clientX - drag.x);
  view.y = drag.vy + (e.clientY - drag.y);
  apply();
});
svg.addEventListener('pointerup', () => { drag = null; svg.classList.remove('drag'); });
svg.addEventListener('wheel', e => {
  e.preventDefault();
  const r = svg.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
  const k = Math.min(2.5, Math.max(0.1, view.k * (e.deltaY < 0 ? 1.12 : 1 / 1.12)));
  view.x = mx - (mx - view.x) * (k / view.k);
  view.y = my - (my - view.y) * (k / view.k);
  view.k = k; apply();
}, {passive: false});
svg.addEventListener('click', () => { if (selected) { selected = null; draw(); detail(); tree(); } });
document.addEventListener('keydown', e => {
  const typing = /input|textarea/i.test(e.target.tagName);
  if (e.key === 'Escape' && scope !== null) enter(parent.get(scope) === undefined ? null : parent.get(scope));
  if (e.key === 'f' && !typing) fit();
  if (e.key === '/' && !typing) { e.preventDefault(); searchBox.focus(); }
});

filters(); crumbs(); tree(); draw(); fit(); detail();
</script>
"""


def render(graph: dict, title: str = "tfgraph") -> str:
    payload = json.dumps(graph, separators=(",", ":"))
    payload = payload.replace("</", "<\\/")  # keep the JSON out of the HTML parser's way
    return TEMPLATE.replace("__DATA__", payload).replace("__TITLE__", title)
