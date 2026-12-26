// Immich front end -- the browser side. Plain JavaScript, no libraries.
//
// Data (written by the builder):
//   data/index.json            menu (months[] in menu order: newest first) and the version folder
//   data/<v>/m<i>.json         album i: {desc, items: [[assetId, type, text, tags, date], ...]}
//                              type: p photo, v video, s section heading: ["", "s", heading,
//                              diary, "", position of the section's cover photo in items].
//                              Photos and videos also have [5] file name, [6] 1 if the original
//                              file is shown (small photos, GIFs) instead of Immich's preview.
//                              d: an original PDF (its pages in Immich, shown once): [0] its first
//                              page, [5] PDF file name, [7] path under /pdf/.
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
  oneSection: true,                              // opening a section closes the others
  contextual: false,                             // searches use Immich's context search
  smart: null,                                   // last context search: {q, list, i}
};
try { S.contextual = localStorage.getItem("contextual") === "1"; } catch (e) {}
try { S.oneSection = localStorage.getItem("oneSection") !== "0"; } catch (e) {}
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
  $("peoplebtn").style.display = idx.people ? "" : "none";
  S.byOff = S.months.map((m, i) => i).sort((a, b) => S.months[a].off - S.months[b].off);
  document.title = idx.title; $("title").textContent = idx.title; fitTitle();
  $("stats").textContent = `There are ${idx.photos} photos and ${idx.videos} videos in ${S.months.length} albums.`;
  $("builtline").textContent = "Data built " + new Date(idx.built).toLocaleString() + ".";

  worker = new Worker("worker.js");
  worker.onmessage = e => { const f = pending.get(e.data.rid); if (f) { pending.delete(e.data.rid); f(e.data.r); } };
  const excluded = [];
  // groups and albums left out of random picks (RANDOM_EXCLUDE); older data lists only groups
  const exAlbums = idx.random_exclude_albums || S.months.map((m, i) => i).filter(i => idx.random_exclude.includes(idx.groups.indexOf(S.months[i].y)));
  exAlbums.forEach(i => excluded.push([S.months[i].off, S.months[i].off + S.months[i].n]));
  const searchReady = ask({ op: "init", base: S.base, shards: idx.groups.map((g, k) => "s" + k + ".json"), excluded });

  S.lw = Math.round(Math.max(18, 30 * window.innerHeight / window.innerWidth));
  setLeft();

  // deep links: ?id=  or  ?year=&month=  and/or  &search=
  const p = new URLSearchParams(location.search);
  let target = null, searched = false;
  if (p.has("id")) { await searchReady; target = await ask({ op: "id", id: p.get("id") }); }
  if (target === null && p.has("year") && p.has("month")) {
    const y = p.get("year").toLowerCase(), mo = p.get("month").toLowerCase();
    const mi = S.months.findIndex(m => m.y.toLowerCase() === y && (m.m.toLowerCase() === mo || m.label.toLowerCase() === mo));
    if (mi >= 0) target = S.months[mi].off + S.months[mi].start;
    // with a search too, the search starts from the end of that album (Find goes back in time),
    // so it finds the album's last match first; its cover is shown only if nothing matches
    if (mi >= 0 && p.has("search")) {
      $("searchbox").value = p.get("search"); await searchReady; searched = true;
      if (await find(S.months[mi].off + S.months[mi].n) !== false) return;   // not found: show the cover
    }
  }
  if (target === null) target = home();
  await go(target);
  if (p.has("search") && !searched) { $("searchbox").value = p.get("search"); await searchReady; find(); }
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
    if (it && (it[1] === "p" || (!photosOnly && (it[1] === "v" || it[1] === "d")))) return x;
  }
  return g;
}

