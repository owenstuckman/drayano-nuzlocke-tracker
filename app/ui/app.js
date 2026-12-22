"use strict";
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const SPR = "https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/";

let api = null;
let state = { rev: -1, runs: [], current: null, run: null, tab: "encounters", showHidden: false, filter: "",
  capSel: null, capVar: 0, capRun: null,
  hideUnvisited: localStorage.getItem("hideUnvisited") === "1" };
const dexIcon = (id) => SPR + "versions/generation-vii/icons/" + id + ".png";

// Alternate forms: save form index -> Showdown suffix, and PokeAPI ids for their sprites.
const FORM_NAMES = { 479: ["", "Heat", "Wash", "Frost", "Fan", "Mow"], 413: ["", "Sandy", "Trash"],
  386: ["", "Attack", "Defense", "Speed"], 487: ["", "Origin"], 492: ["", "Sky"], 555: ["", "Zen"],
  641: ["", "Therian"], 642: ["", "Therian"], 645: ["", "Therian"], 646: ["", "White", "Black"],
  647: ["", "Resolute"], 648: ["", "Pirouette"] };
const FORM_IDS = { "Deoxys-Attack": 10001, "Deoxys-Defense": 10002, "Deoxys-Speed": 10003,
  "Wormadam-Sandy": 10004, "Wormadam-Trash": 10005, "Shaymin-Sky": 10006, "Giratina-Origin": 10007,
  "Rotom-Heat": 10008, "Rotom-Wash": 10009, "Rotom-Frost": 10010, "Rotom-Fan": 10011, "Rotom-Mow": 10012,
  "Darmanitan-Zen": 10017, "Meloetta-Pirouette": 10018, "Tornadus-Therian": 10019, "Thundurus-Therian": 10020,
  "Landorus-Therian": 10021, "Kyurem-Black": 10022, "Kyurem-White": 10023, "Keldeo-Resolute": 10024 };
const BATTLE_ONLY = new Set(["Zen", "Pirouette"]); // Showdown wants the base species for these
const formOf = (m) => m.form && typeof m.form === "string" ? m.form : ((FORM_NAMES[m.species] || [])[m.form] || "");
const fullName = (base, form) => (form ? `${base}-${form}` : base);
const formId = (base, form) => FORM_IDS[fullName(base, form)];

function spriteUrl(m, game) {
  const fid = formId(m.species_name, formOf(m));
  if (fid) return SPR + fid + ".png";
  const dir = { HGSS: "versions/generation-iv/heartgold-soulsilver/", Pt: "versions/generation-iv/platinum/",
    DP: "versions/generation-iv/diamond-pearl/", BW: "versions/generation-v/black-white/",
    B2W2: "versions/generation-v/black-white/" }[game] || "";
  return SPR + dir + (m.shiny ? "shiny/" : "") + m.species + ".png";
}
const iconUrl = (m) => SPR + "versions/generation-vii/icons/" + (formId(m.species_name, formOf(m)) || m.species) + ".png";
const fallback = (m) => `onerror="this.onerror=null;this.src='${SPR}${m.species}.png'"`;
const fmtTime = (s) => `${Math.floor(s / 3600)}h ${String(Math.floor(s / 60) % 60).padStart(2, "0")}m`;
const fmtDate = (d) => {
  if (!d) return "";
  const dt = new Date(d + "T00:00:00");
  return isNaN(dt) ? d : dt.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
};
const ago = (t) => {
  const s = Date.now() / 1000 - t;
  if (s < 90) return "just now";
  if (s < 3600) return Math.round(s / 60) + "m ago";
  if (s < 86400) return Math.round(s / 3600) + "h ago";
  return Math.round(s / 86400) + "d ago";
};
const maxBadges = (g) => (g === "HGSS" ? 16 : 8);
const STATUS_LABEL = { team: "Team", boxed: "Boxed", dead: "Dead", gone: "Gone (released?)", alive: "Alive" };

// ------------------------------------------------------------------ data
async function refresh(force) {
  const r = await api.get_rev();
  $("#status").textContent = r.status;
  const leftCol = r.column === "left";  // the docked boss column window
  if (!!r.docked !== !!state.docked || leftCol !== !!state.leftCol || !!r.two_cols !== !!state.twoCols) {
    state.docked = !!r.docked || (r.column || "main") !== "main";  // a column beside the emulator: compact view
    state.leftCol = leftCol;
    state.twoCols = !!r.two_cols;
    document.body.classList.toggle("mini", state.docked);
    document.body.classList.toggle("col-left", leftCol);
    document.body.classList.toggle("col-right", state.docked && !leftCol && state.twoCols);
    force = true;
  }
  const dockBtn = $("#btnDock");
  dockBtn.hidden = !r.can_dock;
  dockBtn.textContent = `Dock beside melonDS: ${r.dock ? "on" : "off"}`;
  state.dockOn = r.dock;
  if (!force && r.rev === state.rev) return;
  const data = await api.get_runs();
  state.rev = data.rev;
  state.runs = data.runs;
  state.settings = data.settings;
  const liveRun = state.runs.find((x) => x.live);
  if (state.docked && liveRun) state.current = liveRun.id;  // docked: always show the game being played
  if (!state.current || !state.runs.find((x) => x.id === state.current)) {
    const vis = state.runs.filter((x) => !x.hidden);
    state.current = vis.length ? vis[0].id : null;
  }
  state.run = state.current ? await api.get_run(state.current) : null;
  render();
}

async function selectRun(id) {
  state.current = id;
  state.run = await api.get_run(id);
  render();
}

// ------------------------------------------------------------------ render
function render() {
  renderSidebar();
  const run = state.run;
  $("#empty").hidden = !!run;
  $("#run").hidden = !run;
  if (!run) return;
  renderHeader(run);
  renderMini(run);
  renderHere(run);
  renderNext(run);
  renderTeam(run);
  renderCaps(run);
  renderTab(run);
}

