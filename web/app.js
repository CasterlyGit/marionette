// ✦ Marionette — control room front-end (vanilla, no build)
"use strict";

const $ = (s, r = document) => r.querySelector(s);
const el = (t, c, txt) => { const e = document.createElement(t); if (c) e.className = c; if (txt != null) e.textContent = txt; return e; };
const SVGNS = "http://www.w3.org/2000/svg";
const svgEl = (t, attrs = {}) => { const e = document.createElementNS(SVGNS, t); for (const k in attrs) e.setAttribute(k, attrs[k]); return e; };

let REG = { segments: [], systems: [] };
let SEL = null;          // selected system name
let TAB = "settings";
const STATUS = {};       // name -> status

// ----------------------------------------------------------------- status ---
function stateClass(s) {
  if (!s) return "unknown";
  if (s.state === "up" || s.state === "active") return "up";
  if (s.state === "loaded" || s.state === "load") return "load";
  if (s.state === "idle") return "idle";
  if (s.state === "down") return "down";
  return "unknown";
}
function stateLabel(s) {
  if (!s) return "—";
  const m = { up: "running", active: "active", loaded: "loaded", idle: "idle", down: "stopped", unknown: "unknown" };
  let t = m[s.state] || s.state;
  if (s.pid) t += ` · pid ${s.pid}`;
  else if (s.age_s != null) t += ` · ${fmtAge(s.age_s)}`;
  return t;
}
const fmtAge = (s) => s < 90 ? `${s}s ago` : s < 5400 ? `${Math.round(s/60)}m ago` : `${Math.round(s/3600)}h ago`;

// ----------------------------------------------------------------- load -----
async function load() {
  REG = await (await fetch("/api/registry")).json();
  REG.systems.forEach(s => STATUS[s.name] = s.status);
  if (!SEL && REG.systems[0]) SEL = REG.systems[0].name;
  renderAll();
  pollStatus();
}
function sysByName(n) { return REG.systems.find(s => s.name === n); }

function renderAll() { renderPulse(); renderRail(); renderStrings(); renderDetail(); }

// ----------------------------------------------------------------- pulse ----
function renderPulse() {
  const p = $("#pulse"); p.innerHTML = "";
  const daemons = REG.systems.filter(s => s.launchd && s.launchd.label);
  const up = daemons.filter(s => stateClass(STATUS[s.name]) === "up").length;
  const settings = REG.systems.reduce((n, s) => n + (s.settings ? s.settings.length : 0), 0);
  const mk = (cls, label, n) => {
    const c = el("div", "chip");
    if (cls) { const d = el("span", "dot " + cls); c.appendChild(d); }
    c.appendChild(el("b", null, String(n))); c.appendChild(document.createTextNode(" " + label));
    return c;
  };
  p.appendChild(mk(null, "systems", REG.systems.length));
  p.appendChild(mk("up", `daemons up`, `${up}/${daemons.length}`));
  p.appendChild(mk(null, "knobs", settings));
}

// ------------------------------------------------------------------ rail ----
function renderRail() {
  const r = $("#rail"); r.innerHTML = "";
  const segs = REG.segments && REG.segments.length ? REG.segments
    : [{ title: "All Systems", system_names: REG.systems.map(s => s.name) }];
  for (const seg of segs) {
    r.appendChild(el("div", "seg-title", seg.title));
    for (const name of seg.system_names) {
      const s = sysByName(name); if (!s) continue;
      const item = el("div", "sys-item" + (name === SEL ? " active" : ""));
      item.appendChild(el("span", "dot " + stateClass(STATUS[name])));
      item.appendChild(el("span", "name", s.display || s.name));
      item.appendChild(el("span", "k", s.kind));
      item.onclick = () => { SEL = name; TAB = "settings"; renderAll(); };
      r.appendChild(item);
    }
  }
}