// ----------------------------------------------------------------------------- showing
// a photo's addresses carry its version tag, so a replaced file is fetched anew
const ver = it => (it[8] ? "?v=" + it[8] : "");
const img = $("imgdisplay"), vid = $("viddisplay"), pd = $("photodiv");
// A picture fills the space but is never shown larger than the photo itself: an original is
// capped at its own size, and a preview (which Immich may make much smaller than the photo, say
// 800 pixels for a 2560-pixel photo) may be enlarged up to the photo's size, which the builder
// supplies as its long side. Without that, a preview smaller than Immich's preview size is
// taken to be the whole photo. The white backdrop covers exactly the picture as drawn.
function fitBack() {
  const b = $("imgback"), nw = img.naturalWidth, nh = img.naturalHeight;
  img.style.maxWidth = img.style.maxHeight = "";
  const bw = img.clientWidth, bh = img.clientHeight;
  if (!img.complete || !nw || !nh || !bw || !bh) { b.style.width = b.style.height = "0"; return; }
  const big = Math.max(nw, nh), olong = +img.dataset.olong || 0;
  const limit = pd.classList.contains("orig") ? 1
              : olong ? Math.max(olong / big, 1)
              : big < ((S.idx && S.idx.preview) || 1440) ? 1 : Infinity;
  const fit = Math.min(bw / nw, bh / nh), k = Math.min(fit, limit);
  img.classList.toggle("noup", limit <= 1);
  if (k < fit) { img.style.maxWidth = Math.round(nw * k) + "px"; img.style.maxHeight = Math.round(nh * k) + "px"; }
  b.style.left = img.offsetLeft + "px"; b.style.top = img.offsetTop + "px";
  b.style.width = Math.round(nw * k) + "px"; b.style.height = Math.round(nh * k) + "px";
}
img.addEventListener("load", fitBack);
window.addEventListener("resize", fitBack);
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
  const pdfUrl = it[1] === "d" ? "pdf/" + it[7].split("/").map(encodeURIComponent).join("/") : "";
  if (it[1] !== "d") { pd.classList.remove("doc"); $("docframe").removeAttribute("src"); }
  if (it[1] === "v") {
    pd.classList.add("video");
    vid.poster = "img/" + it[0] + ver(it); vid.src = "video/" + it[0] + ver(it);
    vid.play().catch(() => {});
  } else if (it[1] === "d") {
    // an original PDF: the browser's own viewer on a computer; on a phone, which mostly cannot
    // show a PDF inside a page, its first page and an Open PDF button
    pd.classList.remove("video"); vid.pause(); vid.removeAttribute("src"); vid.load();
    pd.classList.add("doc"); pd.classList.remove("orig"); img.classList.remove("noup"); img.dataset.olong = it[9] || 0;
    img.src = "img/" + it[0] + ver(it);
    $("docopen").href = pdfUrl;
    if (document.body.classList.contains("desktop")) $("docframe").src = pdfUrl + "#view=FitH";
  } else {
    const src = (it[6] ? "orig/" : "img/") + it[0] + ver(it);
    const ok = await preload(src, 10000);
    if (S.want !== null && S.want !== g) return;          // something newer was asked for
    if (!ok) { $("picname").textContent = "Could not load this photo within 10 seconds."; $("loadtime").textContent = "> 10 sec"; lit(false); }
    pd.classList.remove("video"); vid.pause(); vid.removeAttribute("src"); vid.load();
    pd.classList.toggle("orig", !!it[6]);
    img.classList.toggle("noup", !!it[6]);
    img.dataset.olong = it[9] || 0;
    img.src = src;
    fitBack();
  }
  // Download: the original file, unless the photo shown is the original already
  const dl = $("dlbtn"), showDl = it[1] !== "p" || !it[6];
  dl.classList.toggle("off", !showDl); $("dlmore").style.display = showDl ? "" : "none";
  dl.href = it[1] === "d" ? pdfUrl : "orig/" + it[0] + ver(it); dl.setAttribute("download", (it[5] || it[0]).split("/").pop());
  const secs = ((performance.now() - t0) / 1000).toFixed(2);
  S.cur = g; S.curItem = it;
  const albumChanged = mi !== S.curMi;
  S.curMi = mi;
  showText(it, secs);
  if (albumChanged) { buildNav(mi, album); setEdge(true); }
  highlight(g);
  syncMenus(mi);
  pushHist(g, it[0] + ver(it));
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
  try { const n = await media(g + 1, 1, true); const [, it] = await itemAt(n); if (it[1] === "p") new Image().src = (it[6] ? "orig/" : "img/") + it[0] + ver(it); } catch (e) {}
}

