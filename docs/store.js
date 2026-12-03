"use strict";
const API = "http://127.0.0.1:47321";
const CATS = [["all", "全部"], ["time", "時間"], ["weather", "天氣"], ["finance", "金融"], ["system", "電腦"],
  ["focus", "效率"], ["info", "資訊"], ["dev", "開發"], ["tools", "工具"], ["games", "遊戲"], ["pets", "寵物"], ["board", "輪播看板"]];
const CAT_NAME = Object.fromEntries(CATS.slice(1));
const STAR_AT = [1, 3, 10, 30, 100];   // launches on this PC needed for 1..5 stars

let catalog = [];
let st = null;               // launcher /status, or null when not reachable
let filter = "all";
let query = "";
let openId = null;
let shotIdx = 0;
const busy = {};             // app id -> label while a request is running
let msg = { id: null, text: "", err: false };
let cfg = null;              // settings being edited for an app made of pages: { id, data, ready, msg, err, can }

const $ = (id) => document.getElementById(id);
function el(tag, props, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (k === "class") n.className = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (v === true) n.setAttribute(k, "");
    else if (v !== false && v != null) n.setAttribute(k, v);
  }
  for (const c of kids.flat()) if (c != null) n.append(c.nodeType ? c : document.createTextNode(String(c)));
  return n;
}

async function api(path, body) {
  const opt = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const r = await fetch(API + path, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok || j.ok === false) throw new Error(j.error || ("HTTP " + r.status));
  return j;
}

async function poll() {
  try { st = await api("/status"); } catch { st = null; }
  render();
}

// ---------------------------------------------------------------- actions
async function act(app, kind) {
  busy[app.id] = kind === "run" ? "啟動中…" : kind === "stop" ? "停止中…" : "安裝中…";
  msg = { id: app.id, text: "", err: false };
  render();
  const call = async (path) => {                       // a launcher reads the catalog every few hours: if it has not heard of a new app yet, ask it to re-read and try again
    try { return await api(path, { id: app.id }); }
    catch (e) {
      if (!/unknown app/.test(e.message)) throw e;
      await api("/refresh", {});
      return await api(path, { id: app.id });
    }
  };
  try {
    if (kind === "run") { const r = await call("/run"); msg = { id: app.id, text: "已啟動 v" + r.version + "。看一下鍵盤螢幕。", err: false }; }
    else if (kind === "stop") { await api("/stop", {}); msg = { id: app.id, text: "已停止。", err: false }; }
    else if (kind === "install") { const r = await call("/install"); msg = { id: app.id, text: "已安裝 v" + r.version + "。", err: false }; }
    else if (kind === "remove") { await api("/remove", { id: app.id }); msg = { id: app.id, text: "已移除。", err: false }; }
  } catch (e) {
    msg = { id: app.id, text: "失敗：" + e.message, err: true };
  }
  delete busy[app.id];
  await poll();
}

// ---------------------------------------------------------------- rendering
function appState(app) {
  const installed = st && st.installed[app.id];
  return {
    installed,
    running: st && st.running === app.id,
    update: st && st.updates && st.updates.includes(app.id),
  };
}

function buttons(app, big) {
  const s = appState(app), b = busy[app.id];
  const off = !st || !!b;
  const list = [];
  if (s.running) list.push(el("button", { class: "btn primary", disabled: off, onclick: () => act(app, "stop") }, b || "停止"));
  else list.push(el("button", { class: "btn primary", disabled: off, title: st ? "" : "需要先啟動「啟動器」", onclick: () => act(app, "run") },
    b || (!st ? "需要啟動器" : s.installed ? "執行" : "安裝並執行")));
  if (s.update && !s.running) list.push(el("button", { class: "btn", disabled: off, onclick: () => act(app, "install") }, "更新到 v" + app.version));
  if (big && s.installed) list.push(el("button", { class: "btn", disabled: off, onclick: () => act(app, "remove") }, "移除"));
  return list;
}

