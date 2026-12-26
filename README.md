# Immich Front End

A fast, read-only website for browsing Immich albums in docker with docker-compose.  It is based on a private website I developed over the past 27 years, which grouped photos and videos into year folders with month subfolders, and some other folders.  It offers easy navigation, both literal and contextual search, flexible slideshows, and voice reading.  It is quite light-weight as immich does all the heavy lifting.  Claude wrote the code.

It only shows albums.  I use immich to upload photos but only add the better ones to albums.  ImmichFrontEnd expects albums to be organized in two levels: Year / Month, Travel / Mexico, Events / Wedding.  Direct navigation works by first selecting a top level (in my case, mostly years):

<img width="2166" height="1308" alt="Screenshot From 2026-12-13 09-23-33" src="https://github.com/user-attachments/assets/03cbc6ba-00a7-499e-a6a9-750edb7c9ab3" />

and then the second level:

<img width="2166" height="1308" alt="Screenshot From 2026-12-13 09-26-29" src="https://github.com/user-attachments/assets/9d1f1ae8-9b8f-4911-8728-7eacb56000e2" />

which takes you to that album, and shows the featured photo immediately.  The program supports a third level of organization, e.g. 2026 / April / Snorkeling, and the third level is a folder (a "section") inside the second level, and these folders can be opened or closed.  This allows, for example, months with a very large number of entities to be readily navigable.  The text is the description, if available, and otherwise the people and place Immich knows ("Jack and Jill, San Francisco, CA"), or the date if there are neither.  Here is an example of an open folder (videos are marked by a triangle, PDFs by 📄, and sections by a circle: filled when closed, open when open):

<img width="2166" height="1308" alt="Screenshot From 2026-12-13 09-31-08" src="https://github.com/user-attachments/assets/7c3e7715-c8cd-40f7-b5c1-989fa41e5a87" />

Natively search is text-based and supports conjunctions (&&) and disjunctions (||), so that one can search travel&&june or kristin||kristen.  It looks at the description and at hidden tags: the people Immich recognized, Immich tags, the place, the month and year taken, and the file name.  Immich's fantastic contextual search is also supported.  There is a menu of selections:

<img width="2166" height="1308" alt="Screenshot From 2026-12-13 09-26-54" src="https://github.com/user-attachments/assets/4059d937-ed6e-4b19-8443-31c81e5f6e56" />

to reach it.  This menu also supports other functionality, including a history showing the last 12 photos examined: 

<img width="2166" height="1308" alt="Screenshot From 2026-12-13 09-27-06" src="https://github.com/user-attachments/assets/e5eed4ff-c1c3-42a5-9959-76a29731247c" />

and information about how to use the site.  In particular, this menu enables voice reading of descriptions, showing or hiding the information bar at the bottom of the photo (file name, album, date and tags), jumping to the top or bottom of the album's list, random or sequential slideshows and their speed, diaries (the album description from immich, if available), a list of the people named in Immich with how many photos each appears in (Identified People), sharing a link to a specific photo or video (which is copied to the clipboard for pasting), downloading the original file, switching contextual search on or off, keeping only one section open at a time, and the ability to widen or narrow the left navigational panel.  The information screen gives further details.

<img width="2166" height="1308" alt="Screenshot From 2026-12-13 09-27-53" src="https://github.com/user-attachments/assets/5cfe7c67-c520-45da-b8b1-67113fcb4772" />

The slideshow functionality is especially nuanced.  One can get a random picture by searching with an empty search box, and produce a timed slideshow (timing in the More menu) by searching rndm or r:.  But searching r:kristin produces a slideshow of photos that have kristin in the description or the hidden tags (for instance in the people database from immich), each equally likely.  seq:kristin plays them in order instead, forward in time.  Random choices skip videos and PDFs, and skip any groups or albums listed in RANDOM_EXCLUDE.  With contextual search on, r: and seq: use the best contextual matches and will also match to videos as well as photographs.

