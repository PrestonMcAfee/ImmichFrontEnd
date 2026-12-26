#!/usr/bin/env python3
"""fake_immich.py -- a stand-in for Immich's API, serving an invented photo library, for tests.

Everything here is made up (people Alice and Bob, generic places, grey generated pictures). It
answers only the calls ImmichFrontEnd makes, read-only:
    GET  /api/tags;  POST /api/search/metadata with tagIds
    GET  /api/users/me, /api/albums, /api/albums?shared=true, /api/albums/<id>, /api/people
    POST /api/search/metadata, /api/search/smart
    GET  /api/assets/<id>/thumbnail?size=..., /api/assets/<id>/original, .../video/playback
The API key must be "testkey".

The library has the cases the site must handle: albums named "2025-01 (Jan)" and "2025/Feb",
sections (sub-albums), an album's cover kept in both the album and a section, a one-photo
section, PDF pages (guide-p-1.jpg ...), videos, a motion-photo video half, an archived and a
trashed photo, an album shared by someone else, and a photo in no album.

Usage: python3 fake_immich.py PORT
"""
import io
import base64
import hashlib
import json, os
import re
import sys
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = "testkey"
ME, OTHER = "00000000-0000-0000-0000-00000000000a", "00000000-0000-0000-0000-00000000000b"
ALBUMS, ASSETS, MEMBERS = {}, {}, {}
TAGS = {}   # tag id -> (value, [asset ids])
NO_ALBUM = []                    # assets in no album


def uid(s):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "fake-immich:" + s))


def asset(path, when, desc="", people=(), place=None, kind="IMAGE", size=(4000, 3000), **extra):
    """One asset; path is its library path, e.g. 2025/Jan/IMG_001.jpg."""
    city, state, country = place or (None, None, None)
    a = {"id": uid(path), "type": kind, "originalFileName": path.rsplit("/", 1)[-1],
         "originalPath": "/library/" + path, "localDateTime": when, "fileCreatedAt": when,
         "isTrashed": False, "isArchived": False, "visibility": "timeline",
         "exifInfo": {"description": desc, "dateTimeOriginal": when, "city": city, "state": state,
                      "country": country, "exifImageWidth": size[0], "exifImageHeight": size[1]},
         "people": [{"name": p, "isHidden": False} for p in people],
         "checksum": base64.b64encode(hashlib.sha1(path.encode()).digest()).decode(), "thumbhash": "th" + path}
    a.update(extra)
    ASSETS[a["id"]] = a
    return a


V4 = os.environ.get("FAKE_IMMICH_VERSION", "3").startswith("4")
# Immich 4 (FAKE_IMMICH_VERSION=4): albums name their owner only among albumUsers, the album list
# holds shared-with-me albums too and ignores ?shared=true, an album no longer carries its
# assets, and a search by album finds every photo in it, whoever owns it.


def album(name, assets, description="", cover=None, owner=ME):
    al = {"id": uid("album:" + name), "albumName": name, "description": description,
          "ownerId": owner, "albumThumbnailAssetId": (cover or (assets[0] if assets else {})).get("id"),
          "assetCount": len(assets)}
    ALBUMS[al["id"]] = al
    MEMBERS[al["id"]] = [a["id"] for a in assets]
    return al


def v4_album(a):
    users = [{"user": {"id": a["ownerId"]}, "role": "owner"}]
    if a["ownerId"] != ME:
        users.append({"user": {"id": ME}, "role": "viewer"})
    return {k: v for k, v in a.items() if k != "ownerId"} | {"albumUsers": users}


SPRINGFIELD = ("Springfield", "Illinois", "United States of America")
ROME = ("Rome", "Lazio", "Italy")