function badges(app) {
  const s = appState(app), out = [];
  if (s.running) out.push(el("span", { class: "badge run" }, "執行中"));
  else if (s.installed) out.push(el("span", { class: "badge ok" }, "已安裝 v" + s.installed));
  if (s.update) out.push(el("span", { class: "badge up" }, "有更新"));
  if (app.network) out.push(el("span", { class: "badge" }, "需要網路"));
  out.push(el("span", { class: "badge" }, CAT_NAME[app.category] || app.category));
  if ((app.in_boards || []).length) out.push(el("span", { class: "badge board", title: "這個程式也是輪播看板的一頁" }, "輪播"));
  return out;
}

function rating(app) {
  if (!st || !st.launches) return null;        // no launcher, or one too old to count launches
  const n = st.launches[app.id] || 0;
  const stars = STAR_AT.filter((t) => n >= t).length;
  return el("div", { class: "rating", title: "依這台電腦的啟動次數評分：" + STAR_AT.join("、") + " 次以上為 1–5 顆星" },
    el("span", { class: "stars", role: "img", "aria-label": stars + " / 5 顆星" },
      el("span", { class: "lit" }, "★".repeat(stars)), "★".repeat(5 - stars)),
    el("span", {}, n ? "啟動 " + n + " 次" : "還沒啟動過"));
}

function renderGrid() {
  const grid = $("grid");
  grid.replaceChildren();
  const q = query.trim().toLowerCase();
  const apps = catalog.filter((a) => (filter === "all" || a.category === filter) &&
    (!q || [a.id, a.name.zh, a.name.en, a.tagline.zh, a.tagline.en, (a.in_boards || []).length ? "輪播 board" : ""].some((t) => (t || "").toLowerCase().includes(q))));
  $("none").hidden = apps.length > 0 || catalog.length === 0;
  for (const app of apps) {
    grid.append(el("article", { class: "card" },
      el("button", { class: "shot", type: "button", "aria-label": "查看 " + app.name.zh + " 的介紹", onclick: () => openDetail(app.id) },
        el("img", { src: app.shots[0], alt: app.name.zh + " 的螢幕畫面", loading: "lazy" })),
      el("div", { class: "info" },
        el("h3", {}, app.name.zh, el("span", { class: "ver" }, "v" + app.version)),
        rating(app),
        el("p", {}, app.tagline.zh),
        el("div", { class: "badges" }, badges(app)),
        el("div", { class: "row" }, buttons(app, false), el("button", { class: "btn", type: "button", onclick: () => openDetail(app.id) }, "介紹")))));
  }
}

function renderChips() {
  const nav = $("chips");
  const used = new Set(catalog.map((a) => a.category));      // no chip for a category without apps
  const extra = [...used].filter((k) => !CAT_NAME[k]).map((k) => [k, k]);   // a category this page does not know yet still gets its chip
  nav.replaceChildren(...CATS.concat(extra).filter(([k]) => k === "all" || used.has(k)).map(([k, label]) =>
    el("button", { class: "chip", type: "button", "aria-pressed": String(filter === k), onclick: () => { filter = k; render(); } }, label)));
}

function renderPill() {
  const pill = $("launcher-pill"), text = $("launcher-text");
  pill.classList.toggle("on", !!st); pill.classList.toggle("off", !st);
  text.textContent = st ? (st.running ? "啟動器已連線 · 執行中：" + (nameOf(st.running)) : "啟動器已連線") : "啟動器未連線";
  $("setup").hidden = !!st;
  const warn = $("warn");
  const problems = [];
  if (st && !st.rog_exe) problems.push("找不到 ROG MCP Service.exe：請先安裝 ROG MCP Service，程式才能把畫面送到鍵盤。");
  const su = (st && st.self_update) || {};
  pill.title = st && st.version ? "啟動器 v" + st.version : "";
  if (st && !st.version) problems.push(["這個啟動器是舊版，不會自己更新。重新下載 ",
    el("a", { href: $("dl-launcher").href, download: true }, "azoth_launcher.py"), " 並重新執行一次，之後它會自動更新。"]);
  if (su.pending) problems.push("啟動器已下載新版 v" + su.pending + "，" + (st.running ? "停止目前的程式後" : "幾秒內") + "會自動重新啟動。");
  if (su.error) problems.push("啟動器自動更新失敗（" + su.error + "），下次檢查時會再試。");
  if (st && st.catalog_error) problems.push("啟動器暫時抓不到最新目錄（" + st.catalog_error + "），先使用已安裝的版本。");
  if (st && st.last_exit != null && st.last_exit !== 0 && !st.running) problems.push("上一個程式結束了（代碼 " + st.last_exit + "）。打開該程式的介紹頁，展開「執行紀錄」看原因。");
  warn.hidden = problems.length === 0;
  warn.replaceChildren(...problems.map((p) => el("p", { style: "margin:4px 0" }, p)));
}

