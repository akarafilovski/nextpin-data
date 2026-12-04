"""Gets extracts from download.geofabrik.de: one request at a time, each file once, checked against its .md5."""
import hashlib
import json
import shutil
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

HOST = 'download.geofabrik.de'
INDEX_URL = f'https://{HOST}/index-v1-nogeom.json'
AGENT = 'NextPin-data-pipeline/0.1'
INDEX_MAX_AGE = 7 * 24 * 3600
SPARE_BYTES = 1_000_000_000
# The server is sometimes unreachable from build machines for a short while: wait and ask again.
RETRY_WAITS = (20, 60, 180)


def _trusted(url):
    return urlsplit(url).scheme == 'https' and urlsplit(url).hostname == HOST


def secure_redirect(url):
    """The server sometimes names its own dated file with http:// in a redirect: ask for the same address over https."""
    parts = urlsplit(url)
    return urlunsplit(('https',) + tuple(parts[1:])) if parts.scheme == 'http' and parts.hostname == HOST else url


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, secure_redirect(newurl))


_OPENER = urllib.request.build_opener(_Redirects)


def _open(url, method='GET'):
    if not _trusted(url):
        raise ValueError(f'refusing to download from {url}')
    request = urllib.request.Request(url, headers={'User-Agent': AGENT}, method=method)
    response = _retry(lambda: _OPENER.open(request, timeout=120), url)
    if not _trusted(response.geturl()):
        response.close()
        raise ValueError(f'redirected away from {HOST}')
    return response


def _retry(ask, url, waits=RETRY_WAITS, sleep=time.sleep):
    """Asks again after a network failure, 429 or a server error. Other answers (404) fail at once."""
    for wait in (*waits, None):
        try:
            return ask()
        except urllib.error.HTTPError as error:
            if wait is None or (error.code != 429 and error.code < 500):
                raise
            reason = f'HTTP {error.code}'
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            if wait is None:
                raise
            reason = str(getattr(error, 'reason', error))
        print(f'{url}: {reason}; trying again in {wait} s', flush=True)
        sleep(wait)


def load_index(cache):
    """{extract id: properties} from Geofabrik's list of extracts."""
    path = Path(cache) / 'geofabrik-index.json'
    if not path.exists() or time.time() - path.stat().st_mtime > INDEX_MAX_AGE:
        path.parent.mkdir(parents=True, exist_ok=True)
        with _open(INDEX_URL) as response:
            body = response.read()
        json.loads(body)
        path.write_bytes(body)
    features = json.loads(path.read_text(encoding='utf-8'))['features']
    return {f['properties']['id']: f['properties'] for f in features}


def extract_url(index, extract):
    return index[extract]['urls']['pbf']


def _paths(cache, extract):
    safe = extract.replace('/', '_')
    if not safe.replace('-', '').replace('_', '').isalnum():
        raise ValueError(f'unexpected extract id {extract!r}')
    folder = Path(cache) / 'extracts' / safe
    return folder / 'extract.osm.pbf', folder / 'source.json'


def fetch(cache, index, extract, refresh=False):
    """Returns (path, source). A file that is already here is used again; `refresh` asks whether there is a newer one."""
    target, note = _paths(cache, extract)
    known = json.loads(note.read_text(encoding='utf-8')) if target.exists() and note.exists() else None
    if known and not refresh:
        return target, known
    url = extract_url(index, extract)
    # Resolve "latest" first, so the checksum and the file belong to the same dated copy.
    with _open(url, 'HEAD') as response:
        final, length = response.geturl(), int(response.headers.get('Content-Length') or 0)
    with _open(final + '.md5') as response:
        md5 = response.read(200).decode('ascii').split()[0].lower()
    if known and known['md5'] == md5:
        return target, known
    target.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(target.parent).free < length + SPARE_BYTES:
        raise OSError(f'not enough free disk space for {extract} ({length} bytes)')
    part = target.with_suffix('.part')
    digest, size, started = hashlib.md5(), 0, time.monotonic()
    with _open(final) as response, open(part, 'wb') as out:
        while chunk := response.read(1 << 20):
            out.write(chunk)
            digest.update(chunk)
            size += len(chunk)
    if digest.hexdigest() != md5 or (length and size != length):
        part.unlink()
        raise ValueError(f'download of {extract} is damaged (checksum or size differs)')
    part.replace(target)
    source = {'extract': extract, 'url': final, 'md5': md5, 'bytes': size}
    note.write_text(json.dumps(source) + '\n', encoding='utf-8')
    print(f'downloaded {extract}: {size / 1e6:.1f} MB in {time.monotonic() - started:.0f} s', flush=True)
    return target, source


def remove(cache, extract):
    target, note = _paths(cache, extract)
    target.unlink(missing_ok=True)
    note.unlink(missing_ok=True)
