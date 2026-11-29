"""Builds all countries on one computer, one extract at a time, and can be stopped and started again at any point.

For every extract (some hold several countries): download it, check its checksum, build and check each country in a
process of its own, delete the download, note the result in state.json. Everything lives below one folder, which is
never committed:

    world/v1/        the output, with manifest.json
    world/cache/     the download being worked on
    world/stats/     measurements of each country
    world/state.json what is done, failed or left for later; times of recent downloads
    world/world.log  everything that happened
    world/STOP       create this file to stop after the extract in progress
"""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
from datetime import datetime
from pathlib import Path

from . import countries, download
from .build import write_manifest
from .validate import check_country

ROOT = Path(__file__).resolve().parents[2]
SIZES = ROOT / 'state' / 'extract-sizes.json'
# The Balkans first, then the rest of Europe, then the other continents; smallest first within each step.
FIRST = ('MK', 'AL', 'GR', 'XK', 'RS', 'ME', 'BG', 'BA', 'HR', 'SI', 'RO')
CONTINENTS = ('europe', 'russia', 'asia', 'africa', 'north-america', 'central-america', 'south-america',
              'australia-oceania')
MAX_ATTEMPTS = 3
FAILED_DOWNLOADS_IN_A_ROW = 5
TOO_MANY_REQUESTS_WAIT = 3600
PAUSE = 10
BUILD_TIMEOUT = 8 * 3600
HOUR = 3600


class Group:
    """The countries which come out of the same extract(s)."""

    def __init__(self, codes, extracts, megabytes, continent):
        self.codes, self.extracts, self.megabytes, self.continent = codes, extracts, megabytes, continent

    def order(self):
        first = min((FIRST.index(c) for c in self.codes if c in FIRST), default=len(FIRST))
        rank = CONTINENTS.index(self.continent) if self.continent in CONTINENTS else len(CONTINENTS)
        return first, rank, self.megabytes, self.codes


def continent_of(index, extract):
    while index.get(extract, {}).get('parent'):
        extract = index[extract]['parent']
    return extract


def make_groups(codes, index, sizes):
    """Returns (groups in building order, {code: why no extract is known})."""
    together, unknown = {}, {}
    for code in codes:
        try:
            together.setdefault(tuple(countries.extracts_for(code, index)), []).append(code)
        except ValueError as error:
            unknown[code] = str(error)
    groups = [Group(sorted(members), list(extracts), sum(sizes.get(e, 100) for e in extracts),
                    continent_of(index, extracts[0])) for extracts, members in together.items()]
    return sorted(groups, key=Group.order), unknown


def wait_before_download(times, now, burst, per_hour):
    """Seconds to wait so that no more than `burst` files are taken at once and `per_hour` an hour afterwards.

    A bucket holds `burst` downloads and fills again at `per_hour`; `times` are the earlier downloads.
    """
    if per_hour <= 0:
        return 0
    level, last = float(burst), None
    for moment in sorted(times):
        if last is not None:
            level = min(burst, level + (moment - last) * per_hour / HOUR)
        level, last = level - 1, moment
    if last is not None:
        level = min(burst, level + (now - last) * per_hour / HOUR)
    return 0 if level >= 1 else (1 - level) * HOUR / per_hour