function nameOf(id) { const a = catalog.find((x) => x.id === id); return a ? a.name.zh : id; }

function renderDetail() {
  const app = catalog.find((a) => a.id === openId);
  if (!app) return;
  $("d-title").textContent = app.name.zh;
  $("d-en").textContent = app.name.en + " · v" + app.version;
  const stars = rating(app);
  $("d-rating").replaceChildren(...(stars ? [stars] : []));
  $("d-intro").textContent = app.intro.zh;
  $("d-img").src = app.shots[shotIdx]; $("d-img").alt = app.name.zh + " 的螢幕畫面 " + (shotIdx + 1);
  $("d-thumbs").replaceChildren(...(app.shots.length > 1 ? app.shots.map((s, i) =>
    el("button", { type: "button", "aria-current": String(i === shotIdx), "aria-label": "畫面 " + (i + 1), onclick: () => { shotIdx = i; renderDetail(); } },
      el("img", { src: s, alt: "" })) ) : []));
  $("d-keys").tBodies[0].replaceChildren(...app.keys.map(([k, v]) => el("tr", {}, el("td", {}, el("kbd", {}, k)), el("td", {}, v))));
  $("d-notes").textContent = (app.notes && app.notes.zh) || "";
  const inBoards = (app.in_boards || []).map(nameOf);
  $("d-meta").textContent = (inBoards.length ? "也收在輪播看板：" + inBoards.join("、") + " · " : "") +
    "大小 " + (app.size / 1024).toFixed(1) + " KB · sha256 " + app.sha256.slice(0, 12) + "…";
  $("d-actions").replaceChildren(...buttons(app, true));
  const m = $("d-msg");
  m.textContent = msg.id === app.id ? msg.text : ""; m.classList.toggle("err", msg.id === app.id && msg.err);
}

async function refreshLog() {
  if (!openId || !st || !$("d-logbox").open) return;
  try {
    const r = await fetch(API + "/log/" + openId);
    $("d-log").textContent = (await r.text()) || "（沒有紀錄）";
  } catch { /* launcher gone */ }
}

// ---------------------------------------------------------------- settings of an app made of pages (the carousel)
const DAYS = ["一", "二", "三", "四", "五", "六", "日"];
const SECS = [5, 10, 15, 20, 30, 60, 120, 300];
const canConfig = () => !!(st && (st.features || []).includes("config"));

function defaultConfig(app) {
  return { v: 1, mode: "auto", secs: 10, pages: app.pages.map((p) => ({ id: p.id, on: !!p.default, secs: 0 })), schedules: [],
    alerts: Object.fromEntries(app.pages.filter((p) => p.alert).map((p) => [p.id, p.alert.on !== false])),
    idle: { on: false, mins: 5, page: app.pages[0].id } };
}

