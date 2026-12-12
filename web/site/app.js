// Immich front end -- the browser side. Plain JavaScript, no libraries.
//
// Data (written by the builder):
//   data/index.json            menu (months[] in menu order: newest first) and the version folder
//   data/<v>/m<i>.json         album i: {desc, items: [[assetId, type, text, tags, date], ...]}
//                              type: p photo, v video, s section heading (text = name, tags = its diary)
//   data/<v>/s<k>.json         search shard for group k (read by worker.js)
//   data/<v>/diaries.json      [[title, text], ...]
// Every item has a position g in one sequence that runs forward in time: album i covers
// g = months[i].off .. off+n-1, and the oldest album has off 0. "Next" is g+1.
"use strict";

const $ = id => document.getElementById(id);
const S = {
  idx: null, base: "", months: [], byOff: [],   // byOff: album numbers sorted by off
  cache: new Map(),                              // album number -> Promise of album data
  cur: -1, curMi: -1, curItem: null,             // current position, album and item
  want: null, busy: false,                       // the picture asked for, and a change underway
  hist: [],                                      // last 12 positions shown
  auto: null, autoTimer: null, autoQuery: "",    // slideshow mode: random | seq | seek
  slidetime: 2000, sounds: false, voice: 0, tags: true,
  lw: 18, firstShown: false,
};
const SPEEDS = [2000, 3000, 4000, 6000, 10000, 15000, 1000];

// ----------------------------------------------------------------------------- start up
const HDR = ["#003333", "#000033", "#220044", "#330000"];
document.documentElement.style.setProperty("--hdr", HDR[Math.floor(Math.random() * 4)]);

function setLayout() {
  const mobile = window.innerHeight > window.innerWidth;
  document.body.classList.toggle("mobile", mobile);
  document.body.classList.toggle("desktop", !mobile);
}
setLayout();
window.addEventListener("resize", setLayout);

let worker = null, ridSeq = 0;
const pending = new Map();
function ask(msg) {
  return new Promise(res => { const rid = ++ridSeq; pending.set(rid, res); worker.postMessage({ ...msg, rid }); });
}

async function start() {
  let idx;
  try {
    const r = await fetch("data/index.json", { cache: "no-cache" });
    if (!r.ok) throw new Error("HTTP " + r.status);
    idx = await r.json();
  } catch (e) {
    $("picname").textContent = "No data yet: the builder has not finished its first run (see /build.log).";
    return;
  }
  S.idx = idx; S.months = idx.months; S.base = "data/" + idx.version + "/";
  S.byOff = S.months.map((m, i) => i).sort((a, b) => S.months[a].off - S.months[b].off);
  document.title = idx.title; $("title").textContent = idx.title;
  $("stats").textContent = `There are ${idx.photos} photos and ${idx.videos} videos in ${S.months.length} albums.`;
  $("builtline").textContent = "Data built " + new Date(idx.built).toLocaleString() + ".";

  worker = new Worker("worker.js");
  worker.onmessage = e => { const f = pending.get(e.data.rid); if (f) { pending.delete(e.data.rid); f(e.data.r); } };
  const excluded = [];
  S.months.forEach((m, i) => { if (idx.random_exclude.includes(idx.groups.indexOf(m.y))) excluded.push([m.off, m.off + m.n]); });
  const searchReady = ask({ op: "init", base: S.base, shards: idx.groups.map((g, k) => "s" + k + ".json"), excluded });

  fillYears();
  S.lw = Math.round(Math.max(18, 30 * window.innerHeight / window.innerWidth));
  setLeft();

  // deep links: ?id=  or  ?year=&month=  and/or  &search=
  const p = new URLSearchParams(location.search);
  let target = null;
  if (p.has("id")) { await searchReady; target = await ask({ op: "id", id: p.get("id") }); }
  if (target === null && p.has("year") && p.has("month")) {
    const y = p.get("year").toLowerCase(), mo = p.get("month").toLowerCase();
    const mi = S.months.findIndex(m => m.y.toLowerCase() === y && (m.m.toLowerCase() === mo || m.label.toLowerCase() === mo));
    if (mi >= 0) target = S.months[mi].off + S.months[mi].start;
  }
  if (target === null) target = home();
  await go(target);
  if (p.has("search")) { $("searchbox").value = p.get("search"); await searchReady; find(); }
}