Nearly all of the functionality is available on a mobile site; what it leaves out is the list of photos and sections in the left panel (with going to its top or bottom, and changing its width).  On a phone one swipes left or right to move through photos, and taps the photo to hide or show the controls.  There is only one code base; the mobile form is used whenever the screen is taller than it is wide, and otherwise the desktop mode, switching when a phone or tablet is turned.

<img width="656" height="1288" alt="Screenshot From 2026-12-13 10-16-41" src="https://github.com/user-attachments/assets/18c47354-6c7e-4b8e-b8dc-c34cf1a5f51d" />

Finally, ImmichFrontEnd supports pdfs.  There are advantages, mostly in sharing, of pdfs and it is a shame immich doesn't support them.  Suppose you have a pdf named lecture.pdf for July 2020.  Turn its pages into jpgs named lecture-p-01.jpg, lecture-p-02.jpg, etc. (for example `pdftoppm -jpeg -r 150 lecture.pdf lecture-p`), put them in immich, and add them to the album 2020-07.  That way you have a clean backup in immich, and immich decides where the pdf appears.  Meanwhile also place the pdf itself in the pdfs folder inside the ImmichFrontEnd folder.  ImmichFrontEnd looks at that folder and shows the pdf in place of the lecture jpgs: one entry, marked 📄, named after the pages' description (without ", page N").  The pdf is matched to its pages by name: the pages must be called lecture-p-<number>.  If you have many pdfs, some with the same name (01.pdf in several folders), keep the pdfs folder in the same layout as your immich library (pdfs/2020/Jul/lecture.pdf for pages in .../2020/Jul/ in an external library) and the folder settles which is which; pages uploaded through the immich app don't keep their folders, so give those pdfs distinctive names.  Here is an illustration:

<img width="1976" height="816" alt="Screenshot From 2026-12-13 11-48-25" src="https://github.com/user-attachments/assets/3a6aebf4-48a7-4772-b5c7-9ea44ccdb6fa" />

This site was originally developed with vanilla, hand-coded html, javascript and css starting in 1998, and increased in complexity and functionality most years since.  Eventually I learned python and started using it to do things like extract the exif metadata for locations.  I had a Rube Goldberg method of adding faces -- copy the site to a Windows computer and run Tag That Photo (Windows only) and write the people into the metadata on it, then port the photos back, extract the faces from the metadata, and add them to the photo descriptions.  Using immich makes handling photos and videos much easier, plus immich's contextual search works very well.  (I had created AI search by using AI to produce a list of tags for each photo, with searchable tags, but with 50K photos and 30-50 tags per photo, search was too slow to be useful most of the time.)

You should implement whatever security you are comfortable with.  I use password protection through cloudflare and cloudflare tunnels, but you might use nginx or tailscale.  ImmichFrontEnd itself has no logins.  But an added plus: you can give it a read-only API key from immich, so that a relative can't inadvertently wreck your immich.  The key stays on the server (the browser never sees it), and the site only ever shows photos that are in your albums, even if someone guesses the id of another photo.

## Quick start

```sh
git clone https://github.com/PrestonMcAfee/ImmichFrontEnd.git
cd ImmichFrontEnd
cp .env.example .env        # then edit it: every setting is explained in the file
docker compose up -d --build
docker compose logs -f builder    # the first build; ends with "Wrote version ..."
```

Then open `http://<this machine>:8080`. The first build takes a minute or so for tens of
thousands of photos; the first look at each album is a little slower while thumbnails are cached.
`data/` (the builder's output), `logs/` (the visit log) and `pdfs/` are created next to
`docker-compose.yml`. To update later: `git pull` and `docker compose up -d --build`.

* **IMMICH_URL**: how the containers reach Immich. If Immich runs in Docker on the same machine,
  the compose file joins Immich's network (`IMMICH_NETWORK`, often `immich_default`; check with
  `docker network ls`) and the URL is `http://immich_server:2283`. If Immich is on another
  machine, use its address (`http://192.168.7.6:2283`) and remove the `networks:` lines from
  `docker-compose.yml`.
