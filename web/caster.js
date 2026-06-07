/* ✦ CASTER — living organism hero
   Drives: organ map, synapse lines, event ticker, intent input, bg canvas.
   All slow work on background intervals; paint never blocked. */

'use strict';

// ─────────────────────── config ──────────────────────────────────────────────
const ORGAN_POLL_MS   = 8000;   // re-check health
const BUS_POLL_MS     = 2500;   // refresh ticker
const BUS_N           = 60;     // events to fetch
const TICKER_ROWS     = 4;      // visible rows

// organ role → icon (emoji, renders everywhere)
const ROLE_ICON = {
  brain:        '🧠',
  brainstem:    '⚡',
  heart:        '♾',
  liver:        '🔬',
  ears:         '👂',
  eyes:         '👁',
  immune:       '🛡',
  'face-deep':  '🖥',
  'face-ambient':'✦',
  skin:         '🎨',
};

// adjacency for synapse lines: [source_role, target_role]
const SYNAPSE_EDGES = [
  ['ears',    'brain'],
  ['eyes',    'brain'],
  ['brain',   'brainstem'],
  ['brain',   'heart'],
  ['brain',   'liver'],
  ['brain',   'face-deep'],
  ['immune',  'brain'],
  ['skin',    'face-ambient'],
  ['face-ambient', 'face-deep'],
];

// ─────────────────────── state ───────────────────────────────────────────────
let organs = [];                // [{name, role, state, ...}]
let nodePositions = {};         // role → {cx, cy}  (px in #organism)
let lastSeq = -1;               // for dedup

