#!/usr/bin/env python3
"""build.py -- turn one Immich user's albums into the static data the front end reads.

Immich is only read, never changed. Everything is configured with environment variables
(see README.md); the important ones are IMMICH_URL and IMMICH_API_KEY.

Albums become a three-level menu: group / album / section.
    "2025/Aug"            group 2025, album Aug
    "2025-08 (Aug)"       the same ("YYYY-MM" is read as year and month)
    "2025/Aug/Birthday"   section "Birthday" inside 2025/Aug
    "Travel/Mexico/Guadalajara_2024"
    "Kenilworth"          a one-level name goes into the group UNFILED_GROUP ("Albums")

Output, under DATA_DIR (default /data):
    site/index.json             menu, month offsets, which version folder to read
    site/<version>/m<i>.json    one file per album (menu position i): diary text and items
    site/<version>/s<k>.json    search shard for group k (all its photos and videos)
    site/<version>/diaries.json every album description, newest first
    site/<version>/people.txt   each person named in Immich, with how many photos  w:name  finds
    allowed.map                 asset ids the web server may fetch from Immich
    build.log                   the report of the most recent run
Optional input:
    generated.csv               asset_id,description##tags  (e.g. from an AI tagger).
                                The description is used only where Immich has none;
                                the tags are always added to the hidden tags.
"""
import hashlib
import json
import os
import re
import shutil
import signal
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

# ----------------------------------------------------------------------------- settings
def env(name, default=""):
    return os.environ.get(name, default).strip()


IMMICH_URL = env("IMMICH_URL").rstrip("/")
API_KEY = env("IMMICH_API_KEY")
DATA_DIR = Path(env("DATA_DIR", "/data"))
SITE_TITLE = env("SITE_TITLE", "Photo Albums")
INCLUDE_SHARED = env("INCLUDE_SHARED", "false").lower() in ("1", "true", "yes", "on")
UNFILED_GROUP = env("UNFILED_GROUP", "Albums")
GROUP_ORDER = [g.strip() for g in env("GROUP_ORDER").split(",") if g.strip()]
# groups ("Other") or single albums ("Older/Journals") left out of random picks
RANDOM_EXCLUDE = {re.sub(r"\s*/\s*", "/", g.strip()).lower() for g in env("RANDOM_EXCLUDE").split(",") if g.strip()}
# albums ("group/album") whose sections go by album name instead of by date (for scans and
# other photos whose dates are wrong or missing)
SECTIONS_BY_NAME = {re.sub(r"\s*/\s*", "/", g.strip()).lower() for g in env("SECTIONS_BY_NAME").split(",") if g.strip()}
INTERVAL = float(env("INTERVAL_MINUTES", "60") or 60)
PREVIEW_SIZE = int(env("PREVIEW_SIZE", "1440") or 1440)   # Immich's preview size (long side)
WEB_TYPES = {"jpg", "jpeg", "png", "gif", "webp"}
MAX_HEADING = 60                                          # longer first paragraphs are captions
KEEP_VERSIONS = 3
PDF_DIR = Path(env("PDF_DIR", "/pdfs"))                   # original PDFs (optional), see README
SMART_PORT = int(env("SMART_PORT", "8000") or 8000)       # context search, for the web server

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
LONG = ["January", "February", "March", "April", "May", "June", "July", "August",
        "September", "October", "November", "December"]
MONTH_ALIAS = {}
for _i, (_s, _l) in enumerate(zip(MONTHS, LONG)):
    for _a in (_s, _l, str(_i + 1), f"{_i + 1:02d}"):
        MONTH_ALIAS[_a.lower()] = _i
MONTH_ALIAS["sept"] = 8

US_STATES = {
    "Alabama": "AL", "Alaska": "AK", "Arizona": "AZ", "Arkansas": "AR", "California": "CA",
    "Colorado": "CO", "Connecticut": "CT", "Delaware": "DE", "District of Columbia": "DC",
    "Florida": "FL", "Georgia": "GA", "Hawaii": "HI", "Idaho": "ID", "Illinois": "IL",
    "Indiana": "IN", "Iowa": "IA", "Kansas": "KS", "Kentucky": "KY", "Louisiana": "LA",
    "Maine": "ME", "Maryland": "MD", "Massachusetts": "MA", "Michigan": "MI", "Minnesota": "MN",
    "Mississippi": "MS", "Missouri": "MO", "Montana": "MT", "Nebraska": "NE", "Nevada": "NV",
    "New Hampshire": "NH", "New Jersey": "NJ", "New Mexico": "NM", "New York": "NY",
    "North Carolina": "NC", "North Dakota": "ND", "Ohio": "OH", "Oklahoma": "OK", "Oregon": "OR",
    "Pennsylvania": "PA", "Rhode Island": "RI", "South Carolina": "SC", "South Dakota": "SD",
    "Tennessee": "TN", "Texas": "TX", "Utah": "UT", "Vermont": "VT", "Virginia": "VA",
    "Washington": "WA", "West Virginia": "WV", "Wisconsin": "WI", "Wyoming": "WY",
    "Puerto Rico": "PR"}
