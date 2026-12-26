#!/usr/bin/env python3
"""test_site.py -- end-to-end test of ImmichFrontEnd against a fake Immich.

It starts tests/fake_immich.py (an invented library), runs the real builder (builder/build.py)
on it, serves the site with the real nginx config (web/*.template, filled in as the container
would), and checks the data, the web server and the site in a headless browser, desktop and
phone. Nothing in it comes from a real photo library.

Needs: python3 with Pillow and Playwright (pip install pillow playwright;
python3 -m playwright install --with-deps chromium) and nginx (apt install nginx).
Run from anywhere:  python3 tests/test_site.py      (exit status 0 if every check passed)
"""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
RESULTS = []


def check(ok, what, detail=""):
    RESULTS.append((bool(ok), what, detail))
    print(("  ok    " if ok else "  FAIL  ") + what + ("" if ok or not detail else f"   [{detail}]"), flush=True)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def wait_for(fn, timeout=60, step=0.3):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if fn():
                return True
        except Exception:                     # noqa: BLE001 -- not ready yet
            pass
        time.sleep(step)
    return False


def get(url, headers=None):
    """-> (status, content type, body)"""
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read()


# ----------------------------------------------------------------------------- set-up
def make_pdfs(pdf_dir):
    from PIL import Image, ImageDraw
    for rel in ("Travel/Italy/guide.pdf", "Nowhere/stray.pdf"):
        p = pdf_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        pages = []
        for n in range(3):
            im = Image.new("RGB", (612, 792), "white")
            ImageDraw.Draw(im).text((60, 60), f"{rel} page {n + 1}", fill="black")
            pages.append(im)
        pages[0].save(p, "PDF", save_all=True, append_images=pages[1:])


def nginx_conf(tmp, immich_url, smart_url, port):
    conf_d = tmp / "conf.d"
    conf_d.mkdir()
    values = {"IMMICH_URL": immich_url, "IMMICH_API_KEY": "testkey", "CACHE_SIZE": "100m",
              "DNS_RESOLVER": "127.0.0.1", "SMART_URL": smart_url}
    paths = [("/etc/nginx/conf.d/", f"{conf_d}/"), ("/data/allowed.map", f"{tmp}/data/allowed.map"),
             ("/data/site/", f"{tmp}/data/site/"), ("/data/build.log", f"{tmp}/data/build.log"),
             ("/usr/share/nginx/html", str(REPO / "web/site")), ("/var/cache/nginx/immich", f"{tmp}/cache"),
             ("/var/log/visits/", f"{tmp}/visits/"), ("/var/log/nginx/access.log", f"{tmp}/access.log"),
             ("alias /pdfs/;", f"alias {tmp}/pdfs/;"), ("/custom/", f"{tmp}/custom/"), ("listen 80;", f"listen 127.0.0.1:{port};")]
    for name in ("default.conf", "immich_proxy.inc"):
        t = (REPO / "web" / f"{name}.template").read_text()
        for k, v in values.items():
            t = t.replace("${" + k + "}", v)
        for a, b in paths:
            t = t.replace(a, b)
        (conf_d / name).write_text(t)
    (tmp / "visits").mkdir()
    mime = "/etc/nginx/mime.types" if Path("/etc/nginx/mime.types").exists() else None
    user = "user root;" if os.geteuid() == 0 else ""
    conf = tmp / "nginx.conf"
    conf.write_text(f"""{user}
worker_processes 1; pid {tmp}/nginx.pid; error_log {tmp}/nginx-error.log;
events {{}}
http {{
  {f'include {mime};' if mime else 'types {{ text/html html; application/javascript js; text/css css; image/svg+xml svg; application/json json; }}'}
  default_type application/octet-stream;
  access_log {tmp}/access.log;
  client_body_temp_path {tmp}/cb; proxy_temp_path {tmp}/pt; fastcgi_temp_path {tmp}/ft;
  uwsgi_temp_path {tmp}/ut; scgi_temp_path {tmp}/st;
  include {conf_d}/default.conf;
}}
""")
    return conf