function home() { const m = S.months[0]; return m.off + m.start; }

// ----------------------------------------------------------------------------- data
function loadAlbum(mi) {
  if (!S.cache.has(mi)) {
    S.cache.set(mi, fetch(S.base + "m" + mi + ".json").then(r => { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .catch(e => { S.cache.delete(mi); throw e; }));
    if (S.cache.size > 40) S.cache.delete(S.cache.keys().next().value);
  }
  return S.cache.get(mi);
}
function albumOf(g) {          // album number holding position g
  const b = S.byOff; let lo = 0, hi = b.length - 1;
  while (lo < hi) { const m = (lo + hi + 1) >> 1; if (S.months[b[m]].off <= g) lo = m; else hi = m - 1; }
  return b[lo];
}
function wrap(g) { const n = S.idx.total; return ((g % n) + n) % n; }
async function itemAt(g) { const mi = albumOf(g); const a = await loadAlbum(mi); return [mi, a.items[g - S.months[mi].off], a]; }

// position of the nearest photo/video at or after (dir 1) or before (dir -1) g
async function media(g, dir, photosOnly) {
  for (let k = 0; k < S.idx.total; k++) {
    const x = wrap(g + dir * k); const [, it] = await itemAt(x);
    if (it && (it[1] === "p" || (!photosOnly && it[1] === "v"))) return x;
  }
  return g;
}

// ----------------------------------------------------------------------------- showing
const img = $("imgdisplay"), vid = $("viddisplay"), pd = $("photodiv");
function lit(on) { $("findbtn").classList.toggle("lit", on || !!S.auto); }

// go(g): show position g. If a change is underway, the newest request wins when it finishes.
function go(g) {
  S.want = g;
  if (S.busy) return Promise.resolve();
  S.busy = true;
  return (async () => {
    try { while (S.want !== null) { const x = S.want; S.want = null; await show(x); } }
    finally { S.busy = false; }
  })();
}

async function show(g) {
  g = await media(wrap(g), 1, false);
  if (g === S.cur) { lit(false); if (S.auto) scheduleAuto(); return; }
  const [mi, it, album] = await itemAt(g);
  lit(true);
  const t0 = performance.now();
  if (it[1] === "v") {
    pd.classList.add("video");
    vid.poster = "img/" + it[0]; vid.src = "video/" + it[0];
    vid.play().catch(() => {});
  } else {
    const ok = await preload("img/" + it[0], 10000);
    if (S.want !== null && S.want !== g) return;          // something newer was asked for
    if (!ok) { $("picname").textContent = "Could not load this photo within 10 seconds."; $("loadtime").textContent = "> 10 sec"; lit(false); }
    pd.classList.remove("video"); vid.pause(); vid.removeAttribute("src"); vid.load();
    img.src = "img/" + it[0];
  }
  const secs = ((performance.now() - t0) / 1000).toFixed(2);
  S.cur = g; S.curItem = it;
  const albumChanged = mi !== S.curMi;
  S.curMi = mi;
  showText(it, secs);
  if (albumChanged) buildNav(mi, album);
  highlight(g);
  syncMenus(mi);
  pushHist(g, it[0]);
  if (S.sounds) say(it[2]);
  try { history.replaceState(null, "", "?id=" + it[0]); } catch (e) {}
  lit(false);
  prefetch(g);
  if (S.auto) scheduleAuto();
}

function preload(src, ms) {
  return new Promise(res => {
    const im = new Image(); let done = false;
    const t = setTimeout(() => { if (!done) { done = true; res(false); } }, ms);
    im.onload = () => { if (!done) { done = true; clearTimeout(t); res(true); } };
    im.onerror = () => { if (!done) { done = true; clearTimeout(t); res(false); } };
    im.src = src;
  });
}
async function prefetch(g) {
  try { const n = await media(g + 1, 1, true); const [, it] = await itemAt(n); if (it[1] === "p") new Image().src = "img/" + it[0]; } catch (e) {}
}

function showText(it, secs) {
  const m = S.months[S.curMi];
  $("picname").textContent = it[2];
  $("picname").title = it[2];
  const tags = it[3] ? "Tags: " + it[3].split(";").join("; ") : "";
  const when = it[4] ? it[4] : "";
  const where = m.y === m.label || !/^\d{4}$/.test(m.y) ? m.y + " / " + m.label : m.label + " " + m.y;
  $("tagspan").textContent = [where, when, tags].filter(Boolean).join(" · ");
  $("loadtime").textContent = secs + " sec";
}

// ----------------------------------------------------------------------------- menus
function fillYears() {
  const ys = $("yearsel"); ys.textContent = "";
  for (const g of S.idx.groups) { const o = document.createElement("option"); o.value = o.textContent = g; ys.appendChild(o); }
}
function fillMonths(group) {
  const ms = $("monthsel"); ms.textContent = "";
  S.months.forEach((m, i) => { if (m.y === group) { const o = document.createElement("option"); o.value = i; o.textContent = m.label; ms.appendChild(o); } });
}
function syncMenus(mi) {
  const m = S.months[mi];
  if ($("yearsel").value !== m.y || $("monthsel").options.length === 0) { $("yearsel").value = m.y; fillMonths(m.y); }
  $("monthsel").value = String(mi);
}
function gotoAlbum(mi) { autooff(); const m = S.months[mi]; go(m.off + m.start); }
function earlierAlbum() { const i = S.byOff.indexOf(S.curMi); if (i > 0) gotoAlbum(S.byOff[i - 1]); }
function laterAlbum() { const i = S.byOff.indexOf(S.curMi); if (i < S.byOff.length - 1) gotoAlbum(S.byOff[i + 1]); }
$("yearsel").addEventListener("change", e => { fillMonths(e.target.value); gotoAlbum(Number($("monthsel").value)); });
$("monthsel").addEventListener("change", e => gotoAlbum(Number(e.target.value)));

// navigation list (desktop): rebuilt only when the album changes
function buildNav(mi, album) {
  const nav = $("navg"), m = S.months[mi]; nav.textContent = "";
  const frag = document.createDocumentFragment();
  const top = document.createElement("div"); top.id = "navtop"; frag.appendChild(top);
  if (album.desc) frag.appendChild(btn("Diary", "bb dia", () => showDiary()));
  const secsel = $("secsel"); secsel.textContent = "";
  const opt = (t, v) => { const o = document.createElement("option"); o.textContent = t; o.value = v; secsel.appendChild(o); };
  opt("Jump to a section…", ""); opt("Top", "navtop");
  let nsec = 0;
  album.items.forEach((it, j) => {
    const g = m.off + j;
    if (it[1] === "s") {
      const d = document.createElement("div"); d.className = "sec"; d.id = "sec" + j; d.textContent = it[2];
      frag.appendChild(d); opt(it[2], "sec" + j); nsec++;
      return;
    }
    const b = btn(it[2], "bb" + (it[1] === "v" ? " vid" : ""), () => { autooff(); go(g); });
    b.id = "e" + g; b.title = it[4] || "";
    frag.appendChild(b);
  });
  const foot = document.createElement("div"); foot.className = "foot"; foot.id = "navbot";
  foot.textContent = `${album.items.filter(i => i[1] !== "s").length} items`;
  frag.appendChild(foot); opt("Bottom", "navbot");
  nav.appendChild(frag);
  $("jump").classList.toggle("on", nsec > 0);
}
$("secsel").addEventListener("change", e => { const id = e.target.value; if (id) $(id).scrollIntoView({ block: "start", behavior: "smooth" }); e.target.value = ""; });
function btn(text, cls, fn) { const b = document.createElement("button"); b.className = cls; b.textContent = text; b.onclick = fn; return b; }
let lastHi = null;
function highlight(g) {
  if (lastHi) lastHi.classList.remove("cur");
  const b = $("e" + g); lastHi = b;
  if (b) { b.classList.add("cur"); if (document.body.classList.contains("desktop")) b.scrollIntoView({ block: "nearest" }); }
}
function gototop() { const t = $("navtop"); if (t) t.scrollIntoView({ behavior: "smooth" }); }
function gotobot() { const t = $("navbot"); if (t) t.scrollIntoView({ behavior: "smooth" }); }

// ----------------------------------------------------------------------------- moving
async function nextPic() { autooff(); go(await media(S.cur + 1, 1, false)); }
async function prevPic() { autooff(); go(await media(S.cur - 1, -1, false)); }
async function firstOfAlbum() { autooff(); go(await media(S.months[S.curMi].off, 1, false)); }
$("nextpic").onclick = nextPic; $("prevpic").onclick = prevPic;
$("title").onclick = () => { autooff(); go(home()); };
$("mup").onclick = earlierAlbum; $("mdn").onclick = laterAlbum;
$("c-first").onclick = firstOfAlbum; $("c-up").onclick = earlierAlbum; $("c-dn").onclick = laterAlbum;
$("c-prev").onclick = prevPic; $("c-next").onclick = nextPic;
$("c-info").onclick = e => { e.stopPropagation(); toggle("more"); };
$("morebtn").onclick = () => toggle("more");

// mobile: tap toggles the controls, swipe moves
let tx = 0, ty = 0, tt = 0;
pd.addEventListener("click", e => {
  if (!document.body.classList.contains("mobile") || e.target === vid || e.target.closest("#cntrl") || e.target.closest("#displaytags")) return;
  $("cntrl").classList.toggle("off");
});
pd.addEventListener("touchstart", e => { tx = e.changedTouches[0].screenX; ty = e.changedTouches[0].screenY; tt = Date.now(); }, { passive: true });
pd.addEventListener("touchend", e => {
  const dx = e.changedTouches[0].screenX - tx, dy = e.changedTouches[0].screenY - ty;
  if (Date.now() - tt < 400 && Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy)) { if (dx < 0) nextPic(); else prevPic(); }
}, { passive: true });

// ----------------------------------------------------------------------------- search
function cmd(x, names) { for (const n of names) if (x.startsWith(n)) return x.slice(n.length).trim(); return null; }
async function find() {
  const raw = $("searchbox").value;
  if (S.auto) { autooff(); return; }                 // Find stops a running slideshow
  const x = raw.trim().toLowerCase();
  let a;
  if (x === "") return randomOne("");
  if (x === "not found!") { $("searchbox").value = ""; return go(home()); }
  if (["rndm", "slideshow", "randomizer", "random"].includes(x)) return startAuto("random", "");
  if (x === "sequential") { $("searchbox").value = ""; return startAuto("seq", ""); }
  if ((a = cmd(x, ["rndm:", "random:", "r:"])) !== null) return startAuto("random", a);
  if ((a = cmd(x, ["seq:", "s:"])) !== null) { $("searchbox").value = a; return a ? startAuto("seek", a) : startAuto("random", ""); }
  if ((a = cmd(x, ["wordcount:", "w:"])) !== null) return wordcount(a);
  // an album name with its group, e.g. "jun 2018" or "other kenilworth"
  const words = x.split(/\s+/);
  if (words.length >= 2) {
    const mi = S.months.findIndex(m => {
      const names = [m.y.toLowerCase(), m.m.toLowerCase(), m.label.toLowerCase()];
      return words.every(w => names.includes(w)) && words.includes(m.y.toLowerCase());
    });
    if (mi >= 0) return gotoAlbum(mi);
  }
  lit(true);
  const g = await ask({ op: "find", q: raw.trim(), from: S.cur, back: true });
  if (g === null) { $("searchbox").value = "Not Found!"; lit(false); return; }
  go(g);
}
async function randomOne(q) {
  const l = await ask({ op: "list", q });
  if (!l.length) { $("searchbox").value = "Not Found!"; return; }
  go(l[Math.floor(Math.random() * l.length)]);
}
async function wordcount(q) {
  if (q === "") { $("picname").textContent = `${S.idx.photos} photos in total`; return; }
  const n = await ask({ op: "count", q });
  $("picname").textContent = `${n} photos match ${q}`;
}
$("findbtn").onclick = find;
// Enter runs the search and leaves the box, so the arrow keys move through photos again
$("searchbox").addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); e.target.blur(); find(); } });

