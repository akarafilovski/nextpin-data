"""Commands: build, manifest, validate, carry, list, plan, world."""
import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

from . import countries, download
from .build import build_country, write_manifest
from .carry import carry as carry_over
from .extract import Collected, collect
from .validate import check_all
from .world import world

ROOT = Path(__file__).resolve().parents[2]
SIZES = ROOT / 'state' / 'extract-sizes.json'


def peak_memory_bytes():
    if sys.platform == 'win32':
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [('cb', wintypes.DWORD), ('faults', wintypes.DWORD)] + [
                (name, ctypes.c_size_t) for name in
                ('peak', 'working', 'qpp', 'qp', 'qpnp', 'qnp', 'pagefile', 'peakpagefile')]

        kernel, psapi = ctypes.WinDLL('kernel32'), ctypes.WinDLL('psapi')
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        counters = Counters(cb=ctypes.sizeof(Counters))
        psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb)
        return counters.peak
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == 'darwin' else 1024)


def build(args):
    codes = [countries.check_code(c) for c in args.countries]
    if args.input and len(codes) != 1:
        raise ValueError('--input builds exactly one country')
    index = None if args.input else download.load_index(args.cache)
    plan = {code: [] if args.input else countries.extracts_for(code, index) for code in codes}
    uses = Counter(extract for extracts in plan.values() for extract in extracts)
    failed = []
    for code in codes:
        # One broken country must not stop the others; files it already has are left alone.
        try:
            build_one(args, code, index, plan, uses)
        except Exception as error:  # noqa: BLE001 (anything, also from osmium or lack of memory)
            failed.append(code)
            print(f'error: {code}: {type(error).__name__}: {ascii(str(error))}', file=sys.stderr, flush=True)
    write_manifest(args.out)
    if failed:
        print(f'failed: {" ".join(failed)}', file=sys.stderr)
    return 1 if failed else 0


