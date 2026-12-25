"use strict";
const API = "http://127.0.0.1:47321";
const CATS = [["all", "全部"], ["time", "時間"], ["weather", "天氣"], ["finance", "金融"], ["system", "電腦"],
  ["focus", "效率"], ["info", "資訊"], ["dev", "開發"], ["tools", "工具"], ["games", "遊戲"], ["pets", "寵物"], ["art", "視覺藝術"],
  ["board", "輪播看板"]];
const CAT_NAME = Object.fromEntries(CATS.slice(1));
const STAR_AT = [1, 3, 10, 30, 100];   // launches on this PC needed for 1..5 stars

let catalog = [];
const byId = new Map();
let collections = [];        // [{id, name, tagline, apps: [ids that exist]}]
let st = null;               // launcher /status, or null when not reachable
let filter = "all";
let query = "";
let col = null;              // id of the collection being listed
let view = "cards";          // "cards" | "list" | "wall"
let openId = null;
let shotSel = 0;             // "demo" or the index of a still shot, in the detail dialog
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
const catName = (k) => CAT_NAME[k] || k;
const saved = (k) => { try { return localStorage.getItem(k); } catch { return null; } };
const save = (k, v) => { try { localStorage.setItem(k, v); } catch { /* private window */ } };

// ---------------------------------------------------------------- animation: only screens that can be seen play
const reduceMQ = window.matchMedia("(prefers-reduced-motion: reduce)");
let motionPref = saved("azoth.motion");                                   // "on" | "off" | null = follow the system
const motion = () => (motionPref ? motionPref === "on" : !reduceMQ.matches);
const watched = new Set();
const deadDemos = new Set();                                              // demo files that failed to load
const demoOf = (app) => (app.demo && !deadDemos.has(app.demo) ? app.demo : null);
const topModal = () => ($("dlg").open ? $("dlg") : $("show").open ? $("show") : null);

function paint(img) {
  const demo = img.dataset.demo, modal = topModal();
  const play = demo && !deadDemos.has(demo) && motion() && img.dataset.vis === "1" && !document.hidden && (!modal || modal.contains(img));
  const want = play ? demo : img.dataset.still;
  if (img.getAttribute("src") !== want) img.src = want;
}
const io = new IntersectionObserver((entries) => {
  for (const e of entries) { e.target.dataset.vis = e.isIntersecting ? "1" : "0"; paint(e.target); }
}, { rootMargin: "80px" });
const repaint = () => watched.forEach(paint);
function unwatch(box) {
  for (const img of box.querySelectorAll("img[data-still]")) { io.unobserve(img); watched.delete(img); }
}
function onBroken(e) {                                                    // a demo that does not load: keep the still shot
  const img = e.target;
  if (img.dataset.demo && img.getAttribute("src") === img.dataset.demo) { deadDemos.add(img.dataset.demo); img.src = img.dataset.still; }
}

// A screen drawn inside the frame of the keyboard's display. size: xs | sm | md | lg | xl
function screen(app, size, opts = {}) {
  const still = opts.still || app.shots[0], anim = opts.animate && demoOf(app);
  const img = el("img", { src: anim || still, alt: opts.alt || "", loading: opts.eager ? "eager" : "lazy", decoding: "async",
    width: 320, height: 172, onerror: onBroken });
  if (anim) { img.dataset.still = still; img.dataset.demo = anim; }         // plays without being watched (the showcase stage)
  if (!opts.fixed) {
    img.dataset.still = still;
    if (app.demo && !opts.still) img.dataset.demo = app.demo;
    watched.add(img); io.observe(img);
  }
  return el("span", { class: "kb kb-" + size }, el("span", { class: "glass" }, img));
}

// ---------------------------------------------------------------- keys drawn as keycaps
// "INS＋→／INS＋3" -> [{caps: ["INS", "→"]}, {caps: ["INS", "3"]}]; sentences stay sentences.
function parseKeys(text) {
  if (/任何|不需要/.test(text)) return [{ text }];
  const notes = [];
  const bare = text.replace(/（[^（）]*）|\([^()]*[一-鿿][^()]*\)/g, (m) => { notes.push(m); return ""; }).trim();
  const tokens = bare.split(/\s+/);
  let out;
  if (!/INS|F\d/.test(bare) && !/[一-鿿]/.test(bare) && tokens.length >= 5 && tokens.every((t) => t.length <= 3)) {
    out = tokens.map((t) => ({ caps: [t], tight: true }));                 // a row of characters, e.g. "0–9 . + - * /"
  } else {
    out = [];
    for (const alt of bare.split(/\s*／\s*|\s+\/\s+|\s*、\s*|\s*或\s*/).filter(Boolean)) {
      const bits = alt.split(/\s+/);
      if (bits.length > 1 && bits.every((b) => b.length === 1)) out.push(...bits.map((b) => ({ caps: [b], tight: true })));
      else out.push({ caps: alt.length === 1 ? [alt] : alt.split(/\s*[＋+]\s*/).filter(Boolean) });
    }
  }
  if (notes.length) out.push({ text: notes.join("") });
  return out.length ? out : [{ text }];
}

function keycaps(text) {
  const box = el("span", { class: "keys", "aria-label": text, role: "img" });
  parseKeys(text).forEach((alt, i, all) => {
    if (alt.text) { box.append(el("span", { class: "key-note" }, alt.text)); return; }
    if (i > 0 && !(alt.tight && all[i - 1].tight)) box.append(el("span", { class: "or" }, "／"));
    const combo = el("span", { class: "combo" });
    alt.caps.forEach((c, j) => {
      if (j > 0) combo.append(el("span", { class: "plus" }, "＋"));
      combo.append(el("kbd", { class: c.length > 3 ? "wide" : "" }, c));
    });
    box.append(combo);
  });
  return box;
}

