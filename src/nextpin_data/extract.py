"""Reads .osm.pbf files in a few passes. Only what is needed is kept, so memory does not grow with the file size.

A country may be given as several files (parts); everything is merged by OpenStreetMap id.
"""
import osmium

from .categories import PLACE_TAGS, POI_TAGS, RADIUS_BY_KIND, recognise


class Collected:
    def __init__(self, areas=()):
        self.areas = frozenset(areas)  # Wikidata ids of the areas the country is limited to
        self.pois = {}          # (type letter, id) -> tags
        self.settlements = {}   # (type letter, id) -> tags
        self.boundaries = {}    # relation id -> (tags, [(member type, ref, role)])
        self.relations = {}     # relation id -> members, for place and settlement relations
        self.ways = {}          # way id -> [node ids]
        self.nodes = {}         # node id -> (lat, lon)
        self.timestamps = []


def _tags(obj):
    return {tag.k: tag.v for tag in obj.tags}


def _wanted(tags):
    if 'name' not in tags:
        return False, False
    return recognise(tags) is not None, tags.get('place') in RADIUS_BY_KIND


def is_national(tags, country):
    """The boundary of the country itself. Territories with their own code are often mapped at level 3 or 4."""
    return (tags.get('admin_level') in ('2', '3', '4')
            and country in (tags.get('ISO3166-1:alpha2'), tags.get('ISO3166-1')))


def _boundary_with_lines(tags, country, region_level, areas):
    """True for the boundaries whose shape is needed: the country itself, the areas it is limited to, its regions."""
    if is_national(tags, country) or tags.get('wikidata') in areas:
        return True
    return tags.get('admin_level') == str(region_level)


def header_timestamp(path):
    reader = osmium.io.Reader(str(path), osmium.osm.NOTHING)
    try:
        return reader.header().get('osmosis_replication_timestamp') or None
    finally:
        reader.close()


def collect(path, country, region_level, into):
    path = str(path)
    stamp = header_timestamp(path)
    if stamp:
        into.timestamps.append(stamp)
    need_ways, need_nodes = set(), set()

    # 1. Relations: places, settlements, administrative boundaries.
    keys = sorted({key for key, _ in POI_TAGS} | {'place', 'boundary'})
    for relation in osmium.FileProcessor(path, osmium.osm.RELATION).with_filter(osmium.filter.KeyFilter(*keys)):
        tags = _tags(relation)
        is_poi, is_settlement = _wanted(tags)
        is_admin = tags.get('boundary') == 'administrative' and 'name' in tags
        if not (is_poi or is_settlement or is_admin):
            continue
        members = [(member.type, member.ref, member.role) for member in relation.members]
        if is_poi:
            into.pois['r', relation.id] = tags
        if is_settlement:
            into.settlements['r', relation.id] = tags
        if is_poi or is_settlement:
            into.relations[relation.id] = members
            need_ways.update(ref for kind, ref, _ in members if kind == 'w')
            need_nodes.update(ref for kind, ref, _ in members if kind == 'n')
        if not is_admin:
            continue
        if _boundary_with_lines(tags, country, region_level, into.areas):
            into.boundaries[relation.id] = (tags, members)
            need_ways.update(ref for kind, ref, role in members if kind == 'w' and role in ('outer', 'inner', ''))
        else:
            # Other boundaries only tell which settlement point they belong to.
            centres = [(kind, ref, role) for kind, ref, role in members if kind == 'n' and role in ('label', 'admin_centre')]
            if centres:
                into.boundaries[relation.id] = (tags, centres)

    # 2. Ways: tagged ones, then the members of the relations above.
    tagged = osmium.filter.TagFilter(*POI_TAGS, *PLACE_TAGS)
    for way in osmium.FileProcessor(path, osmium.osm.WAY).with_filter(tagged):
        tags = _tags(way)
        is_poi, is_settlement = _wanted(tags)
        if is_poi:
            into.pois['w', way.id] = tags
        if is_settlement:
            into.settlements['w', way.id] = tags
        if is_poi or is_settlement:
            need_ways.add(way.id)
    if need_ways:
        for way in osmium.FileProcessor(path, osmium.osm.WAY).with_filter(osmium.filter.IdFilter(need_ways)):
            refs = [node.ref for node in way.nodes]
            into.ways[way.id] = refs
            need_nodes.update(refs)

    # 3. Nodes: tagged ones, then those the ways need.
    tagged = osmium.filter.TagFilter(*POI_TAGS, *PLACE_TAGS)
    for node in osmium.FileProcessor(path, osmium.osm.NODE).with_filter(tagged):
        tags = _tags(node)
        is_poi, is_settlement = _wanted(tags)
        if not (is_poi or is_settlement) or not node.location.valid():
            continue
        if is_poi:
            into.pois['n', node.id] = tags
        if is_settlement:
            into.settlements['n', node.id] = tags
        into.nodes[node.id] = (node.location.lat, node.location.lon)
    if need_nodes:
        for node in osmium.FileProcessor(path, osmium.osm.NODE).with_filter(osmium.filter.IdFilter(need_nodes)):
            if node.location.valid():
                into.nodes[node.id] = (node.location.lat, node.location.lon)
    return into
