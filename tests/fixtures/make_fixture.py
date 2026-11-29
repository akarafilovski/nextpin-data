"""Writes tiny.osm, an invented map around two made-up towns. Run:  python -I tests/fixtures/make_fixture.py"""
from pathlib import Path
from xml.sax.saxutils import quoteattr

nodes, ways, relations = [], [], []


def node(ident, lat, lon, **tags):
    nodes.append((ident, lat, lon, tags))
    return ident


def way(ident, refs, **tags):
    ways.append((ident, refs, tags))


def relation(ident, members, **tags):
    relations.append((ident, members, tags))


def square(first, way_id, south, west, north, east, **tags):
    corners = [node(first + i, lat, lon) for i, (lat, lon) in
               enumerate(((south, west), (south, east), (north, east), (north, west)))]
    way(way_id, corners + corners[:1], **tags)
    return corners


# The country: a square made of two ways, so the boundary has to be put together. Way 998 is a far-off part
# which this file does not have.
a, b, c, d = (node(1, 40.0, 20.0), node(2, 40.0, 22.0), node(3, 42.0, 22.0), node(4, 42.0, 20.0))
way(10, [a, b, c])
way(11, [c, d, a])
relation(100, [('way', 10, 'outer'), ('way', 11, 'outer'), ('way', 998, 'outer')], boundary='administrative', admin_level='2',
         name='Земја', **{'name:en': 'Testland', 'ISO3166-1:alpha2': 'XT'})
# A region covering the west half.
square(20, 12, 40.0, 20.0, 42.0, 21.2)
relation(101, [('way', 12, 'outer')], boundary='administrative', admin_level='4', name='Запад', **{'name:en': 'West'})
# A neighbour's region which the extract cut in half: it must be skipped, not fail the build.
relation(102, [('way', 999, 'outer')], boundary='administrative', admin_level='4', name='Broken')

# Settlements.
node(1000, 41.0, 21.0, place='town', name='Град', population='12 000', wikidata='Q10', **{'name:en': 'Grad', 'name:sq': 'Qyteti'})
node(1001, 41.5, 21.5, place='village', name='Selo')
node(1002, 41.9, 20.1, place='hamlet', name='Empty')
node(1003, 43.0, 21.0, place='town', name='Abroad')
node(1004, 41.2, 21.2, place='suburb', name='Suburb')
node(1005, 41.3, 21.3, place='village')
# The town's own boundary (alias), and a wider municipality which is another thing.
square(30, 13, 40.99, 20.99, 41.01, 21.01)
relation(103, [('way', 13, 'outer'), ('node', 1000, 'label')], boundary='administrative', admin_level='8', name='Град', wikidata='Q10')
relation(104, [('way', 13, 'outer'), ('node', 1000, 'admin_centre')], boundary='administrative', admin_level='7', name='Град', wikidata='Q99')
# The village is also drawn as an area: one town, not two.
square(40, 14, 41.499, 21.499, 41.501, 21.501, place='village', name='Selo')

# Places around Grad.
node(2000, 41.001, 21.0, amenity='cafe', name='Plain')
node(2001, 41.005, 21.0, amenity='cafe', name='Rich', opening_hours='Mo-Su 08:00-22:00', website='www.example.org', outdoor_seating='yes', wheelchair='yes', cuisine='coffee_shop;cake')
node(2002, 41.010, 21.0, amenity='cafe', name='Кафе', wikidata='Q1', **{'name:en': 'Known'})
node(2003, 41.001, 21.001, amenity='fast_food', name='Quick', website='javascript:alert(1)', opening_hours='Mo ' + '08:00-09:00,' * 20)
node(2004, 41.001, 21.002, shop='bakery', name='  Bread \t shop  ')
node(2005, 41.001, 21.003, amenity='place_of_worship', name='Church')
node(2006, 41.001, 21.004, historic='monastery', amenity='place_of_worship', name='Monastery')
node(2007, 41.001, 21.005, historic='castle', tourism='museum', name='Castle museum')
node(2008, 41.001, 21.006, tourism='viewpoint', name='View')
node(2009, 41.001, 21.007, amenity='cafe')
node(2010, 41.001, 21.008, amenity='bank', name='Bank')
node(2011, 41.04, 21.0, amenity='cafe', name='Far away')
square(50, 15, 41.002, 21.002, 41.004, 21.006, natural='beach', name='Sand')
square(60, 16, 40.996, 20.996, 40.998, 20.998)
relation(105, [('way', 16, 'outer')], type='multipolygon', leisure='park', name='Park')

# Around Selo: more restaurants than the limit allows.
for i in range(90):
    node(3000 + i, 41.5 + i * 0.00005, 21.5, amenity='restaurant', name=f'R{i:02d}')
for i in range(45):
    node(3100 + i, 41.51, 21.5 + i * 0.00005, amenity='restaurant', name=f'K{i:02d}', wikidata=f'Q{500 + i}')
# The same for places of worship, which are not food: there the well known ones are kept although they are farther.
for i in range(90):
    node(4000 + i, 41.5 - i * 0.00005, 21.5, amenity='place_of_worship', name=f'W{i:02d}')
for i in range(45):
    node(4100 + i, 41.49, 21.5 + i * 0.00005, amenity='place_of_worship', name=f'F{i:02d}', wikidata=f'Q{700 + i}')


def tag_lines(tags):
    return ''.join(f'  <tag k={quoteattr(k)} v={quoteattr(v)}/>\n' for k, v in tags.items())


lines = ['<?xml version="1.0" encoding="UTF-8"?>\n<osm version="0.6" generator="make_fixture">\n']
for ident, lat, lon, tags in sorted(nodes):
    lines.append(f' <node id="{ident}" version="1" lat="{lat:.7f}" lon="{lon:.7f}">\n{tag_lines(tags)} </node>\n')
for ident, refs, tags in sorted(ways):
    inner = ''.join(f'  <nd ref="{ref}"/>\n' for ref in refs)
    lines.append(f' <way id="{ident}" version="1">\n{inner}{tag_lines(tags)} </way>\n')
for ident, members, tags in sorted(relations):
    inner = ''.join(f'  <member type="{kind}" ref="{ref}" role="{role}"/>\n' for kind, ref, role in members)
    lines.append(f' <relation id="{ident}" version="1">\n{inner}{tag_lines(tags)} </relation>\n')
lines.append('</osm>\n')
Path(__file__).with_name('tiny.osm').write_bytes(''.join(lines).encode('utf-8'))