// ---------------------------------------------------------------- the corner of a keyboard that lights the keys an app uses
const DECK_ROWS = [
  [["Esc"], ["F9"], ["F10"], ["F11"], ["F12"], ["INS"]],
  [["1"], ["2"], ["3"], ["Backspace", 2, "⌫"], ["↑"]],
  [["Space", 1.5], ["Enter", 1.5], ["←"], ["↓"], ["→"]],
];
function usedKeys(app) {
  const used = new Set();
  const add = (c) => {
    if (c === "方向鍵") ["←", "↑", "↓", "→"].forEach((k) => used.add(k));
    else if (/^空[白格]鍵?$/.test(c)) used.add("SPACE");
    else if (/^F9[–-]F1[12]$/.test(c)) ["F9", "F10", "F11", c.slice(-3)].forEach((k) => used.add(k.toUpperCase()));
    else used.add(c.toUpperCase());
  };
  for (const [k] of app.keys) for (const alt of parseKeys(k)) (alt.caps || []).forEach(add);
  return used;
}
function makeDeck() {
  const holder = el("div", { class: "deck-screen" }), keys = [];
  const node = el("div", { class: "deck" }, holder, el("div", { class: "deck-keys", "aria-hidden": "true" }, DECK_ROWS.map((row) =>
    el("div", { class: "deck-row" }, row.map(([name, w, label]) => {
      const k = el("span", { class: "cap", style: "flex-grow:" + (w || 1) }, label || (name === "INS" ? "Ins" : name));
      keys.push([name.toUpperCase(), k]);
      return k;
    })))));
  return { node, holder, light(app) { const used = usedKeys(app); for (const [name, k] of keys) k.classList.toggle("lit", used.has(name)); } };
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
// everything about an app that can change while the page is open: redraw only when this changes
function stateSig(app) {
  const s = appState(app);
  return JSON.stringify([!!st, s.installed || "", !!s.running, !!s.update, busy[app.id] || "",
    st && st.launches ? st.launches[app.id] || 0 : -1]);
}
// replace the buttons of a row without dropping the keyboard focus
function refill(box, kids) {
  let at = [...box.children].indexOf(document.activeElement);
  const lost = [null, document.body, $("dlg")].includes(document.activeElement);
  if (at < 0 && lost && box.dataset.refocus) at = Number(box.dataset.refocus);
  delete box.dataset.refocus;
  box.replaceChildren(...kids);
  const n = at >= 0 && (box.children[at] || box.lastElementChild);
  if (!n) return;
  if (n.disabled) box.dataset.refocus = at;                 // cannot be focused yet: give it back on the next redraw
  else n.focus({ preventScroll: true });
}

function buttons(app, big) {
  const s = appState(app), b = busy[app.id];
  const off = !st || !!b;
  const list = [];
  if (s.running) list.push(el("button", { class: "btn primary", type: "button", disabled: off, onclick: () => act(app, "stop") }, b || "停止"));
  else list.push(el("button", { class: "btn primary", type: "button", disabled: off, title: st ? "" : "需要先啟動「啟動器」", onclick: () => act(app, "run") },
    b || (!st ? "需要啟動器" : s.installed ? "執行" : "安裝並執行")));
  if (s.update && !s.running) list.push(el("button", { class: "btn", type: "button", disabled: off, onclick: () => act(app, "install") }, "更新到 v" + app.version));
  if (big && s.installed) list.push(el("button", { class: "btn", type: "button", disabled: off, onclick: () => act(app, "remove") }, "移除"));
  return list;
}

function badges(app) {
  const s = appState(app), out = [];
  if (s.running) out.push(el("span", { class: "badge run" }, "執行中"));
  else if (s.installed) out.push(el("span", { class: "badge ok" }, "已安裝 v" + s.installed));
  if (s.update) out.push(el("span", { class: "badge up" }, "有更新"));
  if (app.network) out.push(el("span", { class: "badge" }, "需要網路"));
  out.push(el("span", { class: "badge" }, catName(app.category)));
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

// ---------------------------------------------------------------- the list of apps: cards, rows or a wall of screens
const cards = new Map(), wallTiles = new Map();
let gridKey = "";

function visibleApps() {
  const q = query.trim().toLowerCase();
  const c = col && collections.find((x) => x.id === col);
  const pool = c ? c.apps.map((id) => byId.get(id)) : catalog.filter((a) => filter === "all" || a.category === filter);
  if (!q) return pool;
  return pool.filter((a) => [a.id, a.name.zh, a.name.en, a.tagline.zh, a.tagline.en, catName(a.category),
    (a.in_boards || []).length ? "輪播 board" : ""].some((t) => (t || "").toLowerCase().includes(q)));
}

function makeCard(app) {
  const rate = el("div", { class: "rate" }), badgeBox = el("div", { class: "badges" }), row = el("div", { class: "row" });
  const node = el("article", { class: "card" },
    el("button", { class: "shot", type: "button", "aria-label": "查看 " + app.name.zh + " 的介紹", onclick: () => openDetail(app.id) },
      screen(app, "md", { alt: app.name.zh + " 的螢幕畫面" })),
    el("div", { class: "info" },
      el("h3", {}, app.name.zh, el("span", { class: "ver" }, "v" + app.version)),
      rate,
      el("p", {}, app.tagline.zh),
      badgeBox, row));
  return { node, rate, badgeBox, row, sig: null };
}
function updateCard(app, c) {
  const sig = stateSig(app);
  if (sig === c.sig) return;
  c.sig = sig;
  c.node.classList.toggle("running", !!appState(app).running);
  const stars = rating(app);
  c.rate.replaceChildren(...(stars ? [stars] : []));
  c.badgeBox.replaceChildren(...badges(app));
  refill(c.row, buttons(app, false).concat(el("button", { class: "btn", type: "button", onclick: () => openDetail(app.id) }, "介紹")));
}

function wallTile(app) {
  return el("button", { class: "brick", type: "button", title: app.tagline.zh, "aria-label": app.name.zh + "：" + app.tagline.zh,
    onclick: () => openDetail(app.id) },
    screen(app, "sm"), el("span", { class: "brick-name" }, app.name.zh));
}

const atHome = () => view === "cards" && filter === "all" && !col && !query.trim();

function renderGrid() {
  const grid = $("grid"), list = visibleApps();
  $("home").hidden = !atHome() || catalog.length === 0;
  $("none").hidden = list.length > 0 || catalog.length === 0;
  $("list-head").hidden = catalog.length === 0;
  $("list-title").textContent = col ? "合集裡的程式" : query.trim() ? "搜尋結果" : filter !== "all" ? catName(filter) : "全部程式";
  const count = list.length + " 個";
  if ($("count").textContent !== count) $("count").textContent = count;
  const here = col ? "合集" : query.trim() ? "搜尋" : filter !== "all" ? catName(filter) : view === "list" ? "清單" : view === "wall" ? "螢幕牆" : "首頁";
  if ($("crumb").textContent !== here) $("crumb").textContent = here;
  const wall = view === "wall";
  const nodes = list.map((app) => {
    if (wall) {
      if (!wallTiles.has(app.id)) wallTiles.set(app.id, wallTile(app));
      return wallTiles.get(app.id);
    }
    if (!cards.has(app.id)) cards.set(app.id, makeCard(app));
    const c = cards.get(app.id);
    updateCard(app, c);
    return c.node;
  });
  const key = view + " " + list.map((a) => a.id).join(",");
  if (key !== gridKey) {
    gridKey = key;
    grid.className = "grid " + view;
    grid.replaceChildren(...nodes);
  }
}

let chipsKey = "";
function renderChips() {
  const nav = $("chips");
  const used = new Set(catalog.map((a) => a.category));      // no chip for a category without apps
  const extra = [...used].filter((k) => !CAT_NAME[k]).map((k) => [k, k]);   // a category this page does not know yet still gets its chip
  const items = CATS.concat(extra).filter(([k]) => k === "all" || used.has(k));
  const key = items.map(([k]) => k).join(",");
  if (key !== chipsKey) {
    chipsKey = key;
    nav.replaceChildren(...items.map(([k, label]) =>
      el("button", { class: "chip", type: "button", "data-cat": k, "data-count": k === "all" ? catalog.length : catalog.filter((a) => a.category === k).length,
        onclick: () => chooseCategory(k) }, label)));
  }
  for (const b of nav.children) b.setAttribute("aria-pressed", String(!col && filter === b.dataset.cat));
  renderColNav();
}
let shownCol = null;
function renderColNav() {
  const nav = $("colnav");
  if (nav.children.length !== collections.length) {
    nav.replaceChildren(...collections.map((c) => el("a", { class: "col-link", href: "#collection=" + c.id, "data-col": c.id, "data-count": c.apps.length }, c.name.zh)));
    $("col-title").hidden = collections.length === 0;
  }
  for (const a of nav.children) {
    if (col === a.dataset.col) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  }
  if (col === shownCol) return;                              // on a phone the list is a strip: bring the open one into it
  shownCol = col;
  const on = nav.querySelector("[aria-current]");
  if (on) nav.scrollLeft += on.getBoundingClientRect().left - nav.getBoundingClientRect().left - (nav.clientWidth - on.offsetWidth) / 2;
}
function chooseCategory(k) {
  filter = k; col = null;
  setHash(viewHash());
  render();
  window.scrollTo(0, 0);                                     // the side rail stays on screen while the list is scrolled
}

let pillKey = "";
function renderPill() {
  const key = JSON.stringify(st ? [st.running, st.version, st.rog_exe, st.self_update, st.catalog_error, st.last_exit] : null) + catalog.length;
  if (key === pillKey) return;
  pillKey = key;
  const pill = $("launcher-pill"), text = $("launcher-text");
  pill.classList.toggle("on", !!st); pill.classList.toggle("off", !st);
  text.textContent = st ? (st.running ? "啟動器已連線 · 執行中：" + (nameOf(st.running)) : "啟動器已連線") : "啟動器未連線";
  $("setup").hidden = !!st;
  const warn = $("warn");
  const problems = [];
  if (st && !st.rog_exe) problems.push("找不到 ROG MCP Service.exe：請先安裝 ROG MCP Service，程式才能把畫面送到鍵盤。");
  const su = (st && st.self_update) || {};
  pill.title = st && st.version ? "啟動器 v" + st.version : text.textContent;
  pill.setAttribute("aria-label", text.textContent);
  if (st && !st.version) problems.push(["這個啟動器是舊版，不會自己更新。重新下載 ",
    el("a", { href: $("dl-launcher").href, download: true }, "azoth_launcher.py"), " 並重新執行一次，之後它會自動更新。"]);
  if (su.pending) problems.push("啟動器已下載新版 v" + su.pending + "，" + (st.running ? "停止目前的程式後" : "幾秒內") + "會自動重新啟動。");
  if (su.error) problems.push("啟動器自動更新失敗（" + su.error + "），下次檢查時會再試。");
  if (st && st.catalog_error) problems.push("啟動器暫時抓不到最新目錄（" + st.catalog_error + "），先使用已安裝的版本。");
  if (st && st.last_exit != null && st.last_exit !== 0 && !st.running) problems.push("上一個程式結束了（代碼 " + st.last_exit + "）。打開該程式的介紹頁，展開「執行紀錄」看原因。");
  warn.hidden = problems.length === 0;
  warn.replaceChildren(...problems.map((p) => el("p", { style: "margin:4px 0" }, p)));
}

function nameOf(id) { const a = byId.get(id); return a ? a.name.zh : id; }

// ---------------------------------------------------------------- links
function viewHash() { return col ? "#collection=" + col : view !== "cards" ? "#" + view : ""; }
function setHash(hash) { history.replaceState(null, "", hash || location.pathname + location.search); }
const linkTo = (hash) => location.origin + location.pathname + location.search + hash;

async function copyLink(button, hash) {
  const url = linkTo(hash), was = button.textContent;
  try { await navigator.clipboard.writeText(url); }
  catch { window.prompt("複製這個連結", url); return; }
  if (button.dataset.busy) return;
  button.dataset.busy = "1";
  button.textContent = "已複製連結";
  $("count").textContent = "已複製連結";
  setTimeout(() => { button.textContent = was; delete button.dataset.busy; renderGrid(); }, 1600);
}

// ---------------------------------------------------------------- home: a featured carousel, then a card track per collection
const hero = { list: [], i: 0, playing: false, secs: 0, hover: false, seen: true, deck: null };

function shuffled(a) {
  const out = a.slice();
  for (let i = out.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [out[i], out[j]] = [out[j], out[i]]; }
  return out;
}

function makeHero() {
  const picks = collections.find((c) => c.id === "featured");          // the hand-picked list leads, when there is one
  let ids = (picks ? picks.apps : [...new Set(collections.flatMap((c) => c.apps.slice(0, 2)))]).slice(0, 10);
  if (ids.length < 4) ids = ids.concat(shuffled(catalog).map((a) => a.id).filter((id) => !ids.includes(id))).slice(0, 8);
  hero.list = ids; hero.i = 0; hero.playing = motion();
  hero.deck = makeDeck();
  // the dimmed neighbours are for the mouse and finger; the keyboard has the arrows and the dots
  const peek = (side, dir) => el("button", { class: "peek " + side, id: "hero-peek-" + side, type: "button", tabindex: "-1", "aria-hidden": "true",
    onclick: () => setHero(hero.i + dir) });
  const box = el("section", { class: "hero", "aria-roledescription": "輪播", "aria-label": "精選程式" },
    el("p", { class: "eyebrow" }, "精選示範 · 共 " + catalog.length + " 個程式"),
    el("div", { class: "car" },
      peek("prev", -1),
      el("div", { class: "feature" },
        el("div", { class: "hero-scene" }, hero.deck.node),
        el("div", { class: "hero-text" },
          el("div", { id: "hero-words" }),
          el("div", { class: "hero-actions" },
            el("button", { class: "btn primary", type: "button", onclick: () => openDetail(hero.list[hero.i]) }, "看介紹"),
            el("button", { class: "btn", type: "button", onclick: () => openShow("all", hero.list[hero.i]) }, "全螢幕展示")))),
      peek("next", 1),
      el("button", { class: "car-arrow prev", type: "button", "aria-label": "上一個精選", onclick: () => setHero(hero.i - 1) }, "‹"),
      el("button", { class: "car-arrow next", type: "button", "aria-label": "下一個精選", onclick: () => setHero(hero.i + 1) }, "›")),
    el("div", { class: "hero-nav" },
      el("button", { class: "step", id: "hero-toggle", type: "button", onclick: () => { hero.playing = !hero.playing; heroToggle(); } }),
      el("div", { id: "hero-dots", class: "dots", role: "group", "aria-label": "選擇精選程式" }, hero.list.map((id, i) =>
        el("button", { class: "dot-btn", type: "button", "aria-label": "第 " + (i + 1) + " 個精選：" + byId.get(id).name.zh, onclick: () => setHero(i) }))),
      el("span", { id: "hero-pos", class: "fine" })));
  box.addEventListener("pointerenter", (e) => { if (e.pointerType === "mouse") hero.hover = true; });
  box.addEventListener("pointerleave", () => { hero.hover = false; });
  new IntersectionObserver((es) => { hero.seen = es[es.length - 1].isIntersecting; }).observe(box);
  return box;
}
function heroToggle() {
  const b = $("hero-toggle");
  b.textContent = hero.playing ? "❚❚" : "▶";
  b.setAttribute("aria-label", hero.playing ? "暫停自動換頁" : "自動換頁");
}
function setHero(i) {
  hero.i = (i + hero.list.length) % hero.list.length; hero.secs = 0;
  const app = byId.get(hero.list[hero.i]);
  unwatch(hero.deck.holder);
  hero.deck.holder.replaceChildren(el("button", { class: "shot", type: "button", "aria-label": "查看 " + app.name.zh + " 的介紹",
    onclick: () => openDetail(app.id) }, screen(app, "lg", { eager: true, alt: app.name.zh + " 的螢幕畫面" })));
  hero.deck.light(app);
  $("hero-words").replaceChildren(el("h2", {}, app.name.zh), el("p", { class: "hero-en" }, app.name.en),
    el("p", { class: "hero-tag" }, app.tagline.zh), el("p", { class: "hero-cat" }, el("span", { class: "badge" }, catName(app.category))));
  for (const [side, dir] of [["prev", -1], ["next", 1]]) {
    const other = byId.get(hero.list[(hero.i + dir + hero.list.length) % hero.list.length]);
    $("hero-peek-" + side).replaceChildren(screen(other, "md", { fixed: true }), el("span", { class: "peek-name" }, other.name.zh));
  }
  [...$("hero-dots").children].forEach((b, k) => b.setAttribute("aria-current", String(k === hero.i)));
  $("hero-pos").textContent = (hero.i + 1) + " / " + hero.list.length;
}
setInterval(() => {
  if (!hero.playing || !hero.seen || hero.hover || document.hidden || topModal() || $("home").hidden || !hero.deck) return;
  const box = document.querySelector(".hero");
  if (box && box.querySelector(":focus-visible")) return;                 // do not change what someone is reading with the keyboard
  if (++hero.secs >= 7) setHero(hero.i + 1);
}, 1000);

function tile(app, size, extra) {
  return el("button", { class: "tile" + (extra ? " " + extra : ""), type: "button", onclick: () => openDetail(app.id) },
    el("span", { class: "art" }, screen(app, size)),
    el("span", { class: "tile-info" }, el("span", { class: "tile-name" }, app.name.zh), el("span", { class: "tile-tag" }, app.tagline.zh)));
}

// a row of cards that scrolls sideways, with an arrow at each end
function track(apps) {
  const rail = el("div", { class: "track" }, apps.slice(0, 15).map((a) => tile(a, "sm")));
  const go = (dir) => rail.scrollBy({ left: dir * (rail.clientWidth + 12), behavior: motion() ? "smooth" : "auto" });
  const prev = el("button", { class: "rail-btn prev", type: "button", "aria-label": "往左捲", onclick: () => go(-1) }, "‹");
  const next = el("button", { class: "rail-btn next", type: "button", "aria-label": "往右捲", onclick: () => go(1) }, "›");
  const ends = () => {                                  // dim the arrow that has nowhere left to go (it keeps the focus)
    if (!rail.clientWidth) return;                      // not laid out yet
    prev.setAttribute("aria-disabled", String(rail.scrollLeft <= 1));
    next.setAttribute("aria-disabled", String(rail.scrollLeft >= rail.scrollWidth - rail.clientWidth - 1));
  };
  rail.addEventListener("scroll", ends, { passive: true });
  new ResizeObserver(ends).observe(rail);
  return el("div", { class: "track-box" }, rail, prev, next);
}

function collectionBlock(c, i) {
  const apps = c.apps.map((id) => byId.get(id));
  const link = el("button", { class: "linkish", type: "button", onclick: () => copyLink(link, "#collection=" + c.id) }, "複製連結");
  return el("section", { class: "block", "aria-labelledby": "col-" + i },
    el("div", { class: "block-head" },
      el("div", { class: "block-title" },
        el("h2", { id: "col-" + i }, c.name.zh),
        el("p", {}, (c.tagline && c.tagline.zh) || "")),
      el("div", { class: "block-actions" },
        el("button", { class: "btn small", type: "button", "aria-label": "播放合集 " + c.name.zh, onclick: () => openShow("col:" + c.id) }, "▶ 播放"),
        el("a", { class: "btn small", href: "#collection=" + c.id }, "全部 " + apps.length + " 個"),
        link)),
    track(apps));
}

function buildHome() {
  if (!catalog.length) return;
  const home = $("home");
  unwatch(home);
  home.replaceChildren(makeHero(), ...collections.map(collectionBlock));
  setHero(0); heroToggle();
}

function renderColHead() {
  const box = $("colhead"), c = col && collections.find((x) => x.id === col);
  if (!c) { box.hidden = true; box.replaceChildren(); box.dataset.id = ""; return; }
  box.hidden = false;
  if (box.dataset.id === c.id) return;
  box.dataset.id = c.id;
  const link = el("button", { class: "btn", type: "button", onclick: () => copyLink(link, "#collection=" + c.id) }, "複製連結");
  box.replaceChildren(
    el("button", { class: "linkish back", type: "button", onclick: () => { chooseCategory("all"); window.scrollTo(0, 0); } }, "‹ 所有合集"),
    el("p", { class: "eyebrow" }, "合集"),
    el("h2", {}, c.name.zh),
    el("p", {}, (c.tagline && c.tagline.zh) || ""),
    el("div", { class: "hero-actions" },
      el("button", { class: "btn primary", type: "button", onclick: () => openShow("col:" + c.id) }, "▶ 播放這個合集"), link));
}

// ---------------------------------------------------------------- one app
function renderDetail(force) {
  const app = byId.get(openId);
  if (!app) return;
  const sig = stateSig(app) + (msg.id === app.id ? msg.text + msg.err : "");
  if (!force && sig === $("dlg").dataset.sig) return;
  $("dlg").dataset.sig = sig;
  const stars = rating(app);
  $("d-rating").replaceChildren(...(stars ? [stars] : []));
  refill($("d-actions"), buttons(app, true));
  const m = $("d-msg");
  m.textContent = msg.id === app.id ? msg.text : ""; m.classList.toggle("err", msg.id === app.id && msg.err);
}

const frames = (app) => (app.demo ? ["demo"] : []).concat(app.shots.map((_, i) => i));
function showShot(app) {
  const img = $("d-img"), anim = shotSel === "demo";
  const src = anim ? demoOf(app) || app.shots[0] : app.shots[shotSel];
  img.dataset.demo = anim ? app.demo : ""; img.dataset.still = app.shots[0];
  if (img.getAttribute("src") !== src) img.src = src;
  img.alt = app.name.zh + (anim ? " 的動畫示範" : " 的螢幕畫面 " + (shotSel + 1));
  for (const b of $("d-thumbs").children) b.setAttribute("aria-current", String(b.dataset.shot === String(shotSel)));
}
function stepShot(dir) {
  const app = byId.get(openId);
  if (!app) return;
  const all = frames(app), at = all.indexOf(shotSel);
  shotSel = all[(at + dir + all.length) % all.length];
  showShot(app);
}

function fillDetail(app) {
  $("d-title").textContent = app.name.zh;
  $("d-en").textContent = app.name.en + " · v" + app.version + " · " + catName(app.category);
  $("d-intro").textContent = app.intro.zh;
  const all = frames(app);
  $("d-thumbs").replaceChildren(...(all.length > 1 ? all.map((f) => {
    const anim = f === "demo";
    return el("button", { type: "button", "data-shot": String(f), "aria-label": anim ? "動畫示範" : "畫面 " + (f + 1),
      onclick: () => { shotSel = f; showShot(app); } },
      screen(app, "xs", { fixed: true, still: app.shots[anim ? 0 : f] }), el("span", {}, anim ? "▶ 動畫" : "畫面 " + (f + 1)));
  }) : []));
  $("d-prev").hidden = $("d-next").hidden = all.length < 2;
  showShot(app);
  $("d-keys").tBodies[0].replaceChildren(...app.keys.map(([k, v]) => el("tr", {}, el("td", {}, keycaps(k)), el("td", {}, v))));
  $("d-notes").textContent = (app.notes && app.notes.zh) || "";
  const inBoards = (app.in_boards || []).map(nameOf);
  $("d-meta").textContent = (inBoards.length ? "也收在輪播看板：" + inBoards.join("、") + " · " : "") +
    "大小 " + (app.size / 1024).toFixed(1) + " KB · sha256 " + app.sha256.slice(0, 12) + "…";
  $("d-log").textContent = "";

  const rel = $("d-related");
  unwatch(rel);
  const same = shuffled(catalog.filter((a) => a.category === app.category && a.id !== app.id)).slice(0, 4);
  rel.hidden = same.length === 0;
  rel.replaceChildren(el("h3", {}, "同類程式"), el("div", { class: "related-row" }, same.map((a) => tile(a, "sm", "bare"))));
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
  const form = cfg = { id: app.id, data: defaultConfig(app), ready: false, read: false, msg: "", err: false, can: canConfig() };
  renderConfig();
  if (form.can) {
    try { const r = await api("/config/" + app.id); form.data = mergeConfig(app, r.config); form.read = true; } catch { /* keep the defaults */ }
  }
  if (cfg === form) { form.ready = true; renderConfig(); }
}

async function saveConfig(app) {
  const form = cfg, d = form.data, order = d.pages.map((p) => p.id);
  for (const s of d.schedules) s.pages.sort((a, b) => order.indexOf(a) - order.indexOf(b));
  try {
    await api("/config", { id: app.id, config: d });
    form.msg = "已儲存。輪播看板正在執行的話，一秒內就會套用。"; form.err = false;
  } catch (e) { form.msg = "儲存失敗：" + e.message; form.err = true; }
  if (cfg === form) renderConfig();
}

function pick(options, value, onchange, label) {
  const s = el("select", { "aria-label": label, onchange: (e) => onchange(e.target.value) },
    options.map(([v, t]) => el("option", { value: v, selected: String(v) === String(value) }, t)));
  s.value = String(value);
  return s;
}

// The form is rebuilt after most changes: the keyboard stays on the control it was on.
function renderConfig() {
  const box = $("d-config"), on = box.contains(document.activeElement) ? document.activeElement : null;
  const controls = () => [...box.querySelectorAll("button, input, select, textarea")];
  const mark = (n) => n.tagName + " " + (n.getAttribute("aria-label") || n.textContent);
  const key = on && mark(on), at = on ? controls().indexOf(on) : -1;
  const nth = on ? controls().filter((n) => mark(n) === key).indexOf(on) : -1;
  drawConfig(box);
  box.inert = !!cfg && cfg.can && !cfg.ready;      // nothing to edit until the saved settings are here: they would replace it
  if (!on || on.isConnected) return;
  const all = controls();
  let next = all.filter((n) => mark(n) === key)[nth] || all[Math.min(at, all.length - 1)];
  if (next && next.disabled) next = [...next.parentNode.children].find((n) => !n.disabled);      // "move up" at the top
  if (next) next.focus({ preventScroll: true });
}

function drawConfig(box) {
  const app = byId.get(openId);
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
      el("span", { class: "kb kb-xs" }, el("span", { class: "glass" }, el("img", { src: meta.shot, alt: "", loading: "lazy" }))),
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
  const form = cfg = { id: app.id, data: defaultOptions(app), ready: false, read: false, msg: "", err: false, can: canConfig() };
  renderConfig();
  if (form.can) {
    try { const r = await api("/config/" + app.id); form.data = mergeOptions(app, r.config); form.read = true; } catch { /* keep the defaults */ }
  }
  if (cfg === form) { form.ready = true; renderConfig(); }
}

async function saveOptions(app) {
  const form = cfg;
  try {
    await api("/config", { id: app.id, config: form.data });
    form.msg = "已儲存。程式正在執行的話，幾秒內就會套用。"; form.err = false;
  } catch (e) { form.msg = "儲存失敗：" + e.message; form.err = true; }
  if (cfg === form) renderConfig();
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
  renderChips(); renderPill(); renderColHead(); renderGrid();
  if ($("dlg").open) {
    renderDetail();
    if (cfg && cfg.can !== canConfig()) {                                                       // the launcher came or went
      const a = byId.get(cfg.id);
      if (cfg.read) { cfg.can = canConfig(); renderConfig(); }          // already read: keep the form, unsaved changes and all
      else if (a && a.pages) loadConfig(a); else if (a && a.options) loadOptions(a);
    }
  }
}

function openDetail(id) {
  const app = byId.get(id);
  if (!app) return;
  openId = id;
  shotSel = app.demo && motion() ? "demo" : 0;
  cfg = null;
  const dlg = $("dlg"), was = dlg.open;
  if (!was) dlg.showModal();
  if (app.pages) loadConfig(app); else if (app.options) loadOptions(app); else renderConfig();
  fillDetail(app);
  renderDetail(true);
  dlg.scrollTop = 0;
  if (!was) $("d-close").focus({ preventScroll: true });
  else if (!dlg.contains(document.activeElement) || document.activeElement === document.body) $("d-close").focus({ preventScroll: true });
  setHash("#app=" + id);
  if ($("show").open) holdShow();
  repaint();
}

let lastRandom = null;
function randomApp() {
  let pool = visibleApps();
  if (pool.length < 2) pool = catalog;
  if (!pool.length) return;
  let app;
  do { app = pool[Math.floor(Math.random() * pool.length)]; } while (pool.length > 1 && (app.id === lastRandom || app.id === openId));
  lastRandom = app.id;
  openDetail(app.id);
}

// ---------------------------------------------------------------- showcase: one big screen after another
const show = { list: [], i: 0, key: "all", playing: false, left: 0, since: 0, timer: 0, held: false, idle: 0, tabbed: false, lock: null };
const dwell = () => Number($("s-dwell").value) * 1000;

function showList(key) {
  const [kind, id] = key.split(":");
  if (kind === "col") { const c = collections.find((x) => x.id === id); if (c) return c.apps.slice(); }
  if (kind === "cat") { const l = catalog.filter((a) => a.category === id).map((a) => a.id); if (l.length) return l; }
  return shuffled(catalog).map((a) => a.id);
}
function fillShowFilter() {
  const cats = [...new Set(catalog.map((a) => a.category))];
  const order = CATS.map(([k]) => k).filter((k) => cats.includes(k)).concat(cats.filter((k) => !CAT_NAME[k]));
  $("s-filter").replaceChildren(el("option", { value: "all" }, "全部（隨機順序）"),
    collections.length ? el("optgroup", { label: "合集" }, collections.map((c) => el("option", { value: "col:" + c.id }, c.name.zh))) : null,
    el("optgroup", { label: "分類" }, order.map((k) => el("option", { value: "cat:" + k }, catName(k)))));
}

function openShow(key, startId) {
  if (!catalog.length) return;
  if ($("dlg").open) $("dlg").close();
  fillShowFilter();
  $("s-filter").value = key;
  show.key = $("s-filter").value || "all"; $("s-filter").value = show.key;
  show.list = showList(show.key);
  show.i = 0;
  if (startId && byId.has(startId)) {
    const at = show.list.indexOf(startId);
    if (at >= 0) show.i = at; else show.list.unshift(startId);
  }
  show.playing = motion(); show.held = false; show.tabbed = false;
  const dlg = $("show");
  if (!dlg.open) dlg.showModal();
  $("s-root").focus({ preventScroll: true });
  setHash(show.key === "all" ? "#show" : "#show=" + show.key);
  goShow(show.i);
  wake(true);
  stir();
  repaint();
}

function goShow(i) {
  const n = show.list.length;
  show.i = ((i % n) + n) % n;
  const app = byId.get(show.list[show.i]);
  const anim = app.demo && (motion() || show.playing);
  const frame = screen(app, "xl", { eager: true, fixed: true, animate: anim, alt: app.name.zh + " 的螢幕畫面" });
  $("s-stage").replaceChildren(frame);
  $("s-bg").src = app.shots[0];
  const c = show.key.startsWith("col:") && collections.find((x) => "col:" + x.id === show.key);
  $("s-info").setAttribute("aria-live", show.playing ? "off" : "polite");
  $("s-cat").textContent = (c ? c.name.zh + " · " : "") + catName(app.category);
  $("s-name").textContent = app.name.zh;
  $("s-tag").textContent = app.tagline.zh;
  $("s-keys").replaceChildren(...app.keys.filter(([k]) => !/F\d|Esc/.test(k)).slice(0, 3).map(([k, v]) => el("span", { class: "s-key" }, keycaps(k), el("span", {}, v))));
  $("s-count").textContent = (show.i + 1) + " / " + n;
  $("s-queue").replaceChildren(...[1, 2, 3, 4, 5].filter((k) => k < n).map((k) => {
    const a = byId.get(show.list[(show.i + k) % n]);
    return el("button", { type: "button", "aria-label": "跳到 " + a.name.zh, title: a.name.zh, onclick: () => goShow(show.i + k) },
      screen(a, "xs", { fixed: true }));
  }));
  const next = byId.get(show.list[(show.i + 1) % n]);
  if (demoOf(next) && anim) new Image().src = next.demo;                     // ready before it is shown
  show.left = dwell();
  runShow();
}

// (re)start the countdown and its bar with what is left of this app's time
function runShow() {
  clearTimeout(show.timer);
  const on = show.playing && !show.held;
  const total = dwell(), bar = el("i", { style: "animation-duration:" + total + "ms;animation-delay:" + (show.left - total) + "ms;animation-play-state:" + (on ? "running" : "paused") });
  $("s-progress").replaceChildren(bar);
  show.since = performance.now();
  if (on) show.timer = setTimeout(() => goShow(show.i + 1), show.left);
  const t = $("s-toggle");
  t.textContent = show.playing ? "❚❚" : "▶";
  t.setAttribute("aria-label", show.playing ? "暫停" : "播放");
}
function stopClock() {
  if (show.playing && !show.held) show.left = Math.max(300, show.left - (performance.now() - show.since));
  clearTimeout(show.timer);
}
function toggleShow() {
  stopClock();
  show.playing = !show.playing;
  const app = byId.get(show.list[show.i]), img = $("s-stage").querySelector("img");
  if (show.playing && demoOf(app) && img.getAttribute("src") !== app.demo) { img.dataset.still = app.shots[0]; img.dataset.demo = app.demo; img.src = app.demo; }
  $("s-info").setAttribute("aria-live", show.playing ? "off" : "polite");
  runShow();
  stir();
}
function holdShow() { if (!show.held) { stopClock(); show.held = true; runShow(); } }
function unholdShow() { if (show.held) { show.held = false; runShow(); } }

function stir() {                                             // the controls fade away while it plays by itself
  const root = $("s-root");
  root.classList.remove("idle");
  clearTimeout(show.idle);
  show.idle = setTimeout(() => { if (show.playing && !show.tabbed) root.classList.add("idle"); }, 3500);   // never hide what Tab is on
}
async function wake(on) {                                     // keep the display awake at a booth, where the browser can
  try {
    if (on && navigator.wakeLock && (!show.lock || show.lock.released)) show.lock = await navigator.wakeLock.request("screen");
    else if (!on && show.lock) { await show.lock.release(); show.lock = null; }
  } catch { /* not allowed: nothing to do */ }
}

function showKeys(e) {
  if (!$("show").open || $("dlg").open) return;
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === "Tab") show.tabbed = true;
  stir();
  const inSelect = e.target.tagName === "SELECT";
  if (e.key === " " && !inSelect && !(show.tabbed && e.target.tagName === "BUTTON")) {
    e.preventDefault();
    if (e.type === "keydown" && !e.repeat) toggleShow();
  } else if (e.type === "keydown" && !inSelect && (e.key === "ArrowLeft" || e.key === "ArrowRight")) {
    e.preventDefault();
    goShow(show.i + (e.key === "ArrowRight" ? 1 : -1));
  }
}

// ---------------------------------------------------------------- deep links: #app=id #collection=id #show #wall #list
function setView(v) {
  view = v;
  for (const b of $("views").children) b.setAttribute("aria-pressed", String(b.dataset.view === v));
}
function route() {
  let hash = location.hash.slice(1);
  try { hash = decodeURIComponent(hash); } catch { /* keep as typed */ }
  const at = hash.indexOf("="), kind = at < 0 ? hash : hash.slice(0, at), arg = at < 0 ? "" : hash.slice(at + 1);
  if (kind === "show") { openShow(arg || "all"); return; }
  if (kind === "app" || byId.has(hash)) { openDetail(arg || hash); return; }     // "#<id>" is the old form of the link
  if ($("show").open) $("show").close();
  if ($("dlg").open) $("dlg").close();
  if (kind === "collection" && collections.some((c) => c.id === arg)) {
    col = arg; filter = "all"; query = ""; $("q").value = ""; setView("cards");
    setHash("#collection=" + arg);
    render();
    window.scrollTo(0, 0);
    return;
  }
  col = null;
  setView(kind === "wall" || kind === "list" ? kind : "cards");
  setHash(viewHash());
  render();
}

// ---------------------------------------------------------------- start
function applyMotion() {
  const on = motion();
  document.documentElement.classList.toggle("still", !on);
  $("b-motion").setAttribute("aria-pressed", String(on));
  $("b-motion").textContent = on ? "畫面動畫：開" : "畫面動畫：關";
  hero.playing = on && !!hero.deck;
  if ($("hero-toggle")) heroToggle();
  repaint();
}

$("d-img").addEventListener("error", onBroken);
$("d-close").addEventListener("click", () => $("dlg").close());
$("dlg").addEventListener("click", (e) => { if (e.target === $("dlg")) $("dlg").close(); });
$("dlg").addEventListener("close", () => {
  openId = null; cfg = null;
  unwatch($("d-related")); $("d-related").replaceChildren();
  $("d-img").removeAttribute("src");
  setHash($("show").open ? (show.key === "all" ? "#show" : "#show=" + show.key) : viewHash());
  if ($("show").open) unholdShow();
  repaint();
});
$("dlg").addEventListener("keydown", (e) => {
  if (e.ctrlKey || e.metaKey || e.altKey || /^(INPUT|SELECT|TEXTAREA|PRE)$/.test(e.target.tagName)) return;
  if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); stepShot(e.key === "ArrowRight" ? 1 : -1); }
});
$("d-prev").addEventListener("click", () => stepShot(-1));
$("d-next").addEventListener("click", () => stepShot(1));
$("d-link").addEventListener("click", () => copyLink($("d-link"), "#app=" + openId));
$("d-play").addEventListener("click", () => {
  const id = openId, app = byId.get(id);
  if ($("show").open) { const at = show.list.indexOf(id); $("dlg").close(); goShow(at >= 0 ? at : show.i); return; }
  openShow(col ? "col:" + col : "cat:" + app.category, id);
});
$("d-again").addEventListener("click", randomApp);
$("d-logbox").addEventListener("toggle", refreshLog);
$("launcher-pill").addEventListener("click", () => { if (!st) { $("setup-more").open = true; window.scrollTo(0, 0); } poll(); });
$("q").addEventListener("input", (e) => { query = e.target.value; renderGrid(); });
$("views").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  setView(b.dataset.view);
  setHash(viewHash());
  render();
});
$("b-motion").addEventListener("click", () => { motionPref = motion() ? "off" : "on"; save("azoth.motion", motionPref); applyMotion(); });
$("b-random").addEventListener("click", randomApp);
$("b-show").addEventListener("click", () => openShow(col ? "col:" + col : filter !== "all" ? "cat:" + filter : "all"));
$("home-link").addEventListener("click", (e) => {
  e.preventDefault();
  query = ""; $("q").value = ""; setView("cards"); chooseCategory("all"); window.scrollTo(0, 0);
});