USA = ("United States", "United States of America", "USA")
JUNK_DESC = [r"^OLYMPUS DIGITAL CAMERA", r"^SONY DSC", r"^DCIM", r"^This video is about",
             r"Google Chrome$", r"^(untitled|default|image)$"]


TAGGED = {}           # asset id -> Immich tags (read each build: search results have none)
SEEN_PEOPLE = set()   # names met on assets: the people list if Immich's cannot be read


# ----------------------------------------------------------------------------- log
class Log:
    def __init__(self):
        self.lines = []

    def __call__(self, *a):
        s = " ".join(str(x) for x in a)
        print(s, flush=True)
        self.lines.append(s)


log = Log()


# ----------------------------------------------------------------------------- Immich
class Immich:
    def __init__(self, url, key):
        self.url, self.key = url, key

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        h = {"x-api-key": self.key, "Accept": "application/json"}
        if data is not None:
            h["Content-Type"] = "application/json"
        req = urllib.request.Request(self.url + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"{method} {path}: HTTP {e.code}: "
                               f"{e.read().decode('utf-8', 'replace')[:300]}") from None
        except urllib.error.URLError as e:
            raise RuntimeError(f"{method} {path}: cannot reach Immich at {self.url} "
                               f"({e.reason})") from None

    def me(self):
        return self.call("GET", "/api/users/me")

    def people(self):
        """Names of the named, visible people in Immich's People page."""
        names, page = [], 1
        while True:
            r = self.call("GET", f"/api/people?withHidden=false&page={page}&size=500") or {}
            for p in r.get("people") or []:
                n = clean(p.get("name"))
                if n and not p.get("isHidden") and n not in names:
                    names.append(n)
            if not r.get("hasNextPage") or not r.get("people"):
                return names
            page += 1

    def albums(self, include_shared, me):
        """Your albums, and with include_shared those others share with you. Immich 3 lists
        only your own unless asked for ?shared=true; Immich 4 lists both and ignores that, so
        albums are kept or dropped by their owner, which works with either."""
        out = {a["id"]: a for a in self.call("GET", "/api/albums") or []}
        if include_shared:
            for a in self.call("GET", "/api/albums?shared=true") or []:
                out.setdefault(a["id"], a)
            return list(out.values())
        return [a for a in out.values() if album_owner(a) in (None, me)]

    def tagged(self):
        """{asset id: [tag values]}. Search results carry no tags, so ask, tag by tag, which
        assets have it: one search per tag rather than one call per asset."""
        out = {}
        for t in self.call("GET", "/api/tags") or []:
            v = clean(t.get("value") or t.get("name"))
            page = 1
            while v:
                res = self.call("POST", "/api/search/metadata",
                                {"tagIds": [t["id"]], "page": page, "size": 1000})
                block = (res or {}).get("assets", {})
                for a in block.get("items", []):
                    if v not in out.setdefault(a["id"], []):
                        out[a["id"]].append(v)
                if not block.get("nextPage"):
                    break
                page = int(block["nextPage"])
        return out

    def album_assets(self, album):
        items, page = [], 1
        while True:
            res = self.call("POST", "/api/search/metadata",
                            {"albumIds": [album["id"]], "withExif": True, "withPeople": True,
                             "page": page, "size": 1000})
            block = (res or {}).get("assets", {})
            items.extend(block.get("items", []))
            if not block.get("nextPage"):
                break
            page = int(block["nextPage"])
        if not items and album.get("assetCount"):
            # e.g. an album shared by another user: search only covers your own photos
            full = self.call("GET", f"/api/albums/{album['id']}?withoutAssets=false") or {}
            items = full.get("assets") or []
        return items


# ----------------------------------------------------------------------------- versions
def file_version(x):
    """A short tag that changes when the photo's file or Immich's preview of it changes
    (Immich updates updatedAt when it writes new previews, and on other edits).
    Picture addresses carry it (img/<id>?v=<tag>), so a replaced photo gets a new address and
    neither nginx's cache nor a browser's keeps showing the old picture."""
    key = "|".join(str(x.get(k) or "") for k in ("checksum", "thumbhash", "fileModifiedAt", "updatedAt"))
    key += f"|{PREVIEW_SIZE}"     # previews regenerated at a new size: change PREVIEW_SIZE to match
    return hashlib.sha1(key.encode()).hexdigest()[:8]


# ----------------------------------------------------------------------------- albums
def album_owner(a):
    """Owner's user id: ownerId in Immich 3; in Immich 4 the album user with the owner role."""
    if a.get("ownerId"):
        return a["ownerId"]
    if (a.get("owner") or {}).get("id"):
        return a["owner"]["id"]
    for u in a.get("albumUsers") or []:
        if u.get("role") == "owner":
            return (u.get("user") or {}).get("id")
    return None