// ----------------------------------------------------------------------------- slideshows
function startAuto(mode, q) {
  autooff();
  S.auto = mode; S.autoQuery = q;
  if (mode === "random") $("searchbox").value = q ? "rndm:" + q : "Slideshow running";
  if (mode === "seq") $("searchbox").value = "Sequential running";
  lit(true);
  step();
}
async function step() {
  if (!S.auto) return;
  if (S.auto === "random") {
    const l = await ask({ op: "list", q: S.autoQuery });
    if (S.auto !== "random") return;
    if (!l.length) { autooff(); $("searchbox").value = "Not Found!"; return; }
    return go(l[Math.floor(Math.random() * l.length)]);
  }
  if (S.auto === "seq") { const g = await media(S.cur + 1, 1, true); if (S.auto === "seq") go(g); return; }
  if (S.auto === "seek") {
    const g = await ask({ op: "find", q: S.autoQuery, from: S.cur, back: false });
    if (S.auto !== "seek") return;
    if (g === null) { autooff(); $("searchbox").value = "Not Found!"; return; }
    return go(g);
  }
}
function scheduleAuto() { clearTimeout(S.autoTimer); S.autoTimer = setTimeout(step, S.slidetime); }
function autooff() {
  if (!S.auto) return;
  const wasText = S.auto === "random" || S.auto === "seq";
  S.auto = null; clearTimeout(S.autoTimer);
  if (wasText) $("searchbox").value = "";
  lit(false);
}

