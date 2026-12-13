# Immich Front End

A fast, read-only website for browsing one Immich user's albums: a menu of groups and albums, a
photo viewer, search with `&&` and `||`, slideshows (random, sequential, or over a search),
a 12-photo history, voice, album diaries and deep links. It is based on a personal website 
the author developed over twenty years with vanilla python, javascript and CSS. No PHP and no 
database: a small Python builder turns your albums into static files, and nginx serves them and 
fetches pictures from Immich.

Immich is only read, never changed and API access doesn't require write capability. Login 
and access control are left to whatever sits in front of the site (a Cloudflare worker 
or Access, an nginx reverse proxy with auth, a VPN).

## Quick start

```sh
git clone https://github.com/PrestonMcAfee/ImmichFrontEnd.git
cd ImmichFrontEnd
cp .env.example .env        # then edit: IMMICH_URL, IMMICH_API_KEY, SITE_TITLE
docker compose up -d --build
docker compose logs -f builder    # the first build; ends with "Wrote version ..."
```

Then open `http://<this machine>:8080`.

* **IMMICH_URL**: how the containers reach Immich. If Immich runs in Docker on the same machine,
  the compose file joins Immich's network (`IMMICH_NETWORK`, often `immich_default`; check with
  `docker network ls`) and the URL is `http://immich_server:2283`. If Immich is on another
  machine, use its address (`http://192.168.7.6:2283`) and remove the `networks:` lines from
  `docker-compose.yml`.
* **IMMICH_API_KEY**: Immich > Account Settings > API Keys. If you give the key limited
  permissions, it needs to read your user, albums and assets, and to view assets (thumbnails
  and video playback). A build log line such as `HTTP 403` names the call that was refused.

## How albums become the menu

Album names are split on `/` into up to three levels: **group / album / section**.

| Immich album name | Menu |
|---|---|
| `2025/Aug` or `2025/August` or `2025-08` or `2025-08 (Aug)` | group 2025, album August |
| `2025/Aug/Birthday` | section "Birthday" inside August 2025 |
| `Travel/Mexico/Guadalajara_2024` | group Travel, album Mexico, section "Guadalajara 2024" |
| `Kenilworth` (no `/`) | group `UNFILED_GROUP` (default "Albums"), album Kenilworth |

* Groups: years newest first, then the groups listed in `GROUP_ORDER`, then the rest A to Z.
* Albums in a year: months newest first, then other albums A to Z. Other groups: A to Z.
* Inside an album: its own photos and videos by date taken, then each section (sub-album) as a
  heading followed by its photos, sections ordered by their earliest photo. A section's heading
  is the first paragraph of the sub-album's description when that is short (60 characters or
  less), else the sub-album's name; the rest of the description is shown with the album's diary. PDF pages (`name-p-1.jpg`, `name-p-2.jpg`, ...)
  are in page order. A photo that is both in an album and in one of its sections (e.g. the
  album's cover, kept in both in Immich) is shown once, in the section.
* **Next always moves forward in time**, including from the end of one album into the next, so
  there is no jump backwards at a month boundary. The menus still list the newest first, and the
  site opens on the newest album's cover photo.
* Trashed and archived photos are left out, as are the video halves of live/motion photos.
  Albums shared with you by other users are included only with `INCLUDE_SHARED=true`.
* An album's description in Immich is its **diary** (shown as plain text; blank lines separate
  paragraphs). A section's description is shown under its heading.

## Descriptions and hidden tags

Each photo shows its Immich description. Everything else Immich knows goes into hidden tags,
which search covers: people Immich recognised, Immich tags, the place (city, state or country),
and the month and year it was taken. Text after `##` in a description is treated as tags too
(the mcafeefamily convention).

A photo without a description gets one from its people and place, e.g. "Ellie and Sophie,
Hermosa Beach, CA", or else its date.

**Generated descriptions** (optional): put a file `data/generated.csv` with lines
`asset_id,description##tag1;tag2;` (for example from an AI tagger). The description is used only
where Immich has none; the tags are always added to the hidden tags. The file is never
overwritten by the builder. A tagger container that writes it is planned.

## Using the site

Wider than tall gives the desktop layout (menu panel on the left); taller than wide gives the
phone layout (menus on top, controls over the photo; tap the photo to hide them, swipe to move).
Info/Help in More lists everything. In short:

* Choose a group (2026, Older, ...): its albums pop up to choose from, in as many columns as fit.
* Sections (&#9679;) start closed; clicking one opens it (&#9675;) and shows its cover photo. The
  section holding the current photo opens by itself. With One Section Open (in More, on by
  default, remembered by the browser) opening a section closes the others.
* The arrows beside the title: &#8592; &#8594; photo, &#8595; &#8593; album (up is more recent, as
  in Immich); earlier on the left of the title, later on the right.

* The bar along the photo starts with the file name (search finds file names too). The ⤓ button
  on the photo, or Download Original in More, saves the original file; it is hidden when the
  photo shown is the original already. The API key then also needs permission to download.
* Contextual Search (in More, off by default, remembered by the browser) searches by what is in
  the photos with Immich's context search ("dog on a beach"): Find shows the best match, each
  further Find the next best; `rndm:` and `seq:` use the best matches too. It needs Immich's
  machine learning (smart search) to be on, and the API key to be allowed to search.