def parse_album(name):
    """Album name -> (group, album, section) or None."""
    parts = [p.strip() for p in (name or "").split("/") if p.strip()]
    if not parts:
        return None
    m = re.fullmatch(r"(\d{4})-(\d{1,2})(?:\s*\(.*\))?", parts[0])
    if m and 1 <= int(m[2]) <= 12:
        parts = [m[1], MONTHS[int(m[2]) - 1]] + parts[1:]
    if len(parts) == 1:
        parts = [UNFILED_GROUP, parts[0]]
    group, alb = parts[0], parts[1]
    if re.fullmatch(r"\d{4}", group) and alb.lower() in MONTH_ALIAS:
        alb = MONTHS[MONTH_ALIAS[alb.lower()]]
    section = " / ".join(parts[2:])
    return group, alb, section


def natural(s):
    """Sort key that puts 'p-2' before 'p-10'."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def is_year(g):
    return re.fullmatch(r"\d{4}", g) is not None


def group_key(g):
    """Years newest first, then GROUP_ORDER, then the rest alphabetically."""
    if is_year(g):
        return (0, -int(g), "")
    if g in GROUP_ORDER:
        return (1, GROUP_ORDER.index(g), "")
    return (2, 0, g.lower())


def album_key(group, alb):
    """Within a group: months newest first, then other albums alphabetically."""
    if is_year(group) and alb in MONTHS:
        return (0, -MONTHS.index(alb), "")
    return (1, 0, alb.lower())


# ----------------------------------------------------------------------------- assets
def clean(s):
    s = (s or "").replace("\u0000", "")
    return re.sub(r"\s+", " ", s).strip()


def is_junk(d):
    return any(re.search(p, d.strip(), re.I) for p in JUNK_DESC)


def when(asset):
    """Local date-time string 'YYYY-MM-DD HH:MM:SS' for sorting and display, or ''."""
    ex = asset.get("exifInfo") or {}
    for v in (asset.get("localDateTime"), ex.get("dateTimeOriginal"), asset.get("fileCreatedAt")):
        if v:
            try:
                d = datetime.fromisoformat(v.replace("Z", "+00:00"))
                return d.strftime("%Y-%m-%d %H:%M:%S")
            except ValueError:
                pass
    return ""


def place(ex):
    city, state, country = ex.get("city"), ex.get("state"), ex.get("country")
    if country in USA:
        st = US_STATES.get(state or "", state or "")
        return ", ".join(x for x in (city, st) if x)
    return ", ".join(x for x in (city or state, country) if x)


def names_phrase(names):
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    if len(names) > 4:
        return ", ".join(names[:3]) + f" and {len(names) - 3} others"
    return ", ".join(names[:-1]) + " and " + names[-1]


def long_side(asset):
    """The photo's longer side in pixels (0 if Immich doesn't know): the page enlarges a small
    preview up to this, never beyond."""
    ex = asset.get("exifInfo") or {}
    w = asset.get("width") or ex.get("exifImageWidth") or 0
    h = asset.get("height") or ex.get("exifImageHeight") or 0
    try:
        return int(max(w, h))
    except (TypeError, ValueError):
        return 0


def show_original(asset):
    """1 if the site should show the original file rather than Immich's preview: a GIF (so
    animations play) or a photo a browser can show that is no bigger than the preview."""
    if asset.get("type") != "IMAGE":
        return 0
    name = (asset.get("originalFileName") or "").lower()
    ext = name.rsplit(".", 1)[-1] if "." in name else ""
    mime = (asset.get("originalMimeType") or "").lower()
    if ext not in WEB_TYPES and mime.split("/")[-1] not in WEB_TYPES:
        return 0
    if ext == "gif" or mime == "image/gif":
        return 1
    ex = asset.get("exifInfo") or {}
    w = asset.get("width") or ex.get("exifImageWidth")
    h = asset.get("height") or ex.get("exifImageHeight")
    return 1 if w and h and max(w, h) <= PREVIEW_SIZE else 0


def keep(asset):
    if asset.get("isTrashed") or asset.get("isArchived"):
        return False
    vis = asset.get("visibility")
    if vis is not None and vis != "timeline":
        return False
    return asset.get("type") in ("IMAGE", "VIDEO")


def date_words(w):
    """'April 2026' for a date: searchable, though no longer shown among the tags."""
    return f"{LONG[int(w[5:7]) - 1]} {w[:4]}" if w and len(w) >= 7 and w[5:7].isdigit() else ""


def tidy_tags(tags, w):
    """-> (tags, places). Drops a parent tag whose child is also there (Immich gives a photo
    tagged Location/Mesa both 'Location' and 'Location/Mesa'), date words that only repeat the
    photo's own date (Apr, April, 2026), and takes out place tags (Geo=..., Location/...)."""
    own = set()
    if w:
        own = {w[:4], MONTHS[int(w[5:7]) - 1].lower(), LONG[int(w[5:7]) - 1].lower()}
    out, places = [], []
    for t in tags:
        m = re.match(r"(?i)\s*(geo|location|place)\s*[=:/]\s*(.+)$", t)
        if m:
            places.append(m[2].strip())
            continue
        low = t.lower().strip()
        if low in ("geo", "location", "place"):
            continue
        if any(o != t and o.lower().startswith(low + "/") for o in tags):
            continue
        if low in own:
            continue
        out.append(t)
    return out, places