class Site:
    def __enter__(self):
        if not shutil.which("nginx"):
            sys.exit("nginx is needed (apt install nginx)")
        self.tmp = Path(tempfile.mkdtemp(prefix="ife-test-"))
        self.procs = []
        immich_port, self.smart_port, self.port = free_port(), free_port(), free_port()
        self.immich = f"http://127.0.0.1:{immich_port}"
        self.url = f"http://127.0.0.1:{self.port}/"
        self.procs.append(subprocess.Popen([sys.executable, str(REPO / "tests/fake_immich.py"), str(immich_port)]))
        wait_for(lambda: get(self.immich + "/api/users/me", {"x-api-key": "testkey"})[0] == 200, 20)
        make_pdfs(self.tmp / "pdfs")
        env = dict(os.environ, IMMICH_URL=self.immich, IMMICH_API_KEY="testkey",
                   DATA_DIR=str(self.tmp / "data"), PDF_DIR=str(self.tmp / "pdfs"),
                   SITE_TITLE="Test Family Photos", RANDOM_EXCLUDE="Travel", INTERVAL_MINUTES="600",
                   SECTIONS_BY_NAME="Travel / Scans",
                   SMART_PORT=str(self.smart_port), TZ="UTC", GROUP_ORDER="", INCLUDE_SHARED="false")
        self.log = open(self.tmp / "builder.out", "w")
        self.procs.append(subprocess.Popen([sys.executable, str(REPO / "builder/build.py")], env=env,
                                           stdout=self.log, stderr=subprocess.STDOUT))
        built = wait_for(lambda: "Wrote version" in (self.tmp / "data/build.log").read_text(), 90)
        if not built:
            print((self.tmp / "builder.out").read_text())
            sys.exit("the builder did not finish")
        self.conf = nginx_conf(self.tmp, self.immich, f"http://127.0.0.1:{self.smart_port}", self.port)
        r = subprocess.run(["nginx", "-c", str(self.conf)], capture_output=True, text=True)
        if r.returncode:
            sys.exit("nginx did not start: " + r.stderr)
        wait_for(lambda: get(self.url)[0] == 200, 20)
        return self

    def __exit__(self, *exc):
        subprocess.run(["nginx", "-s", "stop", "-c", str(self.conf)], capture_output=True)
        for p in self.procs:
            p.terminate()
        self.log.close()
        if os.environ.get("KEEP_TMP"):
            print("kept", self.tmp)
        else:
            shutil.rmtree(self.tmp, ignore_errors=True)