// What was saved, fitted to the pages this version of the app has: unknown pages go, new ones are added switched off.
function mergeConfig(app, saved) {
  const d = defaultConfig(app), known = new Set(app.pages.map((p) => p.id));
  if (!saved || typeof saved !== "object") return d;
  if (saved.mode === "auto" || saved.mode === "manual") d.mode = saved.mode;
  if (Number.isInteger(saved.secs)) d.secs = saved.secs;
  const seen = new Set(), pages = [];
  for (const p of Array.isArray(saved.pages) ? saved.pages : []) {
    if (p && known.has(p.id) && !seen.has(p.id)) { seen.add(p.id); pages.push({ id: p.id, on: !!p.on, secs: Number.isInteger(p.secs) ? p.secs : 0 }); }
  }
  if (pages.some((p) => p.on)) d.pages = pages.concat(app.pages.filter((p) => !seen.has(p.id)).map((p) => ({ id: p.id, on: false, secs: 0 })));
  for (const s of Array.isArray(saved.schedules) ? saved.schedules : []) {
    if (!s || !Array.isArray(s.pages) || !/^\d\d:\d\d$/.test(s.from) || !/^\d\d:\d\d$/.test(s.to)) continue;
    d.schedules.push({ days: (Array.isArray(s.days) ? s.days : []).filter((x) => Number.isInteger(x) && x >= 0 && x <= 6),
      from: s.from, to: s.to, pages: s.pages.filter((i) => known.has(i)) });
  }
  if (saved.alerts && typeof saved.alerts === "object") for (const k of Object.keys(d.alerts)) if (k in saved.alerts) d.alerts[k] = !!saved.alerts[k];
  if (saved.idle && known.has(saved.idle.page)) d.idle = { on: !!saved.idle.on, mins: Number.isInteger(saved.idle.mins) ? saved.idle.mins : 5, page: saved.idle.page };
  return d;
}

async function loadConfig(app) {
  cfg = { id: app.id, data: defaultConfig(app), ready: false, msg: "", err: false, can: canConfig() };
  renderConfig();
  if (cfg.can) {
    try { const r = await api("/config/" + app.id); if (cfg && cfg.id === app.id) cfg.data = mergeConfig(app, r.config); } catch { /* keep the defaults */ }
  }
  if (cfg && cfg.id === app.id) { cfg.ready = true; renderConfig(); }
}

async function saveConfig(app) {
  const d = cfg.data, order = d.pages.map((p) => p.id);
  for (const s of d.schedules) s.pages.sort((a, b) => order.indexOf(a) - order.indexOf(b));
  try {
    await api("/config", { id: app.id, config: d });
    cfg.msg = "已儲存。輪播看板正在執行的話，一秒內就會套用。"; cfg.err = false;
  } catch (e) { cfg.msg = "儲存失敗：" + e.message; cfg.err = true; }
  renderConfig();
}

function pick(options, value, onchange, label) {
  const s = el("select", { "aria-label": label, onchange: (e) => onchange(e.target.value) },
    options.map(([v, t]) => el("option", { value: v, selected: String(v) === String(value) }, t)));
  s.value = String(value);
  return s;
}