// ----------------------------------------------------------------------------- panels
const PANELS = ["more", "hist", "diary", "help"];
function toggle(id, on) {
  const el = $(id), show = on === undefined ? !el.classList.contains("on") : on;
  if (show) PANELS.forEach(p => { if (p !== id) $(p).classList.remove("on"); });
  el.classList.toggle("on", show);
}
$("hist").onclick = e => { if (e.target.tagName !== "IMG") toggle("hist", false); };
$("diary").onclick = () => toggle("diary", false);
$("help").onclick = () => toggle("help", false);

function pushHist(g, id) {
  S.hist.unshift([g, id]); S.hist.length = Math.min(S.hist.length, 12);
  const grid = $("histgrid"); grid.textContent = "";
  for (const [hg, hid] of S.hist) {
    const im = document.createElement("img"); im.src = "thumb/" + hid; im.loading = "lazy";
    im.onclick = () => { autooff(); go(hg); };
    grid.appendChild(im);
  }
}

function paragraphs(el, text) {
  for (const para of text.split(/\n\s*\n/)) {
    if (!para.trim()) continue;
    const p = document.createElement("p");
    para.trim().split("\n").forEach((line, i) => { if (i) p.appendChild(document.createElement("br")); p.appendChild(document.createTextNode(line)); });
    el.appendChild(p);
  }
}
async function showDiary() {
  const a = await loadAlbum(S.curMi), m = S.months[S.curMi], d = $("diary");
  d.textContent = "";
  const h = document.createElement("h3"); h.textContent = /^\d{4}$/.test(m.y) ? `${m.label} ${m.y}` : `${m.y} / ${m.label}`; d.appendChild(h);
  if (a.desc) paragraphs(d, a.desc); else d.appendChild(document.createTextNode("This album has no description."));
  for (const it of a.items) if (it[1] === "s" && it[3]) { const h4 = document.createElement("h4"); h4.textContent = it[2]; d.appendChild(h4); paragraphs(d, it[3]); }
  toggle("diary", true);
}
async function showDiaries() {
  const d = $("diary"); d.textContent = "Loading…"; toggle("diary", true);
  const list = await fetch(S.base + "diaries.json").then(r => r.json());
  d.textContent = "";
  const h = document.createElement("h3"); h.textContent = `All diaries (${list.length})`; d.appendChild(h);
  for (const [title, text] of list) { const h4 = document.createElement("h4"); h4.textContent = title; d.appendChild(h4); paragraphs(d, text); }
}

