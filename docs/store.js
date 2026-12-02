"use strict";
const API = "http://127.0.0.1:47321";
const CATS = [["all", "全部"], ["time", "時間"], ["weather", "天氣"], ["finance", "金融"], ["system", "電腦"],
  ["focus", "效率"], ["info", "資訊"], ["dev", "開發"], ["tools", "工具"], ["games", "遊戲"], ["pets", "寵物"]];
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
  try {
    if (kind === "run") { const r = await api("/run", { id: app.id }); msg = { id: app.id, text: "已啟動 v" + r.version + "。看一下鍵盤螢幕。", err: false }; }
    else if (kind === "stop") { await api("/stop", {}); msg = { id: app.id, text: "已停止。", err: false }; }
    else if (kind === "install") { const r = await api("/install", { id: app.id }); msg = { id: app.id, text: "已安裝 v" + r.version + "。", err: false }; }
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
    (!q || [a.id, a.name.zh, a.name.en, a.tagline.zh, a.tagline.en].some((t) => (t || "").toLowerCase().includes(q))));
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
  nav.replaceChildren(...CATS.filter(([k]) => k === "all" || used.has(k)).map(([k, label]) =>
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
  $("d-meta").textContent = "大小 " + (app.size / 1024).toFixed(1) + " KB · sha256 " + app.sha256.slice(0, 12) + "…";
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

function render() { renderChips(); renderPill(); renderGrid(); if ($("dlg").open) renderDetail(); }

function openDetail(id) {
  openId = id; shotIdx = 0;
  renderDetail();
  $("dlg").showModal();
  history.replaceState(null, "", "#" + id);
}

// ---------------------------------------------------------------- start
$("d-close").addEventListener("click", () => $("dlg").close());
$("dlg").addEventListener("click", (e) => { if (e.target === $("dlg")) $("dlg").close(); });
$("dlg").addEventListener("close", () => { openId = null; history.replaceState(null, "", location.pathname); });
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
