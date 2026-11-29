"""A country whose new build is missing or not good enough keeps the files which are published now."""
import json
import shutil
import tempfile
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .build import town_path
from .download import AGENT
from .validate import TOWN_ID, check_against_previous, check_country


def http_get(url):
    if not url.startswith('https://'):
        raise ValueError(f'refusing to download from {url}')
    for attempt in range(3):
        try:
            request = urllib.request.Request(url, headers={'User-Agent': AGENT})
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.read()
        except OSError:
            if attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))


def why_not_usable(out, code, previous, max_drop):
    """None when the new build of a country can be published, otherwise the first reason why not."""
    meta = Path(out) / code / 'meta.json'
    if not meta.is_file():
        return 'was not built'
    problems = check_country(out, code)
    old = (previous or {}).get('countries', {}).get(code)
    if not problems and old:
        new = json.loads(meta.read_bytes())
        problems = check_against_previous({'countries': {code: new}}, {'countries': {code: old}}, max_drop)
    return problems[0] if problems else None


def fetch_country(out, code, base, get=http_get):
    """Copies the published folder of one country to out/<code>, and only when it passes every check."""
    base = f'{base.rstrip("/")}/{code}/'
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=f'.{code}.old', dir=out))
    try:
        folder = work / code
        folder.mkdir()

        def save(relative):
            body = get(base + relative)
            target = folder / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
            return body

        save('meta.json')
        towns = json.loads(save('index.json'))['towns']
        wanted = [t['id'] for t in towns if t['places']]
        # The ids become file names, so they are checked first.
        if not all(isinstance(i, str) and TOWN_ID.fullmatch(i) for i in wanted):
            raise ValueError('the published index holds a bad town id')
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda ident: len(save(town_path(ident))), wanted))
        problems = check_country(work, code)
        if problems:
            raise ValueError(f'the published files do not pass the checks: {problems[0]}')
        shutil.rmtree(out / code, ignore_errors=True)
        folder.rename(out / code)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def carry(out, codes, base, previous=None, max_drop=0.3, get=http_get):
    """{code: reason} for the countries which keep their old files. Raises when there are none to keep."""
    kept = {}
    for code in codes:
        reason = why_not_usable(out, code, previous, max_drop)
        if reason:
            try:
                fetch_country(out, code, base, get)
            except (OSError, ValueError, KeyError, TypeError) as error:
                raise ValueError(f'{code}: {reason}; its old files cannot be taken over: {error}') from error
            kept[code] = reason
    return kept