function share() {
  if (!S.curItem) return;
  const url = location.origin + location.pathname + "?id=" + S.curItem[0];
  const done = () => { $("picname").textContent = "Link copied to the clipboard"; };
  if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(url).then(done, () => prompt("Copy this link:", url));
  else prompt("Copy this link:", url);
}
function toggleTags() { S.tags = !S.tags; $("displaytags").classList.toggle("off", !S.tags); }
$("displaytags").onclick = e => { e.stopPropagation(); toggleTags(); };
function speed() {
  const i = (SPEEDS.indexOf(S.slidetime) + 1) % SPEEDS.length; S.slidetime = SPEEDS[i];
  $("speedbtn").textContent = `Slide Speed: ${S.slidetime / 1000} sec`;
}
function setLeft() { document.documentElement.style.setProperty("--lw", S.lw + "%"); }

const ACTIONS = {
  help: () => toggle("help", true),
  history: () => { autooff(); toggle("hist", true); },
  tags: () => { toggleTags(); toggle("more", false); },
  random: () => { toggle("more", false); S.auto === "random" ? autooff() : startAuto("random", ""); },
  sequential: () => { toggle("more", false); S.auto === "seq" ? autooff() : startAuto("seq", ""); },
  top: () => { gototop(); toggle("more", false); },
  bottom: () => { gotobot(); toggle("more", false); },
  speed,
  diary: () => showDiary(),
  diaries: () => showDiaries(),
  share: () => { share(); toggle("more", false); },
  narrow: () => { if (S.lw > 10) { S.lw--; setLeft(); } },
  widen: () => { if (S.lw < 40) { S.lw++; setLeft(); } },
  close: () => toggle("more", false),
};
$("more").addEventListener("click", e => { const b = e.target.closest("button[data-act]"); if (b) ACTIONS[b.dataset.act](); });