function renderConfig() {
  const box = $("d-config"), app = catalog.find((a) => a.id === openId);
  if (app && app.options && !app.pages) { renderOptions(app, box); return; }
  if (!app || !app.pages || !cfg || cfg.id !== app.id) { box.hidden = true; box.replaceChildren(); return; }
  box.hidden = false;
  const d = cfg.data, name = (id) => (app.pages.find((p) => p.id === id) || { name: { zh: id } }).name.zh;
  const edit = (fn) => () => { fn(); cfg.msg = ""; renderConfig(); };
  const kids = [el("h3", {}, "輪播設定"), el("p", { class: "fine" }, "選擇要輪流顯示的頁面和換頁規則。規則由強到弱：釘住（F6）、事件插播、閒置、時段、定時輪播。")];
  if (!st) kids.push(el("p", { class: "msg err" }, "啟動器未連線：可以先看選項，連線後才能儲存。"));
  else if (!cfg.can) kids.push(el("p", { class: "msg err" }, "這個啟動器還不支援儲存設定。它會自動更新到新版；更新後重新打開這個介紹頁。"));

  kids.push(el("h4", {}, "頁面與順序"));
  kids.push(el("ul", { class: "cfg-pages" }, d.pages.map((p, i) => {
    const meta = app.pages.find((x) => x.id === p.id);
    return el("li", { class: "cfg-page" + (p.on ? "" : " off") },
      el("input", { type: "checkbox", checked: p.on, "aria-label": "顯示 " + name(p.id), onchange: edit(() => { p.on = !p.on; }) }),
      el("img", { src: meta.shot, alt: "", loading: "lazy" }),
      el("span", { class: "nm" }, name(p.id)),
      pick([[0, "預設秒數"]].concat(SECS.map((n) => [n, n + " 秒"])), p.secs, (v) => { p.secs = Number(v); cfg.msg = ""; }, name(p.id) + " 停留秒數"),
      el("span", { class: "cfg-move" },
        el("button", { class: "mini", type: "button", disabled: i === 0, "aria-label": name(p.id) + " 往前", onclick: edit(() => { d.pages.splice(i - 1, 0, d.pages.splice(i, 1)[0]); }) }, "↑"),
        el("button", { class: "mini", type: "button", disabled: i === d.pages.length - 1, "aria-label": name(p.id) + " 往後", onclick: edit(() => { d.pages.splice(i + 1, 0, d.pages.splice(i, 1)[0]); }) }, "↓")));
  })));

  kids.push(el("h4", {}, "定時輪播"));
  kids.push(el("ul", { class: "cfg-list" },
    el("li", {}, el("span", {}, "換頁方式"), el("span", { class: "seg", role: "group", "aria-label": "換頁方式" },
      el("button", { type: "button", "aria-pressed": String(d.mode === "auto"), onclick: edit(() => { d.mode = "auto"; }) }, "自動換頁"),
      el("button", { type: "button", "aria-pressed": String(d.mode === "manual"), onclick: edit(() => { d.mode = "manual"; }) }, "只用按鍵（F7／F8）"))),
    el("li", {}, el("span", {}, "預設每頁停留"),
      pick(SECS.map((n) => [n, n + " 秒"]), d.secs, (v) => { d.secs = Number(v); cfg.msg = ""; }, "預設停留秒數"))));

  kids.push(el("h4", {}, "依時段"));
  kids.push(el("p", { class: "fine" }, "符合的時段只播那一組頁面；結束時間早於開始時間代表跨過午夜。都不符合時播上面勾選的頁面。"));
  d.schedules.forEach((s, si) => {
    kids.push(el("div", { class: "cfg-rule" },
      el("div", { class: "cfg-row" },
        el("span", { class: "cfg-tags", role: "group", "aria-label": "星期" }, DAYS.map((t, k) =>
          el("button", { class: "mini", type: "button", "aria-pressed": String(s.days.includes(k)), "aria-label": "星期" + t,
            onclick: edit(() => { s.days = s.days.includes(k) ? s.days.filter((x) => x !== k) : s.days.concat(k).sort(); }) }, t))),
        el("label", {}, "從", el("input", { type: "time", value: s.from, onchange: (e) => { s.from = e.target.value || s.from; cfg.msg = ""; } })),
        el("label", {}, "到", el("input", { type: "time", value: s.to, onchange: (e) => { s.to = e.target.value || s.to; cfg.msg = ""; } })),
        el("button", { class: "mini del", type: "button", onclick: edit(() => { d.schedules.splice(si, 1); }) }, "刪除")),
      el("div", { class: "cfg-tags", role: "group", "aria-label": "這個時段的頁面" }, d.pages.map((p) =>
        el("button", { class: "mini", type: "button", "aria-pressed": String(s.pages.includes(p.id)),
          onclick: edit(() => { s.pages = s.pages.includes(p.id) ? s.pages.filter((x) => x !== p.id) : s.pages.concat(p.id); }) }, name(p.id))))));
  });
  kids.push(el("button", { class: "btn", type: "button", disabled: d.schedules.length >= 12,
    onclick: edit(() => { d.schedules.push({ days: [0, 1, 2, 3, 4], from: "09:00", to: "18:00", pages: d.pages.filter((p) => p.on).map((p) => p.id) }); }) }, "新增時段"));

  const alertPages = app.pages.filter((p) => p.alert);
  if (alertPages.length) {
    kids.push(el("h4", {}, "事件插播"));
    kids.push(el("p", { class: "fine" }, "事情發生時自動跳到那一頁並停住，結束後回到原本的輪播；按 F7 或 F8 可以略過。沒有勾選顯示的頁面也會在背景執行。"));
    kids.push(el("ul", { class: "cfg-list" }, alertPages.map((p) => el("li", {}, el("span", {}, p.alert.zh),
      el("input", { type: "checkbox", "aria-label": p.alert.zh, checked: !!d.alerts[p.id], onchange: edit(() => { d.alerts[p.id] = !d.alerts[p.id]; }) })))));
  }

  kids.push(el("h4", {}, "閒置規則"));
  kids.push(el("ul", { class: "cfg-list" },
    el("li", {}, el("span", {}, "鍵盤閒置時停在指定頁面"),
      el("input", { type: "checkbox", "aria-label": "啟用閒置規則", checked: d.idle.on, onchange: edit(() => { d.idle.on = !d.idle.on; }) })),
    el("li", {}, el("span", {}, "沒有按鍵超過"),
      pick([1, 2, 5, 10, 15, 30, 60].map((n) => [n, n + " 分鐘"]), d.idle.mins, (v) => { d.idle.mins = Number(v); cfg.msg = ""; }, "閒置分鐘數")),
    el("li", {}, el("span", {}, "停在"),
      pick(app.pages.map((p) => [p.id, p.name.zh]), d.idle.page, (v) => { d.idle.page = v; cfg.msg = ""; }, "閒置時的頁面"))));

  const none = !d.pages.some((p) => p.on);
  kids.push(el("div", { class: "cfg-save" },
    el("button", { class: "btn primary", type: "button", disabled: !cfg.can || !cfg.ready || none, onclick: () => saveConfig(app) }, "儲存設定"),
    el("button", { class: "btn", type: "button", onclick: edit(() => { cfg.data = defaultConfig(app); }) }, "恢復預設"),
    el("span", { class: "msg" + (cfg.err ? " err" : ""), role: "status" }, none ? "至少要勾選一個頁面。" : cfg.msg)));
  box.replaceChildren(...kids);
}

