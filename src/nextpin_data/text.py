"""Cleaning of free text, behaving like the app's TypeScript (mapPlaces.ts). Map data is written by anyone."""
import re

# Exactly what JavaScript's \s matches, written for use inside a character class.
_JS_SPACE = r'\t\n\x0b\x0c\r \xa0  -     　﻿'
_SPACES = re.compile(f'[{_JS_SPACE}]+')
_ENDS = re.compile(f'^[{_JS_SPACE}]+|[{_JS_SPACE}]+$')
_FULL = re.compile(f'https?://[^{_JS_SPACE}"<>]+', re.IGNORECASE | re.ASCII)
_BARE = re.compile(f'www\\.[^{_JS_SPACE}"<>/]+\\.[a-z]{{2,}}(/[^{_JS_SPACE}"<>]*)?', re.IGNORECASE | re.ASCII)

WEBSITE_LIMIT = 500


def flatten(value):
    return _SPACES.sub(' ', value or '').strip(' ')


_GERMAN = str.maketrans({'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'Ä': 'Ae', 'Ö': 'Oe', 'Ü': 'Ue', 'ß': 'ss'})


def german_spelling(value):
    """Köln as Koeln: the way umlauts are written without them. The app's search drops accents (Köln = Koln) only."""
    spelled = value.translate(_GERMAN)
    return spelled if spelled != value else None


def cut(value, maximum):
    """Like JavaScript's slice, counted in UTF-16 units, but never leaving half a character."""
    return value.encode('utf-16-le', 'replace')[:maximum * 2].decode('utf-16-le', 'ignore')


def clean(value, maximum=120):
    flat = flatten(value)
    return cut(flat, maximum) if flat else None


def web_address(value):
    """Only real web addresses become links."""
    trimmed = _ENDS.sub('', value or '')
    if len(trimmed) > WEBSITE_LIMIT:
        return None
    if _FULL.fullmatch(trimmed):
        return trimmed
    return f'https://{trimmed}' if _BARE.fullmatch(trimmed) else None