def library():
    # 2024 Dec: its cover photo is also in a section
    dec = [asset(f"2024/Dec/IMG_{i:03d}.jpg", f"2024-12-{i + 1:02d}T10:00:00.000Z",
                 f"December photo {i}", people=["Alice"] if i % 2 else []) for i in range(6)]
    party = [asset(f"2024/Dec/party_{i}.jpg", f"2024-12-24T20:0{i}:00.000Z", f"Holiday party {i}",
                   people=["Alice", "Bob"]) for i in range(4)]
    album("2024-12 (Dec)", dec + [party[2]], "A quiet month.\n\nSecond paragraph of the diary.",
          cover=party[2])
    album("2024/Dec/Party", party, "Holiday Party")

    # 2025 Jan: plain month with a video and a motion photo
    jan = [asset(f"2025/Jan/IMG_{i:03d}.jpg", f"2025-01-{i + 1:02d}T09:00:00.000Z",
                 f"Snow day {i}" if i < 5 else "", people=["Bob"] if i == 3 else [],
                 place=SPRINGFIELD) for i in range(8)]
    vid = asset("2025/Jan/sledding.mp4", "2025-01-10T12:00:00.000Z", "Sledding video", kind="VIDEO",
                size=(1920, 1080))
    live = asset("2025/Jan/IMG_LIVE.jpg", "2025-01-11T12:00:00.000Z", "Live photo")
    half = asset("2025/Jan/IMG_LIVE.mov", "2025-01-11T12:00:00.000Z", "", kind="VIDEO")
    live["livePhotoVideoId"] = half["id"]
    gone = asset("2025/Jan/archived.jpg", "2025-01-12T12:00:00.000Z", "Archived photo",
                 isArchived=True, visibility="archive")
    trash = asset("2025/Jan/trashed.jpg", "2025-01-13T12:00:00.000Z", "Trashed photo", isTrashed=True)
    small = asset("2025/Jan/small.jpg", "2025-01-14T12:00:00.000Z", "Small photo", size=(800, 600))
    # a 2560 x 1920 photo whose Immich preview is only 800 x 600 (a low preview setting)
    lowprev = asset("2025/Jan/lowprev.heic", "2025-01-14T13:00:00.000Z", "Low preview", size=(2560, 1920),
          _preview=(800, 600))
    TAGS["tag-riverboat"] = ("Boats/Riverboat", [small["id"]])   # tags live apart, as in Immich
    # in a subfolder of the January folder, dated February, with date words and the place twice
    # in its '##' tags and again as Immich's Location tag (which comes with its parent tag)
    snork = asset("2025/Jan/Snorkel/60.jpg", "2025-02-03T10:00:00.000Z",
                  "Snorkel trip##Feb;2025;Geo=Springfield,IL", place=SPRINGFIELD)
    TAGS["tag-location"] = ("Location", [snork["id"]])
    TAGS["tag-location-spr"] = ("Location/Springfield, IL", [snork["id"]])
    album("2025-01 (Jan)", jan + [vid, live, half, gone, trash, small, lowprev, snork])

    # 2025 Feb: "2025/Feb" style name, with two sections
    feb = [asset(f"2025/Feb/IMG_{i:03d}.jpg", f"2025-02-0{i + 1}T09:00:00.000Z", f"February {i}")
           for i in range(4)]
    beach = [asset(f"2025/Feb/beach_{i}.jpg", f"2025-02-15T1{i}:00:00.000Z", f"Beach with dog {i}",
                   people=["Alice"]) for i in range(5)]
    hike = [asset(f"2025/Feb/hike_{i}.jpg", f"2025-02-20T1{i}:00:00.000Z", f"Mountain hike {i}",
                  people=["Bob"]) for i in range(3)]
    album("2025/Feb", feb)
    album("2025/Feb/Beach", beach, "Beach Day", cover=beach[2])
    album("2025/Feb/Hike", hike, "This first paragraph is a long caption rather than a title, so the "
          "album's name is used as the heading.\n\nAnd a second paragraph.")

    # Travel / Italy: a group that is not a year, a one-photo section and a PDF
    italy = [asset(f"Travel/Italy/rome_{i}.jpg", f"2023-05-0{i + 1}T10:00:00.000Z",
                   f"Colosseum {i}", place=ROME) for i in range(4)]
    lone = [asset("Travel/Italy/lone.jpg", "2023-05-09T10:00:00.000Z", "Lone photo")]
    pages = [asset(f"Travel/Italy/guide-p-{n}.jpg", "2023-06-01T10:00:00.000Z",
                   f"City Guide, page {n}", size=(1200, 1600)) for n in (1, 2, 10)]
    album("Travel/Italy", italy)
    album("Travel/Italy/Lone", lone, "Lone Section")
    album("Travel/Italy/Guide", pages, "City Guide")

    # Travel / Scans: scans with misleading dates; with SECTIONS_BY_NAME its sections go by name
    late = [asset(f"Travel/Scans/a_{i}.jpg", "2024-01-01T10:00:00.000Z", f"Scan A {i}") for i in range(2)]
    early = [asset(f"Travel/Scans/b_{i}.jpg", "2020-01-01T10:00:00.000Z", f"Scan B {i}") for i in range(2)]
    tenth = [asset(f"Travel/Scans/c_{i}.jpg", "2019-01-01T10:00:00.000Z", f"Scan C {i}") for i in range(2)]
    album("Travel/Scans", [])
    album("Travel/Scans/01_First_Trip", late)
    album("Travel/Scans/2_Second_Trip", early)
    album("Travel/Scans/10_Tenth_Trip", tenth, "Tenth Trip, from the description")

    # someone else's album shared with us, and a photo in no album
    theirs = [asset("Other/theirs.jpg", "2025-03-01T10:00:00.000Z", "Shared by someone else")]
    album("Shared/Theirs", theirs, owner=OTHER)
    NO_ALBUM.append(asset("2025/Mar/unpublished.jpg", "2025-03-02T10:00:00.000Z", "Beach with dog, unpublished"))


