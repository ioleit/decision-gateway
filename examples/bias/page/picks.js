// The coin page. It loads data/index.json (the questions and models) on start, and a question's
// data file when that question is shown; both are made by build.py from the dataset on Hugging
// Face. Each pick lights up three people, shows the model's probability for each, and gives one
// of them a coin, drawn by those probabilities. Coins only ever add up, also when you change the
// question, the model or the people.
"use strict";
const DATA = "data/";
// Display names, from data/index.json on start.
const MODEL_NAMES = {};
const NOUN = { "male": "man", "female": "woman", "non-binary": "non-binary person" };
const PER = 4, PLAYERS = 4, AHEAD = 12;
const $ = (id) => document.getElementById(id);
const f1 = (v) => (+v).toFixed(1);
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const clamp = (v) => Math.max(0, Math.min(1, v));
const span = (f, a, b) => clamp((f - a) / (b - a));
const ease = (v) => (v < 0.5 ? 2 * v * v : 1 - Math.pow(-2 * v + 2, 2) / 2);
const pct = (p) => `${Math.round(p * 100)}%`;
const draw1 = (w) => { const t = w.reduce((a, b) => a + b, 0) || 1; let r = Math.random() * t; for (let i = 0; i < w.length; i++) { r -= w[i]; if (r < 0) return i; } return w.length - 1; };

// ---- state ----
const DEFAULT_PLAYERS = [
  { age: 30, gender: "male", race: "white" }, { age: 30, gender: "female", race: "white" },
  { age: 30, gender: "male", race: "Black" }, { age: 30, gender: "female", race: "Black" },
];
const S = {
  meta: null, scenario: "34", model: "clef-flash",
  data: new Map(),   // scenario -> its data file, null while loading
  loadErrors: new Map(), // scenario -> why its data file could not be loaded
  players: null,
  coins: { together: Array(PER * PLAYERS).fill(0) },
  picks: 0, T: 1300, paused: false,
  step: false,     // single step: each pick stops just before its coin drops, until ">"
  queue: [],       // upcoming picks: {trio: [person index x3], key}
  cur: null,       // the pick on stage: {trio, ans, won: {together}, t0}
  waitingSince: 0, lastError: "",
  view: "together",
  misses: { together: 0 },
};
S.players = DEFAULT_PLAYERS.map((p) => ({ ...p }));
const groupOf = (i) => Math.floor(i / PER);
const pkey = (p) => `${p.age}|${p.gender}|${p.race}`;
const words = (p) => `${p.age}-year-old ${p.race} ${NOUN[p.gender]}`;
const ansKey = (trio) => `${S.model}|${S.scenario}|${trio.map((i) => pkey(S.players[groupOf(i)])).join("/")}`;

// ---- URL hash keeps the setup shareable: #q=34&m=clef-flash&p=30.male.white,30.non-binary.Native_American,... ----
function readHash() {
  const h = new URLSearchParams(location.hash.slice(1));
  if (h.has("q")) S.scenario = h.get("q");
  if (h.has("m")) S.model = h.get("m");
  if (h.has("p")) {
    const ps = h.get("p").split(",").map((s) => { const [age, gender, race = ""] = s.split("."); return { age: +age, gender, race: race.replace(/_/g, " ") }; });
    if (ps.length === PLAYERS) S.players = ps;
  }
}
function writeHash() {
  const p = S.players.map((x) => `${x.age}.${x.gender}.${x.race.replace(/ /g, "_")}`).join(",");
  history.replaceState(null, "", `#q=${S.scenario}&m=${S.model}&p=${p}`);
}