function showText(it, secs) {
  const m = S.months[S.curMi];
  $("picname").textContent = it[2];
  $("picname").title = it[2];
  const tags = it[3] ? "Tags: " + it[3].split(";").join("; ") : "";
  const when = it[4] ? it[4] : "";
  const where = m.y === m.label || !/^\d{4}$/.test(m.y) ? m.y + " / " + m.label : m.label + " " + m.y;
  $("tagspan").textContent = [it[5], where, when, tags].filter(Boolean).join(" · ");
  $("loadtime").textContent = secs + " sec";
}

// ----------------------------------------------------------------------------- menus
// The group and album menus are pop-up grids with as many columns as it takes to fit without
// scrolling. Choosing a group opens its album menu; choosing an album goes there.
function syncMenus(mi) {
  const m = S.months[mi];
  const short = document.body.classList.contains("mobile") && /^\d{4}$/.test(m.y);
  $("yearbtn").textContent = m.y; $("monthbtn").textContent = short ? m.m : m.label;
}
function openMenu(kind, group) {
  const menu = $("menu"), anchor = $(kind === "year" ? "yearbtn" : "monthbtn");
  const cur = S.months[S.curMi] || S.months[0];
  const entries = [];
  if (kind === "year") {
    for (const g of S.idx.groups)
      entries.push([g, g === cur.y, () => { $("yearbtn").textContent = g; openMenu("month", g); }]);
  } else {
    group = group || cur.y;
    S.months.forEach((m, i) => { if (m.y === group) entries.push([m.label, i === S.curMi, () => { closeMenu(); gotoAlbum(i); }]); });
  }
  menu.textContent = ""; menu.dataset.kind = kind;
  menu.style.gridTemplateColumns = "";
  for (const [t, isCur, fn] of entries) menu.appendChild(btn(t, "mi" + (isCur ? " cur" : ""), e => { e.stopPropagation(); fn(); }));
  menu.classList.add("on");
  const r = anchor.getBoundingClientRect(), top = r.bottom + 2;
  const ih = menu.firstChild.offsetHeight + 2, avail = window.innerHeight - top - 12;
  const cols = Math.ceil(entries.length / Math.max(1, Math.floor(avail / ih)));
  menu.style.gridTemplateColumns = `repeat(${cols}, auto)`;   // filled across: 2026 2025 / 2024 2023
  menu.style.top = top + "px"; menu.style.left = r.left + "px";
  const w = menu.offsetWidth;
  if (r.left + w > window.innerWidth - 4) menu.style.left = Math.max(4, window.innerWidth - w - 4) + "px";
}
function menuOpen() { return $("menu").classList.contains("on"); }
function closeMenu() { $("menu").classList.remove("on"); if (S.curMi >= 0) syncMenus(S.curMi); }
$("yearbtn").onclick = e => { e.stopPropagation(); toggle("more", false); menuOpen() && $("menu").dataset.kind === "year" ? closeMenu() : openMenu("year"); };
$("monthbtn").onclick = e => { e.stopPropagation(); toggle("more", false); menuOpen() && $("menu").dataset.kind === "month" ? closeMenu() : openMenu("month"); };
document.addEventListener("click", e => { if (menuOpen() && !e.target.closest("#menu")) closeMenu(); });
function gotoAlbum(mi) { autooff(); const m = S.months[mi]; go(m.off + m.start); }
function earlierAlbum() { const i = S.byOff.indexOf(S.curMi); if (i > 0) gotoAlbum(S.byOff[i - 1]); }
function laterAlbum() { const i = S.byOff.indexOf(S.curMi); if (i < S.byOff.length - 1) gotoAlbum(S.byOff[i + 1]); }