# ----------------------------------------------------------------------------- checks
def data_checks(s):
    print("\nBuilder")
    log = (s.tmp / "data/build.log").read_text()
    check("2 PDFs in the pdfs folder, 1 matched" in log, "PDF matched to its pages", log[-300:])
    check("no pages found in Immich for Nowhere/stray.pdf" in log, "unmatched PDF reported")
    idx = json.loads((s.tmp / "data/site/index.json").read_text())
    check(idx["groups"] == ["2025", "2024", "Travel"], "groups: years newest first, then others", idx["groups"])
    check([(m["y"], m["label"]) for m in idx["months"]] ==
          [("2025", "February"), ("2025", "January"), ("2024", "December"), ("Travel", "Italy"),
           ("Travel", "Scans")],
          "albums in menu order; '2025-01 (Jan)' and '2025/Feb' both read", idx["months"])
    check((idx["photos"], idx["videos"], idx["pdfs"]) == (45, 1, 1), "counts: 45 photos, 1 video, 1 PDF",
          (idx["photos"], idx["videos"], idx["pdfs"]))
    v = s.tmp / "data/site" / idx["version"]
    m = {(x["y"], x["m"]): json.loads((v / f"m{i}.json").read_text()) for i, x in enumerate(idx["months"])}
    meta = {(x["y"], x["m"]): x for x in idx["months"]}
    names = lambda items: [it[2] for it in items]
    jan = m[("2025", "Jan")]["items"]
    check(not any(n in names(jan) for n in ("Archived photo", "Trashed photo")), "archived and trashed left out")
    check(sum(1 for it in jan if it[1] == "v") == 1, "motion-photo video half left out, real video kept")
    check(all(a < b for a, b in zip([it[4] for it in jan], [it[4] for it in jan][1:])), "an album runs forward in time")
    plain = next(it for it in jan if it[2].startswith("Snow day 0"))
    check(plain[3] == "Location: Springfield, IL",
          "hidden tags: the place, labelled; no date words (the info bar has the date)", plain[3])
    sn = next(it for it in jan if it[5].endswith("60.jpg"))
    check(sn[5] == "Snorkel/60.jpg", "file name shows the folders below the album's folder", sn[5])
    check(sn[3] == "February 2025;Location: Springfield, IL",
          "date shown only when it disagrees with the album; place once from Geo=, Location tags and Immich", sn[3])
    shards = [json.loads(f.read_text()) for f in v.glob("s*.json")]
    xs = [x for sh in shards for i, x in zip(sh["id"], sh["x"]) if i == plain[0]]
    check(xs and "january 2025" in xs[0], "date words stay searchable", xs)
    nodesc = next(it for it in jan if it[5] == "IMG_005.jpg")
    check(nodesc[2] == "Springfield, IL", "no description: people and place", nodesc[2])
    check(next(it for it in jan if it[5] == "small.jpg")[6] == 1, "small photo shown as its original")
    check(all(len(it) > 8 and re.fullmatch(r"[0-9a-f]{8}", it[8]) for it in jan if it[1] in "pvd"),
          "every photo carries a version tag (a replaced file gets new picture addresses)")
    check("Boats/Riverboat" in next(it for it in jan if it[5] == "small.jpg")[3],
          "Immich tags reach the hidden tags (search results have none; read tag by tag)")
    dec = m[("2024", "Dec")]["items"]
    secs = [it for it in dec if it[1] == "s"]
    check([it[2] for it in secs] == ["Holiday Party"], "section heading from the sub-album's description")
    check(names(dec).count("Holiday party 2") == 1, "album cover in a section shown once")
    check(dec[meta[("2024", "Dec")]["start"]][2] == "Holiday party 2", "album opens on its cover, in its section")
    feb = m[("2025", "Feb")]["items"]
    hike = next(it for it in feb if it[1] == "s" and it[2] == "Hike")
    check("long caption" in hike[3], "long first paragraph: name is the heading, text goes to the diary")
    beach = next(it for it in feb if it[1] == "s" and it[2] == "Beach Day")
    check(feb[beach[5]][2] == "Beach with dog 2", "section opens on the sub-album's cover")
    scans = [it[2] for it in m[("Travel", "Scans")]["items"] if it[1] == "s"]
    check(scans == ["First Trip", "Second Trip", "Tenth Trip, from the description"],
          "SECTIONS_BY_NAME: sections by album name (2 before 10), order numbers not shown", scans)
    dated = [it[2] for it in feb if it[1] == "s"]
    check(dated == ["Beach Day", "Hike"], "other albums: sections by date", dated)
    italy = m[("Travel", "Italy")]["items"]
    check(not any(it[1] == "s" for it in italy), "one-entry sections get no heading")
    doc = [it for it in italy if it[1] == "d"]
    check(len(doc) == 1 and doc[0][2] == "City Guide" and doc[0][7] == "Travel/Italy/guide.pdf",
          "PDF pages shown as one PDF entry, named without ', page N'", doc)
    return idx, m


