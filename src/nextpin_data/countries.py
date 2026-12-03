"""Which extract(s) hold a country, and at which boundary level its regions are."""
import json
import re
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[2] / 'countries.json'
DEFAULT_REGION_LEVEL = 4


def config():
    return json.loads(CONFIG.read_text(encoding='utf-8'))


def check_code(code):
    code = code.upper()
    if not re.fullmatch('[A-Z]{2}', code):
        raise ValueError(f'not a two letter country code: {code!r}')
    return code


def region_level(code):
    return config()['countries'].get(code, {}).get('regionLevel', DEFAULT_REGION_LEVEL)


def limited_areas(code):
    """Wikidata ids of the areas a country is limited to ([] = the whole country is built)."""
    return config()['countries'].get(code, {}).get('areas', [])


def limited_name(code):
    """The name published for a country limited to areas, so that nobody takes it for the whole country."""
    rule = config()['countries'].get(code, {})
    if 'areas' in rule and 'name' not in rule:
        raise ValueError(f'{code} is limited to areas and needs a "name" in countries.json')
    return rule.get('name')


def extracts_for(code, index):
    rule = config()['countries'].get(code, {})
    if 'extracts' in rule:
        return rule['extracts']
    if 'childrenOf' in rule:
        parent = rule['childrenOf']
        # Only the true parts ("us/ohio"), not the larger regions listed beside them, and not territories
        # which have a country code of their own.
        parts = sorted(ident for ident, props in index.items()
                       if props.get('parent') == parent and ident.startswith(parent + '/')
                       and code in props.get('iso3166-1:alpha2', (code,)))
        if not parts:
            raise ValueError(f'no extracts below {rule["childrenOf"]}')
        return parts
    holding = [(len(props['iso3166-1:alpha2']), ident) for ident, props in index.items()
               if code in props.get('iso3166-1:alpha2', ())]
    if not holding:
        raise ValueError(f'no extract known for {code}; add it to countries.json')
    return [min(holding)[1]]


def all_codes(index):
    codes = {c for props in index.values() for c in props.get('iso3166-1:alpha2', ())}
    return sorted((codes | set(config()['countries'])) - set(config()['skip']))
