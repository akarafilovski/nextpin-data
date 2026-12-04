"""Run:  python -I tests/test_pipeline.py"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'src'))

from nextpin_data import cli, countries, download, world  # noqa: E402
from nextpin_data.carry import carry, http_get  # noqa: E402
from nextpin_data.geo import Area, distance  # noqa: E402
from nextpin_data.text import clean, german_spelling, web_address  # noqa: E402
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

    def test_umlauts_spelled_out(self):
        self.assertEqual(german_spelling('Köln'), 'Koeln')
        self.assertEqual(german_spelling('Düsseldorf Große'), 'Duesseldorf Grosse')
        self.assertIsNone(german_spelling('Cologne'))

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
        self.assertEqual((grad['name'], grad['localName'], grad['region']), ('Grad', 'Град', 'West'))
        # Only used for the order, or read from the town file: not repeated in the index.
        self.assertNotIn('population', grad)
        self.assertNotIn('wikidata', grad)
        self.assertEqual(self.grad['town']['wikidata'], 'Q10')
        self.assertNotIn('country', self.grad['town'])
        self.assertNotIn('attribution', self.grad)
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

    def selo(self, category):
        document = read(self.out / 'XT' / 'towns' / '001' / 'N1001.json')
        self.assertEqual(document['capped'], ['restaurants', 'worship'])
        return [p for p in document['places'] if p['category'] == category]

    def test_food_and_drink_keep_the_nearest(self):
        # 90 plain restaurants up to 500 m away and 45 well known ones about 1.1 km away.
        places = self.selo('restaurants')
        self.assertEqual({p['name'] for p in places},
                         {f'R{i:02d}' for i in range(90)} | {f'K{i:02d}' for i in range(30)})
        # The order inside the file stays the app's: notable first.
        self.assertTrue(all(p.get('notable') for p in places[:30]))
        self.assertFalse(any(p.get('notable') for p in places[30:]))

    def test_other_categories_keep_the_well_known(self):
        # 40 well known ones have their own allowance; the other 80 are the 5 left over and 75 plain ones.
        places = self.selo('worship')
        self.assertEqual(len(places), 40 + 80)
        self.assertEqual(sum(1 for p in places if p.get('notable')), 45)
        self.assertEqual({p['name'] for p in places if not p.get('notable')}, {f'W{i:02d}' for i in range(75)})

    def test_one_failing_country_does_not_stop_the_others(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        for module, name in ((cli.countries, 'extracts_for'), (cli.download, 'load_index'), (cli.download, 'fetch')):
            self.addCleanup(setattr, module, name, getattr(module, name))
        cli.countries.extracts_for = lambda code, index: [code]
        cli.download.load_index = lambda cache: {}
        cli.download.fetch = lambda cache, index, part, refresh: (FIXTURE, {'extract': part})
        code = cli.main(['build', 'ZZ', 'XT', '--out', str(folder / 'v1'), '--stats', str(folder / 'stats')])
        self.assertEqual(code, 1)
        self.assertEqual(list(read(folder / 'v1' / 'manifest.json')['countries']), ['XT'])
        self.assertEqual(check_all(folder / 'v1'), [])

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


class LimitedToAreas(unittest.TestCase):
    """A country built from an extract but limited to chosen areas (by Wikidata id), published under its own name."""

    def build(self, areas):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        self.addCleanup(setattr, countries, 'config', countries.config)
        countries.config = lambda: {'countries': {'XT': {'areas': areas, 'name': 'Testland (Grad only)'}}, 'skip': []}
        code = cli.main(['build', 'XT', '--input', str(FIXTURE), '--out', str(folder / 'v1'), '--stats', str(folder / 'stats')])
        return code, folder / 'v1'

    def test_only_the_area_is_built_and_says_so(self):
        code, out = self.build(['Q10'])
        self.assertEqual(code, 0)
        index = read(out / 'XT' / 'index.json')
        self.assertEqual(index['countryName'], 'Testland (Grad only)')
        self.assertEqual([t['id'] for t in index['towns']], ['N1000'])
        entry = read(out / 'manifest.json')['countries']['XT']
        self.assertEqual((entry['coverage'], entry['areas'], entry['towns']), ('partial', ['Град'], 1))
        self.assertEqual(check_all(out), [])

    def test_a_whole_country_says_nothing_about_coverage(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        self.assertNotIn('coverage', read(run_build(folder) / 'manifest.json')['countries']['XT'])

    def test_missing_area_fails_and_builds_nothing(self):
        code, out = self.build(['Q10', 'Q404'])
        self.assertEqual(code, 1)
        self.assertFalse((out / 'XT').exists())

    def test_name_is_required(self):
        self.addCleanup(setattr, countries, 'config', countries.config)
        countries.config = lambda: {'countries': {'XT': {'areas': ['Q10']}}}
        with self.assertRaises(ValueError):
            countries.limited_name('XT')


class Carry(unittest.TestCase):
    base = 'https://data.example/v1/'

    @classmethod
    def setUpClass(cls):
        cls.temp = Path(tempfile.mkdtemp())
        cls.live = run_build(cls.temp)
        cls.manifest = read(cls.live / 'manifest.json')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.temp, ignore_errors=True)

    def setUp(self):
        self.new = Path(tempfile.mkdtemp()) / 'v1'
        self.addCleanup(shutil.rmtree, self.new.parent, True)

    def get(self, url):
        self.assertTrue(url.startswith(self.base), url)
        return (self.live / url[len(self.base):]).read_bytes()

    def run_carry(self, previous=None, get=None):
        return carry(self.new, ['XT'], self.base, previous, get=get or self.get)

    def test_good_build_is_left_alone(self):
        shutil.copytree(self.live, self.new)
        self.assertEqual(self.run_carry(self.manifest, lambda url: self.fail(url)), {})

    def test_missing_country_is_taken_over(self):
        self.assertEqual(self.run_carry(self.manifest), {'XT': 'was not built'})
        self.assertEqual(tree(self.new / 'XT'), tree(self.live / 'XT'))
        self.assertEqual([p.name for p in self.new.iterdir()], ['XT'])

    def test_damaged_build_is_replaced(self):
        shutil.copytree(self.live, self.new)
        (self.new / 'XT' / 'towns' / '000' / 'N1000.json').unlink()
        self.assertEqual(list(self.run_carry()), ['XT'])
        self.assertEqual(tree(self.new / 'XT'), tree(self.live / 'XT'))

    def test_large_loss_is_replaced(self):
        shutil.copytree(self.live, self.new)
        previous = json.loads(json.dumps(self.manifest))
        previous['countries']['XT']['places'] *= 3
        self.assertIn('fell', self.run_carry(previous)['XT'])

    def test_nothing_to_take_over_stops_the_publication(self):
        def get(url):
            raise OSError('404')

        with self.assertRaises(ValueError):
            self.run_carry(get=get)
        self.assertEqual(list(self.new.iterdir()), [])

    def test_damaged_published_files_are_refused(self):
        def get(url):
            body = self.get(url)
            return body + b' ' if url.endswith('N1000.json') else body

        with self.assertRaises(ValueError):
            self.run_carry(get=get)
        self.assertEqual(list(self.new.iterdir()), [])

    def test_only_https(self):
        with self.assertRaises(ValueError):
            http_get('file:///etc/hostname')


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


class World(unittest.TestCase):
    def test_order(self):
        index = {'europe': {}, 'asia': {},
                 'big': {'parent': 'asia', 'iso3166-1:alpha2': ['JP']},
                 'serbia': {'parent': 'europe', 'iso3166-1:alpha2': ['RS']},
                 'malta': {'parent': 'europe', 'iso3166-1:alpha2': ['MT']},
                 'macedonia': {'parent': 'europe', 'iso3166-1:alpha2': ['MK']}}
        groups, unknown = world.make_groups(['JP', 'MT', 'RS', 'MK', 'QQ'], index, {'big': 1, 'malta': 9})
        self.assertEqual([g.codes[0] for g in groups], ['MK', 'RS', 'MT', 'JP'])
        self.assertEqual(list(unknown), ['QQ'])

    def test_pacing(self):
        self.assertEqual(world.wait_before_download([], 0, 2, 1), 0)
        self.assertEqual(world.wait_before_download([0], 0, 2, 1), 0)
        self.assertEqual(world.wait_before_download([0, 0], 0, 2, 1), 3600)
        self.assertEqual(world.wait_before_download([0, 0], 1800, 2, 1), 1800)
        self.assertEqual(world.wait_before_download([0, 0], 3600, 2, 1), 0)
        self.assertEqual(world.wait_before_download([0, 0], 0, 2, 0), 0)

    def test_run_continues_after_failures_and_resumes(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        fetched, built = [], []
        index = {name: {'iso3166-1:alpha2': [code]} for name, code in (('broken', 'ZZ'), ('tiny', 'XT'), ('huge', 'XH'))}
        for module, name in ((world.download, 'load_index'), (world.download, 'fetch'), (world.countries, 'extracts_for'),
                             (world, 'PAUSE'), (world, 'SIZES')):
            self.addCleanup(setattr, module, name, getattr(module, name))

        def fetch(cache, index, extract):
            fetched.append(extract)
            if extract == 'broken':
                raise ValueError('damaged')
            return FIXTURE, {'extract': extract, 'bytes': 1}

        def build(run, codes):
            built.extend(codes)
            return cli.main(['build', *codes, '--input', str(FIXTURE), '--out', str(run.out), '--stats', str(run.stats)])

        self.addCleanup(setattr, world.Run, 'build', world.Run.build)
        self.addCleanup(setattr, world.Run, 'check', world.Run.check)
        check = world.Run.check
        # A build from a local file notes only the file's name as its source.
        world.Run.check = lambda run, code, sources: check(run, code, [{'extract': FIXTURE.name}])
        world.Run.build = build
        world.download.load_index = lambda cache: index
        world.download.fetch = fetch
        world.countries.extracts_for = lambda code, index: [n for n, p in index.items() if code in p['iso3166-1:alpha2']]
        world.PAUSE = 0
        world.SIZES = folder / 'sizes.json'
        world.SIZES.write_text('{"huge": 9000, "broken": 1, "tiny": 2}', encoding='utf-8')
        command = ['world', 'ZZ', 'XT', 'XH', '--dir', str(folder / 'world'), '--min-free', '0']
        self.assertEqual(cli.main(command), 1)
        state = read(folder / 'world' / 'state.json')['countries']
        self.assertEqual({c: v['status'] for c, v in state.items()}, {'ZZ': 'failed', 'XT': 'done', 'XH': 'later'})
        self.assertEqual(list(read(folder / 'world' / 'v1' / 'manifest.json')['countries']), ['XT'])
        fetched.clear()
        cli.main(command)
        self.assertEqual((fetched, built), (['broken'], ['XT']))
        # Not enough free space: nothing is fetched.
        fetched.clear()
        self.assertEqual(cli.main(command[:-1] + ['100000000']), 2)
        self.assertEqual(fetched, [])


class Redirects(unittest.TestCase):
    def test_http_redirect_on_the_trusted_host_is_asked_for_over_https(self):
        got = download.secure_redirect('http://download.geofabrik.de/europe/x/x-261203.osm.pbf')
        self.assertEqual(got, 'https://download.geofabrik.de/europe/x/x-261203.osm.pbf')

    def test_other_addresses_are_left_alone_and_later_refused(self):
        for url in ('https://download.geofabrik.de/a', 'http://example.com/a', 'https://example.com/a'):
            self.assertEqual(download.secure_redirect(url), url)
        with self.assertRaises(ValueError):
            download._open('https://example.com/a')


if __name__ == '__main__':
    unittest.main()