def date_disagrees(w, album):
    """Does the photo's date (YYYY-MM-...) fall outside its year / month album?"""
    g, a = album
    if not is_year(g):
        return False
    if w[:4] != g:
        return True
    return a in MONTHS and MONTHS.index(a) != int(w[5:7]) - 1


def shown_name(asset, album):
    """The file name as shown: with the folders below the album's own folder, so a photo in
    .../2026/Apr/Snorkel/60.jpg in the album 2026 / Apr reads Snorkel/60.jpg. The album's folder
    is the last folder named like a year, a month or the album; with none of those, the name alone."""
    name = asset.get("originalFileName") or ""
    folders = (asset.get("originalPath") or "").replace("\\", "/").split("/")[:-1]
    g, a = album or ("", "")
    marks = {g.lower(), a.lower()} - {""}
    months = {m.lower() for m in MONTHS + LONG}
    last = -1
    for i, f in enumerate(folders):
        fl = f.lower()
        if fl in marks or fl in months or re.fullmatch(r"\d{4}([-_ ]\d{2})?([-_ ].*)?", fl):
            last = i
    if last < 0:
        return name
    return "/".join([f for f in folders[last + 1:] if f] + [name])


def describe(asset, generated, album=None):
    """-> (description, [hidden tags], type letter). album: (group, album name) the photo is in.
    The info bar shows the album and the date already, so date words are left out of the tags
    unless the photo's date disagrees with its album; place names are given once, as
    'Location: ...', with a second only where a tag names a different place."""
    ex = asset.get("exifInfo") or {}
    raw = ex.get("description") or ""
    desc, _, oldtags = raw.partition("##")         # '##' tags, as on mcafeefamily
    desc = clean(desc)
    if desc and is_junk(desc):
        desc = ""
    tags = [clean(t) for t in oldtags.split(";") if clean(t)]
    people = []
    for p in asset.get("people") or []:
        n = clean(p.get("name"))
        if n and not p.get("isHidden") and n not in people:
            people.append(n)
            SEEN_PEOPLE.add(n)
    for t in asset.get("tags") or []:
        v = clean(t.get("value") or t.get("name"))
        if v:
            tags.append(v)
    tags += TAGGED.get(asset.get("id"), [])
    where = place(ex)
    w = when(asset)
    gdesc, gtags = generated.get(asset["id"], ("", []))
    if not desc:
        desc = gdesc
    if not desc:
        bits = [names_phrase(people), where]
        desc = ", ".join(b for b in bits if b)
    if not desc and w:
        d = datetime.strptime(w[:10], "%Y-%m-%d")
        desc = f"{d.day} {LONG[d.month - 1]} {d.year}"
    if not desc:
        desc = "Untitled"
    tags, places = tidy_tags(tags + gtags, w)
    extra = people + tags
    if w and album and date_disagrees(w, album):
        extra.append(f"{LONG[int(w[5:7]) - 1]} {w[:4]}")
    seen_places = set()
    for pl in ([where] if where else []) + places:
        k = re.sub(r"[^0-9a-z]+", "", pl.lower())
        if k and k not in seen_places:
            seen_places.add(k)
            extra.append("Location: " + pl)
    # duplicates differing only in spaces/punctuation ('Hermosa Beach,CA' and 'Hermosa Beach, CA')
    # are dropped, as are tags already in the description
    seen, hidden = set(), []
    squash = lambda x: re.sub(r"[^0-9a-z]+", "", x.lower())
    dl = squash(desc)
    for t in extra:
        t = t.replace(";", ",").replace("##", "").strip()
        k = squash(t)
        bare = squash(t[len("Location: "):]) if t.startswith("Location: ") else k
        if k and k not in seen and bare not in dl:
            seen.add(k)
            hidden.append(t)
    return desc, hidden, ("v" if asset["type"] == "VIDEO" else "p")


def scan_pdfs():
    """PDFs in PDF_DIR: stem (lower case) -> [(folder, path)], paths relative to PDF_DIR."""
    out = {}
    if not PDF_DIR.is_dir():
        return out
    for f in PDF_DIR.rglob("*"):
        if f.is_file() and f.suffix.lower() == ".pdf":
            rel = f.relative_to(PDF_DIR).as_posix()
            folder = rel.rsplit("/", 1)[0] if "/" in rel else ""
            out.setdefault(f.stem.lower(), []).append((folder.lower(), rel))
    return out