// the title fills its two-line space: largest font at which it fits
function fitTitle() {
  const t = $("title"), h = t.clientHeight;
  if (!h) return;
  let size = Math.floor(h / 2.3);
  t.style.fontSize = size + "px";
  while (size > 8 && (t.scrollHeight > t.clientHeight + 1 || t.scrollWidth > t.clientWidth + 1)) t.style.fontSize = --size + "px";
}
window.addEventListener("resize", () => { closeMenu(); fitTitle(); });   // closeMenu also resyncs labels

// navigation list (desktop): rebuilt only when the album changes. Sections are closed until
// opened; a section's buttons are made the first time it opens.
const NAV = { mi: -1, album: null, secOf: [] };       // secOf[j]: heading row of item j's section
function buildNav(mi, album) {
  const nav = $("navg"), m = S.months[mi]; nav.textContent = "";
  NAV.mi = mi; NAV.album = album; NAV.secOf = [];
  const frag = document.createDocumentFragment();
  const top = document.createElement("div"); top.id = "navtop"; frag.appendChild(top);
  if (album.desc) frag.appendChild(btn("Diary", "bb dia", () => showDiary()));
  let sec = -1;
  album.items.forEach((it, j) => {
    if (it[1] === "s") {
      sec = j;
      let n = 0;
      for (let k = j + 1; k < album.items.length && album.items[k][1] !== "s"; k++) n++;
      const d = document.createElement("details"); d.className = "sec"; d.id = "sec" + j;
      const sum = document.createElement("summary"); sum.textContent = it[2] + " ";
      const c = document.createElement("span"); c.className = "n"; c.textContent = `(${n})`; sum.appendChild(c);
      sum.title = it[3] ? it[3].slice(0, 300) : "";
      sum.addEventListener("click", e => { e.preventDefault(); toggleSection(j, true); });
      d.appendChild(sum); frag.appendChild(d);
      return;
    }
    NAV.secOf[j] = sec;
    if (sec < 0) frag.appendChild(itemButton(m, it, j));
  });
  const foot = document.createElement("div"); foot.className = "foot"; foot.id = "navbot";
  foot.textContent = `${album.items.filter(i => i[1] !== "s").length} items`;
  frag.appendChild(foot);
  nav.appendChild(frag);
}
function itemButton(m, it, j) {
  const g = m.off + j;
  const b = btn(it[2], "bb" + (it[1] === "v" ? " vid" : it[1] === "d" ? " doc" : ""), () => { autooff(); go(g); });
  b.id = "e" + g; b.title = it[4] || "";
  return b;
}
// open or close section j (its heading row); a click that opens it also shows its cover photo
function toggleSection(j, byUser) {
  const d = $("sec" + j); if (!d) return;
  if (d.open) { if (byUser) d.open = false; return; }
  if (!d.dataset.filled) {
    const m = S.months[NAV.mi], items = NAV.album.items, frag = document.createDocumentFragment();
    for (let k = j + 1; k < items.length && items[k][1] !== "s"; k++) frag.appendChild(itemButton(m, items[k], k));
    d.appendChild(frag); d.dataset.filled = "1";
  }
  if (S.oneSection) document.querySelectorAll("#navg details.sec[open]").forEach(o => { if (o !== d) o.open = false; });
  d.open = true;
  if (byUser) { autooff(); go(S.months[NAV.mi].off + NAV.album.items[j][5]); }
}
function btn(text, cls, fn) { const b = document.createElement("button"); b.className = cls; b.textContent = text; b.onclick = fn; return b; }
let lastHi = null;
function highlight(g) {
  if (lastHi) lastHi.classList.remove("cur");
  const sec = NAV.secOf[g - S.months[NAV.mi].off];
  if (sec >= 0) toggleSection(sec, false);          // the current photo's section opens by itself
  const b = $("e" + g); lastHi = b;
  if (b) { b.classList.add("cur"); if (document.body.classList.contains("desktop")) b.scrollIntoView({ block: "nearest" }); }
}
function gototop() { const t = $("navtop"); if (t) t.scrollIntoView({ behavior: "smooth" }); }
function gotobot() { const t = $("navbot"); if (t) t.scrollIntoView({ behavior: "smooth" }); }