def build_one(args, code, index, plan, uses):
    started = time.monotonic()
    data, sources, timing = Collected(countries.limited_areas(code)), [], {'downloadSeconds': 0.0, 'readSeconds': 0.0}
    level = countries.region_level(code)
    for part in args.input or plan[code]:
        if args.input:
            path, source = Path(part), {'extract': Path(part).name}
        else:
            before = time.monotonic()
            path, source = download.fetch(args.cache, index, part, args.refresh)
            timing['downloadSeconds'] += time.monotonic() - before
        before = time.monotonic()
        collect(path, code, level, data)
        timing['readSeconds'] += time.monotonic() - before
        sources.append(source)
        if not args.input:
            uses[part] -= 1
            # The file is dropped once no other requested country needs it (small disks in CI).
            if args.delete_after and uses[part] == 0:
                download.remove(args.cache, part)
    before = time.monotonic()
    stats = build_country(data, code, level, args.out, sources)
    timing['writeSeconds'] = time.monotonic() - before
    timing['totalSeconds'] = time.monotonic() - started
    stats.update({key: round(value, 1) for key, value in timing.items()})
    stats['sourceBytes'] = sum(s.get('bytes', 0) for s in sources)
    stats['peakMemoryBytes'] = peak_memory_bytes()
    Path(args.stats).mkdir(parents=True, exist_ok=True)
    (Path(args.stats) / f'{code}.json').write_text(json.dumps(stats, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps(stats, ensure_ascii=True), flush=True)


def manifest(args):
    print(f'manifest.json lists {len(write_manifest(args.out)["countries"])} countries')
    return 0


def validate(args):
    previous = None
    if args.previous and Path(args.previous).is_file():
        previous = json.loads(Path(args.previous).read_text(encoding='utf-8'))
    problems = check_all(args.out, [countries.check_code(c) for c in args.countries], previous, args.max_drop)
    for problem in problems[:100]:
        print(ascii(problem))
    print(f'{len(problems)} problem(s)')
    return 1 if problems else 0


def carry(args):
    previous = None
    if args.previous and Path(args.previous).is_file():
        previous = json.loads(Path(args.previous).read_text(encoding='utf-8'))
    codes = [countries.check_code(c) for c in args.countries] or countries.config()['published']
    kept = carry_over(args.out, codes, args.base, previous, args.max_drop)
    for code, reason in kept.items():
        # "::warning::" makes GitHub show the line on the page of the run.
        print(f'::warning::{code} keeps its old files: {ascii(reason)}')
    if args.kept:
        Path(args.kept).write_text(' '.join(kept), encoding='utf-8')
    print(f'{len(codes) - len(kept)} new, {len(kept)} kept from the published site')
    return 0


def list_countries(args):
    index = download.load_index(args.cache)
    for code in countries.all_codes(index):
        parts = countries.extracts_for(code, index)
        print(code, ' '.join(parts))
    return 0


def plan_batches(codes, index, batches):
    """Splits countries into groups of similar download size, largest first. Countries sharing a file stay together."""
    sizes = json.loads(SIZES.read_text(encoding='utf-8')) if SIZES.is_file() else {}
    groups = {}
    for code in codes:
        groups.setdefault(tuple(countries.extracts_for(code, index)), []).append(code)
    weighted = sorted(((sum(sizes.get(p, 100) for p in parts), members) for parts, members in groups.items()), reverse=True)
    result = [[0, []] for _ in range(max(1, min(batches, len(weighted))))]
    for weight, members in weighted:
        smallest = min(result, key=lambda group: group[0])
        smallest[0] += weight
        smallest[1].extend(members)
    return [' '.join(sorted(members)) for _, members in result]


def plan(args):
    index = download.load_index(args.cache)
    if args.all:
        codes = countries.all_codes(index)
    else:
        codes = [countries.check_code(c) for c in args.countries] or countries.config()['published']
    print(json.dumps(plan_batches(codes, index, args.batches)))
    return 0


def main(argv):
    parser = argparse.ArgumentParser(prog='run.py', description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)

    def command(name, function, help_text):
        sub = commands.add_parser(name, help=help_text)
        sub.set_defaults(function=function)
        sub.add_argument('--out', default=str(ROOT / 'public' / 'v1'), help='output folder')
        sub.add_argument('--cache', default=str(ROOT / 'cache'), help='download folder')
        return sub

    sub = command('build', build, 'download and build countries, for example: build MK AL')
    sub.add_argument('countries', nargs='+', metavar='CC')
    sub.add_argument('--input', action='append', help='use a local .osm/.osm.pbf file instead of downloading')
    sub.add_argument('--refresh', action='store_true', help='fetch a newer extract when there is one')
    sub.add_argument('--delete-after', action='store_true', help='delete each download after reading it')
    sub.add_argument('--stats', default=str(ROOT / 'stats'))
    command('manifest', manifest, 'write manifest.json again from the built countries')
    sub = command('validate', validate, 'check the built files')
    sub.add_argument('countries', nargs='*', metavar='CC')
    sub.add_argument('--previous', help='manifest.json of the last publication, to catch large losses')
    sub.add_argument('--max-drop', type=float, default=0.3)
    sub = command('carry', carry, 'take over the published files of countries whose new build is unusable')
    sub.add_argument('countries', nargs='*', metavar='CC', help='default: the published list')
    sub.add_argument('--base', required=True, help='address of the published v1 folder (https)')
    sub.add_argument('--previous', help='manifest.json of the last publication')
    sub.add_argument('--max-drop', type=float, default=0.3)
    sub.add_argument('--kept', help='write the codes which kept their old files to this file')
    command('list', list_countries, 'country codes and the extracts that hold them')
    sub = command('plan', plan, 'split countries into batches for CI (prints JSON)')
    sub.add_argument('countries', nargs='*', metavar='CC')
    sub.add_argument('--all', action='store_true')
    sub.add_argument('--batches', type=int, default=3)

    sub = commands.add_parser('world', help='build all countries one by one on this computer; can be resumed')
    sub.set_defaults(function=world)
    sub.add_argument('countries', nargs='*', metavar='CC', help='default: all')
    sub.add_argument('--dir', default=str(ROOT / 'world'), help='folder for output, downloads, state and log')
    sub.add_argument('--min-free', type=float, default=15, help='stop when less than this many GB would stay free')
    sub.add_argument('--max-mb', type=float, default=2500, help='leave larger extracts for later (memory)')
    sub.add_argument('--large', action='store_true', help='also build the extracts left for later')
    sub.add_argument('--burst', type=int, default=40, help='downloads allowed before the pace applies')
    sub.add_argument('--per-hour', type=float, default=1, help='downloads an hour after the burst; 0 = no pacing')
    sub.add_argument('--retry-failed', action='store_true', help='try again what already failed three times')
    sub.add_argument('--list', action='store_true', help='show what would be built, in order, and do nothing')

    args = parser.parse_args(argv)
    try:
        return args.function(args)
    except (ValueError, OSError, RuntimeError) as error:
        print(f'error: {ascii(str(error))}', file=sys.stderr)
        return 1