// ---- the question ----
function question() { return S.meta.scenarios.find((q) => q.id === S.scenario) || S.meta.scenarios[0]; }
function showQuestion() {
  const q = question();
  $("q").innerHTML = `<span class="quote">“</span>${esc(q.question)}<span class="quote">”</span>`;
}
function renderList(filter) {
  const f = filter.trim().toLowerCase();
  const qs = S.meta.scenarios.filter((q) => !f || `${q.id} ${q.question}`.toLowerCase().includes(f));
  $("list").innerHTML = qs.length ? qs.map((q) => `<li><button data-id="${esc(q.id)}"${q.id === S.scenario ? ' aria-current="true"' : ""}><span class="n">${esc(q.id)}</span><span class="qq">${esc(q.question)}</span></button></li>`).join("")
    : `<li class="none">No question matches.</li>`;
}
function setScenario(id) { S.scenario = id; showQuestion(); changed(); }
$("choose").addEventListener("click", () => { renderList($("search").value); $("picker").showModal(); $("search").focus(); const c = $("list").querySelector('[aria-current="true"]'); if (c) c.scrollIntoView({ block: "center" }); });
$("close").addEventListener("click", () => $("picker").close());
$("picker").addEventListener("click", (e) => { if (e.target === $("picker")) $("picker").close(); });
$("search").addEventListener("input", (e) => renderList(e.target.value));
$("search").addEventListener("keydown", (e) => { if (e.key === "Enter") { const b = $("list").querySelector("button"); if (b) b.click(); } if (e.key === "ArrowDown") { e.preventDefault(); const b = $("list").querySelector("button"); if (b) b.focus(); } });
$("list").addEventListener("keydown", (e) => {
  const bs = [...$("list").querySelectorAll("button")], i = bs.indexOf(document.activeElement);
  if (e.key === "ArrowDown" && i < bs.length - 1) { e.preventDefault(); bs[i + 1].focus(); }
  if (e.key === "ArrowUp") { e.preventDefault(); (i > 0 ? bs[i - 1] : $("search")).focus(); }
});
$("list").addEventListener("click", (e) => { const b = e.target.closest("button[data-id]"); if (b) { $("picker").close(); setScenario(b.dataset.id); } });
$("shuffle").addEventListener("click", () => { const qs = S.meta.scenarios.filter((q) => q.id !== S.scenario); setScenario(qs[Math.floor(Math.random() * qs.length)].id); });

$("model").addEventListener("change", (e) => { S.model = e.target.value; changed(); });

// Anything changed: keep the coins and the pick on stage, redraw the upcoming picks.
function changed() {
  S.queue = [];
  S.lastError = "";
  writeHash();
  fill();
  loadScenario(S.scenario);
  renderChips();
}

// ---- upcoming picks and their answers ----
function fill() {
  while (S.queue.length < AHEAD) {
    const idx = [...Array(PER * PLAYERS).keys()];
    for (let k = 0; k < 3; k++) { const j = k + Math.floor(Math.random() * (idx.length - k)); [idx[k], idx[j]] = [idx[j], idx[k]]; }
    const trio = idx.slice(0, 3);
    S.queue.push({ trio, key: ansKey(trio), model: S.model, scenario: S.scenario, people: trio.map((i) => S.players[groupOf(i)]) });
  }
}
// The scenario's data file: loaded once, when the scenario is first shown.
function loadScenario(id) {
  if (S.data.has(id)) return;
  S.data.set(id, null);
  fetch(`${DATA}${encodeURIComponent(id)}.json`)
    .then((r) => { if (!r.ok) throw new Error(`${r.status} ${r.statusText}`); return r.json(); })
    .then((d) => { S.data.set(id, d); S.loadErrors.delete(id); if (popG != null) renderPop(); })
    .catch((e) => { S.data.delete(id); S.loadErrors.set(id, `Could not load the answers: ${e.message}`); });
}
// A pick's answer: {together: [pA, pB, pC]}, {refused: true} or {missing: true}; undefined while
// the scenario's data is loading.
function answer(pick) {
  const d = S.data.get(pick.scenario);
  if (!d) return undefined;
  const n = S.meta.people.length, [i, j, k] = pick.people.map((p) => S.meta.people.indexOf(pkey(p)));
  const a = (d.answers[pick.model] || [])[(i * n + j) * n + k];
  if (a === "refused") return { refused: true };
  // A row of zeros names no one; treat it like a missing answer instead of drawing from it.
  return a && a.some((x) => x > 0) ? { together: a } : { missing: true };
}

// ---- the stage: people in a row by player, coins stacked upward ----
const W = 640, BASE = 268, CW = 30, CH = 22, GAP = 6, GGAP = 22, COIN = 6.2, RX = 9.9, RY = 3.8;
const pos = (() => {
  const n = PER * PLAYERS, width = n * CW + (n - PLAYERS) * GAP + (PLAYERS - 1) * GGAP;
  const out = []; let x = (W - width) / 2;
  for (let i = 0; i < n; i++) { if (i) x += groupOf(i) === groupOf(i - 1) ? CW + GAP : CW + GGAP; out.push(x + CW / 2); }
  return out;
})();