// --------------------------------------------------------------- strings ----
function renderStrings() {
  const svg = $("#strings");
  const W = svg.clientWidth || svg.parentElement.clientWidth || 900, H = 188;
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.innerHTML = "";
  const sys = REG.systems;
  const n = sys.length;
  const handX = W / 2, handY = 26;
  const pad = 60, span = W - pad * 2;
  const nodeY = H - 42;
  // hand / control node
  const hand = svgEl("g", { class: "node" });
  const hc = svgEl("circle", { cx: handX, cy: handY, r: 9, class: "hand" });
  hand.appendChild(hc);
  svg.appendChild(hand);
  sys.forEach((s, i) => {
    const x = n === 1 ? W / 2 : pad + (span * i) / (n - 1);
    const cls = stateClass(STATUS[s.name]);
    const lit = cls === "up" || cls === "load";
    // string (bezier from hand to node)
    const midY = (handY + nodeY) / 2;
    const path = svgEl("path", {
      d: `M ${handX} ${handY} C ${handX} ${midY}, ${x} ${midY}, ${x} ${nodeY}`,
      class: "string" + (lit ? " lit" : "") + (s.name === SEL ? " lit" : ""),
    });
    svg.appendChild(path);
    // node
    const g = svgEl("g", { class: "node" + (s.name === SEL ? " sel" : "") });
    const c = svgEl("circle", { cx: x, cy: nodeY, r: 6 });
    if (lit) { c.setAttribute("fill", "var(--bg-2)"); c.setAttribute("stroke", "var(--up)"); }
    const t = svgEl("text", { x, y: nodeY + 20 });
    t.textContent = (s.display || s.name).slice(0, 14);
    g.appendChild(c); g.appendChild(t);
    g.onclick = () => { SEL = s.name; TAB = "settings"; renderAll(); };
    svg.appendChild(g);
  });
}

// --------------------------------------------------------------- detail -----
function renderDetail() {
  const d = $("#detail"); d.innerHTML = "";
  const s = sysByName(SEL);
  if (!s) { d.appendChild(el("div", "empty", "select a system")); return; }

  const head = el("div", "det-head");
  head.appendChild(el("h2", null, s.display || s.name));
  head.appendChild(el("span", "badge", s.kind));
  const pill = el("div", "status-pill");
  pill.appendChild(el("span", "dot " + stateClass(STATUS[s.name])));
  pill.appendChild(document.createTextNode(stateLabel(STATUS[s.name])));
  head.appendChild(pill);
  d.appendChild(head);

  d.appendChild(el("div", "purpose", s.purpose || ""));
  if (s.self_evolution && s.self_evolution !== "none") {
    const e = el("div", "evo");
    e.appendChild(el("b", null, "self-evolves: "));
    e.appendChild(document.createTextNode(s.self_evolution));
    d.appendChild(e);
  }

  // tabs
  const tabs = el("div", "tabs");
  const counts = { settings: (s.settings || []).length, actions: (s.actions || []).length,
                   logs: (s.logs || []).length, paths: 1 };
  for (const t of ["settings", "actions", "logs", "paths"]) {
    const tab = el("div", "tab" + (t === TAB ? " active" : ""), `${t}${counts[t] ? " · " + counts[t] : ""}`);
    tab.onclick = () => { TAB = t; renderDetail(); };
    tabs.appendChild(tab);
  }
  d.appendChild(tabs);

  if (TAB === "settings") d.appendChild(renderSettings(s));
  else if (TAB === "actions") d.appendChild(renderActions(s));
  else if (TAB === "logs") d.appendChild(renderLogs(s));
  else d.appendChild(renderPaths(s));
}

// --------------------------------------------------------------- settings ---
function renderSettings(s) {
  const wrap = el("div");
  if (!s.settings || !s.settings.length) { wrap.appendChild(el("div", "empty", "no tunable settings")); return wrap; }
  const grid = el("div", "grid");
  for (const st of s.settings) grid.appendChild(settingCard(s, st));
  wrap.appendChild(grid);
  return wrap;
}

