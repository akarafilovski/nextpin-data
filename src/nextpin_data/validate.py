"""Checks built data before it may be published. Returns a list of problems; empty means good."""
import hashlib
import json
import re
from pathlib import Path

from .build import town_path
from .categories import CATEGORIES, KNOWN_LIMIT, OTHER_LIMIT, RADIUS_BY_KIND
from .geo import distance
from .text import web_address

TOWN_ID = re.compile(r'[NWR]\d{1,12}')
PLACE_ID = re.compile(r'(node|way|relation)/\d{1,12}')
PLACE_FIELDS = {'id', 'category', 'name', 'localName', 'latitude', 'longitude', 'distanceMetres', 'openingHours',
                'openingHoursTooLong', 'website', 'cuisine', 'outdoorSeating', 'wheelchair', 'notable'}
MAX_TOWN_BYTES = 2_000_000
# Coordinates are rounded to 5 decimals (about 1 m), distances are measured before rounding.
TOLERANCE = 3


def _text(value, maximum):
    return isinstance(value, str) and value != '' and len(value.encode('utf-16-le')) <= maximum * 2


def _position(item):
    return (isinstance(item.get('latitude'), (int, float)) and -90 <= item['latitude'] <= 90
            and isinstance(item.get('longitude'), (int, float)) and -180 <= item['longitude'] <= 180)


def check_town(document, entry):
    problems = []
    town, places = document['town'], document['places']
    radius = RADIUS_BY_KIND[entry['kind']]
    for key in ('id', 'name', 'latitude', 'longitude'):
        if town.get(key) != entry.get(key):
            problems.append(f'{key} differs from the index')
    if town.get('radiusMetres') != radius:
        problems.append('wrong radius')
    if len(places) != entry['places']:
        problems.append('place count differs from the index')
    seen, per_category, notable_over = set(), {}, False
    for place in places:
        where = place.get('id')
        if not isinstance(where, str) or not PLACE_ID.fullmatch(where) or where in seen:
            problems.append(f'bad or repeated place id {where!r}')
            continue
        seen.add(where)
        per_category[place.get('category')] = per_category.get(place.get('category'), 0) + 1
        if set(place) - PLACE_FIELDS:
            problems.append(f'{where}: unknown fields')
        if place.get('category') not in CATEGORIES:
            problems.append(f'{where}: unknown category')
        if not _text(place.get('name'), 90) or ('localName' in place and not _text(place['localName'], 90)):
            problems.append(f'{where}: bad name')
        if 'openingHours' in place and not _text(place['openingHours'], 120):
            problems.append(f'{where}: bad opening hours')
        if 'cuisine' in place and not _text(place['cuisine'], 60):
            problems.append(f'{where}: bad cuisine')
        if 'website' in place and web_address(place['website']) != place['website']:
            problems.append(f'{where}: bad web address')
        if not _position(place):
            problems.append(f'{where}: bad position')
            continue
        away = place.get('distanceMetres')
        real = distance(town['latitude'], town['longitude'], place['latitude'], place['longitude'])
        if not isinstance(away, int) or away > radius or abs(away - real) > TOLERANCE:
            problems.append(f'{where}: bad distance')
        if place.get('notable') and notable_over:
            problems.append(f'{where}: wrong order')
        notable_over = notable_over or not place.get('notable')
    if any(count > KNOWN_LIMIT + OTHER_LIMIT for count in per_category.values()):
        problems.append('a category holds more than the limit')
    if any(category not in per_category for category in document.get('capped', ())):
        problems.append('capped names an empty category')
    return problems


def check_country(root, code):
    folder = Path(root) / code
    problems = []
    try:
        index_bytes = (folder / 'index.json').read_bytes()
        index = json.loads(index_bytes)
        meta = json.loads((folder / 'meta.json').read_bytes())
        entries = index['towns']
        if index['country'] != code or meta['country'] != code:
            problems.append('country code differs')
        if not entries:
            problems.append('no towns')
        ids = [e['id'] for e in entries]
        if len(ids) != len(set(ids)):
            problems.append('repeated town ids')
        digest, expected, total, unique = hashlib.sha256(), set(), 0, set()
        for entry in sorted(entries, key=lambda e: e['id']):
            if not TOWN_ID.fullmatch(entry['id']) or entry['kind'] not in RADIUS_BY_KIND or not _text(entry['name'], 90) \
                    or not _position(entry) or not isinstance(entry['places'], int):
                problems.append(f'bad index entry {entry.get("id")!r}')
                continue
            if entry['places'] == 0:
                continue
            relative = town_path(entry['id'])
            expected.add(relative)
            body = (folder / relative).read_bytes()
            digest.update(body)
            total += len(body)
            if len(body) > MAX_TOWN_BYTES:
                problems.append(f'{relative}: larger than {MAX_TOWN_BYTES} bytes')
            document = json.loads(body)
            unique.update(p['id'] for p in document['places'])
            problems.extend(f'{relative}: {p}' for p in check_town(document, entry))
        digest.update(index_bytes)
        found = {p.relative_to(folder).as_posix() for p in folder.glob('towns/*/*')}
        if found != expected:
            problems.append(f'{len(found ^ expected)} town files missing or not in the index')
        if (meta['towns'], meta['townsWithPlaces'], meta['places']) != (len(entries), len(expected), len(unique)):
            problems.append('meta.json counts differ')
        if meta['bytes'] != total + len(index_bytes) or meta['sha256'] != digest.hexdigest():
            problems.append('meta.json size or checksum differs')
    except (OSError, ValueError, KeyError, TypeError) as error:
        problems.append(f'unreadable: {type(error).__name__}: {error}')
    return [f'{code}: {p}' for p in problems]


def check_against_previous(manifest, previous, max_drop):
    """A broken extract must not quietly replace good data: refuse large losses since the last publication."""
    problems = []
    for code, old in previous.get('countries', {}).items():
        new = manifest['countries'].get(code)
        if new is None:
            problems.append(f'{code}: was published before and is missing now')
            continue
        for key in ('towns', 'places'):
            if new[key] < old[key] * (1 - max_drop):
                problems.append(f'{code}: {key} fell from {old[key]} to {new[key]}')
    return problems


def check_all(root, codes=None, previous=None, max_drop=0.3):
    root = Path(root)
    problems = []
    try:
        manifest = json.loads((root / 'manifest.json').read_bytes())
        for name in ('LICENSE.txt', 'ATTRIBUTION.txt'):
            if not (root / name).is_file():
                problems.append(f'{name} is missing')
        built = sorted(p.parent.name for p in root.glob('[A-Z][A-Z]/meta.json'))
        if built != sorted(manifest['countries']):
            problems.append('manifest.json does not list exactly the built countries')
        for code, entry in manifest['countries'].items():
            meta = json.loads((root / code / 'meta.json').read_bytes())
            if any(meta.get(key) != value for key, value in entry.items()):
                problems.append(f'{code}: manifest.json differs from meta.json')
        for code in codes or built:
            problems.extend(check_country(root, code))
        if previous:
            problems.extend(check_against_previous(manifest, previous, max_drop))
    except (OSError, ValueError, KeyError, TypeError) as error:
        problems.append(f'unreadable: {type(error).__name__}: {error}')
    return problems