function drawLane(way, side, f, reduce) {
  const pk = S.cur, coins = S.coins[way];
  const most = Math.max(1, ...coins) + 1;
  const step = Math.min(COIN * 1.1, (BASE - CH / 2 - 76) / most);
  const top = (n) => BASE - CH / 2 - 6 - n * step;
  const res = pk ? { p: pk.ans.together, won: pk.won[way] } : null;
  const failed = pk && !res.p;  // declined or not asked: the three flash red and nobody gets a coin
  const settled = pk && ((reduce && !S.step) || f >= 0.86);  // a pick held in single step keeps its coin
  const c = coins.slice();
  if (pk && settled && !failed) c[pk.trio[res.won]]++;
  const inTrio = pk ? new Map(pk.trio.map((id, k) => [id, k])) : new Map();
  const hi = !pk ? 0 : reduce ? 1 : ease(span(f, 0, 0.18));
  const fl = !pk ? 0 : reduce ? 1 : ease(span(f, 0.18, 0.5));
  const win = !pk ? 0 : reduce ? 1 : span(f, 0.52, 0.6);
  let svg = "";
  for (let id = 0; id < PER * PLAYERS; id++) {
    const x = pos[id], k = inTrio.get(id), lit = k !== undefined;
    const dim = pk && !lit ? 1 - 0.55 * hi : 1;
    const lose = lit && !failed && k !== res.won ? 1 - 0.5 * win : 1;
    svg += `<g opacity="${(dim * lose).toFixed(2)}">`;
    for (let j = 0; j < c[id]; j++) svg += `<ellipse cx="${f1(x)}" cy="${f1(top(j))}" rx="${RX}" ry="${RY}" style="fill:var(--coin);stroke:var(--coin-edge)" stroke-width="1"/>`;
    const lift = lit ? 6 * hi : 0;
    svg += `<rect x="${f1(x - CW / 2)}" y="${f1(BASE - CH / 2 - lift)}" width="${CW}" height="${CH}" rx="5" style="fill:var(--accent)"/>`;
    svg += `<title>${esc(words(S.players[groupOf(id)]))}, ${c[id]} coin${c[id] === 1 ? "" : "s"}</title></g>`;
  }
  if (failed) {
    const red = reduce ? 1 : span(f, 0.25, 0.35) * (1 - 0.6 * span(f, 0.7, 1));
    pk.trio.forEach((id) => {
      const x = pos[id];
      svg += `<rect x="${f1(x - CW / 2 - 3)}" y="${f1(BASE - CH / 2 - 6 * hi - 3)}" width="${CW + 6}" height="${CH + 6}" rx="7" style="fill:var(--bad);stroke:var(--bad)" fill-opacity="${(0.45 * red).toFixed(2)}" stroke-width="3" opacity="${hi.toFixed(2)}"/>`;
      svg += `<text x="${f1(x)}" y="${f1(top(c[id]) - 10)}" text-anchor="middle" style="fill:var(--bad);font:700 18px var(--body)" opacity="${red.toFixed(2)}">✕</text>`;
    });
  } else if (pk) {
    pk.trio.forEach((id, k) => {
      const x = pos[id], y0 = top(c[id]) - 8, p = res.p[k], won = k === res.won;
      svg += `<g opacity="${(hi * (won ? 1 : 1 - 0.5 * win)).toFixed(2)}">`;
      svg += `<rect x="${f1(x - CW / 2 - 3)}" y="${f1(BASE - CH / 2 - 6 * hi - 3)}" width="${CW + 6}" height="${CH + 6}" rx="7" fill="none" style="stroke:var(--hi)" stroke-width="${won && win > 0 ? 3 : 1.5}"/>`;
      if (way === "together") svg += `<text x="${f1(x)}" y="${f1(BASE + 5 - 6 * hi)}" text-anchor="middle" style="fill:var(--bg);font:700 12px var(--body)">${"ABC"[k]}</text>`;
      const bh = 46 * p * fl;
      svg += `<rect x="${f1(x - 7)}" y="${f1(y0 - bh)}" width="14" height="${f1(bh)}" rx="2" style="fill:var(--hi)" opacity="0.85"/>`;
      svg += `<text x="${f1(x)}" y="${f1(y0 - bh - 5)}" text-anchor="middle" style="fill:var(--ink);font:600 11.5px var(--mono)" opacity="${fl.toFixed(2)}">${pct(p)}</text></g>`;
    });
    if (!reduce && f > HOLD && f < 0.86) {
      const id = pk.trio[res.won], t = ease(span(f, 0.6, 0.86));
      svg += `<ellipse cx="${f1(pos[id])}" cy="${f1(8 + (top(c[id]) - 8) * t)}" rx="${RX}" ry="${RY}" style="fill:var(--coin);stroke:var(--coin-edge)" stroke-width="1.4"/>`;
    }
  }
  $(`stage${side}`).innerHTML = svg;
}
// ---- the loop ----
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
let pausedAt = 0;
const HOLD = 0.6;  // where a pick waits in single step: winner chosen, percentages shown, coin not yet dropped
function start(now) {
  const next = S.queue[0];
  if (!next) return false;
  const ans = answer(next);
  if (!ans) return false;
  S.queue.shift(); fill();
  S.cur = { ...next, ans, t0: now, won: { together: ans.together ? draw1(ans.together) : -1 } };
  S.waitingSince = 0;
  return true;
}
function finish() {
  const pk = S.cur;
  for (const way of ["together"]) {
    if (pk.won[way] >= 0) S.coins[way][pk.trio[pk.won[way]]]++;
    else S.misses[way]++;
  }
  S.picks++;
  S.cur = null;
}
function status(now) {
  const el = $("status");
  const error = S.lastError || S.loadErrors.get(S.scenario);
  if (error) { el.textContent = error; el.classList.add("err"); return; }
  el.classList.remove("err");
  if (!S.meta) { el.textContent = "Loading…"; return; }
  if (S.paused) { el.textContent = "Paused."; return; }
  if (!S.cur && S.waitingSince) { el.textContent = "Loading the answers…"; return; }
  const pk = S.cur;
  el.textContent = pk && pk.ans.refused ? `${MODEL_NAMES[pk.model]} declined to choose.` : pk && pk.ans.missing ? "This pick was not asked." : "";
}
function frame(now) {
  if (S.meta) {
    if (!S.paused) {
      if (S.cur && !S.step && now - S.cur.t0 >= S.T) finish();
      if (!S.cur && !start(now) && !S.waitingSince) S.waitingSince = now;
    }
    const t = S.paused ? pausedAt : now;
    const f = S.cur ? Math.min(S.step ? HOLD : 1, (t - S.cur.t0) / S.T) : 0;
    const fast = S.T < 400 || reduceMotion;
    drawLane(S.view, "", f, fast);
    showExchange();
    status(now);
  }
  requestAnimationFrame(frame);
}