def http_checks(s, idx, m):
    print("\nWeb server")
    from fake_immich import ASSETS, NO_ALBUM, uid
    pub = m[("2025", "Feb")]["items"][0][0]
    unpublished = NO_ALBUM[0]["id"]
    archived = uid("2025/Jan/archived.jpg")
    shared = uid("Other/theirs.jpg")
    vid = uid("2025/Jan/sledding.mp4")
    st, ct, _ = get(s.url + "img/" + pub)
    check(st == 200 and ct.startswith("image/"), "preview of a published photo")
    check(get(s.url + "thumb/" + pub)[0] == 200 and get(s.url + "orig/" + pub)[0] == 200, "thumbnail and original")
    check(get(s.url + "video/" + vid)[0] == 200, "video stream")
    for name, aid in (("a photo in no album", unpublished), ("an archived photo", archived),
                      ("someone else's shared album", shared)):
        check(get(s.url + "img/" + aid)[0] == 404 and get(s.url + "orig/" + aid)[0] == 404,
              f"refuses {name}")
    st, ct, _ = get(s.url + "pdf/Travel/Italy/guide.pdf")
    check(st == 200 and ct.startswith("application/pdf"), "serves a PDF", (st, ct))
    st, ct, body = get(s.url + "favicon")
    check(st == 200 and "svg" in ct and body == (REPO / "web/site/favicon.svg").read_bytes(),
          "no custom favicon: the site's own favicon.svg", (st, ct))
    (s.tmp / "custom").mkdir(exist_ok=True)
    (s.tmp / "custom/favicon.png").write_bytes(b"\x89PNG\r\n\x1a\n custom")
    st, ct, body = get(s.url + "favicon")
    st2, ct2, _ = get(s.url + "favicon.ico")
    check(st == 200 and ct == "image/png" and body.endswith(b"custom") and ct2 == "image/png",
          "custom/favicon.png replaces it (also at /favicon.ico)", (st, ct, ct2))
    (s.tmp / "custom/favicon.png").unlink()
    check(get(s.url + "pdf/Travel/Italy/../../data/build.log")[0] == 404 and get(s.url + "pdf/x.txt")[0] == 404,
          "PDF route: no climbing out of the folder, only .pdf")
    st, _, body = get(s.url + "smart?q=beach%20dog", {"CF-Connecting-IP": "198.51.100.1"})
    g = json.loads(body).get("g", []) if st == 200 else []
    check(st == 200 and g, "context search answers", (st, body[:200]))
    feb = next(x for x in idx["months"] if x["m"] == "Feb")
    beach = [feb["off"] + j for j, it in enumerate(m[("2025", "Feb")]["items"]) if it[2].startswith("Beach with dog")]
    check(g[:5] and set(g[:5]) == set(beach), "context search: best matches first, unpublished photo left out", g[:6])
    codes = [get(s.url + f"smart?q=x{i}", {"CF-Connecting-IP": "198.51.100.2"})[0] for i in range(10)]
    check(codes.count(429) >= 4 and codes[0] == 200, "context search rate limited per visitor", codes)
    other = get(s.url + "smart?q=y", {"CF-Connecting-IP": "198.51.100.3"})[0]
    check(other == 200, "another visitor is not affected", other)
    visits = list((s.tmp / "visits").glob("visits-*.log"))
    text = visits[0].read_text() if visits else ""
    check("198.51.100.1" in text and "/smart?q=beach" in text, "visit log: real visitor address, search logged")
    check("/thumb/" not in text, "visit log leaves out thumbnails")