function renderSidebar() {
  const runs = state.runs.filter((r) => state.showHidden || !r.hidden);
  const card = (r) => {
    const live = r.live || Date.now() / 1000 - r.last_played < 900;
    const tag = r.won && !r.active ? '<span class="won-tag">🏆 WON</span>' : !r.active ? '<span class="failed-tag">FAILED</span>'
      : live ? '<span class="live-dot">● LIVE</span>' : `<span class="tiny">${ago(r.last_played)}</span>`;
    return `<div class="run-card ${r.id === state.current ? "active" : ""} ${r.active ? "" : r.won ? "won" : "failed"}" data-id="${r.id}">
      <div class="rc-top"><span class="rc-game">${esc(r.hack)}</span>${tag}</div>
      <div class="rc-name">${r.attempt ? `<span class="attempt-tag cur">#${r.attempt}</span>` : ""}${esc(r.custom_name || (r.attempt ? "Attempt " + r.attempt : r.trainer) + " · " + fmtDate(r.started))}</div>
      <div class="rc-meta"><span>${fmtTime(r.playtime)}</span><span>${r.badges} badges</span>
        <span class="alive-n">${r.alive_count} alive</span><span class="dead-n">${r.dead_count} dead</span>${r.hidden ? "<span>hidden</span>" : ""}
        ${r.next_cap && r.active ? `<span class="cap-mini">cap ${r.next_cap.level}</span>` : ""}</div>
      <div class="rc-icons">${r.team.map((m) => `<img src="${iconUrl(m)}" ${fallback(m)} title="${esc(m.nickname)}">`).join("")}</div>
    </div>`;
  };
  const cur = runs.filter((r) => r.active), won = runs.filter((r) => !r.active && r.won),
    failed = runs.filter((r) => !r.active && !r.won);
  $("#runList").innerHTML = (cur.length ? `<div class="group-h">Current runs</div>` + cur.map(card).join("") : "")
    + (won.length ? `<div class="group-h won-h">Won runs (${won.length})</div>` + won.map(card).join("") : "")
    + (failed.length ? `<div class="group-h">Failed runs (${failed.length})</div>` + failed.map(card).join("") : "")
    || '<div class="muted tiny" style="padding:10px">No runs found yet.</div>';
}

const fmtPct = (r) => (Math.round(r * 10) / 10) + "%";
// chance of the caught species on its route (best over methods), for the encounter row
const caughtRate = (e, m) => {
  let best = null;
  for (const p of e.possible || []) for (const sp of p.species)
    if (sp.id === m.species && sp.rate != null && (best == null || sp.rate > best.rate)) best = { rate: sp.rate, method: p.method };
  return best;
};

const defaultName = (run) => run.attempt ? `${run.hack} — Attempt ${run.attempt}` : `${run.hack} run — ${fmtDate(run.started)}`;

function renderHeader(run) {
  $("#rhGame").innerHTML = `${esc(run.hack)}  ·  ${esc(run.trainer)}  ·  TID ${String(run.tid).padStart(5, "0")} `
    + (run.active ? '<span class="run-state ok">CURRENT RUN</span>' : run.won ? "" : '<span class="run-state bad">FAILED RUN</span>')
    + (run.won ? '<span class="run-state won">🏆 WON</span>' : "")
    + (run.attempt ? `<span class="run-state att">ATTEMPT ${run.attempt}</span>` : "");
  $("#btnNewRun").hidden = !run.active;
  const nameEl = $("#rhName");
  if (document.activeElement !== nameEl) nameEl.value = run.custom_name || defaultName(run);
  $("#rhMeta").innerHTML = `<span>Started ${fmtDate(run.started)}</span><span>Last catch ${fmtDate(run.last_date)}</span>
    <span>Saved ${ago(run.last_played)}</span><span>${run.snapshots} snapshot${run.snapshots === 1 ? "" : "s"}</span>`;
  $("#hackSel").innerHTML = `<option value="">${run.hack_options.length ? "— pick hack for routes & caps —" : "no route data for this game"}</option>`
    + run.hack_options.map((h) => `<option value="${h.id}" ${h.id === run.hack_id ? "selected" : ""}>${esc(h.name)}</option>`).join("");
  $("#docLinks").innerHTML = run.docs.map((d) => `<a class="doc" href="${esc(d.url)}" target="_blank">${esc(d.label)} ↗</a>`).join("");
  const pips = Array.from({ length: maxBadges(run.game) }, (_, i) => `<i class="badge-pip ${i < run.badges ? "on" : ""}"></i>`).join("");
  $("#rhStats").innerHTML = `
    <div class="stat"><b>${run.encounters_count}</b><span>Encounters</span></div>
    <div class="stat"><b class="alive-n">${run.alive_count}</b><span>Alive</span></div>
    <div class="stat"><b class="dead-n">${run.dead_count}</b><span>Dead</span></div>
    <div class="stat"><b>${fmtTime(run.playtime)}</b><span>Played</span></div>
    <div class="stat"><b>${run.badges}</b><span class="badges">${pips}</span></div>
    ${run.next_cap ? `<div class="stat cap"><b>${run.next_cap.level}</b><span>Cap · ${esc(run.next_cap.name)}</span></div>` : ""}`;
  $("#liveBadge").hidden = !run.live;
  const unsaved = run.live ? Math.max(0, run.playtime - run.save_playtime) : 0;
  $("#liveNote").textContent = run.live
    ? `read from the running game · last in-game save ${unsaved < 60 ? "just now" : fmtTime(unsaved) + " of play ago"}`
    : run.active ? "from the last in-game save" : "";
}

// ------------------------------------------------------------------ battle details (types, stats, moves)
const NATURE_LIST = ["Hardy", "Lonely", "Brave", "Adamant", "Naughty", "Bold", "Docile", "Relaxed", "Impish", "Lax",
  "Timid", "Hasty", "Serious", "Jolly", "Naive", "Modest", "Mild", "Quiet", "Bashful", "Rash", "Calm", "Gentle",
  "Sassy", "Careful", "Quirky"];
const NAT_STAT = [1, 2, 5, 3, 4]; // nature table order Atk Def Spe SpA SpD -> index in [HP Atk Def SpA SpD Spe]
function natureMods(nature) {
  const n = NATURE_LIST.indexOf(nature);
  if (n < 0 || Math.floor(n / 5) === n % 5) return {};
  return { [NAT_STAT[Math.floor(n / 5)]]: "up", [NAT_STAT[n % 5]]: "down" };
}
const typeChips = (types) => (types || []).map((t) => `<span class="tchip t-${esc(t)}">${esc(t)}</span>`).join("");
function statsGrid(stats, nature) {
  if (!stats || stats.length !== 6) return "";
  const mods = natureMods(nature);
  return `<div class="stats">${["HP", "Atk", "Def", "SpA", "SpD", "Spe"].map((n, i) =>
    `<span class="st ${mods[i] || ""}" title="${mods[i] === "up" ? "+10% from nature" : mods[i] === "down" ? "−10% from nature" : ""}"><i>${n}</i><b>${stats[i]}</b></span>`).join("")}</div>`;
}
const CAT_ICON = { phys: "⚔", spec: "✦", status: "◇" };
const CAT_NAME = { phys: "Physical", spec: "Special", status: "Status" };
function movesList(m) {
  const info = m.move_info && m.move_info.length ? m.move_info : (m.moves || []).map((name) => ({ name }));
  if (!info.length) return "";
  return `<ul class="moves">${info.map((mv) => `<li class="t-${esc(mv.type || "none")}" title="${esc([mv.type, CAT_NAME[mv.cat], mv.power > 1 ? mv.power + " power" : mv.power === 1 ? "variable damage" : ""].filter(Boolean).join(" · "))}">
      <span class="mv-name">${esc(clean(mv.name))}</span>
      <span class="mv-pow">${mv.cat ? `<i>${CAT_ICON[mv.cat] || ""}</i>` : ""}${mv.power > 1 ? mv.power : mv.power === 1 ? "var" : mv.cat === "status" ? "" : "—"}</span></li>`).join("")}</ul>`;
}

function monCard(m, game, extra = "") {
  const pct = m.max_hp ? Math.round((m.hp / m.max_hp) * 100) : null;
  const hpCls = pct === null ? "" : pct <= 20 ? "low" : pct <= 50 ? "mid" : "";
  return `<div class="mon-card ${extra} ${m.hp === 0 ? "fainted" : ""}">
    <span class="lvl">Lv${m.level}</span>${m.shiny ? '<span class="shiny">★</span>' : ""}
    <img class="sprite" src="${spriteUrl(m, game)}" ${fallback(m)}>
    <div class="nick">${esc(m.nickname)}</div>
    <div class="spec">${esc(m.species_name)}</div>
    ${pct !== null ? `<div class="hp ${hpCls}" title="${m.hp}/${m.max_hp} HP"><i style="width:${pct}%"></i></div>` : ""}
    <div class="loc">${esc(m.loc)}</div>
    ${extra.includes("detail") ? `<div class="types">${typeChips(m.types)}</div>
      <div class="sub">${[m.ability, m.nature, m.item ? `<span class="fm-item">${esc(clean(m.item))}</span>` : ""].filter(Boolean).map((x) => (String(x).startsWith("<") ? x : esc(x))).join(" · ")}</div>
      ${statsGrid(m.stats, m.nature)}${movesList(m)}` : ""}
  </div>`;
}

// rival teams depend on the starter you picked: pick that variant automatically
const STARTER_LINES = [["Chikorita", "Bayleef", "Meganium"], ["Cyndaquil", "Quilava", "Typhlosion"], ["Totodile", "Croconaw", "Feraligatr"],
  ["Turtwig", "Grotle", "Torterra"], ["Chimchar", "Monferno", "Infernape"], ["Piplup", "Prinplup", "Empoleon"],
  ["Snivy", "Servine", "Serperior"], ["Tepig", "Pignite", "Emboar"], ["Oshawott", "Dewott", "Samurott"]];
function myStarter(run) {
  const have = new Set([...(run.team || []), ...(run.box || []), ...(run.grave || []).map((e) => e.mon).filter(Boolean)]
    .map((m) => m.species_name));
  const line = STARTER_LINES.find((l) => l.some((n) => have.has(n)));
  return line ? line[0] : null;
}
function defaultVariant(run, c) {
  const st = myStarter(run);
  const i = st ? (c.teams || []).findIndex((t) => (t.label || "").includes(st)) : -1;
  return i >= 0 ? i : 0;
}

function renderCaps(run) {
  $("#capsPanel").hidden = !run.level_caps.length;
  $("#capHint").textContent = run.badges !== run.save_badges ? `(badges set manually — save says ${run.save_badges})` : "click a battle to see the team";
  const nextIdx = run.level_caps.findIndex((c) => c.state === "next");
  if (state.capRun === run.id && nextIdx !== state.capNextSeen) state.capSel = null;  // progressed: jump to the new next fight
  state.capNextSeen = nextIdx;
  if (state.capRun !== run.id || state.capSel === null || state.capSel >= run.level_caps.length) {
    const nx = nextIdx;
    state.capSel = nx >= 0 ? nx : Math.max(0, run.level_caps.findIndex((c) => c.state === "todo"));
    state.capRun = run.id;
    state.capVar = run.level_caps[state.capSel] ? defaultVariant(run, run.level_caps[state.capSel]) : 0;
    var scroll = true;
  }
  $("#caps").innerHTML = run.level_caps.map((c, i) => `<div class="cap-chip ${c.state} ${c.kind || ""} ${i === state.capSel ? "sel" : ""}" data-i="${i}"
      title="${esc(c.location || "")}${c.unverified ? " (unverified)" : ""}">
      <span class="cap-lv">${c.level}${c.unverified ? "?" : ""}</span><span class="cap-name">${esc(c.name)}</span>
      <span class="cap-kind">${c.kind === "gym" ? "Badge " + c.badge : esc(c.kind || "")}${c.teams && c.teams.length ? "" : " ·"}</span></div>`).join("");
  const sel = $("#caps .cap-chip.sel");
  if (scroll && sel) $("#caps").scrollLeft = sel.offsetLeft - $("#caps").offsetLeft - 120;
  renderFoe(run);
}

// ------------------------------------------------------------------ enemy teams + Showdown export
const STAT_NAMES = ["HP", "Atk", "Def", "SpA", "SpD", "Spe"];
const SD_ORDER = [0, 1, 2, 4, 5, 3]; // save order is HP Atk Def Spe SpA SpD
const clean = (s) => String(s || "").replace(/[\u2018\u2019]/g, "'").replace(/\u00e9/g, "é");

function showdownMon(m, mine) {
  const base = clean(m.species_name || m.species);
  const form = formOf(m);
  const species = form && !BATTLE_ONLY.has(form) ? fullName(base, form) : base;
  let head = species;
  if (mine && m.nickname && m.nickname.toUpperCase() !== base.toUpperCase()) head = `${m.nickname} (${species})`;
  if (mine && (m.gender === "M" || m.gender === "F")) head += ` (${m.gender})`;
  if (m.item) head += ` @ ${clean(m.item)}`;
  const out = [head];
  if (m.ability) out.push(`Ability: ${m.ability}`);
  out.push(`Level: ${m.level}`);
  if (mine && m.shiny) out.push("Shiny: Yes");
  if (mine && m.evs && m.evs.some((v) => v)) {
    out.push("EVs: " + SD_ORDER.map((j, k) => [m.evs[j], STAT_NAMES[k]]).filter(([v]) => v).map(([v, n]) => `${v} ${n}`).join(" / "));
  }
  if (m.nature) out.push(`${m.nature} Nature`);
  if (mine && m.ivs && m.ivs.length === 6) {
    const iv = SD_ORDER.map((j, k) => [m.ivs[j], STAT_NAMES[k]]).filter(([v]) => v !== 31);
    if (iv.length) out.push("IVs: " + iv.map(([v, n]) => `${v} ${n}`).join(" / "));
  } else if (!mine && m.ivs != null && m.ivs !== 31) {
    out.push("IVs: " + STAT_NAMES.map((n) => `${m.ivs} ${n}`).join(" / "));
  }
  (m.moves || []).forEach((mv) => out.push(`- ${clean(mv)}`));
  return out.join("\n");
}
const sdGen = (run) => ({ 3: "gen3", 4: "gen4", 5: "gen5" }[run.gen] || "gen4");
const myTeamText = (run) => run.team.filter((m) => !m.is_egg).map((m) => showdownMon(m, true)).join("\n\n");
const foeTeamText = (t) => t.mons.map((m) => showdownMon(m, false)).join("\n\n");

function currentFoe(run) {
  const c = run.level_caps[state.capSel];
  if (!c) return [null, null];
  const t = (c.teams || [])[Math.min(state.capVar, Math.max(0, (c.teams || []).length - 1))] || null;
  return [c, t];
}

function renderFoe(run) {
  const [c, t] = currentFoe(run);
  if (!c) { $("#foe").innerHTML = ""; return; }
  const teams = c.teams || [];
  const tabs = teams.length > 1 ? `<div class="foe-vars">${teams.map((v, i) =>
    `<button class="chip-btn ${i === Math.min(state.capVar, teams.length - 1) ? "on" : ""}" data-var="${i}">${esc(v.label || "Team " + (i + 1))}</button>`).join("")}</div>` : "";
  const beat = (c.kind === "gym" && c.badge != null) || c.key
    ? `<button class="btn small ghost" id="btnBeat">${c.state === "beaten" ? "Unmark beaten" : "Mark beaten"}</button>` : "";
  const cards = t ? t.mons.map(foeMonCard).join("") : `<div class="muted">No team data for this battle yet${(run.docs || []).length ? " — see the docs links above" : ""}.</div>`;
  $("#foe").innerHTML = `<div class="foe-head">
      <div><span class="foe-title">${esc(c.name)}</span> <span class="muted">${esc(c.location || "")} · cap ${c.level}${t && t.double ? " · double battle" : ""}</span></div>
      <div class="foe-actions">${beat}
        ${t ? `<button class="btn small" id="btnCopyFoe" title="Copy this team in Showdown format">⧉ Copy enemy team</button>
        <button class="btn small" id="btnCopyBoth" title="Copy your team and this team together">⧉ Copy both</button>` : ""}</div></div>
    ${tabs}<div class="foe-team">${cards}</div>`;
  loadTrainers(run);
  renderItems(run);
}

function foeMonCard(m) {
    const over = m.level;
    const fid = formId(m.species, m.form) || m.id;
    const img = fid ? `<img src="${SPR}versions/generation-vii/icons/${fid}.png" onerror="this.onerror=null;this.src='${SPR}${fid}.png'">`
      : `<span class="fm-prop" title="Not a real Pokémon species">?</span>`;
    const sub = [m.ability_note ? `<span title="${esc(m.ability_note)}">${esc(m.ability || "ability")} ?</span>` : m.ability, m.nature,
      m.custom && m.types ? m.types.join("/") : "", m.ivs != null && m.ivs !== 31 ? `${m.ivs} IVs` : ""].filter(Boolean);
    return `<div class="foe-mon${m.custom ? " prop" : ""}">
      <div class="fm-top">${img}
        <div><div class="fm-name">${esc(fullName(m.species, m.form))}</div><div class="fm-lv">Lv${over}${m.item ? ` · <span class="fm-item">${esc(clean(m.item))}</span>` : ""}</div></div></div>
      <div class="types">${typeChips(m.types)}</div>
      <div class="fm-sub">${sub.map((x) => (x.startsWith("<span") ? x : esc(x))).join(" · ")}</div>
      ${statsGrid(m.stats, m.nature)}${movesList(m)}
    </div>`;
}

// ------------------------------------------------------------------ every trainer on the way to a cap
function trainerRange(run) {
  const c = run.level_caps[state.capSel];
  if (!c) return null;
  const prev = state.capSel > 0 ? run.level_caps[state.capSel - 1].level : 0;
  return [prev < c.level ? prev : c.level - 3, c.level];
}
async function loadTrainers(run) {
  const range = trainerRange(run);
  const q = $("#trSearch").value.trim();
  const where = run.here ? run.here.loc : null;
  if (where !== state.trHereSeen) { state.trHereSeen = where; state.trWindow = false; }  // walked somewhere new
  const hereLoc = !q && !state.trWindow ? where : null;
  const key = JSON.stringify([run.id, run.hack, range, q, run.badges, state.trShowBeaten, state.rev, hereLoc, state.trWindow]);
  if (key === state.trKey) return;  // unchanged: keep the list (and what's expanded) as it is
  state.trKey = key;
  if (!range && !q && !hereLoc) { $("#trList").innerHTML = ""; return; }
  // the fights where the player is standing, while any are left; otherwise the road to the next fight
  let list = null, hereMode = false;
  if (hereLoc) {
    const nc = run.next_cap;  // skip trainers that only show up on a later visit (e.g. the Radio Tower)
    const l = (await api.get_trainers(run.id, 0, 999, "", null, hereLoc)).filter((t) => !nc || t.ace <= nc.level + 5);
    if (l.some((t) => !t.beaten)) { list = l; hereMode = true; }
  }
  if (!list) list = range || q ? await api.get_trainers(run.id, range ? range[0] : 0, range ? range[1] : 999, q, state.capSel) : [];
  if (key !== state.trKey) return;  // a newer request superseded this one
  state.trainers = list;
  const beatenN = list.filter((t) => t.beaten).length;
  const placed = list.some((t) => t.order < 9999);
  if (!q && !state.trShowBeaten) list = list.filter((t) => !t.beaten);
  const cap = run.level_caps[state.capSel];
  $("#trTitle").textContent = q ? `Trainers matching “${q}”` : hereMode ? `Trainers here · ${hereLoc}`
    : placed ? `Trainers before ${cap ? cap.name : "the next fight"}` : `Trainers on the way · Lv ${range[0] + 1}–${range[1]}`;
  const modeLink = q ? "" : hereMode ? ` · <a href="#" class="tr-mode" data-w="1">all before ${esc(cap ? cap.name : "next fight")}</a>`
    : state.trWindow && where ? ` · <a href="#" class="tr-mode" data-w="0">trainers here</a>` : "";
  $("#trCount").innerHTML = `${list.length} to go${beatenN ? ` · <a href="#" id="trToggle">${state.trShowBeaten ? "hide" : "show"} ${beatenN} beaten</a>` : ""}${modeLink}`;
  document.querySelectorAll(".tr-mode").forEach((a) => a.onclick = (e) => { e.preventDefault(); state.trWindow = a.dataset.w === "1"; loadTrainers(state.run); });
  state.trOpen = state.trOpen || new Set();
  let lastLoc = null;
  const head = (t) => {
    if (!placed || q || t.loc === lastLoc) return "";
    lastLoc = t.loc;
    return `<div class="tr-loc">${esc(t.loc || "Unknown location")}${t.gym ? ' <span class="tr-gym">gym</span>' : ""}</div>`;
  };
  $("#trList").innerHTML = list.length ? list.map((t) => `${head(t)}<div class="tr ${state.trOpen.has(t.id) ? "open" : ""} ${t.beaten ? "beaten" : ""}" data-tr="${t.id}">
      <div class="tr-row"><span class="tr-lv">${t.beaten ? "✓" : t.ace}</span>
        <span class="tr-name">${esc(t.name)}${t.loc && (!placed || q) ? ` <span class="muted">· ${esc(t.loc)}</span>` : ""}${t.double ? ' <span class="tr-dbl">double</span>' : ""}</span>
        <span class="tr-icons">${t.mons.map((m) => { const id = formId(m.species, m.form) || m.id; return id ? `<img src="${SPR}versions/generation-vii/icons/${id}.png" title="${esc(m.species)} Lv${m.level}" onerror="this.style.display='none'">` : ""; }).join("")}</span></div>
      <div class="tr-body">${state.trOpen.has(t.id) ? trainerBody(t) : ""}</div></div>`).join("")
    : `<div class="muted">No trainers ${q ? "match that search" : "in this level range"}.</div>`;
}
function trainerBody(t) {
  return `<div class="tr-actions"><button class="btn small" data-copytr="${t.id}">⧉ Copy team</button></div>
    <div class="foe-team">${t.mons.map(foeMonCard).join("")}</div>`;
}

async function copyText(text, what) {
  let ok = false;
  try { await navigator.clipboard.writeText(text); ok = true; } catch (e) { /* fall back below */ }
  if (!ok) {
    const ta = document.createElement("textarea");
    ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.select();
    try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    ta.remove();
  }
  if (!ok && api.copy_text) ok = await api.copy_text(text);
  toast(ok ? `Copied ${what}` : "Couldn't access the clipboard");
}
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg; t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => { t.hidden = true; }, 1800);
}

function renderTeam(run) {
  const cards = run.team.map((m) => monCard(m, run.game, "detail"));
  while (cards.length < 6) cards.push('<div class="mon-card empty-slot"></div>');
  $("#team").innerHTML = cards.join("");
}

function renderTab(run) {
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === state.tab));
  document.querySelectorAll(".tab").forEach((t) => (t.hidden = t.id !== "tab-" + state.tab));
  if (state.tab === "encounters") renderEncounters(run);
  if (state.tab === "box") {
    $("#boxGrid").innerHTML = run.box.map((m) => monCard(m, run.game)).join("") || '<div class="grid-empty">Box is empty.</div>';
  }
  if (state.tab === "grave") {
    $("#graveGrid").innerHTML = run.grave.map((e) => e.mon ? monCard(e.mon, run.game, "dead")
      : `<div class="mon-card dead"><div class="nick" style="margin-top:30px">${esc(e.loc)}</div><div class="spec">${esc(e.manual.note || "Dead")}</div></div>`).join("")
      || '<div class="grid-empty">You have no Pokémon in the graveyard. Congratulations!</div>';
  }
  if (state.tab === "files") {
    $("#filesList").innerHTML = run.files.map((f) => `<a data-path="${esc(f)}">${esc(f)}</a>`).join("");
    $("#btnHide").textContent = run.hidden ? "Unhide this run" : "Hide this run";
  }
}

function renderEncounters(run) {
  const sel = $("#addLoc");
  if (sel.dataset.run !== run.id) {
    sel.dataset.run = run.id;
    sel.innerHTML = run.locations.map((l) => `<option>${esc(l)}</option>`).join("");
  }
  const f = state.filter.toLowerCase();
  $("#hideUnvisited").checked = state.hideUnvisited;
  const cap = run.next_cap ? run.next_cap.level : null;
  const rows = run.encounters.map((e, i) => {
    const m = e.mon;
    const possible = (e.possible || []).flatMap((p) => p.species.map((s) => s.name)).join(" ");
    const hay = (e.loc + " " + (e.name || "") + " " + possible + " " + (m ? m.nickname + " " + m.species_name : e.status)).toLowerCase();
    if (f && !hay.includes(f)) return "";
    if (e.status === "none" && state.hideUnvisited) return "";
    const link = e.url ? ` <a class="info" href="${esc(e.url)}" target="_blank" title="Route info">ⓘ</a>` : "";
    const locCell = `<td class="locname">${esc(e.name || e.loc)}${link}</td>`;
    if (e.status === "none") {
      const poss = (e.possible || []).map((p) => `<div class="poss"><span class="meth">${esc(p.method)}</span>${[...p.species]
        .sort((a, b) => (b.rate ?? -1) - (a.rate ?? -1)).map((sp) => {
          const pct = sp.rate != null ? `<span class="pct">${fmtPct(sp.rate)}</span>` : "";
          const tip = `${sp.name}${sp.rate != null ? " — " + fmtPct(sp.rate) : ""}`;
          const dtip = sp.dupe ? ` · dupe (you have ${sp.dupe})` : "";
          return sp.id ? `<span class="sp ${sp.dupe ? "dupe" : ""}" title="${esc(tip + dtip)}"><img src="${dexIcon(sp.id)}">${pct}</span>`
                       : `<span class="sp-txt" title="${esc(tip)}">${esc(sp.name)} ${pct}</span>`;
        }).join("")}
        ${p.note ? `<span class="tiny">${esc(p.note)}</span>` : ""}${p.rates_note ? `<span class="rnote" title="${esc(p.rates_note)}">ⓘ</span>` : ""}</div>`).join("")
        || '<span class="muted tiny">no encounter data</span>';
      return `<tr class="st-none"><td class="idx">${i + 1}</td>${locCell}
        <td colspan="3">${poss}</td>
        <td><select class="st-select none" data-route="${esc(e.loc)}">
          <option value="">Not visited</option><option value="missed">Missed</option><option value="failed">Failed / fled</option><option value="dead">Dead</option>
        </select></td><td></td></tr>`;
    }
    if (!m) {
      return `<tr class="st-${e.status}"><td class="idx">${i + 1}</td>${locCell}
        <td class="muted">—</td><td></td><td></td>
        <td><span class="chip ${e.status}">${esc(e.status.toUpperCase())}</span></td>
        <td><button class="x" data-rm="${e.manual.id}" title="Remove">✕</button></td></tr>`;
    }
    const where = m.where === "party" ? `<span class="where party">TEAM</span>`
      : m.where === "gone" ? `<span class="where gone">GONE</span>`
      : `<span class="where">${esc(m.box_name)}</span>`;
    const autoLbl = STATUS_LABEL[m.auto] || m.auto;
    const ov = m.status !== m.auto ? m.status : "auto";
    const opts = [["auto", `Auto: ${autoLbl}`], ["alive", "Alive"], ["dead", "Dead"], ["ignored", "Ignore (not an encounter)"]]
      .map(([v, l]) => `<option value="${v}" ${v === ov ? "selected" : ""}>${l}</option>`).join("");
    const extras = e.extras.map((x) => `<img src="${iconUrl(x)}" ${fallback(x)} data-loc="${esc(e.loc)}" data-key="${x.key}"
      title="${esc(x.nickname)} (${esc(x.species_name)}) — click to make this the encounter">`).join("");
    return `<tr class="st-${e.status}">
      <td class="idx">${i + 1}</td>
      <td class="locname">${esc(e.name || e.loc)}${link}${m.is_trade ? ' <span class="where">TRADE</span>' : ""}${e.dupe_of
        ? `<div class="dupe-note" title="Dupes clause: same evolution line as your ${esc(e.dupe_of.species)} from ${esc(e.dupe_of.loc)}">DUPE of ${esc(e.dupe_of.species)} (${esc(e.dupe_of.loc)}) · catch again</div>` : ""}</td>
      <td><div class="pk"><img src="${spriteUrl(m, run.game)}" ${fallback(m)}><div>
        <div class="n">${esc(m.nickname)}${m.shiny ? ' <span style="color:var(--yellow)">★</span>' : ""}${where}</div>
        <div class="s">${esc(m.species_name)}${m.gender === "M" ? " ♂" : m.gender === "F" ? " ♀" : ""}</div></div></div></td>
      <td class="${cap && m.level > cap && e.status === "alive" ? "over-cap" : ""}" title="${cap && m.level > cap ? "Over level cap" : ""}">${m.level}</td>
      <td class="caught">Lv${m.met_level || "egg"}${(() => { const r = caughtRate(e, m); return r ? ` · <span class="pct" title="${esc(r.method)}">${fmtPct(r.rate)}</span>` : ""; })()}<br>${fmtDate(m.met_date)}</td>
      <td><select class="st-select ${e.status}" data-key="${m.key}">${opts}</select></td>
      <td><div class="extras">${extras}</div></td></tr>`;
  }).join("");
  $("#encBody").innerHTML = rows || '<tr><td colspan="7" class="grid-empty">No encounters yet.</td></tr>';
}

// ------------------------------------------------------------------ events
// ------------------------------------------------------------------ encounters where the player is standing
function renderHere(run) {
  const h = run.here;
  $("#herePanel").hidden = !h;
  if (!h) return;
  $("#hereName").textContent = h.loc;
  const owned = new Set([...(run.team || []), ...(run.box || []), ...(run.grave || []).map((e) => e.mon).filter(Boolean)]
    .map((m) => m.species_name));
  const rows = h.rows || [];
  const got = rows.find((r) => r.mon && !r.dupe_of);
  const dupeGot = rows.find((r) => r.mon && r.dupe_of);
  const STATUS = { alive: "caught", dead: "died", boxed: "caught", fled: "failed", failed: "failed", missed: "failed" };
  $("#hereNote").textContent = got ? "" : dupeGot ? "· dupe caught, catch again!" : rows.some((r) => (r.possible || []).length) ? "· first encounter still available!" : "";
  $("#hereNote").classList.toggle("here-open", !got && rows.some((r) => (r.possible || []).length));
  let html = "";
  if (dupeGot) {
    const m = dupeGot.mon, d = dupeGot.dupe_of;
    html += `<div class="here-got dupe"><img src="${iconUrl(m)}"><span><b>${esc(m.species_name)}</b> is a dupe of your ${esc(d.species)} (${esc(d.loc)}).
      <b>Dupes clause: catch something else here.</b></span></div>`;
  }
  if (got) {
    const m = got.mon;
    html += `<div class="here-got"><img src="${iconUrl(m)}"><span>Your encounter: <b>${esc(m.nickname || m.species_name)}</b>
      <span class="muted">${esc(m.species_name)} · ${esc(STATUS[got.status] || got.status || "")}</span></span></div>`;
  }
  const methods = rows.flatMap((r) => r.possible || []);
  html += methods.length ? methods.map((p) => `<div class="here-method"><div class="hm-name">${esc(p.method)}${p.rates_note ? ` <span class="muted" title="${esc(p.rates_note)}">ⓘ</span>` : ""}</div>
      <div class="hm-mons">${p.species.map((s) => `<span class="hm-mon ${s.dupe || owned.has(s.name) ? "owned" : ""}" title="${esc(s.name)}${s.rate != null ? ` · ${s.rate}%` : ""}${s.dupe ? ` · dupe (same line as your ${esc(s.dupe)}): skip it` : owned.has(s.name) ? " · already caught (dupe)" : ""}">
        <img src="${SPR}versions/generation-vii/icons/${formId(s.name, "") || s.id}.png" onerror="this.style.visibility='hidden'">
        <span class="hm-n">${esc(s.name)}</span>${s.rate != null ? `<span class="hm-r">${s.rate}%</span>` : ""}</span>`).join("")}</div></div>`).join("")
    : `<div class="muted">${h.wild ? "No encounter data for this area yet." : "No wild Pokémon here."}</div>`;
  if ((h.items || []).length) html += `<div class="here-method"><div class="hm-name">Items here</div>${itemRows(h.items)}</div>`;
  $("#hereBody").innerHTML = html;
}

function renderNext(run) {
  const rows = (run.encounters || []).filter((e) => e.story != null);
  $("#nextPanel").hidden = !rows.length;
  if (!rows.length) return;
  const hereRow = run.here ? rows.find((e) => e.loc === run.here.loc) : null;
  // where you are in the story: the area you're standing in, unless it's listed far from where you really are
  const base = run.reached ?? -1;
  const cur = hereRow && Math.abs(hereRow.story - base) <= 6 ? hereRow.story : base;
  const fresh = (e) => (e.possible || []).filter((p) => p.species.some((s) => !s.dupe));
  // still open: never caught there (or only a dupe), and something new to catch
  const open = rows.filter((e) => (e.status === "none" || e.dupe_of) && fresh(e).length);
  const behind = open.filter((e) => e.story < cur && e !== hereRow);
  const line = (label, body) => `<div class="nx"><span class="nx-l">${label}</span><span class="nx-b">${body}</span></div>`;
  let html = "";
  // the next few areas with an encounter still open, in story order
  const ahead = open.filter((e) => e.story >= cur && e !== hereRow).slice(0, 3);
  if (hereRow && open.includes(hereRow)) ahead.unshift(hereRow);  // open where you're standing: top of the list
  if (ahead.length) {
    html += ahead.map((e, k) => {
      const meths = [...new Set(fresh(e).map((p) => p.method.replace(/ \(.*\)$/, "")))];
      const n = new Set(fresh(e).flatMap((p) => p.species.filter((s) => !s.dupe).map((s) => s.name))).size;
      const isHere = hereRow && e === hereRow;
      return line(k ? "" : "Encounters", `<b class="${isHere ? "nx-here" : ""}">${esc(e.name || e.loc)}</b>${isHere ? " · you're here" : ""}${e.dupe_of ? " · catch again (dupe)" : ""}
        <span class="muted">· ${esc(meths.join(", "))} · ${n} new</span>`);
    }).join("");
  } else {
    html += line("Encounters", '<span class="muted">No open areas ahead</span>');
  }
  const it = (run.items || []).find((a) => a.order >= cur && !(run.here && a.area === run.here.loc));
  if (it) html += line("Items", `<b>${esc(it.area)}</b> <span class="muted">· ${esc(it.items.slice(0, 3).map((i) => i.name).join(", "))}${it.items.length > 3 ? ` +${it.items.length - 3}` : ""}</span>`);
  if (behind.length) html += line("Behind you", `<span class="muted">${esc(behind.slice(0, 4).map((e) => e.name || e.loc).join(", "))}${behind.length > 4 ? ` +${behind.length - 4} more` : ""} still open</span>`);
  $("#nextBody").innerHTML = html;
}

const ITEM_KIND = { key: "Key", tm: "TM", evo: "Evo", item: "Item" };
function itemRows(items) {
  return items.map((i) => `<div class="it it-${i.kind}"><span class="it-kind">${ITEM_KIND[i.kind] || ""}</span>
    <span class="it-name">${esc(i.name)}${i.buy ? ' <span class="it-buy">buy</span>' : ""}</span><span class="it-how">${esc(i.how)}</span></div>`).join("");
}
function renderItems(run) {
  const areas = run.items || [];
  $("#itemsPanel").hidden = !areas.length;
  if (!areas.length) return;
  // the selected fight's stretch of the story: after the previous fight's area, up to this one's
  const caps = run.level_caps || [];
  const sel = state.capSel ?? -1;
  const capOrder = (i) => { for (let k = i; k >= 0; k--) if (caps[k] && caps[k].order != null) return caps[k].order; return -1; };
  const hi = sel >= 0 ? capOrder(sel) : -1;
  let lo = -1;
  for (let k = sel - 1; k >= 0; k--) { const o = capOrder(k); if (o < hi) { lo = o; break; } }
  const showAll = state.itShowAll;
  // show all: places still ahead first, the ones already visited at the end
  const list = showAll ? [...areas.filter((a) => !a.passed), ...areas.filter((a) => a.passed)]
    : areas.filter((a) => a.order > lo && a.order <= hi);
  const cap = caps[sel];
  $("#itTitle").textContent = showAll ? "All important items" : `Items before ${cap ? cap.name : "the next fight"}`;
  $("#itCount").innerHTML = `<a href="#" id="itToggle" class="it-toggle">${showAll ? "only this stretch" : "show all areas"}</a>`;
  $("#itList").innerHTML = (list.length ? list.map((a) => `<div class="it-area ${showAll && a.passed ? "passed" : ""}">
      <div class="tr-loc">${esc(a.area)}${showAll && a.passed ? " · been here" : ""}</div>${itemRows(a.items)}</div>`).join("")
    : '<div class="muted">No important items in this stretch.</div>')
    + (showAll && (run.items_general || []).length ? `<div class="it-area"><div class="tr-loc">Anywhere</div>${itemRows(run.items_general)}</div>` : "");
  $("#itToggle").onclick = (e) => { e.preventDefault(); state.itShowAll = !state.itShowAll; renderItems(run); };
}

function renderMiniBox(run) {
  const box = (run.box || []).filter((m) => m);
  $("#miniBox").innerHTML = box.length ? box.map((m) => {
    const id = formId(m.species_name, formOf(m)) || m.species;
    const tip = [`${m.nickname || m.species_name} Lv${m.level}`, (m.types || []).join("/"), m.ability, m.nature, m.box_name].filter(Boolean).join(" · ");
    return `<div class="mb-mon" title="${esc(tip)}"><img src="${SPR}versions/generation-vii/icons/${id}.png" onerror="this.onerror=null;this.src='${SPR}${id}.png'"><span>${m.level}</span></div>`;
  }).join("") : '<div class="muted">Box is empty</div>';
  $("#miniBoxCount").textContent = box.length;
}

function renderMini(run) {
  renderMiniBox(run);
  const nc = run.next_cap;
  $("#miniBar .mb-title").innerHTML = `<b>${esc(run.hack)}</b>${run.attempt ? ` · Attempt ${run.attempt}` : ""}`
    + (nc ? ` · <span class="mb-cap">cap ${nc.level} ${esc(nc.name)}</span>` : "")
    + (run.live ? ' <span class="live">● LIVE</span>' : "");
}

function bind() {
  $("#btnDock").addEventListener("click", async () => { await api.set_dock(!state.dockOn); refresh(true); });
  $("#btnUndock").addEventListener("click", async () => { await api.set_dock(false); refresh(true); });
  $("#btnRefresh").addEventListener("click", async () => {
    const b = $("#btnRefresh");
    b.classList.add("spin");
    await api.rescan();
    setTimeout(() => { b.classList.remove("spin"); refresh(true); }, 1500);
    toast("Rescanning save folders…");
  });
  $("#runList").addEventListener("click", (ev) => {
    const card = ev.target.closest(".run-card");
    if (card) selectRun(card.dataset.id);
  });
  $("#tabs").addEventListener("click", (ev) => {
    const b = ev.target.closest("button");
    if (!b) return;
    state.tab = b.dataset.tab;
    renderTab(state.run);
  });
  $("#showHidden").addEventListener("change", (ev) => { state.showHidden = ev.target.checked; renderSidebar(); });
  $("#hideUnvisited").addEventListener("change", (ev) => {
    state.hideUnvisited = ev.target.checked;
    localStorage.setItem("hideUnvisited", state.hideUnvisited ? "1" : "0");
    renderEncounters(state.run);
  });
  $("#hackSel").addEventListener("change", async (ev) => { await api.update_run(state.current, { hack_id: ev.target.value }); refresh(true); });
  $("#caps").addEventListener("click", (ev) => {
    const c = ev.target.closest(".cap-chip");
    if (!c) return;
    state.trWindow = true;  // picked a fight: show the road to it
    state.capSel = +c.dataset.i; state.capVar = defaultVariant(state.run, state.run.level_caps[state.capSel]);
    renderCaps(state.run);
  });
  const search = $("#trSearch");
  search.addEventListener("mousedown", () => {  // docked columns don't take focus; ask for it while typing
    if (state.docked && api.keyboard) api.keyboard(true).then(() => search.focus());
  });
  search.addEventListener("blur", () => { if (state.docked && api.keyboard) api.keyboard(false); });
  search.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") search.value = "";
    if (ev.key === "Enter" || ev.key === "Escape") { search.blur(); loadTrainers(state.run); }
  });
  $("#trSearch").addEventListener("input", () => {
    clearTimeout(state.trT);
    state.trT = setTimeout(() => state.run && loadTrainers(state.run), 250);
  });
  $("#trCount").addEventListener("click", (ev) => {
    if (!ev.target.closest("#trToggle")) return;
    ev.preventDefault();
    state.trShowBeaten = !state.trShowBeaten;
    state.trKey = null;
    loadTrainers(state.run);
  });
  $("#trList").addEventListener("click", (ev) => {
    const cp = ev.target.closest("[data-copytr]");
    const t = cp && state.trainers.find((x) => x.id === +cp.dataset.copytr);
    if (t) return copyText(`=== [${sdGen(state.run)}] ${t.name} ===\n\n` + foeTeamText(t), `${t.name}'s team`);
    const row = ev.target.closest(".tr-row");
    if (!row) return;
    const el = row.parentElement, id = +el.dataset.tr;
    const open = !state.trOpen.has(id);
    open ? state.trOpen.add(id) : state.trOpen.delete(id);
    el.classList.toggle("open", open);
    el.querySelector(".tr-body").innerHTML = open ? trainerBody(state.trainers.find((x) => x.id === id)) : "";
  });
  $("#foe").addEventListener("click", async (ev) => {
    const run = state.run;
    const v = ev.target.closest("[data-var]");
    if (v) { state.capVar = +v.dataset.var; return renderFoe(run); }
    const [c, t] = currentFoe(run);
    if (ev.target.closest("#btnCopyFoe")) return copyText(`=== [${sdGen(run)}] ${c.name} ===\n\n` + foeTeamText(t), `${c.name}'s team`);
    if (ev.target.closest("#btnCopyBoth")) return copyText(`=== [${sdGen(run)}] My Team ===\n\n${myTeamText(run)}\n\n=== [${sdGen(run)}] ${c.name} ===\n\n${foeTeamText(t)}`, "both teams");
    if (ev.target.closest("#btnBeat")) {
      if (c.kind === "gym" && c.badge != null) {
        const nb = c.state === "beaten" ? c.badge - 1 : c.badge;
        await api.update_run(state.current, { badges_override: nb === run.save_badges ? null : nb });
      } else {  // rivals and admins: the game keeps no flag we can read, so remember it here
        const marked = new Set(run.caps_beaten || []);
        c.state === "beaten" ? marked.delete(c.key) : marked.add(c.key);
        await api.update_run(state.current, { caps_beaten: [...marked] });
      }
      refresh(true);
    }
  });
  $("#btnCopyTeam").addEventListener("click", () => copyText(myTeamText(state.run), "your team"));
  $("#graveBox").addEventListener("change", async (ev) => { await api.set_setting("grave_box", +ev.target.value || 18); refresh(true); });
  $("#filter").addEventListener("input", (ev) => { state.filter = ev.target.value; renderEncounters(state.run); });
  $("#encBody").addEventListener("change", async (ev) => {
    const s = ev.target.closest(".st-select");
    if (!s) return;
    if (s.dataset.route !== undefined) {
      if (s.value) await api.add_manual(state.current, s.dataset.route, s.value, "");
      return refresh(true);
    }
    await api.set_status(state.current, s.dataset.key, s.value);
    refresh(true);
  });
  $("#encBody").addEventListener("click", async (ev) => {
    const img = ev.target.closest(".extras img");
    if (img) { await api.set_primary(state.current, img.dataset.loc, img.dataset.key); return refresh(true); }
    const rm = ev.target.closest("[data-rm]");
    if (rm) { await api.remove_manual(state.current, rm.dataset.rm); return refresh(true); }
  });
  $("#btnAdd").addEventListener("click", async () => {
    await api.add_manual(state.current, $("#addLoc").value, $("#addStatus").value, "");
    refresh(true);
  });
  const nameEl = $("#rhName");
  const saveName = async () => {
    if (!state.run) return;
    const def = defaultName(state.run);
    const v = nameEl.value.trim();
    await api.update_run(state.current, { name: v === def ? "" : v });
    refresh(true);
  };
  nameEl.addEventListener("change", saveName);
  nameEl.addEventListener("keydown", (e) => { if (e.key === "Enter") nameEl.blur(); });
  $("#filesList").addEventListener("click", (ev) => {
    const a = ev.target.closest("a");
    if (a) api.open_folder(a.dataset.path);
  });
  $("#btnNewRun").addEventListener("click", async () => {
    const p = await api.new_run_plan(state.current);
    if (p.error) return alert(p.error);
    const base = (f) => f.split(/[\/]/).slice(-2).join("\\");
    let msg = `Start attempt ${(state.run.attempt || 0) + 1}?

`
      + `1. Move the current save to:
   ${base(p.archive)}${p.creates_old_dir ? "  (new folder)" : ""}

`
      + (p.start ? `2. Copy the start save into place:
   ${base(p.start)}
` : `2. No start save found — the game will start a NEW GAME from scratch.
`);
    if (p.emulators.length) msg += `
⚠ ${p.emulators.join(", ")} is running. Close the game first, or it may overwrite the new save when it saves/exits.
`;
    if (!confirm(msg)) return;
    const res = await api.new_run(state.current);
    if (res.error) return alert("New run failed: " + res.error);
    state.current = null;  // jump to the new current run once it shows up
    await refresh(true);
  });
  $("#btnHide").addEventListener("click", async () => {
    await api.update_run(state.current, { hidden: !state.run.hidden });
    refresh(true);
  });
  $("#btnImportFiles").addEventListener("click", async () => { await api.import_files(); refresh(true); });
  $("#btnImportFolder").addEventListener("click", async () => { await api.import_folder(); refresh(true); });
  $("#btnSettings").addEventListener("click", () => { renderWatch(); $("#modal").hidden = false; });
  $("#btnClose").addEventListener("click", () => ($("#modal").hidden = true));
  $("#btnAddWatch").addEventListener("click", async () => { await api.add_watch_dir(); await refresh(true); renderWatch(); });
  $("#btnRescan").addEventListener("click", () => api.rescan());
  $("#watchList").addEventListener("click", async (ev) => {
    const b = ev.target.closest("[data-dir]");
    if (!b) return;
    await api.remove_watch_dir(b.dataset.dir);
    await refresh(true);
    renderWatch();
  });
}