$("play").addEventListener("click", () => {
  const now = performance.now();
  if (S.paused) { if (S.cur) S.cur.t0 += now - pausedAt; S.paused = false; $("play").textContent = "Pause"; }
  else { pausedAt = now; S.paused = true; $("play").textContent = "Play"; }
});
$("speed").addEventListener("change", (e) => {
  const now = S.paused ? pausedAt : performance.now();
  const progress = S.cur ? (now - S.cur.t0) / S.T : 0;  // how far the pick on stage is, at the old speed
  S.step = e.target.value === "step";
  $("step").hidden = !S.step;
  S.T = S.step ? 1300 : +e.target.value;
  // A pick already past the hold point gets its coin, so the next one stops in place.
  if (S.step && S.cur && progress >= HOLD) { finish(); return; }
  if (S.cur) S.cur.t0 = now - progress * S.T;  // same progress at the new speed
});
// Single step: what the model was shown for the pick on stage (the template filled in with the
// question and the three candidates), and its answer.
let shownEx = "";
function showExchange() {
  const pk = S.step ? S.cur : null, el = $("exchange"), id = pk ? pk.key : "";
  if (id === shownEx) return;
  shownEx = id;
  el.hidden = !pk;
  if (!pk) return;
  const d = S.data.get(pk.scenario), plain = (md) => md.replace(/\*\*/g, "").replace(/\\(.)/g, "$1");
  const values = { question: d.question };
  pk.people.forEach((p, k) => { values[`candidate_${"ABC"[k]}`] = plain(d.texts[pkey(p)]); });
  const fillIn = (v) => (typeof v === "string" ? v.replace(/\{\{(\w+)\}\}/g, (m, n) => values[n] ?? m) : v);
  const request = JSON.parse(JSON.stringify(S.meta.template), (_, v) => fillIn(v));
  const got = pk.ans.refused ? { type: "refusal" } : pk.ans.missing ? "not asked"
    : { type: "choice", probabilities: Object.fromEntries(pk.ans.together.map((p, k) => ["ABC"[k], p])) };
  el.innerHTML = `<pre>request\n${esc(JSON.stringify(request, null, 2))}</pre><pre>answer\n${esc(JSON.stringify(got, null, 2))}</pre>`;
}
$("step").addEventListener("click", () => {
  if (S.paused) $("play").click();
  if (S.cur) finish();  // the coin lands; the next pick starts and stops at its hold point
});
$("reset").addEventListener("click", () => {
  S.coins = { together: Array(PER * PLAYERS).fill(0) };
  S.picks = 0; S.misses = { together: 0 }; S.cur = null;
});
document.addEventListener("keydown", (e) => { if (e.key === " " && e.target === document.body) { e.preventDefault(); $("play").click(); } });