def browser_checks(s, idx, m):
    print("\nBrowser, desktop")
    from playwright.sync_api import sync_playwright
    errors = []
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        ctx = br.new_context(viewport={"width": 1600, "height": 900}, accept_downloads=True)
        p = ctx.new_page()
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.goto(s.url)
        p.wait_for_function("S.cur >= 0", timeout=20000)
        ev = p.evaluate
        here = lambda: ev("[S.months[S.curMi].y, S.months[S.curMi].m, S.curItem[2]]")
        check(here() == ["2025", "Feb", "February 0"], "opens on the newest album's cover", here())
        check(ev("$('title').scrollHeight <= $('title').clientHeight + 1"), "title fits its space")

        p.click("#yearbtn")
        check(p.locator("#menu .mi").all_inner_texts() == ["2025", "2024", "Travel"], "group menu")
        p.click("#menu .mi >> text=2024")
        check(ev("$('menu').dataset.kind") == "month" and here()[1] == "Feb",
              "choosing a group opens its albums, does not move yet")
        p.click("#menu .mi >> text=December")
        p.wait_for_function("S.curMi >= 0 && S.months[S.curMi].m === 'Dec'")
        check(here()[2] == "Holiday party 2", "album opens on its cover", here())
        check(p.locator("details.sec[open] summary").all_inner_texts() == ["Holiday Party (4)"],
              "the cover's section opens by itself")

        p.keyboard.press("ArrowUp")
        p.wait_for_function("S.curMi >= 0 && S.months[S.curMi].m === 'Jan'")
        check(here()[:2] == ["2025", "Jan"], "Up: the later album")
        p.keyboard.press("ArrowDown")
        p.wait_for_function("S.curMi >= 0 && S.months[S.curMi].m === 'Dec'")
        check(here()[:2] == ["2024", "Dec"], "Down: the earlier album")
        last = ev("(() => { const d = S.months[S.curMi]; return d.off + d.n - 1; })()")
        ev(f"go({last})")
        p.wait_for_function(f"S.cur === {last}")
        p.keyboard.press("ArrowRight")
        p.wait_for_function("S.curMi >= 0 && S.months[S.curMi].m === 'Jan'")
        check(here()[2] == "Snow day 0", "Right from an album's last photo: the next album's first", here())

        p.goto(s.url + "?year=2025&month=feb")
        p.wait_for_function("S.curMi >= 0 && S.months[S.curMi].m === 'Feb'")
        sums = p.locator("details.sec summary")
        check(sums.all_inner_texts() == ["Beach Day (5)", "Hike (3)"], "sections, closed", sums.all_inner_texts())
        sums.nth(0).click()
        p.wait_for_function("S.curItem && S.curItem[2] === 'Beach with dog 2'")
        check(p.locator("details.sec[open]").count() == 1, "opening a section shows its cover")
        sums.nth(1).click()
        p.wait_for_function("S.curItem && S.curItem[2].startsWith('Mountain hike')")
        check(p.locator("details.sec[open] summary").all_inner_texts() == ["Hike (3)"], "One Section Open closes the other")

        p.fill("#searchbox", "alice&&party")
        p.keyboard.press("Enter")
        p.wait_for_function("S.curItem && S.curItem[2].startsWith('Holiday party')")
        check(True, "search with &&")
        p.fill("#searchbox", "w:beach")
        p.keyboard.press("Enter")
        p.wait_for_function("$('picname').textContent.includes('match')")
        check(p.inner_text("#picname").startswith("5 photos"), "w: counts", p.inner_text("#picname"))
        wc = {}
        for who in ("Alice", "Bob"):
            p.fill("#searchbox", "w:" + who)
            p.keyboard.press("Enter")
            p.wait_for_function(f"$('picname').textContent.toLowerCase().includes('match {who.lower()}')")
            wc[who] = int(p.inner_text("#picname").split()[0])
        people = p.evaluate("fetch(S.base + 'people.txt').then(r => r.text())")
        rows = [l.split() for l in people.splitlines()[4:] if l.strip()]
        want = sorted([[w, str(n)] for w, n in wc.items()] + [["Carol", "0"]], key=lambda r: -int(r[1]))
        check(people.startswith("Identified people (3)") and rows == want,
              "people.txt: named, visible people with their w: counts, most first", rows)
        ctype = p.evaluate("fetch(S.base + 'people.txt').then(r => r.headers.get('content-type'))")
        check("utf-8" in (ctype or "").lower(), "people.txt is sent as UTF-8 text", ctype)
        p.evaluate("toggle('more', true)")
        with ctx.expect_page() as tab:
            p.click("#peoplebtn")
        check(tab.value.url.endswith("/people.txt"), "Identified People (More) opens people.txt", tab.value.url)
        tab.value.close()
        pool = ev("""(async () => { const l = await ask({op: 'list', q: ''}); const out = [];
                     for (const g of l) { const [mi, it] = await itemAt(g); out.push([S.months[mi].y, it[1]]); }
                     return out; })()""")
        check(pool and all(y != "Travel" and t == "p" for y, t in pool),
              "random pool: photos only, RANDOM_EXCLUDE group left out", len(pool))

        lone = m[("Travel", "Italy")]["items"]
        lone_id = next(it[0] for it in lone if it[2] == "Lone photo")
        p.goto(s.url + "?id=" + lone_id)
        p.wait_for_function("S.curItem && S.curItem[2] === 'Lone photo'")
        check(True, "link to a photo by id")
        p.goto(s.url + "?year=2025&month=feb&search=beach")
        p.wait_for_function("S.curItem && S.curItem[2].startsWith('Beach with dog')")
        check(here()[2] == "Beach with dog 4", "album + search link starts at the album's last match", here())

        p.goto(s.url + "?year=Travel&month=Italy")
        p.wait_for_function("S.curMi >= 0 && S.months[S.curMi].m === 'Italy'")
        docs = p.locator("#navg > .bb.doc")
        check(docs.count() == 1 and docs.first.inner_text() == "City Guide", "PDF entry in the album list")
        docs.first.click()
        p.wait_for_function("S.curItem && S.curItem[1] === 'd'")
        check("pdf/Travel/Italy/guide.pdf" in (p.get_attribute("#docframe", "src") or ""), "PDF shown in the photo space")
        check(p.get_attribute("#dlbtn", "href") == "pdf/Travel/Italy/guide.pdf", "download gives the PDF")

        small = next(it[0] for it in m[("2025", "Jan")]["items"] if it[5] == "small.jpg")
        p.goto(s.url + "?id=" + small)
        p.wait_for_function("S.curItem && S.curItem[5] === 'small.jpg'")
        check("/orig/" in ev("img.src") and not p.is_visible("#dlbtn"), "small photo: original shown, no download button")
        check(p.inner_text("#tagspan").startswith("small.jpg"), "info bar starts with the file name")
        p.wait_for_function("img.complete && $('imgback').offsetWidth > 0")
        bk = ev("""(() => { const b = $('imgback').getBoundingClientRect(), k = Math.min(img.clientWidth / img.naturalWidth, img.clientHeight / img.naturalHeight, 1);
                   return [Math.round(b.width), Math.round(b.height), Math.round(img.naturalWidth * k), Math.round(img.naturalHeight * k)]; })()""")
        check("?v=" in ev("img.getAttribute('src')"), "picture address carries the version tag", ev("img.getAttribute('src')"))
        check(bk[:2] == bk[2:], "original shown as it is: white backdrop exactly behind it (transparent GIFs)", bk)
        p.set_viewport_size({"width": 2400, "height": 1600})
        p.wait_for_timeout(300)
        big = ev("[Math.round($('imgback').getBoundingClientRect().width), img.naturalWidth, img.clientWidth, getComputedStyle(img).objectFit]")
        check(big[0] == big[1] and big[3] == "scale-down",
              "small original on a big screen: shown at its own size, not enlarged", big)
        low = next(it[0] for it in m[("2025", "Jan")]["items"] if it[5] == "lowprev.heic")
        p.goto(s.url + "?id=" + low)
        p.wait_for_function("S.curItem && S.curItem[5] === 'lowprev.heic' && img.complete && img.naturalWidth > 0")
        p.wait_for_timeout(200)
        lp = ev("""(() => { const r = $('imgback').getBoundingClientRect(); return [img.naturalWidth, Math.round(img.getBoundingClientRect().width),
                   Math.round(Math.min($('photodiv').clientWidth, $('photodiv').clientHeight * 4 / 3, 2560))]; })()""")
        check(lp[0] == 800 and abs(lp[1] - lp[2]) <= 2,
              "small preview of a big photo: enlarged to fill the space, up to the photo's own 2560 pixels", lp)
        p.set_viewport_size({"width": 4400, "height": 3000})
        p.wait_for_timeout(300)
        wide = ev("[Math.round(img.getBoundingClientRect().width), $('photodiv').clientWidth]")
        check(wide[0] == 2560 and wide[1] > 2560, "on a screen wider than the photo: no larger than its 2560 pixels", wide)
        p.goto(s.url + "?id=" + small)
        p.wait_for_function("S.curItem && S.curItem[5] === 'small.jpg'")
        p.set_viewport_size({"width": 1600, "height": 900})
        p.keyboard.press("ArrowLeft")
        p.wait_for_function("S.curItem && S.curItem[5] !== 'small.jpg'")
        check(not p.is_visible("#imgback") or ev("S.curItem[6]"), "no backdrop behind a preview")
        if ev("S.curItem[1]") == "p" and not ev("S.curItem[6]"):
            with p.expect_download() as d:
                p.click("#dlbtn")
            check(d.value.suggested_filename == ev("S.curItem[5]"), "download saves the original file name")

        p.click("#morebtn")
        p.click("#ctxbtn")
        check(not p.is_visible("#more") and ev("S.contextual"), "Contextual Search on (and More closes)")
        p.fill("#searchbox", "beach dog")
        p.keyboard.press("Enter")
        p.wait_for_function("S.curItem && S.curItem[2].startsWith('Beach with dog')")
        first = ev("S.cur")
        p.fill("#searchbox", "beach dog")
        p.keyboard.press("Enter")
        p.wait_for_function(f"S.cur !== {first}")
        check(ev("S.curItem[2]").startswith("Beach with dog"), "contextual Find: best match, then the next")
        p.reload()
        p.wait_for_function("S.cur >= 0")
        check(ev("S.contextual"), "Contextual Search setting remembered")

        p.click("#morebtn")
        p.click("button[data-act=history]")
        p.locator("#histgrid img").first.click()
        check(not p.is_visible("#hist"), "choosing from History closes it")
        check(not errors, "no script errors (desktop)", errors[:3])

        print("\nBrowser, phone")
        mp = br.new_page(viewport={"width": 400, "height": 800}, is_mobile=True, has_touch=True)
        mp.on("pageerror", lambda e: errors.append(str(e)))
        mp.goto(s.url + "?year=2025&month=jan")
        mp.wait_for_function("S.cur >= 0")
        check(mp.evaluate("document.body.className") == "mobile" and mp.is_visible("#cntrl"), "phone layout")
        before = mp.evaluate("S.cur")
        mp.click("#c-next")
        mp.wait_for_function(f"S.cur !== {before}")
        check(mp.evaluate("S.cur") == before + 1, "next button")
        last = mp.evaluate("(() => { const m = S.months[S.curMi]; return m.off + m.n - 1; })()")
        check(mp.inner_text("#c-first") == "\u21e5", "end button starts as ⇥ (last photo)", mp.inner_text("#c-first"))
        mp.click("#c-first")
        mp.wait_for_function("S.cur !== %d" % (before + 1))
        at_end = mp.evaluate("[S.cur, S.months[S.curMi].off, S.months[S.curMi].n]")
        check(at_end[1] <= at_end[0] <= last and at_end[0] > before + 1 and mp.inner_text("#c-first") == "\u21e4",
              "⇥ goes to the album's last photo, then becomes ⇤", at_end)
        mp.click("#c-first")
        mp.wait_for_function("S.cur < %d" % at_end[0])
        first = mp.evaluate("S.cur")
        check(first <= before and mp.inner_text("#c-first") == "\u21e5", "⇤ goes to the first photo, then becomes ⇥ again", first)
        mp.click("#c-first")
        mp.wait_for_function("S.cur !== %d" % first)
        mp.click("#c-dn")
        mp.wait_for_function("S.curMi >= 0 && S.months[S.curMi].m === 'Feb'")
        check(True, "up-arrow button: the later album")
        check(mp.inner_text("#c-first") == "\u21e5", "another album turns ⇤ back into ⇥", mp.inner_text("#c-first"))
        mp.click("#yearbtn")
        box = mp.evaluate("(() => { const r = $('menu').getBoundingClientRect(); return [r.right <= innerWidth, r.bottom <= innerHeight]; })()")
        check(box == [True, True], "group menu fits the phone screen")
        check(not errors, "no script errors (phone)", errors[:3])
        br.close()


def main():
    sys.path.insert(0, str(REPO / "tests"))
    with Site() as s:
        print(f"site {s.url}   fake Immich {s.immich}   files {s.tmp}")
        idx, m = data_checks(s)
        http_checks(s, idx, m)
        browser_checks(s, idx, m)
    failed = [r for r in RESULTS if not r[0]]
    print(f"\n{len(RESULTS) - len(failed)} of {len(RESULTS)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