// ---------------------------------------------------------------- settings of an ordinary app, described by its app.json "options"
// Each option: {key, type: "text" | "lines" | "choice" | "number" | "bool", label: {zh, en}, help?: {zh, en}, default?,
// choices?: [[value, label], ...], min?, max?, secret?}. Saved as one JSON object in the app's config.json.
function defaultOptions(app) {
  return Object.fromEntries(app.options.map((o) => [o.key, o.default !== undefined ? o.default :
    o.type === "lines" ? [] : o.type === "bool" ? false : o.type === "number" ? (o.min || 0) : ""]));
}

function mergeOptions(app, saved) {
  const d = defaultOptions(app);
  if (!saved || typeof saved !== "object") return d;
  for (const o of app.options) {
    const v = saved[o.key];
    if (o.type === "lines" && Array.isArray(v)) d[o.key] = v.filter((x) => typeof x === "string").map((x) => x.slice(0, 200)).slice(0, o.max || 50);
    else if (o.type === "text" && typeof v === "string") d[o.key] = v.slice(0, 500);
    else if (o.type === "bool" && typeof v === "boolean") d[o.key] = v;
    else if (o.type === "number" && Number.isFinite(v)) d[o.key] = Math.min(o.max ?? v, Math.max(o.min ?? v, v));
    else if (o.type === "choice" && (o.choices || []).some(([c]) => c === v)) d[o.key] = v;
  }
  return d;
}

async function loadOptions(app) {
  cfg = { id: app.id, data: defaultOptions(app), ready: false, msg: "", err: false, can: canConfig() };
  renderConfig();
  if (cfg.can) {
    try { const r = await api("/config/" + app.id); if (cfg && cfg.id === app.id) cfg.data = mergeOptions(app, r.config); } catch { /* keep the defaults */ }
  }
  if (cfg && cfg.id === app.id) { cfg.ready = true; renderConfig(); }
}

async function saveOptions(app) {
  try {
    await api("/config", { id: app.id, config: cfg.data });
    cfg.msg = "已儲存。程式正在執行的話，幾秒內就會套用。"; cfg.err = false;
  } catch (e) { cfg.msg = "儲存失敗：" + e.message; cfg.err = true; }
  renderConfig();
}