$("s-close").addEventListener("click", () => $("show").close());
$("s-prev").addEventListener("click", () => goShow(show.i - 1));
$("s-next").addEventListener("click", () => goShow(show.i + 1));
$("s-toggle").addEventListener("click", toggleShow);
$("s-more").addEventListener("click", () => openDetail(show.list[show.i]));
$("s-filter").addEventListener("change", (e) => {
  show.key = e.target.value; show.list = showList(show.key); goShow(0);
  setHash(show.key === "all" ? "#show" : "#show=" + show.key);
  $("s-root").focus({ preventScroll: true });
});
$("s-dwell").addEventListener("change", () => { show.left = dwell(); runShow(); $("s-root").focus({ preventScroll: true }); });
$("s-full").addEventListener("click", () => {
  if (document.fullscreenElement) document.exitFullscreen();
  else if (document.documentElement.requestFullscreen) document.documentElement.requestFullscreen().catch(() => {});
});
if (!document.documentElement.requestFullscreen) $("s-full").hidden = true;
$("show").addEventListener("keydown", showKeys);
$("show").addEventListener("keyup", showKeys);
$("show").addEventListener("pointermove", stir);
$("show").addEventListener("pointerdown", () => { show.tabbed = false; stir(); });
$("show").addEventListener("close", () => {
  clearTimeout(show.timer); clearTimeout(show.idle);
  $("s-stage").replaceChildren(); $("s-queue").replaceChildren();
  wake(false);
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  if (!$("dlg").open) setHash(viewHash());
  repaint();
});

window.addEventListener("hashchange", route);
document.addEventListener("visibilitychange", () => {
  repaint();
  if (!$("show").open) return;
  if (document.hidden) holdShow(); else { if (!$("dlg").open) unholdShow(); wake(true); }
});
reduceMQ.addEventListener("change", applyMotion);

(async function init() {
  applyMotion();
  try {
    const r = await fetch("catalog.json", { cache: "no-cache" });
    const data = await r.json();
    catalog = data.apps;
    for (const a of catalog) byId.set(a.id, a);
    collections = (data.collections || []).map((c) => Object.assign({}, c, { apps: (c.apps || []).filter((id) => byId.has(id)) }))
      .filter((c) => c.apps.length);
  } catch { $("empty").hidden = false; }
  buildHome();
  applyMotion();
  render();
  if (location.hash.length > 1) route();
  await poll();
  setInterval(poll, 2500);
  setInterval(refreshLog, 3000);
})();