* **IMMICH_API_KEY**: Immich > Account Settings > API Keys. If you give the key limited
  permissions, it needs to read your user, albums and assets, to view assets (thumbnails and
  video playback), to download them (the download button, and small photos shown as originals)
  and to search (contextual search), and to read people (Identified People) and tags. It needs nothing
  that changes Immich. A build log line
  such as `HTTP 403` names the call that was refused.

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
  heading followed by its photos, sections ordered by their earliest photo (or, for the albums
  listed in `SECTIONS_BY_NAME`, by Immich album name: useful for scans, whose dates are wrong). A section's heading
  is the first paragraph of the sub-album's description when that is short (60 characters or
  less), else the sub-album's name; the rest of the description is shown with the album's
  diary. A section needs at least two entries: a sub-album with only one (typically a PDF) gets
  no heading, and its entry joins the album's own list, after the album's photos. PDF pages
  (`name-p-1.jpg`, `name-p-2.jpg`, ...) are in page order. A photo that is both in an album and
  in one of its sections (e.g. the album's cover, kept in both in Immich) is shown once, in the
  section, and the album still opens on it.
* **Next always moves forward in time**, including from the end of one album into the next, so
  there is no jump backwards at a month boundary. The menus still list the newest first, and the
  site opens on the newest album's cover photo.
* Trashed and archived photos are left out, as are the video halves of live/motion photos.
  Albums shared with you by other users are included only with `INCLUDE_SHARED=true`.
* An album's description in Immich is its **diary** (Diary at the top of the album's list, and
  All Diaries in More; plain text, blank lines separate paragraphs). A section's description
  gives its heading (above) and the rest joins the album's diary.

## Descriptions and hidden tags

Each photo shows its Immich description. Everything else Immich knows goes into hidden tags,
which search covers: people Immich recognised, Immich tags, the place (city, state or country),
the month and year it was taken ("June", "2018"), and the file name. Text after `##` in a description is treated as tags too
(the mcafeefamily convention).

The tags shown in the info bar leave out what is shown already or said twice. The month and
year appear only when the photo's date falls outside its year or month album (the info bar shows
the album and the date). A place appears once, as `Location: Mesa, Indonesia`, whether it comes
from Immich's place, a `Geo=` tag or an Immich tag such as `Location/Mesa, Indonesia`; a second
`Location:` appears only when a tag names a different place. A parent Immich tag is dropped
when its child is there. The file name includes the folders below the album's own folder, such
as `Snorkel/60.jpg`. Search still finds photos by month and year.

A photo without a description gets one from its people and place, e.g. "Ellie and Sophie,
Hermosa Beach, CA", or else its date.

**Generated descriptions** (optional): put a file `data/generated.csv` with lines
`asset_id,description##tag1;tag2;` (for example from an AI tagger). The description is used only
where Immich has none; the tags are always added to the hidden tags. The builder only reads
this file. No tool that writes it is included; any that writes this format will do.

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
* Esc, an arrow, Find or choosing a photo stops a slideshow. `rndm` or `slideshow`: random slideshow. `rndm:ellie&&sophie`: random slideshow of the
  matches, each equally likely. `sequential`: play forward from here. `seq:tanzania`: play the
  matches forward. `w:ginger`: count matches. `jun 2018`: go to that album.
* Keys: Left/Right photo, Down/Up earlier/later album, Esc stops a slideshow or closes a menu;
  Alt+R random, S sequential, T tags, H history, I help, F find, E search box, U top of list,
  V voice, D download.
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
| `RANDOM_EXCLUDE` | | Groups or single albums left out of random slideshows and random photos, e.g. `Other, Older/Julia` (search, browsing and sequential play still include them) |
| `SECTIONS_BY_NAME` | | Albums whose sections go in album-name order instead of date order, e.g. `Older/Journals`; a leading number (`01_`) in an album name then only sets the order |
| `INTERVAL_MINUTES` | 60 | How often the builder re-reads Immich |
| `WEB_PORT` | 8080 | Port on this machine |
| `IMMICH_NETWORK` | immich_default | Immich's Docker network |
| `TZ` | UTC | Time zone for log times, e.g. `America/Los_Angeles` |
| `CACHE_SIZE` | 10g | Disk for cached thumbnails and previews |
| `PREVIEW_SIZE` | 1440 | Immich's preview size (Administration > Settings > Image); photos no larger, and GIFs, are shown as the original file. Pictures fill the space but are never shown larger than the photo itself |