// ----------------------------------------------------------------------------- voice
function say(text) {
  if (!window.speechSynthesis) return;
  const v = speechSynthesis.getVoices(), msg = new SpeechSynthesisUtterance(text);
  if (v[S.voice]) msg.voice = v[S.voice];
  msg.rate = 1.2; msg.pitch = 0.9; msg.lang = (v[S.voice] && v[S.voice].lang) || "en-US";
  speechSynthesis.cancel(); speechSynthesis.speak(msg);
}
function populateVoices() {
  if (!window.speechSynthesis) return;
  const sel = $("voiceselect");
  [...sel.querySelectorAll("option.v")].forEach(o => o.remove());
  speechSynthesis.getVoices().forEach((v, i) => { const o = document.createElement("option"); o.className = "v"; o.value = i; o.textContent = `${v.name} (${v.lang})`; sel.appendChild(o); });
}
populateVoices();
if (window.speechSynthesis) speechSynthesis.onvoiceschanged = populateVoices;
$("voiceselect").addEventListener("change", e => {
  const v = e.target.value;
  if (v === "off") S.sounds = false;
  else if (v === "on") S.sounds = true;
  else { S.sounds = true; S.voice = Number(v); }
  $("picname").textContent = S.sounds ? "Voice on" : "Voice off";
});
function toggleSounds() { S.sounds = !S.sounds; $("voiceselect").value = S.sounds ? "on" : "off"; $("picname").textContent = S.sounds ? "Voice on" : "Voice off"; }

// ----------------------------------------------------------------------------- keys
document.addEventListener("keydown", e => {
  const typing = e.target === $("searchbox");
  if (e.altKey) {
    const k = e.key.toLowerCase();
    const f = { r: ACTIONS.random, s: ACTIONS.sequential, t: toggleTags, h: ACTIONS.history, i: () => toggle("help"),
                f: find, e: () => $("searchbox").focus(), u: gototop, v: toggleSounds }[k];
    if (f) { e.preventDefault(); f(); }
    return;
  }
  if (typing && (e.key === "ArrowLeft" || e.key === "ArrowRight")) return;   // move the cursor instead
  if (e.target.tagName === "SELECT") return;
  switch (e.key) {
    case "ArrowRight": e.preventDefault(); nextPic(); break;
    case "ArrowLeft": e.preventDefault(); prevPic(); break;
    case "ArrowUp": e.preventDefault(); autooff(); earlierAlbum(); break;
    case "ArrowDown": e.preventDefault(); autooff(); laterAlbum(); break;
    case "Escape": autooff(); PANELS.forEach(p => toggle(p, false)); break;
  }
});

start();