def match_pdf_pages(pdfs, assets):
    """Page images of the PDFs: asset id -> (PDF path, page number). A page is named
    <pdf name>-p-<number>.<ext> and lives in the library folder that matches the PDF's folder in
    PDF_DIR (Immich path .../Older/Julia/01-p-01.jpg <-> PDF_DIR/Older/Julia/01.pdf)."""
    out = {}
    for x in assets:
        m = re.fullmatch(r"(.+)-p-(\d+)\.\w+", x.get("originalFileName") or "", re.I)
        if not m or m[1].lower() not in pdfs:
            continue
        cands = pdfs[m[1].lower()]
        adir = "/" + (x.get("originalPath") or "").rsplit("/", 1)[0].strip("/").lower()
        fits = [(folder, rel) for folder, rel in cands if not folder or adir.endswith("/" + folder)]
        if not fits and len(cands) == 1 and len(m[1]) >= 4:
            fits = cands                       # a distinctive name, filed elsewhere
        if fits:
            out[x["id"]] = (max(fits, key=lambda fr: len(fr[0]))[1], int(m[2]))
    return out


def read_generated(path):
    out = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip() or line.startswith("#") or "," not in line:
            continue
        aid, _, rest = line.partition(",")
        d, _, t = rest.partition("##")
        out[aid.strip()] = (clean(d), [clean(x) for x in t.split(";") if clean(x)])
    return out


def motion_halves(assets):
    """Ids of videos that are the moving half of a live/motion photo."""
    ids = {a.get("livePhotoVideoId") for a in assets if a.get("livePhotoVideoId")}
    stems = {(a.get("originalFileName") or "").rsplit(".", 1)[0]
             for a in assets if a.get("type") == "IMAGE"}
    for a in assets:
        if a.get("type") == "VIDEO" and (a.get("originalFileName") or "").rsplit(".", 1)[0] in stems:
            ids.add(a["id"])
    return ids