// ─────────────────────── background canvas ───────────────────────────────────
(function initBgCanvas() {
  const canvas = document.getElementById('bg-canvas');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  let w, h;
  const dots = [];

  function resize() {
    w = canvas.width  = window.innerWidth;
    h = canvas.height = window.innerHeight;
  }
  resize();
  window.addEventListener('resize', resize, { passive: true });

  // sparse floating particles
  for (let i = 0; i < 55; i++) {
    dots.push({
      x: Math.random() * 1,
      y: Math.random() * 1,
      r: 0.5 + Math.random() * 1.2,
      sp: 0.00006 + Math.random() * 0.00012,
      ph: Math.random() * Math.PI * 2,
    });
  }

  let t = 0;
  function frame() {
    t++;
    ctx.clearRect(0, 0, w, h);

    // radial gradient glows
    const g1 = ctx.createRadialGradient(w * .78, -h * .1, 0, w * .78, -h * .1, w * .55);
    g1.addColorStop(0,   'rgba(0,229,255,0.07)');
    g1.addColorStop(1,   'transparent');
    ctx.fillStyle = g1; ctx.fillRect(0, 0, w, h);

    const g2 = ctx.createRadialGradient(w * .08, h * 1.1, 0, w * .08, h * 1.1, w * .5);
    g2.addColorStop(0,   'rgba(124,108,255,0.06)');
    g2.addColorStop(1,   'transparent');
    ctx.fillStyle = g2; ctx.fillRect(0, 0, w, h);

    // dot-grid (faint)
    ctx.fillStyle = 'rgba(0,229,255,0.045)';
    const gs = 28;
    for (let xi = 0; xi < w; xi += gs) {
      for (let yi = 0; yi < h; yi += gs) {
        ctx.beginPath();
        ctx.arc(xi, yi, 0.8, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    // floating particles
    for (const d of dots) {
      d.ph += d.sp;
      const px = (d.x + Math.sin(d.ph) * .02) * w;
      const py = (d.y + Math.cos(d.ph * .7) * .015) * h;
      const alpha = 0.15 + 0.12 * Math.sin(d.ph * 2.3);
      ctx.beginPath();
      ctx.arc(px, py, d.r, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(0,229,255,${alpha.toFixed(3)})`;
      ctx.fill();
    }

    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
})();

// ─────────────────────── organ map ───────────────────────────────────────────
function computeLayout(organs, containerW, containerH) {
  // arrange by role groups in a rough ellipse
  const positions = {};
  const cx = containerW / 2;
  const cy = containerH / 2;
  const rx = Math.min(containerW * .38, 340);
  const ry = Math.min(containerH * .38, 200);

  // collect unique roles in order
  const roleOrder = [
    'brain', 'brainstem', 'heart', 'liver',
    'ears', 'eyes', 'immune',
    'face-deep', 'face-ambient', 'skin',
  ];

  // build role → [organ names] map
  const roleGroups = {};
  for (const o of organs) {
    (roleGroups[o.role] = roleGroups[o.role] || []).push(o.name);
  }

  const roles = roleOrder.filter(r => roleGroups[r]);
  const n = roles.length;

  // brain goes center, rest around the ellipse
  roles.forEach((role, i) => {
    let x, y;
    if (role === 'brain') {
      x = cx; y = cy;
    } else {
      const angleOffset = -Math.PI / 2; // start top
      const angle = angleOffset + ((i) / (n - 1)) * Math.PI * 1.9;
      x = cx + rx * Math.cos(angle);
      y = cy + ry * Math.sin(angle);
    }
    // assign to first organ of each role (could have multiple)
    for (const name of roleGroups[role]) {
      positions[name] = { cx: x, cy: y, role };
    }
    // if multiple organs share same role, spread them slightly
    if (roleGroups[role].length > 1) {
      roleGroups[role].forEach((name, j) => {
        const spread = (j - (roleGroups[role].length - 1) / 2) * 72;
        positions[name] = { cx: x + spread, cy: y, role };
      });
    }
  });

  return positions;
}

function renderSynapses(positions) {
  const svg = document.getElementById('synapses');
  svg.innerHTML = '';

  // role → first organ with that role
  const roleToOrgan = {};
  for (const o of organs) {
    if (!roleToOrgan[o.role]) roleToOrgan[o.role] = o;
  }

  const container = document.getElementById('organism');
  const W = container.offsetWidth;
  const H = container.offsetHeight;

  for (const [srcRole, dstRole] of SYNAPSE_EDGES) {
    const src = roleToOrgan[srcRole];
    const dst = roleToOrgan[dstRole];
    if (!src || !dst) continue;
    const sp = positions[src.name];
    const dp = positions[dst.name];
    if (!sp || !dp) continue;

    // cubic bezier with slight curve
    const mx = (sp.cx + dp.cx) / 2;
    const my = (sp.cy + dp.cy) / 2 - 30;
    const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    path.setAttribute('d', `M${sp.cx},${sp.cy} Q${mx},${my} ${dp.cx},${dp.cy}`);

    const bothAlive = src.state === 'alive' && dst.state === 'alive';
    path.setAttribute('class', bothAlive ? 'synapse active' : 'synapse');
    svg.appendChild(path);
  }
}

function renderOrgans(pos) {
  const container = document.getElementById('organs');
  container.innerHTML = '';

  for (const o of organs) {
    const p = pos[o.name];
    if (!p) continue;

    const node = document.createElement('div');
    node.className = `organ-node ${o.state}`;
    node.style.left = p.cx + 'px';
    node.style.top  = p.cy + 'px';
    node.title = `${o.name} [${o.role}] — ${o.state}`;

    const icon = ROLE_ICON[o.role] || '◆';
    node.innerHTML = `
      <div class="organ-ring">
        <span class="organ-icon">${icon}</span>
        <span class="health-dot"></span>
      </div>
      <div class="organ-label">${o.name}</div>
      <div class="organ-role">${o.role}</div>
    `;
    container.appendChild(node);
  }
}

function redrawMap() {
  const container = document.getElementById('organism');
  if (!container || organs.length === 0) return;
  const W = container.offsetWidth;
  const H = container.offsetHeight;
  nodePositions = computeLayout(organs, W, H);
  renderOrgans(nodePositions);
  renderSynapses(nodePositions);
}

async function fetchOrgans() {
  try {
    const r = await fetch('/api/caster/organs');
    if (!r.ok) return;
    const data = await r.json();
    organs = data;
    redrawMap();
    updateStatusBar();
  } catch (_) {}
}

function updateStatusBar() {
  const total = organs.length;
  const alive = organs.filter(o => o.state === 'alive').length;
  document.getElementById('sb-organs').textContent = `${total} organs`;
  const el = document.getElementById('sb-alive');
  el.textContent = `${alive} alive`;
  el.className = 'sb-chip ' + (alive === total ? 'alive' : alive > 0 ? 'partial' : 'dead');
}

// ─────────────────────── event ticker ────────────────────────────────────────
function fmtTs(ts) {
  const d = new Date(ts * 1000);
  const hh = String(d.getHours()).padStart(2, '0');
  const mm = String(d.getMinutes()).padStart(2, '0');
  const ss = String(d.getSeconds()).padStart(2, '0');
  return `${hh}:${mm}:${ss}`;
}

function truncate(s, n) {
  if (!s) return '';
  s = String(s).replace(/\n/g, ' ').trim();
  return s.length > n ? s.slice(0, n) + '…' : s;
}

async function fetchBus() {
  try {
    const r = await fetch(`/api/caster/bus?n=${BUS_N}`);
    if (!r.ok) return;
    const events = await r.json();
    if (!events.length) return;

    const newest = events[events.length - 1];
    if (newest.seq === lastSeq) return;
    lastSeq = newest.seq;

    // show last TICKER_ROWS events
    const recent = events.slice(-TICKER_ROWS).reverse();
    const ticker = document.getElementById('ticker');
    ticker.innerHTML = '';
    for (const ev of recent) {
      const row = document.createElement('div');
      row.className = 'tick-row';
      row.innerHTML = `
        <span class="tick-ts">${fmtTs(ev.ts)}</span>
        <span class="tick-organ">${ev.organ || '—'}</span>
        <span class="tick-event">${ev.event || ''}${ev.detail ? ' · ' + truncate(ev.detail, 48) : ''}</span>
      `;
      ticker.appendChild(row);
    }
  } catch (_) {}
}

// ─────────────────────── intent input ────────────────────────────────────────
async function sendIntent(text) {
  const status = document.getElementById('intent-status');
  status.textContent = 'dispatching…';
  status.className = '';

  try {
    const r = await fetch('/api/caster/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ intent: text }),
    });
    if (r.status === 503) {
      // caster CLI not reachable — degrade gracefully
      showCLIFallback(text, status);
      return;
    }
    const data = await r.json();
    if (data.ok) {
      status.textContent = '✓ dispatched to caster';
      status.className = 'ok';
    } else if (data.error === 'caster CLI not found') {
      showCLIFallback(text, status);
    } else {
      status.textContent = `error: ${data.error || data.stderr || 'unknown'}`;
      status.className = 'err';
    }
  } catch (_) {
    showCLIFallback(text, status);
  }
}

function showCLIFallback(text, status) {
  const cmd = `caster "${text.replace(/"/g, '\\"')}"`;
  status.innerHTML = `caster unreachable — run: <code style="color:var(--amber)">${cmd}</code>`;
  status.className = 'cli';
  // copy to clipboard
  navigator.clipboard?.writeText(cmd).catch(() => {});
}

function initIntentBar() {
  const input = document.getElementById('intent-input');
  const btn   = document.getElementById('intent-btn');

  function submit() {
    const text = input.value.trim();
    if (!text) return;
    sendIntent(text);
    input.value = '';
  }

  btn.addEventListener('click', submit);
  input.addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); submit(); }
  });
}

// ─────────────────────── routing ─────────────────────────────────────────────
function initRouting() {
  // /control shows the legacy control room
  if (window.location.pathname === '/control') {
    document.getElementById('hero').style.display = 'none';
    const cr = document.getElementById('control-room');
    cr.style.display = 'block';
    // app.js will initialise the control room when #app is present
    return;
  }
  // default: hero view
  document.getElementById('control-room').style.display = 'none';
}

// ─────────────────────── resize ──────────────────────────────────────────────
let resizeTimer;
window.addEventListener('resize', () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(redrawMap, 120);
}, { passive: true });

// ─────────────────────── boot ────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  initRouting();
  initIntentBar();

  // initial fetch
  fetchOrgans();
  fetchBus();

  // polling
  setInterval(fetchOrgans, ORGAN_POLL_MS);
  setInterval(fetchBus,    BUS_POLL_MS);
});