class Run:
    def __init__(self, folder, args):
        self.folder, self.args = Path(folder), args
        self.out, self.cache, self.stats = self.folder / 'v1', self.folder / 'cache', self.folder / 'stats'
        self.folder.mkdir(parents=True, exist_ok=True)
        self.state_path = self.folder / 'state.json'
        self.state = (json.loads(self.state_path.read_text(encoding='utf-8')) if self.state_path.is_file()
                      else {'countries': {}, 'downloads': []})

    def log(self, message):
        line = f'{datetime.now():%Y-%m-%d %H:%M:%S}  {message}'
        print(line.encode('ascii', 'backslashreplace').decode('ascii'), flush=True)
        with open(self.folder / 'world.log', 'a', encoding='utf-8') as out:
            out.write(line + '\n')

    def save(self):
        temporary = self.state_path.with_suffix('.tmp')
        temporary.write_text(json.dumps(self.state, indent=1, sort_keys=True) + '\n', encoding='utf-8')
        temporary.replace(self.state_path)

    def note(self, code, status, **more):
        attempts = self.state['countries'].get(code, {}).get('attempts', 0) + (status == 'failed')
        self.state['countries'][code] = {'status': status, 'attempts': attempts,
                                         'at': datetime.now().isoformat(timespec='seconds'), **more}
        self.save()

    def todo(self, group):
        """The countries of a group which still have to be built."""
        result = []
        for code in group.codes:
            known = self.state['countries'].get(code, {})
            if known.get('status') == 'done' and (self.out / code / 'meta.json').is_file():
                continue
            if known.get('status') == 'failed' and known.get('attempts', 0) >= MAX_ATTEMPTS and not self.args.retry_failed:
                continue
            result.append(code)
        return result

    def free_gigabytes(self):
        return shutil.disk_usage(self.folder).free / 1e9

    def stop_asked(self):
        return (self.folder / 'STOP').exists()

    def sleep(self, seconds):
        """Waits, but notices a STOP file."""
        end = time.time() + seconds
        while time.time() < end and not self.stop_asked():
            time.sleep(min(30, max(0, end - time.time())))

    def fetch(self, index, group):
        """Downloads the extracts of a group. Returns their sources, or None when asked to stop."""
        sources = []
        for extract in group.extracts:
            target, note = download._paths(self.cache, extract)
            here = target.exists() and note.exists()
            while True:
                if not here:
                    wait = wait_before_download(self.state['downloads'], time.time(), self.args.burst, self.args.per_hour)
                    if wait:
                        self.log(f'pacing downloads: next one in {wait / 60:.0f} min')
                        self.sleep(wait)
                if self.stop_asked():
                    return None
                try:
                    _, source = download.fetch(self.cache, index, extract)
                    break
                except urllib.error.HTTPError as error:
                    if error.code != 429:
                        raise
                    self.log(f'the server says too many requests; waiting {TOO_MANY_REQUESTS_WAIT // 60} min')
                    self.sleep(TOO_MANY_REQUESTS_WAIT)
            if not here:
                # Only the last two weeks matter for the pacing.
                recent = [t for t in self.state['downloads'] if t > time.time() - 14 * 24 * HOUR]
                self.state['downloads'] = recent + [round(time.time())]
                self.save()
                self.log(f'downloaded {extract}: {source["bytes"] / 1e6:.1f} MB, checksum good')
            sources.append(source)
        return sources

    def build(self, codes):
        """Builds in a new process: its memory is returned afterwards and a crash does not end the run."""
        command = [sys.executable, '-I', str(ROOT / 'run.py'), 'build', *codes, '--out', str(self.out),
                   '--cache', str(self.cache), '--stats', str(self.stats)]
        with open(self.folder / 'world.log', 'ab') as out:
            try:
                return subprocess.run(command, stdout=out, stderr=subprocess.STDOUT, timeout=BUILD_TIMEOUT).returncode
            except subprocess.TimeoutExpired:
                return 'timeout'

    def check(self, code, sources):
        """The problems of a freshly built country; empty means good."""
        try:
            meta = json.loads((self.out / code / 'meta.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return ['was not built (see the log)']
        if meta.get('sources') != sources:
            return ['was not built from this download (see the log)']
        return check_country(self.out, code)

    def clear_downloads(self):
        shutil.rmtree(self.cache / 'extracts', ignore_errors=True)
        for leftover in self.out.glob('.*.new'):
            shutil.rmtree(leftover, ignore_errors=True)

    def one(self, index, group, codes):
        """Returns False when the download failed, True otherwise, None when asked to stop."""
        try:
            sources = self.fetch(index, group)
        except Exception as error:  # noqa: BLE001 (network, disk, damaged file: note it and go on)
            for code in codes:
                self.note(code, 'failed', reason=f'download: {error}')
            self.log(f'FAILED download for {" ".join(codes)}: {type(error).__name__}: {error}')
            self.clear_downloads()
            return False
        if sources is None:
            return None
        started = time.monotonic()
        result = self.build(codes)
        seconds = round(time.monotonic() - started)
        for code in codes:
            problems = self.check(code, sources)
            if problems:
                shutil.rmtree(self.out / code, ignore_errors=True)
                reason = f'{problems[0]}; {len(problems)} problem(s), build result {result}'
                self.note(code, 'failed', reason=reason)
                self.log(f'FAILED {code}: {reason}')
            else:
                meta = json.loads((self.out / code / 'meta.json').read_text(encoding='utf-8'))
                kept = {key: meta[key] for key in ('towns', 'townsWithPlaces', 'places', 'bytes', 'dataDate')}
                self.note(code, 'done', groupSeconds=seconds, **kept)
                self.log(f'done {code}: {meta["towns"]} settlements, {meta["townsWithPlaces"]} town files, '
                         f'{meta["bytes"] / 1e6:.1f} MB ({seconds} s)')
        if any((self.out / c / 'meta.json').is_file() for c in codes):
            write_manifest(self.out)
        self.clear_downloads()
        return True

    def all(self):
        args = self.args
        (self.folder / 'STOP').unlink(missing_ok=True)
        index = download.load_index(self.cache)
        sizes = json.loads(SIZES.read_text(encoding='utf-8')) if SIZES.is_file() else {}
        wanted = [countries.check_code(c) for c in args.countries] or countries.all_codes(index)
        groups, unknown = make_groups(wanted, index, sizes)
        for code, reason in unknown.items():
            print(f'no extract: {code}: {reason}')
            if not args.list:
                self.note(code, 'failed', reason=reason)
                self.log(f'FAILED {code}: {reason}')
        queue, later = [], []
        for group in groups:
            codes = self.todo(group)
            if not codes:
                continue
            if group.megabytes > args.max_mb and not args.large:
                later.extend(codes)
                if not args.list:
                    for code in codes:
                        self.note(code, 'later', reason=f'extract of {group.megabytes:.0f} MB is over the limit')
                continue
            queue.append((group, codes))
        summary = (f'{len(queue)} extract groups, {sum(len(c) for _, c in queue)} countries, '
                   f'{sum(g.megabytes for g, _ in queue) / 1000:.1f} GB to download; left for later: '
                   f'{" ".join(sorted(later)) or "none"}; free disk {self.free_gigabytes():.1f} GB')
        if args.list:
            print(summary)
            for group, codes in queue:
                print(f'{group.continent:18} {group.megabytes:7.0f} MB  {" ".join(codes)}')
            return 0
        self.log(f'start: {summary}')
        failures_in_a_row = 0
        for number, (group, codes) in enumerate(queue, 1):
            if self.stop_asked():
                break
            # Room for the download and for the output, with the reserve on top.
            needed = args.min_free + group.megabytes * 1.3 / 1000
            if self.free_gigabytes() < needed:
                self.log(f'STOPPED: {self.free_gigabytes():.1f} GB free, {needed:.1f} GB needed before {" ".join(codes)}')
                return 2
            self.log(f'[{number}/{len(queue)}] {" ".join(codes)} ({group.megabytes:.0f} MB, {group.continent})')
            result = self.one(index, group, codes)
            if result is None:
                break
            failures_in_a_row = 0 if result else failures_in_a_row + 1
            if failures_in_a_row >= FAILED_DOWNLOADS_IN_A_ROW:
                self.log(f'STOPPED: {failures_in_a_row} downloads failed in a row; check the network, then start again')
                return 2
            if number < len(queue):
                self.sleep(PAUSE)
        counts = {}
        for value in self.state['countries'].values():
            counts[value['status']] = counts.get(value['status'], 0) + 1
        self.log(('stopped on request' if self.stop_asked() else 'finished') + f': {counts}')
        return 1 if counts.get('failed') else 0


def _lock(folder):
    """Only one run at a time (one connection to the download server). The system frees the lock if the run dies."""
    handle = open(Path(folder) / 'lock', 'a+')
    try:
        if os.name == 'nt':
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise RuntimeError('another world build is already running') from None
    return handle


def _stay_awake():
    """Asks Windows not to go to sleep while this process runs."""
    if os.name == 'nt':
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)


def world(args):
    run = Run(args.dir, args)
    if args.list:
        return run.all()
    lock = _lock(run.folder)
    try:
        _stay_awake()
        return run.all()
    except KeyboardInterrupt:
        run.log('interrupted; start the same command again to continue')
        return 130
    finally:
        lock.close()
