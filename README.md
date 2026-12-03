# nextpin-data

Town data for NextPin, built in advance from OpenStreetMap extracts and served as static files: a town search
index per country and one file per town with its places. A weekly GitHub Actions run publishes it with GitHub Pages
at `https://<owner>.github.io/nextpin-data/v1/` (start with `v1/manifest.json`). Published countries: North
Macedonia (MK), Albania (AL), Greece (GR) and Germany limited to Cologne (DE, see "A country limited to areas").

## Licences

- **Data** (everything published under `v1/`): (c) OpenStreetMap contributors,
  [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/), individual contents under the
  [Database Contents License 1.0](https://opendatacommons.org/licenses/dbcl/1-0/). See `licences/LICENSE.txt` and
  `licences/ATTRIBUTION.txt`; both are copied into every build.
- **Code** (the programs in this repository): **the licence is not decided yet.** Until a code licence is added, no
  permission to use, copy, change or redistribute the code is granted beyond what the law and GitHub's terms of
  service already allow. The data licence above does not cover the code.

## Commands

```sh
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt      # Linux: .venv/bin/python

.venv/Scripts/python -I run.py build MK            # download once, build one country
.venv/Scripts/python -I run.py build MK AL GR      # several
.venv/Scripts/python -I run.py build MK --refresh  # take a newer extract if there is one
.venv/Scripts/python -I run.py validate            # check everything in public/v1
.venv/Scripts/python -I run.py list                # country codes and their extracts
.venv/Scripts/python -I run.py carry --base https://<owner>.github.io/nextpin-data/v1/ --previous state/manifest.json
.venv/Scripts/python -I run.py plan --all --batches 20
.venv/Scripts/python -I tests/test_pipeline.py     # tests on a small invented map
```

## All countries on one computer

```sh
.venv/Scripts/python -I run.py world --list       # what would be built, in which order
.venv/Scripts/python -I run.py world              # build; start the same command again to continue
.venv/Scripts/python -I run.py world --large      # also the extracts left for later (see below)
```

One extract at a time: download, check the checksum, build each of its countries in a separate process, check the
files, delete the download. The Balkans come first, then the rest of Europe, then the other continents, smallest
first. Everything is in `world/` (not in git): output in `v1/`, `state.json` (done, failed, later), `world.log`,
`stats/`.

- Finished countries are skipped. A failed one is noted and tried again at the next start, three times in all
  (`--retry-failed` for more). After five failed downloads in a row the run stops.
- It stops before less than 15 GB would be free (`--min-free`). Create the file `world/STOP` to stop after the extract
  in progress. On Windows it asks the system not to sleep while it runs.
- Extracts over 2500 MB are marked `later` because of memory (`--max-mb`, `--large`). Today: Canada, France, Germany,
  Russia and the United States (51 parts, which are merged in memory and need more than a 12 GB computer has).
- **Downloads are paced**: 40 files, then one an hour (`--burst`, `--per-hour`). Geofabrik's operator described this
  limit in [2018](https://help.openstreetmap.org/questions/64487/what-is-geofabrik-download-request-rate-limit/) as
  not advertised and open to change. On "too many requests" the run waits an hour. Geofabrik also
  [asks](https://blog.geofabrik.de/index.php/2025/09/10/download-responsibly/) those who want the whole planet to take
  the [planet file](https://planet.openstreetmap.org/) instead of fetching it piece by piece, and recommends updates
  by change files over repeated full downloads. So do not repeat a full run without need.

`-I` keeps the working directory off Python's import path; downloads are untrusted files and are only ever read as
data. The only package installed is `osmium` 4.3.2 (pyosmium); pip also installed what it depends on (`requests`,
`certifi`, `charset-normalizer`, `idna`, `urllib3`).

| Folder | Contents | In git |
|---|---|---|
| `src/nextpin_data/` | the pipeline | yes |
| `cache/` | Geofabrik downloads, checked against their `.md5`, reused until `--refresh` | no |
| `public/v1/` | the output | no |
| `world/` | the whole world build: output, downloads, state, log | no |
| `stats/` | measurements of the last build of each country | no |
| `countries.json` | published countries, region level, special cases | yes |
| `state/` | extract sizes for batching; `manifest.json` of the last publication (written by CI) | yes |

## A country limited to areas

Some extracts are too large to read whole (Germany: 4.6 GB). A country can instead be built from a smaller extract and
limited to chosen areas, by the Wikidata id of their administrative boundary, in `countries.json`:

```json
"DE": {"extracts": ["koeln-regbez"], "areas": ["Q365"], "name": "Germany (Cologne only)", "regionLevel": 9}
```

- Only settlements inside those boundaries are built (Cologne has 1 city, 10 villages and 4 hamlets). Every area must
  be in the extract, or the build fails and builds nothing.
- `name` is required and is what `index.json` and `manifest.json` call the country, so it never reads as the whole
  country. `meta.json` and the manifest entry also carry `"coverage":"partial"` and `"areas":["Cologne"]`; whole
  countries have neither field.
- Names written with umlauts also get their spelling without them in `otherNames` (Köln: Koeln), because the app's
  search drops accents (Köln = Koln) but does not read "ö" as "oe".
- Wider coverage later: add ids to `areas`, or replace the entry by a normal one when the whole country can be built.

## Output format (version 1)

All files are UTF-8 JSON. A missing field means unknown, never "no".

```
v1/manifest.json
v1/LICENSE.txt
v1/ATTRIBUTION.txt
v1/<CC>/index.json                    town search index of a country
v1/<CC>/towns/<shard>/<townId>.json   one town; <shard> = (number in the id) mod 1000, three digits
v1/<CC>/meta.json                     counts, checksum and source files of this build
```

Example: town `N170792214` of MK is at `v1/MK/towns/214/N170792214.json`.

### manifest.json

```json
{"format":1,"licence":"ODbL-1.0","licenceUrl":"...","attribution":"© OpenStreetMap contributors","attributionUrl":"...",
 "oldestDataDate":"2026-11-28T21:20:38Z","newestDataDate":"2026-11-28T21:20:38Z","categories":["sights","..."],
 "countries":{"MK":{"name":"North Macedonia","dataDate":"2026-11-28T21:20:38Z","index":"MK/index.json",
   "towns":1893,"townsWithPlaces":1055,"places":3553,"bytes":1548858,"sha256":"...",
   "sources":[{"extract":"macedonia","url":"https://download.geofabrik.de/...","md5":"...","bytes":29988090}]}}}
```

`dataDate` is the time of the OpenStreetMap data (from the extract), not of the build. Show it to the user.

### <CC>/index.json

`{format, licence, attribution, country, countryName, dataDate, towns: [entry]}`. Entries are ordered by kind
(city, town, municipality, village, hamlet), then population (largest first), then name: matches in file order
make good suggestions. Population and a town's Wikidata id are not repeated here (the app does not read them from the
index; the Wikidata id is in the town file).

| Field | Meaning |
|---|---|
| `id` | OpenStreetMap object, `N…`, `W…` or `R…` (the app's `TownMatch.id` form) |
| `name` | English name if the map has one, else local |
| `localName` | local name, only when different |
| `otherNames` | more names to search by (mk, sr, sq, international, alternative); optional |
| `kind` | `city`, `town`, `municipality`, `village`, `hamlet` |
| `latitude`, `longitude` | 5 decimals |
| `region` | enclosing area, to tell equal names apart; optional (level per country in `countries.json`) |
| `alt` | other map ids of the same town (usually its boundary relation, which Nominatim and old links use) |
| `places` | number of places; **0 means there is no town file** |

### Town file

`{format, licence, town, places, capped?}`. It carries no date, so an unchanged town stays byte for byte the same
between weekly builds; take the date from the index. It is kept short because there are millions of these files: the
full credit is in `manifest.json`, the indexes, `LICENSE.txt` and `ATTRIBUTION.txt`, the country name in the index.

- `town`: the app's `Town` without `country`: `id, name, latitude, longitude, radiusMetres, wikidata?`
- `capped`: categories with more places than were kept; left out when none.
- `places`: the app's `TownPlace`, ordered like the app orders them (notable first, then more details, then nearer):

| Field | Notes |
|---|---|
| `id` | `node/1`, `way/2`, `relation/3` |
| `category` | see below |
| `name`, `localName?` | at most 90 characters |
| `latitude`, `longitude` | for areas the middle of the surrounding box |
| `distanceMetres` | from the town point |
| `openingHours?` | OpenStreetMap format, whole; never cut |
| `openingHoursTooLong?` | `true` when longer than 120 characters and therefore left out |
| `website?` | `http(s)` only, at most 500 characters |
| `cuisine?`, `outdoorSeating?`, `wheelchair?` | as in the app |
| `notable?` | present only when `true` (has a Wikidata or Wikipedia entry) |

### What the app has to do differently from today

1. `mapUrl` is not stored: use `https://www.openstreetmap.org/${place.id}`.
2. `notable` is omitted when false: read `place.notable === true`.
3. `openingHoursTooLong` is new: say "hours too long to show, see the map".
4. **Five new category ids**: `history`, `beaches`, `fastfood`, `bakeries`, `worship` (labels and translations).
5. Show the credit "© OpenStreetMap contributors, ODbL" with a link, and the data date.
6. A search needs to know the country: pick it from `manifest.json`; there is no worldwide index yet.
7. Links like `/town?id=R123`: look for the id in `id` or `alt`; fall back to the live search when absent.
8. File names come from ids: check an id against `^[NWR]\d{1,12}$` before putting it in an address.

## Categories and limits

Screen order: `sights, museums, history, parks, beaches, family, coffee, restaurants, fastfood, bakeries, bars,
shopping, culture, worship`.

| Id | Map tags | |
|---|---|---|
| sights | tourism = attraction, viewpoint | now without historic |
| museums | tourism = museum, gallery | |
| **history** | historic = monument, memorial, castle, ruins, archaeological_site, fort, city_gate, monastery, church | new (was in sights) |
| parks | leisure = park | |
| **beaches** | natural = beach; leisure = beach_resort | new |
| family | tourism = zoo, theme_park, aquarium; leisure = playground | |
| coffee | amenity = cafe | |
| restaurants | amenity = restaurant | |
| **fastfood** | amenity = fast_food | new |
| **bakeries** | shop = bakery | new |
| bars | amenity = bar, pub | |
| shopping | shop = mall, department_store; amenity = marketplace | |
| culture | amenity = cinema, theatre | |
| **worship** | amenity = place_of_worship | new |

A place with two matching tags goes to the first of: museums, family, restaurants, coffee, bakeries, fastfood,
bars, culture, shopping, beaches, parks, history, worship, sights.

As in the app: only places with a `name`; radius by kind (city 5000 m, municipality 4000, town 3000, village 2000,
hamlet 1500); at most 120 places per category. Which ones stay when there are more:

- **Food and drink** (`coffee`, `restaurants`, `fastfood`, `bakeries`, `bars`): the **120 nearest** to the town
  point, whether well known or not.
- **All other categories**: up to 40 places with a Wikidata tag plus 80 others, so well known places are never pushed
  out by a long list.

This only decides which places are kept. Inside the file every category is still ordered as described above.

Differences from the live app, on purpose or unavoidable:

- For food and drink the live app also lets well known places go first; here the nearest stay.
- In the other categories the live app takes the 80 "others" in the server's order; here they are the best 80 by the
  app's own ordering.
- Opening hours over 120 characters are left out instead of cut.
- Places just across a national border may be missing: only the country's extract is read.
- Settlements are `place=city, town, municipality, village, hamlet` with a name, inside the country boundary.
  Nominatim may offer a few others (for example a great city mapped only as a province).

## Weekly publishing (`.github/workflows/build-data.yml`)

Mondays 03:23 UTC, or by hand (*Actions*, *Build town data*, *Run workflow*). A run started by hand with country
codes is a test build and publishes nothing. Publishing happens only from `main`.

| Job | Does | Token may |
|---|---|---|
| `plan` | tests, splits the countries into batches | read |
| `build` | downloads, builds and checks each batch; a failing country does not stop the others | read |
| `assemble` | merges, takes over old files (`carry`), writes the manifest, checks everything, refuses above 950 MB | read |
| `deploy` | publishes to GitHub Pages | write Pages, request an identity token |
| `record` | commits `state/manifest.json`; fails the run if a country was not renewed | write repository contents |

**A country which fails keeps its old files.** This applies when it was not built, does not pass the checks, or lost
more than 30% of its towns or places since the last publication. Its files are copied from the published site and
checked against their checksum. The others are published normally, and the run is marked as failed so that it is
noticed. If there are no old files to take over (for example on the very first run), nothing is published.

To accept a real large loss, or to remove a country, take it out of `state/manifest.json` (to remove it, also out of
`countries.json`). To start again after a failed `assemble`, `deploy` or `record` job, start a new run.

GitHub limits that apply (read 2026-11-29): a Pages site is at most 1 GB, soft 100 GB a month, deployment timeout
10 minutes, and Pages is "not intended for or allowed to be used as a free web hosting service to run your online
business" ([limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits)).
So Pages can hold a first set of countries, **not all countries**.

## Measured (2026-11-29, data of 2026-11-28, Windows PC)

The byte counts in this table are from before the output was made smaller. Since then, MK, AL and GR together:
26.84 to 25.47 MB (gzip 9.41 to 8.62 MB). Built with `run.py world`: Kosovo 30.9 MB download, 1,952 settlements,
1,157 town files, 2.3 MB, peak memory 1.61 GB; Montenegro 34.8 MB, 3,969, 1,652, 3.2 MB, 1.61 GB. Each took under
30 s with download and check. Neither has a region in its index yet (no boundary used at the default level 4).

| | North Macedonia | Albania | Greece |
|---|---|---|---|
| Download | 30.0 MB | 54.6 MB | 343.6 MB |
| Download time | 16 s | 27 s | 196 s |
| Build from cache (read + write) | 11 s | 17 s | 83 s |
| Peak memory | 1.81 GB | 1.73 GB | 2.07 GB |
| Settlements in index | 1,893 | 4,426 | 12,554 |
| Town files | 1,055 | 2,225 | 9,400 |
| Unique places | 3,643 | 7,750 | 50,804 |
| With opening hours | 10.5% | 10.3% | 7.1% |
| Town files, bytes (gzip) | 1.16 MB (0.53) | 3.11 MB (1.17) | 19.01 MB (7.01) |
| Index, bytes (gzip) | 398 KB (76) | 693 KB (124) | 2.47 MB (506) |
| Median / largest town file | 0.6 / 126 KB | 0.5 / 130 KB | 0.9 / 223 KB |

Build times of the same files varied between runs on this PC (for example Macedonia 7 to 11 s).

## Estimate for all countries (not measured)

- Download: 240-odd extracts, about 79 GB each week (sizes in `state/extract-sizes.json`).
- Output: roughly 1.5 to 2.7 million town files, 4 to 10 GB (1.5 to 3.5 GB gzipped), from two rough methods:
  6.3% of the download size as measured on five small countries, and about 4.1 million settlement objects in
  [taginfo](https://taginfo.openstreetmap.org/tags/place=village) at about 1.2 KB each, with a margin for richer
  countries. Small files take about 1.5 times their size on an NTFS disk.
- Build: 6 to 12 runner hours a week; use about 20 batches.

## Before building all countries

1. Move hosting off GitHub Pages (for example Cloudflare R2, which needs an account and a domain).
2. Split large indexes (by first letters, or cities and towns apart from villages) and add a worldwide city index.
   Greece is already 506 KB gzipped; the largest countries would be many megabytes.
3. Try one large extract (2 GB or more) and the multi-part United States to measure memory.
4. Check every country boundary: only MK, AL, GR, XK and ME have been built. The mappings added in `countries.json`
   (Caribbean islands, Comoros, Saudi Arabia, United States parts) have not been built.
5. Set the region level per country (`countries.json`) where the default level 4 gives no or unhelpful regions.