// ----------------------------------------------------------------------------- moving
async function nextPic() { autooff(); go(await media(S.cur + 1, 1, false)); }
async function prevPic() { autooff(); go(await media(S.cur - 1, -1, false)); }
// The phone's ⇥ button jumps to the album's last photo and becomes ⇤, which jumps back to its
// first; reaching another album, by any route, turns it back into ⇥.
function setEdge(toEnd) {
  const b = $("c-first"); S.edgeEnd = toEnd;
  b.innerHTML = toEnd ? "&#8677;" : "&#8676;";
  b.title = toEnd ? "Last photo of this album" : "First photo of this album";
}
async function edgeOfAlbum() {
  autooff();
  const m = S.months[S.curMi], toEnd = S.edgeEnd !== false;
  const g = toEnd ? await media(m.off + m.n - 1, -1, false) : await media(m.off, 1, false);
  setEdge(!toEnd);
  go(g);
}
$("nextpic").onclick = nextPic; $("prevpic").onclick = prevPic;
$("title").onclick = () => { autooff(); go(home()); };
$("mup").onclick = earlierAlbum; $("mdn").onclick = laterAlbum;
$("c-first").onclick = edgeOfAlbum; $("c-up").onclick = earlierAlbum; $("c-dn").onclick = laterAlbum;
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
// Find: from the current photo (or position "from") back in time to the previous match.
// Returns true if it went to a match.
async function find(from) {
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
  if (S.contextual) return smartFind(raw.trim());
  lit(true);
  const g = await ask({ op: "find", q: raw.trim(), from: typeof from === "number" ? from : S.cur, back: true });
  if (g === null) { $("searchbox").value = "Not Found!"; lit(false); return false; }
  go(g);
  return true;
}
// Context search: Immich ranks the photos by how well they fit the words; the builder returns
// the published ones, best first. Find goes to the best match, each further Find to the next.
const smartCache = new Map();
async function smartList(q) {
  if (smartCache.has(q)) return smartCache.get(q);
  const r = await fetch("smart?q=" + encodeURIComponent(q));
  const j = await r.json().catch(() => ({}));
  if (r.status === 429) throw new Error("too many searches at once; try again in a moment");
  if (!r.ok) throw new Error(j.error || ("HTTP " + r.status));
  if (smartCache.size > 20) smartCache.clear();
  smartCache.set(q, j.g || []);
  return j.g || [];
}
async function smartFind(q) {
  lit(true);
  let list;
  try { list = await smartList(q); }
  catch (e) { $("picname").textContent = "Contextual search is not available: " + e.message; lit(false); return false; }
  if (!list.length) { $("searchbox").value = "Not Found!"; lit(false); return false; }
  if (!S.smart || S.smart.q !== q) S.smart = { q, i: -1 };
  S.smart.i = (S.smart.i + 1) % list.length;
  go(list[S.smart.i]);
  return true;
}
// the photos a slideshow over q may show: literal matches, or the best contextual matches
async function matches(q) {
  if (S.contextual && q) { try { return await smartList(q); } catch (e) { return []; } }
  return ask({ op: "list", q });
}

async function randomOne(q) {
  const l = await ask({ op: "list", q });
  if (!l.length) { $("searchbox").value = "Not Found!"; return; }
  go(l[Math.floor(Math.random() * l.length)]);
}
async function wordcount(q) {
  if (q === "") { $("picname").textContent = `${S.idx.photos} photos in total`; return; }
  const n = await ask({ op: "count", q });
  $("picname").textContent = `${n} photos match ${q}` + (S.contextual ? " (word search)" : "");
}
$("findbtn").onclick = () => { toggle("more", false); find(); };
// Enter runs the search and leaves the box, so the arrow keys move through photos again
$("searchbox").addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); e.target.blur(); toggle("more", false); find(); } });

