"""Run:  python -I tests/test_pipeline.py"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'src'))

from nextpin_data import cli, countries  # noqa: E402
from nextpin_data.geo import Area, distance  # noqa: E402
from nextpin_data.text import clean, web_address  # noqa: E402
from nextpin_data.validate import check_all  # noqa: E402

FIXTURE = HERE / 'fixtures' / 'tiny.osm'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob('*')) if p.is_file()}


def run_build(folder):
    code = cli.main(['build', 'XT', '--input', str(FIXTURE), '--out', str(folder / 'v1'), '--stats', str(folder / 'stats')])
    assert code == 0
    return folder / 'v1'


class Text(unittest.TestCase):
    def test_only_real_web_addresses(self):
        self.assertEqual(web_address('https://example.org/a'), 'https://example.org/a')
        self.assertEqual(web_address(' www.example.org '), 'https://www.example.org')
        for bad in ('javascript:alert(1)', 'data:text/html,x', 'see facebook', 'https://a b', 'https://a"b',
                    'https://ok.example\n<x>', 'https://' + 'a' * 600, '', None):
            self.assertIsNone(web_address(bad), bad)

    def test_clean_cuts_like_the_app(self):
        self.assertEqual(clean('  a   b\n', 90), 'a b')
        self.assertIsNone(clean('   '))
        self.assertEqual(clean('x' * 100, 90), 'x' * 90)
        self.assertEqual(clean('ab\U0001F600', 3), 'ab')


class Geometry(unittest.TestCase):
    def test_area_with_a_hole(self):
        def ring(first, low, high):
            points = [(first, low, low), (first + 1, low, high), (first + 2, high, high), (first + 3, high, low)]
            return points + points[:1]
        area = Area([ring(1, 0.0, 4.0), ring(10, 1.0, 2.0)])
        self.assertTrue(area.contains(3.0, 3.0))
        self.assertFalse(area.contains(1.5, 1.5))
        self.assertFalse(area.contains(5.0, 1.0))

    def test_open_boundary_is_refused(self):
        with self.assertRaises(ValueError):
            Area([[(1, 0, 0), (2, 0, 1), (3, 1, 1)]])

    def test_date_line(self):
        points = [(1, -1, 179.0), (2, -1, -179.0), (3, 1, -179.0), (4, 1, 179.0)]
        area = Area([points + points[:1]])
        self.assertTrue(area.contains(0, 179.9))
        self.assertTrue(area.contains(0, -179.9))
        self.assertFalse(area.contains(0, 0))
        self.assertLess(distance(0, 179.999, 0, -179.999), 300)


class Build(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = Path(tempfile.mkdtemp())
        cls.out = run_build(cls.temp)
        cls.index = read(cls.out / 'XT' / 'index.json')
        cls.towns = {t['id']: t for t in cls.index['towns']}
        cls.grad = read(cls.out / 'XT' / 'towns' / '000' / 'N1000.json')
        cls.places = {p['name']: p for p in cls.grad['places']}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.temp, ignore_errors=True)

    def test_towns_inside_the_country_once_each(self):
        self.assertEqual([t['id'] for t in self.index['towns']], ['N1000', 'N1001', 'N1002'])
        self.assertEqual(self.index['countryName'], 'Testland')

    def test_index_entry(self):
        grad = self.towns['N1000']
        self.assertEqual((grad['name'], grad['localName'], grad['region'], grad['population'], grad['wikidata']),
                         ('Grad', 'Град', 'West', 12000, 'Q10'))
        self.assertEqual(grad['otherNames'], ['Qyteti'])
        self.assertEqual(grad['alt'], ['R103'])
        self.assertEqual(self.towns['N1001']['alt'], ['W14'])
        self.assertNotIn('region', self.towns['N1001'])

    def test_town_without_places_has_no_file(self):
        self.assertEqual(self.towns['N1002']['places'], 0)
        self.assertFalse((self.out / 'XT' / 'towns' / '002' / 'N1002.json').exists())

    def test_categories(self):
        self.assertEqual({name: p['category'] for name, p in self.places.items()}, {
            'Plain': 'coffee', 'Rich': 'coffee', 'Known': 'coffee', 'Quick': 'fastfood', 'Bread shop': 'bakeries',
            'Church': 'worship', 'Monastery': 'history', 'Castle museum': 'museums', 'View': 'sights',
            'Sand': 'beaches', 'Park': 'parks'})

    def test_order_and_fields(self):
        self.assertEqual([p['name'] for p in self.grad['places'][:2]], ['Known', 'Rich'])
        self.assertEqual(self.places['Known']['localName'], 'Кафе')
        rich = self.places['Rich']
        self.assertEqual((rich['website'], rich['cuisine'], rich['outdoorSeating'], rich['wheelchair']),
                         ('https://www.example.org', 'coffee shop, cake', True, True))
        self.assertEqual(set(self.places['Plain']), {'id', 'category', 'name', 'latitude', 'longitude', 'distanceMetres'})
        self.assertEqual(self.places['Plain']['distanceMetres'], 111)

    def test_unsafe_and_overlong_values_are_left_out(self):
        quick = self.places['Quick']
        self.assertNotIn('website', quick)
        self.assertNotIn('openingHours', quick)
        self.assertTrue(quick['openingHoursTooLong'])

    def test_area_positions_are_box_centres(self):
        self.assertEqual((self.places['Sand']['latitude'], self.places['Sand']['longitude']), (41.003, 21.004))
        self.assertEqual(self.places['Park']['id'], 'relation/105')

    def test_limits(self):
        selo = read(self.out / 'XT' / 'towns' / '001' / 'N1001.json')
        self.assertEqual(len(selo['places']), 40 + 80)
        self.assertEqual(sum(1 for p in selo['places'] if p.get('notable')), 45)
        self.assertEqual(selo['capped'], ['restaurants'])

    def test_manifest_and_licence(self):
        manifest = read(self.out / 'manifest.json')
        self.assertEqual(manifest['countries']['XT']['towns'], 3)
        self.assertEqual(manifest['countries']['XT']['townsWithPlaces'], 2)
        self.assertEqual(manifest['licence'], 'ODbL-1.0')
        self.assertIn('OpenStreetMap', (self.out / 'ATTRIBUTION.txt').read_text(encoding='utf-8'))
        self.assertIn('opendatacommons.org/licenses/odbl', (self.out / 'LICENSE.txt').read_text(encoding='utf-8'))

    def test_valid_and_deterministic(self):
        self.assertEqual(check_all(self.out), [])
        again = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, again, True)
        self.assertEqual(tree(run_build(again)), tree(self.out))

    def test_validation_catches_damage(self):
        def damaged(change):
            copy = Path(tempfile.mkdtemp())
            self.addCleanup(shutil.rmtree, copy, True)
            shutil.copytree(self.out, copy / 'v1')
            change(copy / 'v1' / 'XT')
            return check_all(copy / 'v1')

        def edit_town(folder):
            path = folder / 'towns' / '000' / 'N1000.json'
            document = read(path)
            document['places'][0].update(website='javascript:alert(1)', category='casino')
            path.write_text(json.dumps(document), encoding='utf-8')

        found = ' | '.join(damaged(edit_town))
        for expected in ('bad web address', 'unknown category', 'checksum'):
            self.assertIn(expected, found)
        self.assertTrue(damaged(lambda f: (f / 'towns' / '000' / 'N1000.json').unlink()))
        self.assertTrue(damaged(lambda f: (f / 'towns' / '000' / 'extra.json').write_text('{}')))

    def test_large_losses_are_refused(self):
        previous = read(self.out / 'manifest.json')
        self.assertEqual(check_all(self.out, previous=previous), [])
        previous['countries']['XT']['places'] *= 3
        previous['countries']['ZZ'] = {'towns': 1, 'places': 1}
        problems = check_all(self.out, previous=previous)
        self.assertEqual(len(problems), 2)

    def test_failed_build_keeps_the_old_files(self):
        before = tree(self.out)
        code = cli.main(['build', 'ZZ', '--input', str(FIXTURE), '--out', str(self.out), '--stats', str(self.temp / 'stats')])
        self.assertEqual(code, 1)
        self.assertEqual(tree(self.out), before)


class Countries(unittest.TestCase):
    index = {
        'macedonia': {'parent': 'europe', 'iso3166-1:alpha2': ['MK']},
        'gcc-states': {'parent': 'asia', 'iso3166-1:alpha2': ['QA', 'AE']},
        'us': {'parent': 'north-america', 'iso3166-1:alpha2': ['US']},
        'us/b': {'parent': 'us'}, 'us/a': {'parent': 'us'}, 'us-west': {'parent': 'us'},
        'us/pr': {'parent': 'us', 'iso3166-1:alpha2': ['PR']},
    }

    def test_extracts(self):
        self.assertEqual(countries.extracts_for('MK', self.index), ['macedonia'])
        self.assertEqual(countries.extracts_for('AE', self.index), ['gcc-states'])
        self.assertEqual(countries.extracts_for('US', self.index), ['us/a', 'us/b'])
        self.assertEqual(countries.extracts_for('PR', self.index), ['us/pr'])
        with self.assertRaises(ValueError):
            countries.extracts_for('QQ', self.index)

    def test_codes_are_checked(self):
        for bad in ('../x', 'MKD', '', 'M1'):
            with self.assertRaises(ValueError):
                countries.check_code(bad)

    def test_batches_keep_shared_files_together(self):
        batches = cli.plan_batches(['MK', 'QA', 'AE'], self.index, 5)
        self.assertEqual(sorted(batches), ['AE QA', 'MK'])


if __name__ == '__main__':
    unittest.main()