# ----------------------------------------------------------------------------- build
def build(api):
    started = time.time()
    SEEN_PEOPLE.clear()
    me = api.me()
    log(f"Immich user: {me.get('name') or me.get('email')} ({me['id']})")
    albums = api.albums(INCLUDE_SHARED, me["id"])
    if not INCLUDE_SHARED:
        albums = [a for a in albums if a.get("ownerId", me["id"]) == me["id"]]
    log(f"{len(albums)} albums ({'including' if INCLUDE_SHARED else 'not including'} "
        f"albums shared with you)")
    TAGGED.clear()
    try:
        TAGGED.update(api.tagged())
        if TAGGED:
            log(f"{len(TAGGED)} assets have Immich tags")
    except RuntimeError as e:
        log(f"  could not read Immich's tags ({e}); photos are published without them")
    generated = read_generated(DATA_DIR / "generated.csv")
    if generated:
        log(f"{len(generated)} generated descriptions/tags read from generated.csv")

    tree = {}   # (group, album) -> {"desc":..., "cover":..., "main": [assets], "sections": {}}
    for al in albums:
        parsed = parse_album(al.get("albumName"))
        if not parsed:
            log(f"  skipped album with no usable name: {al.get('albumName')!r}")
            continue
        g, a, s = parsed
        node = tree.setdefault((g, a), {"desc": "", "cover": None, "main": [], "sections": {}})
        try:
            assets = api.album_assets(al)
        except RuntimeError as e:
            log(f"  ERROR reading album {al.get('albumName')!r}: {e}")
            raise
        halves = motion_halves(assets)
        assets = [x for x in assets if keep(x) and x["id"] not in halves]
        desc = (al.get("description") or "").strip()
        if s:
            sec = node["sections"].setdefault(s, {"desc": "", "assets": [], "cover": None})
            sec["assets"] += assets
            sec["desc"] = desc or sec["desc"]
            sec["cover"] = al.get("albumThumbnailAssetId") or sec["cover"]
        else:
            node["main"] += assets
            node["desc"] = desc or node["desc"]
            node["cover"] = al.get("albumThumbnailAssetId") or node["cover"]

    # original PDFs: their page images in Immich are shown as the PDF itself
    pdfs = scan_pdfs()
    every = [x for node in tree.values() for x in node["main"] + [y for sec in node["sections"].values() for y in sec["assets"]]]
    page_of = match_pdf_pages(pdfs, every)
    if pdfs:
        matched = {rel for rel, _ in page_of.values()}
        allpdf = {rel for lst in pdfs.values() for _, rel in lst}
        log(f"{len(allpdf)} PDFs in the pdfs folder, {len(matched)} matched to pages in Immich")
        for rel in sorted(allpdf - matched)[:30]:
            log(f"  no pages found in Immich for {rel}")
        if len(allpdf - matched) > 30:
            log(f"  ... and {len(allpdf - matched) - 30} more")

    keys = sorted(tree, key=lambda k: (group_key(k[0]), album_key(*k)))
    keys = [k for k in keys if tree[k]["main"] or any(s["assets"] for s in tree[k]["sections"].values())]
    groups = []
    for g, _ in keys:
        if g not in groups:
            groups.append(g)

    # Each album's item list: its own photos and videos by date, then its sections (sub-albums),
    # each a heading row followed by its photos. A photo that is both in the album and in one of
    # its sections (the album's cover, kept in both in Immich) is shown once, in the section.
    # Section heading row: ["", "s", heading, diary, "", start] -- heading is the first paragraph
    # of the sub-album's description if short (else its name), diary the rest, start the position of the
    # sub-album's cover photo (else its first photo).
    # Photo/video row: [id, "p" or "v", description, hidden tags, date, file name, 1 if the site
    # shows the original file instead of Immich's preview, "", version tag (see file_version),
    # the photo's long side in pixels].
    # PDF row (its pages in Immich, shown once as the original PDF): [id of its first page, "d",
    # description, hidden tags, date, PDF file name, 0, path in the pdfs folder, version tag, long side].
    month_items, month_meta = [], []
    doc_first = {}                                       # PDF path -> asset id of its row
    for g, a in keys:
        node = tree[(g, a)]
        items, seen = [], set()

        def order(assets):
            names = [x.get("originalFileName") or "" for x in assets]
            if names and all(re.search(r"-p-\d+\.\w+$", n) for n in names):
                # pages of a PDF: page order, whatever their dates
                return sorted(assets, key=lambda x: natural(x.get("originalFileName") or ""))
            return sorted(assets, key=lambda x: (when(x) or "9999", natural(x.get("originalFileName") or "")))

        docs = set()

        def rows_for(assets):
            out = []
            for x in order(assets):
                if x["id"] in seen:
                    continue
                seen.add(x["id"])
                d, hidden, t = describe(x, generated, (g, a))
                pg = page_of.get(x["id"])
                if pg:                                   # a page of an original PDF
                    rel = pg[0]
                    if rel in docs:
                        continue                         # the PDF is listed once
                    docs.add(rel)
                    raw = clean(((x.get("exifInfo") or {}).get("description") or "").partition("##")[0])
                    name = re.sub(r",?\s*page\s*\d+\s*$", "", raw, flags=re.I).strip()
                    stem = rel.rsplit("/", 1)[-1][:-4].replace("_", " ")
                    out.append([x["id"], "d", name or stem, ";".join(hidden), when(x)[:16],
                                rel.rsplit("/", 1)[-1], 0, rel, file_version(x), long_side(x)])
                    doc_first[rel] = doc_first.get(rel, x["id"])
                    continue
                out.append([x["id"], t, d, ";".join(hidden), when(x)[:16],
                            shown_name(x, (g, a)), show_original(x), "", file_version(x), long_side(x)])
            return out

        in_sections = {x["id"] for sec in node["sections"].values() for x in sec["assets"]}
        items += rows_for([x for x in node["main"] if x["id"] not in in_sections])
        by_name = (f"{g}/{a}".lower() in SECTIONS_BY_NAME or
                   (is_year(g) and a in MONTHS and f"{g}/{LONG[MONTHS.index(a)]}".lower() in SECTIONS_BY_NAME))
        if by_name:      # sections in album-name order, e.g. "01 Barcelona", "02 Australia"
            secs = sorted(node["sections"].items(), key=lambda kv: natural(kv[0]))
        else:            # sections by their earliest photo, then by album name
            secs = sorted(node["sections"].items(),
                          key=lambda kv: (min((when(x) for x in kv[1]["assets"] if when(x)), default="9999"),
                                          natural(kv[0])))
        # A section needs at least two entries: one with a single entry (a PDF, a lone photo)
        # gets no heading, and its entry joins the album's own list, after the album's photos.
        singles, blocks = [], []
        for name, sec in secs:
            rows = rows_for(sec["assets"])
            if len(rows) < 2:
                singles += rows
                continue
            paras = [p.strip() for p in re.split(r"\n\s*\n", sec["desc"] or "") if p.strip()]
            # a long first paragraph (a caption, not a title) stays in the diary; the album's
            # name is the heading then
            if paras and len(paras[0]) <= MAX_HEADING:
                heading, diary = paras[0], paras[1:]
            else:
                heading, diary = name.replace("_", " "), paras
                if by_name:                      # a number that only sets the order is not shown
                    heading = re.sub(r"^\d+[\s._-]+", "", heading) or heading
            blocks.append((heading, diary, rows, sec["cover"]))
        items += singles
        for heading, diary, rows, cover in blocks:
            first = len(items) + 1
            start_at = next((first + k for k, r in enumerate(rows) if r[0] == cover), first)
            items.append(["", "s", heading, "\n\n".join(diary), "", start_at])
            items += rows
        start = next((i for i, it in enumerate(items) if it[0] == node["cover"]), None)
        if start is None:
            start = next((i for i, it in enumerate(items) if it[1] == "p"),
                         next((i for i, it in enumerate(items) if it[1] == "v"), 0))
        label = LONG[MONTHS.index(a)] if is_year(g) and a in MONTHS else a.replace("_", " ")
        month_items.append(items)
        month_meta.append({"y": g, "m": a, "label": label, "n": len(items), "start": start,
                           "diary": bool(node["desc"]), "desc": node["desc"],
                           "secdesc": [(it[2], it[3]) for it in items if it[1] == "s" and it[3]]})

    # Global sequence = menu order reversed (oldest album first), so Next moves forward in time.
    off = 0
    for i in reversed(range(len(month_meta))):
        month_meta[i]["off"] = off
        off += month_meta[i]["n"]
    total_items = off

    # always UTC, so names sort by age whatever TZ is set to (a local-time name once sorted
    # before older UTC ones and was cleaned away as the oldest)
    version = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    files = {}
    months_index = []
    for i, (meta, items) in enumerate(zip(month_meta, month_items)):
        files[f"m{i}.json"] = {"desc": meta["desc"], "items": items}
        months_index.append({k: meta[k] for k in ("y", "m", "label", "n", "start", "off", "diary")})
    for k, g in enumerate(groups):
        rows = []
        for i, meta in enumerate(month_meta):
            if meta["y"] != g:
                continue
            for j, it in enumerate(month_items[i]):
                if it[1] in ("p", "v", "d"):
                    rows.append((meta["off"] + j, it[0], it[1],
                                 (it[2] + "##" + it[3] + ";" + it[5] + ";" + date_words(it[4])).lower()))
        rows.sort()
        files[f"s{k}.json"] = {"g": [r[0] for r in rows], "id": [r[1] for r in rows],
                               "t": "".join(r[2] for r in rows), "x": [r[3] for r in rows]}
    # people.txt: each named person in Immich with the number of photos  w:<name>  finds
    # (description, tags or file name containing the name, capitals ignored), most first
    try:
        names = api.people()
    except RuntimeError as e:
        log(f"  could not read Immich's people ({e}); using the names found on photos")
        names = sorted(SEEN_PEOPLE)
    texts = [(it[2] + "##" + it[3] + ";" + it[5] + ";" + date_words(it[4])).lower()
             for items in month_items for it in items if it[1] == "p"]
    counts = sorted(((sum(1 for x in texts if n.lower() in x), n) for n in names),
                    key=lambda c: (-c[0], c[1].lower()))
    text_files = {}
    if counts:
        wn = max(len(n) for _, n in counts)
        text_files["people.txt"] = (
            f"Identified people ({len(counts)})\n\n"
            "The number of photos the search  w:name  finds for each person named in Immich:\n"
            "photos whose description, tags or file name contain the name.\n\n"
            + "".join(f"{n:<{wn}}  {c:>6}\n" for c, n in counts))
    diaries = []
    for meta in month_meta:
        title = meta["label"] if not is_year(meta["y"]) else f"{meta['label']} {meta['y']}"
        if meta["desc"]:
            diaries.append([title, meta["desc"]])
        for sname, sdesc in meta["secdesc"]:
            diaries.append([f"{title}: {sname}", sdesc])
    files["diaries.json"] = diaries
    # every page of a shown PDF -> the id of the PDF's row (context search finds pages)
    files["aliases.json"] = {aid: doc_first[rel] for aid, (rel, _) in page_of.items() if rel in doc_first}
    photos = sum(1 for items in month_items for it in items if it[1] == "p")
    videos = sum(1 for items in month_items for it in items if it[1] == "v")
    docs_n = sum(1 for items in month_items for it in items if it[1] == "d")
    index = {"title": SITE_TITLE, "built": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "version": version, "groups": groups, "months": months_index,
             "total": total_items, "photos": photos, "people": len(counts), "preview": PREVIEW_SIZE, "videos": videos, "pdfs": docs_n,
             "random_exclude": [k for k, g in enumerate(groups) if g.lower() in RANDOM_EXCLUDE],
             "random_exclude_albums": [i for i, m in enumerate(month_meta)
                                       if m["y"].lower() in RANDOM_EXCLUDE
                                       or f"{m['y']}/{m['m']}".lower() in RANDOM_EXCLUDE
                                       or f"{m['y']}/{m['label']}".lower() in RANDOM_EXCLUDE]}

    # Write only when something changed.
    digest = hashlib.sha256(json.dumps([index["title"], index["groups"], index["random_exclude_albums"],
                                        months_index, files, text_files],
                                       sort_keys=True).encode()).hexdigest()
    site = DATA_DIR / "site"
    site.mkdir(parents=True, exist_ok=True)
    stamp = DATA_DIR / "last_digest"
    if stamp.exists() and stamp.read_text() == digest and serving_ok(site):
        log(f"No changes ({photos} photos, {videos} videos, {docs_n} PDFs in {len(month_meta)} albums).")
        return
    vdir = site / version
    tmp = site / (version + ".tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    if vdir.exists():                            # two builds within one second
        shutil.rmtree(vdir)
    tmp.mkdir()
    for name, data in files.items():
        (tmp / name).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                                encoding="utf-8")
    for name, text in text_files.items():
        (tmp / name).write_text(text, encoding="utf-8")
    os.replace(tmp, vdir)
    ids = sorted({it[0] for items in month_items for it in items if it[0]})
    amap = DATA_DIR / "allowed.map.tmp"
    amap.write_text("".join(f'"{i}" 1;\n' for i in ids))
    os.replace(amap, DATA_DIR / "allowed.map")
    itmp = site / "index.json.tmp"
    itmp.write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(itmp, site / "index.json")
    stamp.write_text(digest)
    # remove old versions, oldest first by when they were written, keeping a few for pages
    # still open; never the one just written
    old = sorted((p for p in site.iterdir() if p.is_dir() and p != vdir
                  and re.fullmatch(r"\d{8}-\d{6}(\.tmp)?", p.name)), key=lambda p: p.stat().st_mtime)
    for p in old[:max(0, len(old) - (KEEP_VERSIONS - 1))]:
        shutil.rmtree(p, ignore_errors=True)
    log(f"Wrote version {version}: {photos} photos, {videos} videos, {docs_n} PDFs, {len(month_meta)} albums "
        f"in {len(groups)} groups, {len(diaries)} diaries ({time.time() - started:.0f} s).")