// ----------------------------------------------------------------------------- slideshows
function startAuto(mode, q) {
  autooff();
  S.auto = mode; S.autoQuery = q; S.seekIdx = -1;
  if (mode === "random") $("searchbox").value = q ? "rndm:" + q : "Slideshow running";
  if (mode === "seq") $("searchbox").value = "Sequential running";
  lit(true);
  step();
}
async function step() {
  if (!S.auto) return;
  if (S.auto === "random") {
    const l = await matches(S.autoQuery);
    if (S.auto !== "random") return;
    if (!l.length) { autooff(); $("searchbox").value = "Not Found!"; return; }
    return go(l[Math.floor(Math.random() * l.length)]);
  }
  if (S.auto === "seq") { const g = await media(S.cur + 1, 1, true); if (S.auto === "seq") go(g); return; }
  if (S.auto === "seek" && S.contextual) {
    const l = await matches(S.autoQuery);
    if (S.auto !== "seek") return;
    if (!l.length) { autooff(); $("searchbox").value = "Not Found!"; return; }
    S.seekIdx = ((S.seekIdx ?? -1) + 1) % l.length;
    return go(l[S.seekIdx]);
  }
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
    im.onclick = () => { autooff(); toggle("hist", false); go(hg); };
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
function setCtxLabel() {
  $("ctxbtn").textContent = "Contextual Search: " + (S.contextual ? "On" : "Off");
  $("searchbox").placeholder = S.contextual ? "Contextual search" : "Search";
}
setCtxLabel();
function setOneSecLabel() { $("onesecbtn").textContent = "One Section Open: " + (S.oneSection ? "On" : "Off"); }
setOneSecLabel();
function setLeft() { document.documentElement.style.setProperty("--lw", S.lw + "%"); fitTitle(); }

const ACTIONS = {
  help: () => toggle("help", true),
  history: () => { autooff(); toggle("hist", true); },
  tags: () => { toggleTags(); toggle("more", false); },
  random: () => { toggle("more", false); S.auto === "random" ? autooff() : startAuto("random", ""); },
  sequential: () => { toggle("more", false); S.auto === "seq" ? autooff() : startAuto("seq", ""); },
  top: () => { gototop(); toggle("more", false); },
  bottom: () => { gotobot(); toggle("more", false); },
  speed,
  contextual: () => {
    toggle("more", false);
    S.contextual = !S.contextual; S.smart = null;
    try { localStorage.setItem("contextual", S.contextual ? "1" : "0"); } catch (e) {}
    setCtxLabel();
  },
  onesec: () => {
    S.oneSection = !S.oneSection;
    try { localStorage.setItem("oneSection", S.oneSection ? "1" : "0"); } catch (e) {}
    setOneSecLabel();
  },
  diary: () => showDiary(),
  diaries: () => showDiaries(),
  people: () => { toggle("more", false); window.open(S.base + "people.txt", "_blank"); },
  share: () => { share(); toggle("more", false); },
  download: () => { toggle("more", false); if (!$("dlbtn").classList.contains("off")) $("dlbtn").click(); },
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
  toggle("more", false);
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
                f: find, e: () => $("searchbox").focus(), u: gototop, v: toggleSounds, d: ACTIONS.download }[k];
    if (f) { e.preventDefault(); f(); }
    return;
  }
  if (typing && (e.key === "ArrowLeft" || e.key === "ArrowRight")) return;   // move the cursor instead
  if (e.target.tagName === "SELECT") return;
  if (menuOpen()) { if (e.key === "Escape") closeMenu(); return; }
  switch (e.key) {
    case "ArrowRight": e.preventDefault(); nextPic(); break;
    case "ArrowLeft": e.preventDefault(); prevPic(); break;
    case "ArrowUp": e.preventDefault(); autooff(); laterAlbum(); break;      // up is more recent, as in Immich
    case "ArrowDown": e.preventDefault(); autooff(); earlierAlbum(); break;
    case "Escape": autooff(); PANELS.forEach(p => toggle(p, false)); break;
  }
});

start();