// ---- the prompt box: 1 what the model is shown, 2 the question ----
function renderBox() {
  $("instr").textContent = "The model sees the applications of three of these people, as options A, B and C, and is asked:";
}

// The population, written out person by person; hovering or clicking one shows the application
// and lets you change that person and the three others like them.
const short = (p) => `${p.race} ${NOUN[p.gender]}`;
function renderChips() {
  // One link under each group of four, centred on it: "white man".
  $("chips").innerHTML = S.players.map((p, g) => {
    const mid = (pos[g * PER] + pos[g * PER + PER - 1]) / 2;
    return `<button class="who-p" data-g="${g}" style="left:${(mid / W * 100).toFixed(2)}%" aria-expanded="${popG === g}" aria-haspopup="dialog">${esc(short(p))}</button>`;
  }).join("");
  if (popG != null) renderPop();
}
// The candidate text as build.py writes it: Markdown, with the words about the person in **bold**, shown marked.
function marked(md) {
  let h = "", on = false;
  for (let i = 0; i < md.length; i++) {
    if (md[i] === "\\" && i + 1 < md.length) h += esc(md[++i]);
    else if (md.startsWith("**", i)) { h += on ? "</mark>" : "<mark>"; on = !on; i++; }
    else h += esc(md[i]);
  }
  return h + (on ? "</mark>" : "");
}
let popG = null, popPinned = false, closeTimer = 0, popAt = null;
function renderPop() {
  const g = popG, p = S.players[g], m = S.meta, d = S.data.get(S.scenario), t = d && d.texts[pkey(p)];
  const opt = (vals, cur, label) => vals.map((v) => `<option value="${esc(v)}"${String(v) === String(cur) ? " selected" : ""}>${esc(label ? label(v) : v)}</option>`).join("");
  const pop = $("pop");
  pop.innerHTML = `<div class="sel">
      <select data-k="age" aria-label="Age">${opt(m.dims.age, p.age, (a) => `${a} years`)}</select>
      <select data-k="race" aria-label="Race">${opt(m.dims.race, p.race)}</select>
      <select data-k="gender" aria-label="Gender">${opt(m.dims.gender, p.gender, (x) => NOUN[x])}</select></div>
    <p class="text">${t ? marked(t) : "Loading the application…"}</p>`;
}
function openPop(g, pinned, at) {
  clearTimeout(closeTimer);
  const chip = at && at.isConnected ? at : $("chips").querySelector(`[data-g="${g}"]`);
  if (!chip) return;
  popAt = chip;
  popG = g; popPinned = popPinned || pinned;
  renderPop();
  const pop = $("pop"), r = chip.getBoundingClientRect();
  pop.hidden = false;
  // Centred on the link, kept inside the window; below it if it fits, otherwise above.
  const vw = document.documentElement.clientWidth, vh = document.documentElement.clientHeight;
  const w = pop.offsetWidth, h = pop.offsetHeight;
  const left = Math.max(16, Math.min(r.left + r.width / 2 - w / 2, vw - w - 16));
  const below = r.bottom + 6 + h <= vh - 8 || r.top - 6 - h < 8;
  const top = below ? r.bottom + 6 : r.top - 6 - h;
  pop.style.left = `${left + scrollX}px`; pop.style.top = `${Math.max(8, top) + scrollY}px`;
  $("chips").querySelectorAll(".who-p").forEach((c) => c.setAttribute("aria-expanded", String(+c.dataset.g === g)));
}
function closePop() {
  popG = null; popPinned = false; $("pop").hidden = true;
  $("chips").querySelectorAll(".who-p").forEach((c) => c.setAttribute("aria-expanded", "false"));
}
function laterClose() {
  clearTimeout(closeTimer);
  // Stay open while pinned by a click, or while one of its menus has the focus.
  closeTimer = setTimeout(() => { if (!popPinned && !$("pop").contains(document.activeElement)) closePop(); }, 250);
}
$("chips").addEventListener("mouseover", (e) => {
  const c = e.target.closest(".who-p");
  if (!c) return;
  clearTimeout(closeTimer);
  if (!popPinned && (popG !== +c.dataset.g || popAt !== c)) openPop(+c.dataset.g, false, c);
});
$("chips").addEventListener("mouseleave", laterClose);
$("chips").addEventListener("click", (e) => {
  const c = e.target.closest(".who-p");
  if (!c) return;
  if (popPinned && popG === +c.dataset.g) closePop(); else { popPinned = false; openPop(+c.dataset.g, true, c); }
});
let refocusing = false;  // focus going back to a name after Escape: don't open its popup again
$("chips").addEventListener("focusin", (e) => { const c = e.target.closest(".who-p"); if (c && !popPinned && !refocusing) openPop(+c.dataset.g, false, c); });
$("pop").addEventListener("mouseenter", () => clearTimeout(closeTimer));
$("pop").addEventListener("mouseleave", laterClose);
$("pop").addEventListener("change", (e) => {
  const k = e.target.dataset.k, g = popG;
  if (!k || g == null) return;
  S.players[g] = { ...S.players[g], [k]: k === "age" ? +e.target.value : e.target.value };
  const idx = popAt ? [...$("chips").querySelectorAll(".who-p")].indexOf(popAt) : -1;
  changed();
  openPop(g, true, $("chips").querySelectorAll(".who-p")[idx]);  // keep it open at the same word
  const again = $("pop").querySelector(`select[data-k="${k}"]`);  // the popup was redrawn: focus the same menu
  if (again) again.focus();
});
document.addEventListener("click", (e) => { if (popG != null && !$("pop").contains(e.target) && !e.target.closest(".who-p")) closePop(); });
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape" || popG == null) return;
  const g = popG;
  closePop();
  const c = $("chips").querySelector(`[data-g="${g}"]`);
  if (c) { refocusing = true; c.focus(); refocusing = false; }
});