# ----------------------------------------------------------------------------- context search
# The browser cannot ask Immich itself (the API key stays on the server), and Immich's answers
# include photos that are not published. So the web server passes  /smart?q=...  to this small
# server, which asks Immich's smart (context) search and returns only published photos, as their
# positions in the site's sequence, best match first:  {"g": [12345, 678, ...]}
PUBLISHED = {}                                  # asset id -> position (g) of its first listing


def load_published():
    """Asset id -> position, from the site data now being served."""
    global PUBLISHED
    try:
        idx = json.loads((DATA_DIR / "site/index.json").read_text(encoding="utf-8"))
        out = {}
        for k in range(len(idx["groups"])):
            sh = json.loads((DATA_DIR / "site" / idx["version"] / f"s{k}.json").read_text(encoding="utf-8"))
            for g, i in zip(sh["g"], sh["id"]):
                if i not in out or g < out[i]:
                    out[i] = g
        try:                                    # pages of a shown PDF lead to the PDF
            al = json.loads((DATA_DIR / "site" / idx["version"] / "aliases.json").read_text(encoding="utf-8"))
            for page, first in al.items():
                if first in out:
                    out.setdefault(page, out[first])
        except (OSError, ValueError):
            pass
        PUBLISHED = out
    except (OSError, ValueError, KeyError):
        pass