* Search box: `ginger` finds the previous photo mentioning Ginger (going back in time, wrapping
  round); `ginger||pup` either; `ellie&&sophie` both. Blank: a random photo.
* `rndm` or `slideshow`: random slideshow. `rndm:ellie&&sophie`: random slideshow of the
  matches, each equally likely. `sequential`: play forward from here. `seq:tanzania`: play the
  matches forward. `w:ginger`: count matches. `jun 2018`: go to that album.
* Keys: Left/Right photo, Down/Up earlier/later album, Esc stops a slideshow or closes a menu; Alt+R, S, T, H, I,
  F, E, U, V as listed in Help.
* Links: `?id=<asset id>` opens a photo (Share Link in More copies one);
  `?year=2018&month=apr&search=joshua` opens at the album's last match (Find goes back in time).

## Settings (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `IMMICH_URL` | | Immich address as seen from the containers |
| `IMMICH_API_KEY` | | API key of the user whose albums are shown |
| `SITE_TITLE` | Photo Albums | Header text |
| `INCLUDE_SHARED` | false | Include albums shared with you |
| `UNFILED_GROUP` | Albums | Group for one-level album names |
| `GROUP_ORDER` | | Order of non-year groups, e.g. `Older,Other` |
| `RANDOM_EXCLUDE` | | Groups left out of random slideshows, e.g. `Other` |
| `INTERVAL_MINUTES` | 60 | How often the builder re-reads Immich |
| `WEB_PORT` | 8080 | Port on this machine |
| `IMMICH_NETWORK` | immich_default | Immich's Docker network |
| `TZ` | UTC | Time zone for log times, e.g. `America/Los_Angeles` |
| `CACHE_SIZE` | 10g | Disk for cached thumbnails and previews |
| `PREVIEW_SIZE` | 1440 | Immich's preview size (Administration > Settings > Image); photos no larger, and GIFs, are shown as the original file |

After changing `.env`: `docker compose up -d`. To rebuild the data now instead of waiting:
`docker compose restart builder`.

## How it works

```
builder (Python, every INTERVAL_MINUTES)          web (nginx)
  reads Immich with the API key                     /                 the app (web/site)
  writes data/site/index.json                       /data/...         the builder's files
         data/site/<version>/m<i>.json  (albums)    /img/<id>         Immich preview  (cached)
         data/site/<version>/s<k>.json  (search)    /thumb/<id>       Immich thumbnail (cached)
         data/site/<version>/diaries.json           /video/<id>       Immich video stream
         data/allowed.map  (published asset ids)    /build.log        the builder's last report
```

* The browser loads a small index, then one file per album as you visit it. Search runs in a
  background worker over one file per group, so the page never freezes while searching.
* nginx adds the API key when it fetches from Immich, so the key never reaches the browser, and
  it refuses any asset id the builder did not publish (`allowed.map`), so the site cannot be
  used to reach other photos in Immich.
* Context search needs Immich and the API key, so the browser cannot ask Immich itself. The web
  server passes `/smart?q=` to the builder, which asks Immich and returns only published photos,
  as positions in the site, best match first. Unpublished photos and the key stay on the server.
  Context searches are rate limited, as each one makes Immich's machine learning work: 2 a second
  per visitor (with a burst of 4) and 10 a second for the whole site; more get "too many
  searches" (HTTP 429). Behind Cloudflare the visitor is the address in CF-Connecting-IP.
* A new build writes a new version folder and then switches `index.json` to it; pages that are
  open keep working, and nothing is rewritten when Immich has not changed.

## Visit log

`logs/visits-YYYY-MM.log` (one file a month, next to `data/`) has a line for each page load,
photo or video opened, download (`/orig/`) and context search (`/smart?q=`), starting with the
visitor's address: behind Cloudflare the real one (CF-Connecting-IP), not Cloudflare's. Photos
appear by their Immich id; `http://<site>/?id=<id>` opens one. The site loads the next photo
ahead, so a photo line may be one the visitor was about to see. Searches typed in word mode run
in the browser and are not logged. Set `TZ` in `.env` (e.g. `America/Los_Angeles`) for local
times. Every request, thumbnails included, is in `docker compose logs web`, capped at 30 MB.

## Troubleshooting

* `http://<machine>:8080/build.log` or `docker compose logs builder` shows the last build.
* "No data yet" on the page: the first build has not finished, or it failed (see the log).
* `cannot reach Immich`: IMMICH_URL is wrong from inside the container, or the network name is.
  Test from inside the container:
  `docker compose exec builder python3 -c "import os,urllib.request as u; print(u.urlopen(os.environ['IMMICH_URL']+'/api/server/ping').read())"`
* Pictures missing but menus fine: `docker compose logs web`; a 404 on `/img/...` means the id is
  not in `data/allowed.map` (it reloads within a minute of a build), a 401/403 is the API key.

## Layout of this repository

```
builder/build.py            Immich -> data files
builder/Dockerfile
web/site/                   index.html, app.css, app.js, worker.js
web/default.conf.template   nginx (filled in from .env when the container starts)
web/immich_proxy.inc.template
web/40-watch-allowed-map.sh reloads nginx when the allow-list changes
docker-compose.yml, .env.example
```
