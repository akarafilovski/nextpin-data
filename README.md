# nextpin-data

Town data for NextPin, built in advance from OpenStreetMap extracts and served as static files: a town search
index per country and one file per town with its places. This folder is local only; no GitHub repository has been
created and the workflow has never run.

Data: (c) OpenStreetMap contributors, [Open Database License](https://opendatacommons.org/licenses/odbl/1-0/)
(`licences/LICENSE.txt`, `licences/ATTRIBUTION.txt`, both copied into every build).

## Commands

```sh
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt      # Linux: .venv/bin/python

.venv/Scripts/python -I run.py build MK            # download once, build one country
.venv/Scripts/python -I run.py build MK AL GR      # several
.venv/Scripts/python -I run.py build MK --refresh  # take a newer extract if there is one
.venv/Scripts/python -I run.py validate            # check everything in public/v1
.venv/Scripts/python -I run.py list                # country codes and their extracts
.venv/Scripts/python -I run.py plan --all --batches 20
.venv/Scripts/python -I tests/test_pipeline.py     # tests on a small invented map
```

`-I` keeps the working directory off Python's import path; downloads are untrusted files and are only ever read as
data. The only package installed is `osmium` 4.3.2 (pyosmium); pip also installed what it depends on (`requests`,
`certifi`, `charset-normalizer`, `idna`, `urllib3`).

| Folder | Contents | In git |
|---|---|---|
| `src/nextpin_data/` | the pipeline | yes |
| `cache/` | Geofabrik downloads, checked against their `.md5`, reused until `--refresh` | no |
| `public/v1/` | the output | no |
| `stats/` | measurements of the last build of each country | no |
| `countries.json` | published countries, region level, special cases | yes |
| `state/` | extract sizes for batching; `manifest.json` of the last publication (written by CI) | yes |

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
make good suggestions.

| Field | Meaning |
|---|---|
| `id` | OpenStreetMap object, `N…`, `W…` or `R…` (the app's `TownMatch.id` form) |
| `name` | English name if the map has one, else local |
| `localName` | local name, only when different |
| `otherNames` | more names to search by (mk, sr, sq, international, alternative); optional |
| `kind` | `city`, `town`, `municipality`, `village`, `hamlet` |
| `latitude`, `longitude` | 5 decimals |
| `region` | enclosing area, to tell equal names apart; optional (level per country in `countries.json`) |
| `population` | optional, as mapped |
| `wikidata` | optional, for the introduction |
| `alt` | other map ids of the same town (usually its boundary relation, which Nominatim and old links use) |
| `places` | number of places; **0 means there is no town file** |

### Town file

`{format, licence, attribution, town, places, capped}`. It carries no date, so an unchanged town stays byte for byte
the same between weekly builds; take the date from the index.

- `town`: the app's `Town`: `id, name, country, latitude, longitude, radiusMetres, wikidata?`
- `capped`: categories with more places than were kept.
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
hamlet 1500); per category at most 40 places with a Wikidata tag plus 80 others.

Differences from the live app, on purpose or unavoidable:

- The live app takes the 80 "others" in the server's order; here they are the best 80 by the app's own ordering.
- Opening hours over 120 characters are left out instead of cut.
- Places just across a national border may be missing: only the country's extract is read.
- Settlements are `place=city, town, municipality, village, hamlet` with a name, inside the country boundary.
  Nominatim may offer a few others (for example a great city mapped only as a province).

## Weekly publishing (`.github/workflows/build-data.yml`)

Written, never run. Plan, build in batches, merge, validate, refuse if a published country is missing or lost more
than 30% of its towns or places, refuse above 950 MB, deploy to GitHub Pages, commit `state/manifest.json`.
One failed batch means nothing is published and the old data stays online. To remove a country on purpose, take it
out of `countries.json` and of `state/manifest.json`.

GitHub limits that apply (read 2026-11-29): a Pages site is at most 1 GB, soft 100 GB a month, deployment timeout
10 minutes, and Pages is "not intended for or allowed to be used as a free web hosting service to run your online
business" ([limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits)).
So Pages can hold a first set of countries, **not all countries**.

## Measured (2026-11-29, data of 2026-11-28, Windows PC)

| | North Macedonia | Albania | Greece |
|---|---|---|---|
| Download | 30.0 MB | 54.6 MB | 343.6 MB |
| Download time | 16 s | 27 s | 196 s |
| Build from cache (read + write) | 11 s | 17 s | 83 s |
| Peak memory | 1.81 GB | 1.73 GB | 2.07 GB |
| Settlements in index | 1,893 | 4,426 | 12,554 |
| Town files | 1,055 | 2,225 | 9,400 |
| Unique places | 3,553 | 7,399 | 49,906 |
| With opening hours | 11.7% | 11.9% | 8.0% |
| Town files, bytes (gzip) | 1.15 MB (0.53) | 3.06 MB (1.16) | 18.90 MB (6.99) |
| Index, bytes (gzip) | 398 KB (76) | 693 KB (124) | 2.47 MB (506) |
| Median / largest town file | 0.6 / 117 KB | 0.5 / 111 KB | 0.9 / 217 KB |

Build times of the same files varied between runs on this PC (for example Macedonia 7 to 11 s).

## Estimate for all countries (not measured)

- Download: 240-odd extracts, about 79 GB each week (sizes in `state/extract-sizes.json`).
- Output: roughly 1.5 to 2.7 million town files, 5 to 12 GB (2 to 4 GB gzipped), from two rough methods:
  6.2% of the download size as measured here, and about 4.1 million settlement objects in
  [taginfo](https://taginfo.openstreetmap.org/tags/place=village) at about 1.2 KB each, with a margin for richer
  countries.
- Build: 6 to 12 runner hours a week; use about 20 batches.

## Before building all countries

1. Move hosting off GitHub Pages (for example Cloudflare R2, which needs an account and a domain).
2. Split large indexes (by first letters, or cities and towns apart from villages) and add a worldwide city index.
   Greece is already 506 KB gzipped; the largest countries would be many megabytes.
3. Try one large extract (2 GB or more) and the multi-part United States to measure memory.
4. Let a failing country keep its old files instead of blocking the whole publication.
5. Check every country boundary: only MK, AL and GR have been built. The mappings added in `countries.json`
   (Caribbean islands, Comoros, Saudi Arabia, United States parts) have not been built.