`.env.example` explains each setting. After changing `.env`: `docker compose up -d`. To rebuild
the data now instead of waiting: `docker compose restart builder`. New photos appear when they
are in an album (the site shows albums only) at the next build, within `INTERVAL_MINUTES`.

## How it works

```
builder (Python, every INTERVAL_MINUTES)          web (nginx)
  reads Immich with the API key                     /                 the app (web/site)
  writes data/site/index.json                       /data/...         the builder's files
         data/site/<version>/m<i>.json  (albums)    /img/<id>         Immich preview  (cached)
         data/site/<version>/s<k>.json  (search)    /thumb/<id>       Immich thumbnail (cached)
         data/site/<version>/diaries.json           /video/<id>       Immich video stream
         data/site/<version>/people.txt
         data/allowed.map  (published asset ids)    /orig/<id>        Immich original (download)
  answers /smart (context search)                   /pdf/...          pdfs folder
                                                    /smart?q=         to the builder
                                                    /build.log        the builder's last report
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

## Original PDFs (optional)

Immich cannot store PDFs, but it can store their pages as images. If you keep those pages in
Immich, named `<pdf name>-p-<page>.<ext>` (`01-p-01.jpg`, `01-p-02.jpg`, ...), and put the original
PDFs in the `pdfs` folder next to `docker-compose.yml`, in the same folders as in the Immich
library (`pdfs/Older/Julia/01.pdf` for pages in `.../Older/Julia/`), the site shows each PDF in
place of its pages: one entry, marked 📄, wherever the pages are in your albums. Immich still
decides where it appears and what it is called (the pages' description, without ", page N").

* On a computer the PDF opens in the photo space in the browser's own viewer; on a phone, the
  first page with an Open PDF button. ⤓ downloads the PDF.
* Slideshows and random photos skip PDFs. Find and context search still reach them (a match on
  any page goes to its PDF).
* The build log lists PDFs in the folder that matched no pages in Immich.
* To copy only the PDFs out of an existing folder tree, keeping its folders:
  `rsync -av --include='*/' --include='*.pdf' --exclude='*' --prune-empty-dirs SOURCE/ pdfs/`
* After adding PDFs, `docker compose restart builder` (or wait for the next build).

## Your own favicon (optional)

The tab icon is the site's `web/site/favicon.svg`. To use your own, put a file named
`favicon.svg`, `favicon.png` or `favicon.ico` in a folder `custom/` next to `docker-compose.yml`
(the first found, in that order, wins). `custom/` is not part of the repository, so `git pull`
never touches it, and the web server reads it as it is: no rebuild or restart is needed. Remove the
file to go back to the original. Browsers keep favicons a long time; a private window shows the change at once.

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

## Tests

`tests/test_site.py` runs the real builder and nginx config against a fake Immich with an invented
library and checks the site in a headless browser (65 checks: menus, sections, search, slideshows,
PDFs, downloads, the allow-list, rate limits, the visit log, the phone layout). GitHub runs it on
every push. See `tests/README.md`.

## Layout of this repository

```
builder/build.py            Immich -> data files
builder/Dockerfile
web/site/                   index.html, app.css, app.js, worker.js
web/default.conf.template   nginx (filled in from .env when the container starts)
web/immich_proxy.inc.template
web/30-visit-log.sh         makes the visit log folder writable
web/40-watch-allowed-map.sh reloads nginx when the allow-list changes
docker-compose.yml, .env.example
tests/                      fake Immich and end-to-end test (see tests/README.md)
.github/workflows/test.yml  runs the test on GitHub
data/, logs/, pdfs/         created on first start (not in git)
```