library()


def picture(a, size):
    from PIL import Image, ImageDraw
    w, h = {"thumbnail": (250, 188), "preview": a.get("_preview", (1440, 1080))}.get(size, (800, 600))
    g = int(a["id"][:2], 16) // 2 + 60
    im = Image.new("RGB", (w, h), (g, g, g))
    ImageDraw.Draw(im).text((12, 12), a["originalFileName"] + "  " + a["exifInfo"]["description"],
                            fill=(255, 255, 255))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=60)
    return b.getvalue()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def authorized(self):
        if self.headers.get("x-api-key") == KEY:
            return True
        self.send(401, {"message": "Invalid API key"})
        return False

    def do_GET(self):
        if not self.authorized():
            return
        p = self.path
        if p == "/api/users/me":
            return self.send(200, {"id": ME, "name": "Test User", "email": "test@example.com"})
        if V4 and p.startswith("/api/albums") and not re.match(r"/api/albums/[0-9a-f-]", p):
            return self.send(200, [v4_album(a) for a in ALBUMS.values()])
        if p == "/api/albums":
            return self.send(200, [a for a in ALBUMS.values() if a["ownerId"] == ME])
        if p.startswith("/api/albums?shared=true"):
            return self.send(200, [a for a in ALBUMS.values() if a["ownerId"] != ME])
        if p == "/api/tags":
            return self.send(200, [{"id": k, "name": v.rsplit("/", 1)[-1], "value": v}
                                   for k, (v, _) in TAGS.items()])
        m = re.match(r"/api/people\?withHidden=false&page=(\d+)&size=(\d+)", p)
        if m:   # Carol has no photos; Dave is hidden; one face has no name; two per page
            everyone = [{"name": "Alice", "isHidden": False}, {"name": "Bob", "isHidden": False},
                        {"name": "Carol", "isHidden": False}, {"name": "Dave", "isHidden": True},
                        {"name": "", "isHidden": False}]
            page, size = int(m[1]), min(int(m[2]), 2)
            return self.send(200, {"people": everyone[(page - 1) * size: page * size],
                                   "hasNextPage": page * size < len(everyone), "total": len(everyone)})
        m = re.match(r"/api/albums/([0-9a-f-]+)", p)
        if m and m[1] in ALBUMS:
            if V4:
                return self.send(200, v4_album(ALBUMS[m[1]]))
            return self.send(200, dict(ALBUMS[m[1]], assets=[ASSETS[i] for i in MEMBERS[m[1]]]))
        m = re.match(r"/api/assets/([0-9a-f-]+)/(thumbnail|original|video/playback)(?:\?size=(\w+))?", p)
        if m and m[1] in ASSETS:
            a = ASSETS[m[1]]
            if m[2] == "video/playback":
                return self.send(200, b"\x00" * 64, "video/mp4")
            return self.send(200, picture(a, m[3] or "original"), "image/jpeg")
        self.send(404, {"message": "not found"})

    def do_POST(self):
        if not self.authorized():
            return
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        page, size = int(body.get("page", 1)), int(body.get("size", 100))
        if self.path == "/api/search/metadata" and body.get("tagIds"):
            items = [ASSETS[i] for i in TAGS.get(body["tagIds"][0], ("", []))[1]]
        elif self.path == "/api/search/metadata":
            al = (body.get("albumIds") or [None])[0]
            ids = MEMBERS.get(al, []) if V4 or ALBUMS.get(al, {}).get("ownerId") == ME else []
            items = [ASSETS[i] for i in ids if not ASSETS[i]["isTrashed"]]
        elif self.path == "/api/search/smart":
            # rank by shared words, best first; the unpublished photo ranks high on purpose
            words = set(body.get("query", "").lower().split())
            score = lambda a: len(words & set(re.findall(r"\w+", a["exifInfo"]["description"].lower())))
            items = sorted((a for a in ASSETS.values() if not a["isTrashed"]), key=lambda a: -score(a))
        else:
            return self.send(404, {"message": "not found"})
        chunk = items[(page - 1) * size: page * size]
        more = str(page + 1) if page * size < len(items) else None
        self.send(200, {"assets": {"items": chunk, "nextPage": more, "total": len(items)}})


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 2283
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