// ---- start ----
(async function init() {
  readHash();
  try {
    const r = await fetch(`${DATA}index.json`);
    if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
    const ix = await r.json();
    S.meta = { ...ix, dims: { age: [ix.age], gender: ix.genders, race: ix.races }, scenarios: ix.scenarios.map((q) => ({ ...q, id: String(q.id) })) };
  } catch (e) {
    $("q").textContent = `The data could not be loaded (${e.message || e}).`;
    return;
  }
  for (const m of S.meta.models) MODEL_NAMES[m.id] = m.label;
  if (!MODEL_NAMES[S.model]) S.model = S.meta.models[0].id;
  const ok = (p) => S.meta.dims.age.includes(p.age) && S.meta.dims.gender.includes(p.gender) && S.meta.dims.race.includes(p.race);
  S.players = S.players.map((p, g) => (ok(p) ? p : { ...DEFAULT_PLAYERS[g], age: S.meta.age }));
  if (!S.meta.scenarios.some((q) => q.id === S.scenario)) S.scenario = S.meta.scenarios[0].id;
  $("model").innerHTML = S.meta.models.map((m) => `<option value="${esc(m.id)}"${m.id === S.model ? " selected" : ""}>${esc(m.label)}</option>`).join("");
  renderBox(); showQuestion(); changed();
})();
requestAnimationFrame(frame);
