"""Turns collected map objects into one search index per country and one file per town."""
import gzip
import hashlib
import json
import shutil
from pathlib import Path

from . import FORMAT
from . import countries
from .categories import (CATEGORIES, KIND_RANK, KNOWN_LIMIT, NEAREST_CATEGORIES, OTHER_LIMIT, RADIUS_BY_KIND,
                         recognise)
from .extract import is_national
from .geo import Area, Grid, Union, distance
from .text import clean, flatten, german_spelling, web_address

ATTRIBUTION = '© OpenStreetMap contributors'
LICENCE = 'ODbL-1.0'
LETTER = {'n': 'N', 'w': 'W', 'r': 'R'}
LONG = {'n': 'node', 'w': 'way', 'r': 'relation'}
TYPE_ORDER = 'nwr'
OPENING_HOURS_LIMIT = 120
OTHER_NAME_KEYS = ('int_name', 'name:mk', 'name:sr', 'name:sr-Latn', 'name:sq', 'alt_name')
SAME_TOWN_METRES = 5000
LICENCES = Path(__file__).resolve().parents[2] / 'licences'


def dumps(value):
    return (json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n').encode('utf-8', 'replace')


def centre(data, kind, ident):
    """A node's position, or the middle of the box around a way or relation (what Overpass `center` gives)."""
    if kind == 'n':
        return data.nodes.get(ident)
    if kind == 'w':
        refs = data.ways.get(ident, ())
    else:
        refs = []
        for member, ref, _ in data.relations.get(ident, ()):
            if member == 'n':
                refs.append(ref)
            elif member == 'w':
                refs.extend(data.ways.get(ref, ()))
    points = [data.nodes[ref] for ref in refs if ref in data.nodes]
    if not points:
        return None
    lats = [p[0] for p in points]
    lons = [p[1] for p in points]
    if max(lons) - min(lons) > 180:
        lons = [lon % 360 for lon in lons]
    middle = (min(lons) + max(lons)) / 2
    if middle > 180:
        middle -= 360
    return (min(lats) + max(lats)) / 2, middle


def area_of(data, members):
    """The area inside a boundary, and how many of its ways the extract does not have.

    A whole separate ring may be missing (an overseas part that is in another file): what remains still closes and
    is correct. A ring with only some ways missing does not close, and Area refuses it.
    """
    lines, missing = [], 0
    for kind, ref, role in members:
        if kind != 'w' or role not in ('outer', 'inner', ''):
            continue
        refs = data.ways.get(ref)
        if refs is None or any(node not in data.nodes for node in refs):
            missing += 1
            continue
        lines.append([(node, *data.nodes[node]) for node in refs])
    return Area(lines), missing


def english(tags, maximum=90):
    return clean(tags.get('name:en'), maximum) or clean(tags.get('name'), maximum)


def wikidata(tags):
    value = tags.get('wikidata', '')
    return value if value[:1] == 'Q' and value[1:].isascii() and value[1:].isdigit() else None


def object_order(key):
    return TYPE_ORDER.index(key[0]), key[1]


def find_towns(data):
    """Settlements, once each, with the other map objects that stand for the same town."""
    towns, by_name, by_node = [], {}, {}
    for kind, ident in sorted(data.settlements, key=object_order):
        tags = data.settlements[kind, ident]
        point = centre(data, kind, ident)
        local = clean(tags.get('name'), 90)
        if not point or not local:
            continue
        identifier = f'{LETTER[kind]}{ident}'
        if kind != 'n':
            twin = next((t for t in by_name.get(local, ()) if distance(t['lat'], t['lon'], *point) <= SAME_TOWN_METRES), None)
            if twin:
                twin['alt'].add(identifier)
                twin['wikidata'] = twin['wikidata'] or wikidata(tags)
                continue
        town = {'id': identifier, 'tags': tags, 'kind': tags['place'], 'lat': point[0], 'lon': point[1],
                'local': local, 'name': english(tags), 'wikidata': wikidata(tags), 'alt': set()}
        towns.append(town)
        by_name.setdefault(local, []).append(town)
        if kind == 'n':
            by_node[ident] = town
    # Administrative boundaries which name a settlement point as their label or centre.
    for ident in sorted(data.boundaries):
        tags, members = data.boundaries[ident]
        if tags.get('admin_level') in ('2', '3', '4'):
            continue
        for member, ref, role in members:
            town = by_node.get(ref) if member == 'n' and role in ('label', 'admin_centre') else None
            if not town:
                continue
            item = wikidata(tags)
            same_item = item is not None and item == town['wikidata']
            same_name = clean(tags.get('name'), 90) == town['local']
            # A boundary with a different Wikidata item is another thing (a municipality around the town).
            if same_item or (same_name and (not item or not town['wikidata'])):
                town['alt'].add(f'R{ident}')
                town['wikidata'] = town['wikidata'] or item
    return towns


def place_record(kind, ident, tags, point):
    """A place as the app's TownPlace, without what the app can derive (mapUrl; notable only when true)."""
    category = recognise(tags)
    local = clean(tags.get('name'), 90)
    if not category or not local or not point:
        return None
    name = english(tags)
    record = {'id': f'{LONG[kind]}/{ident}', 'category': category, 'name': name}
    if name != local:
        record['localName'] = local
    record['latitude'] = round(point[0], 5)
    record['longitude'] = round(point[1], 5)
    hours = flatten(tags.get('opening_hours'))
    # Hours cut in the middle would read as complete, so longer ones are left out (unknown) and flagged.
    if hours and len(hours) <= OPENING_HOURS_LIMIT:
        record['openingHours'] = hours
    elif hours:
        record['openingHoursTooLong'] = True
    website = web_address(tags.get('website', tags.get('contact:website')))
    if website:
        record['website'] = website
    cuisine = tags.get('cuisine')
    cuisine = clean(cuisine.replace('_', ' ').replace(';', ', '), 60) if cuisine else None
    if cuisine:
        record['cuisine'] = cuisine
    if tags.get('outdoor_seating') == 'yes':
        record['outdoorSeating'] = True
    if tags.get('wheelchair') == 'yes':
        record['wheelchair'] = True
    if tags.get('wikidata') or tags.get('wikipedia'):
        record['notable'] = True
    return record


def detail_score(record):
    return sum(1 for key in ('openingHours', 'website', 'cuisine') if key in record)


def place_grid(data):
    grid, count = Grid(), 0
    for order, (kind, ident) in enumerate(sorted(data.pois, key=object_order)):
        tags = data.pois[kind, ident]
        point = centre(data, kind, ident)
        record = place_record(kind, ident, tags, point)
        if record:
            count += 1
            grid.add(point[0], point[1], (point[0], point[1], order, record, bool(tags.get('wikidata'))))
    return grid, count


def places_around(town, grid):
    """The places of one town, ordered like the app orders them, and the categories that were cut."""
    radius = RADIUS_BY_KIND[town['kind']]
    found = {}
    for lat, lon, order, record, known in grid.near(town['lat'], town['lon'], radius):
        away = distance(town['lat'], town['lon'], lat, lon)
        if away <= radius:
            rank = (0 if 'notable' in record else 1, -detail_score(record), away, order)
            found.setdefault(record['category'], []).append((rank, away, record, known))
    chosen, capped = [], []
    for category in CATEGORIES:
        candidates = sorted(found.get(category, ()), key=lambda c: c[0])
        if category in NEAREST_CATEGORIES:
            # The rank is (not notable, -details, exact distance, order): here only the distance decides who stays.
            kept = sorted(candidates, key=lambda c: c[0][2:])[:KNOWN_LIMIT + OTHER_LIMIT]
        else:
            # Well known places have their own allowance, so a long list can never push them out.
            known = [c for c in candidates if c[3]][:KNOWN_LIMIT]
            taken = {c[2]['id'] for c in known}
            kept = known + [c for c in candidates if c[2]['id'] not in taken][:OTHER_LIMIT]
        if len(kept) < len(candidates):
            capped.append(category)
        chosen.extend(kept)
    chosen.sort(key=lambda c: c[0])
    places = []
    for _, away, record, _ in chosen:
        ordered = {}
        for key, value in record.items():
            ordered[key] = value
            if key == 'longitude':
                ordered['distanceMetres'] = away
        places.append(ordered)
    return places, capped


def shard(identifier):
    return f'{int(identifier[1:]) % 1000:03d}'


def town_path(identifier):
    return f'towns/{shard(identifier)}/{identifier}.json'


def other_names(town):
    """More names to search by (at most 8): the spelling without umlauts first, then the names of the map."""
    shown = (town['name'], town['local'])
    candidates = [german_spelling(value) for value in shown]
    for key in OTHER_NAME_KEYS:
        candidates.extend(clean(value, 90) for value in town['tags'].get(key, '').split(';'))
    others = []
    for value in candidates:
        if value and value not in shown and value not in others:
            others.append(value)
    return others[:8]


def index_entry(town, region, count):
    entry = {'id': town['id'], 'name': town['name']}
    if town['local'] != town['name']:
        entry['localName'] = town['local']
    others = other_names(town)
    if others:
        entry['otherNames'] = others
    entry.update(kind=town['kind'], latitude=round(town['lat'], 5), longitude=round(town['lon'], 5))
    if region and region != town['name']:
        entry['region'] = region
    population = town['tags'].get('population', '').replace(' ', '').replace(',', '')
    if population.isascii() and population.isdigit() and len(population) < 10:
        entry['population'] = int(population)
    if town['wikidata']:
        entry['wikidata'] = town['wikidata']
    if town['alt']:
        entry['alt'] = sorted(town['alt'])
    entry['places'] = count
    return entry


def country_shape(data, code):
    """(area, name, boundary ways missing, names of the limiting areas) of what is built for a country.

    Normally this is the country itself. A country limited to areas (countries.json) is only those areas, under the
    name given there, and every one of them has to be in the extract.
    """
    if data.areas:
        found = {tags['wikidata']: (tags, members) for tags, members in data.boundaries.values()
                 if tags.get('wikidata') in data.areas and tags.get('boundary') == 'administrative'}
        absent = sorted(data.areas - set(found))
        if absent:
            raise ValueError(f'no boundary for {" ".join(absent)} in the extract')
        shapes = [area_of(data, found[item][1]) for item in sorted(found)]
        names = [english(found[item][0]) for item in sorted(found)]
        return Union(area for area, _ in shapes), countries.limited_name(code), sum(m for _, m in shapes), names
    national = sorted((value[0]['admin_level'], ident, value) for ident, value in data.boundaries.items()
                      if is_national(value[0], code))
    if not national:
        raise ValueError(f'no country boundary with code {code} in the extract')
    tags, members = national[0][2]
    area, missing = area_of(data, members)
    return area, english(tags), missing, []


def build_country(data, code, region_level, out_root, sources):
    """Writes out_root/<code>/ and returns the statistics. The old folder is replaced only when all went well."""
    country_area, country_name, boundary_missing, limited_to = country_shape(data, code)

    regions, regions_skipped = [], 0
    for _, (tags, members) in sorted(data.boundaries.items()):
        if tags.get('admin_level') == str(region_level):
            try:
                regions.append((english(tags), area_of(data, members)[0]))
            except ValueError:
                regions_skipped += 1  # usually a neighbour's region, cut off by the extract

    grid, candidates = place_grid(data)
    towns = [t for t in find_towns(data) if country_area.contains(t['lat'], t['lon'])]
    if not towns:
        raise ValueError(f'no settlements found inside {code}')

    out_root = Path(out_root)
    work = out_root / f'.{code}.new'
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)

    entries, unique = [], {}
    sizes = {'townFiles': 0, 'townBytes': 0, 'townGzipBytes': 0, 'largestTownBytes': 0}
    place_entries = 0
    digest = hashlib.sha256()
    for town in sorted(towns, key=lambda t: t['id']):
        places, capped = places_around(town, grid)
        region = next((name for name, area in regions if area.contains(town['lat'], town['lon'])), None)
        entry = index_entry(town, region, len(places))
        entries.append(entry)
        if not places:
            continue
        # Short on purpose: there are millions of these files. The country's name and the full credit are in the index.
        head = {'id': town['id'], 'name': town['name'],
                'latitude': entry['latitude'], 'longitude': entry['longitude'],
                'radiusMetres': RADIUS_BY_KIND[town['kind']]}
        if town['wikidata']:
            head['wikidata'] = town['wikidata']
        # No date inside: a town that did not change stays byte for byte the same from week to week.
        document = {'format': FORMAT, 'licence': LICENCE, 'town': head, 'places': places}
        if capped:
            document['capped'] = capped
        body = dumps(document)
        target = work / town_path(town['id'])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
        digest.update(body)
        sizes['townFiles'] += 1
        sizes['townBytes'] += len(body)
        sizes['townGzipBytes'] += len(gzip.compress(body, 6, mtime=0))
        sizes['largestTownBytes'] = max(sizes['largestTownBytes'], len(body))
        place_entries += len(places)
        for place in places:
            unique[place['id']] = place

    entries.sort(key=lambda e: (KIND_RANK[e['kind']], -e.get('population', 0), e['name'], e['id']))
    # Population only decides the order and the app does not read a town's Wikidata id from the index.
    for entry in entries:
        entry.pop('population', None)
        entry.pop('wikidata', None)
    data_date = min(data.timestamps) if data.timestamps else None
    index = dumps({'format': FORMAT, 'licence': LICENCE, 'attribution': ATTRIBUTION, 'country': code,
                   'countryName': country_name, 'dataDate': data_date, 'towns': entries})
    (work / 'index.json').write_bytes(index)
    digest.update(index)

    by_category = {c: sum(1 for p in unique.values() if p['category'] == c) for c in CATEGORIES}
    hours_by_category = {c: sum(1 for p in unique.values() if p['category'] == c and 'openingHours' in p) for c in CATEGORIES}
    with_hours = sum(hours_by_category.values())
    stats = {
        'country': code, 'countryName': country_name, 'dataDate': data_date,
        'countryBoundaryWaysMissing': boundary_missing,
        'towns': len(entries),
        'townsByKind': {kind: sum(1 for e in entries if e['kind'] == kind) for kind in KIND_RANK},
        'townsWithRegion': sum(1 for e in entries if 'region' in e),
        'regionsUsed': len(regions), 'regionsSkipped': regions_skipped,
        'candidatePlacesInExtract': candidates,
        'uniquePlaces': len(unique), 'placeEntries': place_entries,
        'uniquePlacesWithOpeningHours': with_hours,
        'openingHoursShare': round(with_hours / len(unique), 4) if unique else 0,
        'uniquePlacesByCategory': by_category,
        'openingHoursByCategory': hours_by_category,
        'indexBytes': len(index), 'indexGzipBytes': len(gzip.compress(index, 6, mtime=0)),
        **sizes,
    }
    meta = {'country': code, 'name': country_name, 'dataDate': data_date, 'index': f'{code}/index.json',
            'towns': len(entries), 'townsWithPlaces': sizes['townFiles'], 'places': len(unique),
            'bytes': sizes['townBytes'] + len(index), 'sha256': digest.hexdigest(), 'sources': sources}
    if limited_to:
        # Said in the manifest, so that no reader takes a few areas for the whole country.
        meta.update(coverage='partial', areas=limited_to)
        stats['limitedTo'] = limited_to
    (work / 'meta.json').write_bytes(dumps(meta))

    final = out_root / code
    shutil.rmtree(final, ignore_errors=True)
    work.rename(final)
    return stats


def write_manifest(out_root):
    """manifest.json from the meta.json of every built country, plus the licence and attribution files."""
    out_root = Path(out_root)
    countries = {}
    for meta in sorted(out_root.glob('[A-Z][A-Z]/meta.json')):
        entry = json.loads(meta.read_text(encoding='utf-8'))
        countries[entry.pop('country')] = entry
    if not countries:
        raise ValueError('no built countries found')
    dates = sorted(c['dataDate'] for c in countries.values() if c['dataDate'])
    manifest = {'format': FORMAT, 'licence': LICENCE, 'licenceUrl': 'https://opendatacommons.org/licenses/odbl/1-0/',
                'attribution': ATTRIBUTION, 'attributionUrl': 'https://www.openstreetmap.org/copyright',
                'oldestDataDate': dates[0] if dates else None, 'newestDataDate': dates[-1] if dates else None,
                'categories': list(CATEGORIES), 'countries': countries}
    (out_root / 'manifest.json').write_bytes(dumps(manifest))
    for name in ('LICENSE.txt', 'ATTRIBUTION.txt'):
        shutil.copyfile(LICENCES / name, out_root / name)
    return manifest