class SmartHandler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path != "/smart":
            return self.reply(404, {"error": "not found"})
        qs = parse_qs(u.query)
        q = (qs.get("q", [""])[0] or "").strip()[:300]
        try:
            want = max(1, min(int(qs.get("n", ["300"])[0]), 1000))
        except ValueError:
            want = 300
        if not q:
            return self.reply(400, {"error": "empty search"})
        api = Immich(IMMICH_URL, API_KEY)
        out, seen, page = [], set(), 1
        try:
            while len(out) < want and page <= 10:
                res = api.call("POST", "/api/search/smart", {"query": q, "page": page, "size": 250}) or {}
                block = res.get("assets", {})
                for a in block.get("items", []):
                    g = PUBLISHED.get(a.get("id"))
                    if g is not None and g not in seen:
                        seen.add(g)
                        out.append(g)
                if not block.get("nextPage"):
                    break
                page = int(block["nextPage"])
        except (RuntimeError, ValueError) as e:
            return self.reply(502, {"error": str(e)[:300]})
        self.reply(200, {"g": out[:want]})


def serve_smart():
    try:
        srv = ThreadingHTTPServer(("0.0.0.0", SMART_PORT), SmartHandler)
    except OSError as e:
        print(f"context search server not started (port {SMART_PORT}): {e}", flush=True)
        return
    threading.Thread(target=srv.serve_forever, daemon=True).start()


def serving_ok(site):
    """True if index.json exists and the version folder it points to is complete."""
    try:
        idx = json.loads((site / "index.json").read_text(encoding="utf-8"))
        v = site / idx["version"]
        return (v / "m0.json").exists() and all((v / f"s{k}.json").exists() for k in range(len(idx["groups"])))
    except (OSError, ValueError, KeyError):
        return False


def run_once():
    log.lines = []
    log(f"build {datetime.now():%Y-%m-%d %H:%M:%S}  Immich={IMMICH_URL}")
    if not IMMICH_URL or not API_KEY:
        log("IMMICH_URL and IMMICH_API_KEY must be set.")
        return False
    ok = True
    try:
        build(Immich(IMMICH_URL, API_KEY))
    except Exception as e:                      # noqa: BLE001 -- keep the old site, report
        log(f"BUILD FAILED, the site keeps its previous data: {e}")
        ok = False
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    (DATA_DIR / "build.log").write_text("\n".join(log.lines) + "\n", encoding="utf-8")
    load_published()
    return ok


def main():
    # stop at once when Docker asks (as PID 1, Python would otherwise ignore it for 10 s)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    if "--once" in sys.argv:
        sys.exit(0 if run_once() else 1)
    load_published()                            # serve searches from the current data at once
    serve_smart()
    while True:
        run_once()
        time.sleep(max(1.0, INTERVAL) * 60)


if __name__ == "__main__":
    main()
