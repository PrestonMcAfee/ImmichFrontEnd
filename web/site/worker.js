// Search worker: holds the search text of every photo and video so that searching never
// blocks the page. The text is the description plus "##" plus the hidden tags, lowercased.
// Positions (g) are places in the site's sequence: 0 is the oldest item, larger is later.
let G = null, ID = null, T = "", X = null;   // sorted by g
let excluded = [];                             // [from, to) g ranges left out of random
let ready = null;

function terms(q) {
  q = q.toLowerCase();
  if (q.includes("&&")) return { all: true, t: q.split("&&").filter(s => s !== "") };
  return { all: false, t: q.split("||").filter(s => s !== "") };
}
function matcher(q) {
  const { all, t } = terms(q);
  if (t.length === 0) return () => true;
  if (all) return x => t.every(s => x.includes(s));
  return x => t.some(s => x.includes(s));
}
function isExcluded(g) { return excluded.some(r => g >= r[0] && g < r[1]); }

async function init(base, shards, ex) {
  excluded = ex;
  const parts = await Promise.all(shards.map(f => fetch(base + f).then(r => r.json())));
  const n = parts.reduce((s, p) => s + p.g.length, 0);
  const order = [];
  parts.forEach((p, k) => p.g.forEach((g, i) => order.push([g, k, i])));
  order.sort((a, b) => a[0] - b[0]);
  G = new Int32Array(n); ID = new Array(n); X = new Array(n); let t = [];
  order.forEach(([g, k, i], j) => { G[j] = g; ID[j] = parts[k].id[i]; X[j] = parts[k].x[i]; t.push(parts[k].t[i]); });
  T = t.join("");
  return n;
}

// first position (index into G) with G >= g
function lower(g) { let lo = 0, hi = G.length; while (lo < hi) { const m = (lo + hi) >> 1; if (G[m] < g) lo = m + 1; else hi = m; } return lo; }

const listCache = new Map();
function list(q) {
  if (listCache.has(q)) return listCache.get(q);
  const f = matcher(q), out = [];
  for (let j = 0; j < G.length; j++) if (T[j] === "p" && !isExcluded(G[j]) && f(X[j])) out.push(G[j]);
  if (listCache.size > 20) listCache.clear();
  listCache.set(q, out);
  return out;
}

onmessage = async (e) => {
  const m = e.data;
  if (m.op === "init") {
    ready = init(m.base, m.shards, m.excluded);
    try { postMessage({ rid: m.rid, n: await ready }); } catch (err) { postMessage({ rid: m.rid, error: String(err) }); }
    return;
  }
  await ready;
  let r = null;
  if (m.op === "find") {           // next match after/before m.from, wrapping round
    const f = matcher(m.q), n = G.length;
    if (n) {
      let j = lower(m.from);
      if (m.back) {                  // strictly before m.from
        for (let k = 1; k <= n; k++) { const i = ((j - k) % n + n) % n; if (f(X[i])) { r = G[i]; break; } }
      } else {                       // strictly after m.from
        if (j < n && G[j] === m.from) j++;
        for (let k = 0; k < n; k++) { const i = (j + k) % n; if (f(X[i])) { r = G[i]; break; } }
      }
    }
  } else if (m.op === "list") {
    r = list(m.q);
  } else if (m.op === "count") {
    const f = matcher(m.q); r = 0;
    for (let j = 0; j < G.length; j++) if (T[j] === "p" && f(X[j])) r++;
  } else if (m.op === "id") {
    const j = ID.indexOf(m.id); r = j < 0 ? null : G[j];
  }
  postMessage({ rid: m.rid, r });
};