function renderWatch() {
  $("#graveBox").value = state.settings?.grave_box || 18;
  $("#watchList").innerHTML = (state.settings?.watch_dirs || []).map((d) =>
    `<div class="watch-row"><span>${esc(d)}</span><button class="x" data-dir="${esc(d)}">✕</button></div>`).join("")
    || '<div class="muted">No folders watched.</div>';
}

let started = false;
async function start(apiImpl) {
  if (started) return;
  started = true;
  api = apiImpl;
  bind();
  await refresh(true);
  setInterval(() => refresh(false).catch(() => {}), 1500);
}
window.addEventListener("error", (e) => (window.__err = String(e.message)));
window.addEventListener("unhandledrejection", (e) => (window.__err = String(e.reason)));
window.addEventListener("pywebviewready", () => start(window.pywebview.api));
if (window.pywebview && window.pywebview.api && window.pywebview.api.get_rev) start(window.pywebview.api);
// Browser mode (app/devserver.py): proxy API calls over HTTP. pywebview also serves the page
// over http, so only fall back to the proxy when the native bridge never shows up.
setTimeout(() => {
  if (started || window.pywebview) return;
  start(new Proxy({}, { get: (_, name) => (...args) =>
    fetch("/api/" + name, { method: "POST", body: JSON.stringify(args) }).then((r) => r.json()) }));
}, 1200);