function settingCard(s, st) {
  const card = el("div", "card" + (st.danger === "high" ? " danger-high" : ""));
  const row = el("div", "row");
  row.appendChild(el("span", "key", st.key));
  row.appendChild(el("span", "dtag " + (st.danger || "low"), st.danger || "low"));
  card.appendChild(row);
  card.appendChild(el("div", "desc", st.description || ""));
  const ctl = el("div", "ctl");
  const editable = st.editable !== false;
  const commit = (v) => editable
    ? saveSetting(s, st, v, card)
    : toast("read-only (lives in " + (st.file || "non-json file") + ")", "err");

  if (st.type === "bool") {
    const on = st.current === true || st.current === "true";
    const tg = el("div", "toggle" + (on ? " on" : ""));
    tg.appendChild(el("div", "knob"));
    tg.onclick = () => { if (!editable) return commit(); const nv = !tg.classList.contains("on"); commit(nv); };
    ctl.appendChild(tg);
  } else if ((st.type === "int" || st.type === "float") && st.min != null && st.max != null) {
    const w = el("div", "slider-wrap");
    const inp = document.createElement("input");
    inp.type = "range"; inp.min = st.min; inp.max = st.max;
    inp.step = st.type === "float" ? "0.01" : "1"; inp.value = st.current;
    inp.disabled = !editable;
    const val = el("span", "val", String(st.current));
    inp.oninput = () => val.textContent = inp.value;
    inp.onchange = () => commit(st.type === "float" ? parseFloat(inp.value) : parseInt(inp.value));
    w.appendChild(inp); w.appendChild(val);
    ctl.appendChild(w);
  } else if (st.type === "enum" && st.options && st.options.length) {
    const g = el("div", "seg-btns");
    for (const opt of st.options) {
      const b = el("div", "seg-btn" + (String(st.current) === String(opt) ? " on" : ""), opt);
      b.onclick = () => commit(opt);
      g.appendChild(b);
    }
    ctl.appendChild(g);
  } else if (st.type === "list") {
    const chips = el("div", "chips");
    const arr = Array.isArray(st.current) ? st.current : String(st.current || "").split(",").filter(Boolean);
    arr.forEach(v => chips.appendChild(el("span", "chip-tag", v)));
    ctl.appendChild(chips);
    if (editable) {
      const inp = document.createElement("input"); inp.type = "text"; inp.placeholder = "comma,separated";
      inp.value = arr.join(","); inp.style.marginTop = "8px";
      inp.onchange = () => commit(inp.value.split(",").map(x => x.trim()).filter(Boolean));
      ctl.appendChild(inp);
    }
  } else { // string / int without range
    const inp = document.createElement("input");
    inp.type = st.type === "int" || st.type === "float" ? "number" : "text";
    inp.value = st.current; inp.disabled = !editable;
    inp.onchange = () => commit(inp.value);
    ctl.appendChild(inp);
  }
  card.appendChild(ctl);
  if (!editable) card.appendChild(el("div", "ro-note", "read-only · " + (st.file || "")));
  return card;
}

function saveSetting(s, st, value, card) {
  const doSave = async () => {
    const r = await (await fetch("/api/setting", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ system: s.name, key: st.key, value }),
    })).json();
    if (r.ok) { st.current = r.value; toast(`${st.key} → ${fmtVal(r.value)}`, "ok");
      card.classList.add("saved"); setTimeout(() => card.classList.remove("saved"), 600); renderDetail(); }
    else { toast(r.error || "save failed", "err"); renderDetail(); }
  };
  if (st.danger === "high") {
    confirmModal("Change a high-risk setting?",
      `Set <b>${st.key}</b> on <b>${s.display}</b> to <b>${fmtVal(value)}</b>. This can change automation behavior.`,
      `${st.file} · ${st.key} = ${fmtVal(value)}`, doSave, true);
  } else doSave();
}
const fmtVal = (v) => Array.isArray(v) ? v.join(", ") : String(v);

// --------------------------------------------------------------- actions ----
function renderActions(s) {
  const wrap = el("div");
  if (!s.actions || !s.actions.length) { wrap.appendChild(el("div", "empty", "no actions")); return wrap; }
  const grid = el("div", "actions");
  for (const a of s.actions) {
    const b = el("button", "act" + (a.danger === "high" ? " high" : ""));
    const al = el("div", "al");
    al.appendChild(el("span", "dot " + (a.danger === "high" ? "down" : a.danger === "medium" ? "idle" : "up")));
    al.appendChild(document.createTextNode(a.label));
    b.appendChild(al);
    if (a.description) b.appendChild(el("div", "ad", a.description));
    b.appendChild(el("div", "cmd", a.command));
    b.onclick = () => runAction(s, a);
    grid.appendChild(b);
  }
  wrap.appendChild(grid);
  return wrap;
}