function renderOptions(app, box) {
  if (!cfg || cfg.id !== app.id) { box.hidden = true; box.replaceChildren(); return; }
  box.hidden = false;
  const d = cfg.data, set = (k, v) => { d[k] = v; cfg.msg = ""; };
  const kids = [el("h3", {}, "程式設定"), el("p", { class: "fine" }, "設定會存在這台電腦上這個程式的資料夾裡，不會上傳。")];
  if (!st) kids.push(el("p", { class: "msg err" }, "啟動器未連線：可以先看選項，連線後才能儲存。"));
  else if (!cfg.can) kids.push(el("p", { class: "msg err" }, "這個啟動器還不支援儲存設定。它會自動更新到新版；更新後重新打開這個介紹頁。"));
  kids.push(el("ul", { class: "cfg-list" }, app.options.map((o) => {
    const label = (o.label && o.label.zh) || o.key, v = d[o.key];
    let input;
    if (o.type === "lines") {
      input = el("textarea", { rows: 4, "aria-label": label, spellcheck: "false",
        onchange: (e) => set(o.key, e.target.value.split("\n").map((x) => x.trim()).filter(Boolean).slice(0, o.max || 50)) });
      input.value = v.join("\n");
    } else if (o.type === "choice") {
      input = pick(o.choices, v, (x) => set(o.key, (o.choices.find(([c]) => String(c) === x) || [x])[0]), label);
    } else if (o.type === "bool") {
      input = el("input", { type: "checkbox", "aria-label": label, checked: !!v, onchange: (e) => set(o.key, e.target.checked) });
    } else if (o.type === "number") {
      input = el("input", { type: "number", "aria-label": label, value: v, min: o.min, max: o.max,
        onchange: (e) => { const n = Number(e.target.value); if (Number.isFinite(n)) set(o.key, n); } });
    } else {
      input = el("input", { type: o.secret ? "password" : "text", "aria-label": label, value: v, autocomplete: "off", spellcheck: "false",
        onchange: (e) => set(o.key, e.target.value.trim()) });
    }
    const wide = o.type === "lines" || o.type === "text";
    return el("li", { class: wide ? "wide" : "" },
      el("span", {}, label, o.help && o.help.zh ? el("span", { class: "fine help" }, o.help.zh) : ""), input);
  })));
  kids.push(el("div", { class: "cfg-save" },
    el("button", { class: "btn primary", type: "button", disabled: !cfg.can || !cfg.ready, onclick: () => saveOptions(app) }, "儲存設定"),
    el("button", { class: "btn", type: "button", onclick: () => { cfg.data = defaultOptions(app); cfg.msg = ""; renderConfig(); } }, "恢復預設"),
    el("span", { class: "msg" + (cfg.err ? " err" : ""), role: "status" }, cfg.msg)));
  box.replaceChildren(...kids);
}

function render() {
  renderChips(); renderPill(); renderGrid();
  if ($("dlg").open) {
    renderDetail();
    if (cfg && cfg.can !== canConfig()) {                                                       // the launcher came or went
      const a = catalog.find((x) => x.id === cfg.id);
      if (a && a.pages) loadConfig(a); else if (a && a.options) loadOptions(a);
    }
  }
}

function openDetail(id) {
  openId = id; shotIdx = 0;
  const app = catalog.find((a) => a.id === id);
  cfg = null;
  if (app && app.pages) loadConfig(app); else if (app && app.options) loadOptions(app); else renderConfig();
  renderDetail();
  $("dlg").showModal();
  history.replaceState(null, "", "#" + id);
}

// ---------------------------------------------------------------- start
$("d-close").addEventListener("click", () => $("dlg").close());
$("dlg").addEventListener("click", (e) => { if (e.target === $("dlg")) $("dlg").close(); });
$("dlg").addEventListener("close", () => { openId = null; cfg = null; history.replaceState(null, "", location.pathname); });
$("d-logbox").addEventListener("toggle", refreshLog);
$("launcher-pill").addEventListener("click", poll);
$("q").addEventListener("input", (e) => { query = e.target.value; renderGrid(); });

(async function init() {
  try {
    const r = await fetch("catalog.json", { cache: "no-cache" });
    catalog = (await r.json()).apps;
  } catch { $("empty").hidden = false; }
  render();
  await poll();
  const hash = location.hash.slice(1);
  if (hash && catalog.some((a) => a.id === hash)) openDetail(hash);
  setInterval(poll, 2500);
  setInterval(refreshLog, 3000);
})();