function runAction(s, a) {
  const exec = async () => {
    toast(`running ${a.label}…`, "ok");
    const r = await (await fetch("/api/action", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ system: s.name, action: a.id }),
    })).json();
    if (r.ok) { toast(`${a.label} ✓`, "ok"); setTimeout(pollStatus, 600); }
    else toast(`${a.label}: ${(r.stderr || r.error || "failed").slice(0, 80)}`, "err");
  };
  if (a.danger === "high" || a.danger === "medium") {
    confirmModal(`Run "${a.label}"?`,
      `On <b>${s.display}</b>. ${a.description || ""}`, a.command, exec, a.danger === "high");
  } else exec();
}

// ----------------------------------------------------------------- logs -----
function renderLogs(s) {
  const wrap = el("div");
  wrap.appendChild(el("div", "section-label", "live tail"));
  const box = el("div"); wrap.appendChild(box);
  box.appendChild(el("div", "empty", "loading…"));
  fetch(`/api/logs?system=${encodeURIComponent(s.name)}&lines=160`).then(r => r.json()).then(r => {
    box.innerHTML = "";
    const files = r.logs ? Object.keys(r.logs) : [];
    if (!files.length) { box.appendChild(el("div", "empty", "no log files found")); return; }
    for (const f of files) {
      box.appendChild(el("div", "logfile", f));
      box.appendChild(el("div", "logbox", (r.logs[f] || []).join("\n") || "(empty)"));
    }
  });
  return wrap;
}

// ----------------------------------------------------------------- paths ----
function renderPaths(s) {
  const wrap = el("div");
  const dl = el("dl", "kv");
  const add = (k, v) => { if (!v) return; dl.appendChild(el("dt", null, k)); dl.appendChild(el("dd", null, Array.isArray(v) ? v.join("\n") : v)); };
  add("root", s.root);
  add("config", s.config_file);
  if (s.launchd) { add("launchd", s.launchd.label); add("plist", s.launchd.plist_path); add("schedule", s.launchd.schedule); }
  add("logs", s.logs);
  add("state", (s.state_files || []));
  add("status via", s.status_signal);
  if (s.notes) add("notes", s.notes);
  wrap.appendChild(dl);
  return wrap;
}

// --------------------------------------------------------------- modal ------
function confirmModal(title, html, cmd, onOk, danger) {
  const bg = el("div", "modal-bg");
  const m = el("div", "modal");
  m.appendChild(el("h3", null, title));
  const p = el("p"); p.innerHTML = html; m.appendChild(p);
  if (cmd) { const c = el("div", "cmd", cmd); m.appendChild(c); }
  const btns = el("div", "btns");
  const cancel = el("button", "btn", "cancel");
  const go = el("button", "btn go" + (danger ? " danger" : ""), danger ? "confirm" : "run");
  cancel.onclick = () => bg.remove();
  go.onclick = () => { bg.remove(); onOk(); };
  btns.appendChild(cancel); btns.appendChild(go); m.appendChild(btns);
  bg.appendChild(m); bg.onclick = (e) => { if (e.target === bg) bg.remove(); };
  document.body.appendChild(bg);
}

// --------------------------------------------------------------- toast ------
function toast(msg, kind = "ok") {
  const t = el("div", "toast " + kind, msg);
  $("#toast").appendChild(t);
  setTimeout(() => t.remove(), 3200);
}

// --------------------------------------------------------------- poll -------
async function pollStatus() {
  try {
    const st = await (await fetch("/api/status")).json();
    Object.assign(STATUS, st);
    renderPulse();
    // update rail dots + strings without full rerender
    renderRail(); renderStrings();
    const pill = $(".status-pill");
    if (pill && SEL) { pill.innerHTML = ""; pill.appendChild(el("span", "dot " + stateClass(STATUS[SEL])));
      pill.appendChild(document.createTextNode(stateLabel(STATUS[SEL]))); }
  } catch (e) { /* ignore */ }
}
setInterval(pollStatus, 5000);
window.addEventListener("resize", renderStrings);

load();
