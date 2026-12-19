"""Resolve shortened ex-date labels without guessing a missing suffix."""
from datetime import datetime
import re

FIELDS = ('ts_code', 'name', 'start_date', 'end_date')
MARKERS = ('XD', 'XR', 'DR')
SYMBOL = re.compile(r'[0-9]{6}\.(SH|SZ|BJ)')


def _day(value):
    try:
        return bool(isinstance(value, str) and len(value) == 8 and
                    datetime.strptime(value, '%Y%m%d').strftime('%Y%m%d') == value)
    except ValueError:
        return False


def _compact(name):
    return ''.join(name.split()).upper()


def verified_name(code, raw, day, records):
    """Only one effective name may match, including when two rename periods overlap."""
    if (not _day(day) or not isinstance(raw, str) or not raw.startswith(MARKERS)
            or not isinstance(records, (tuple, list))):
        return None
    candidates = set()
    for row in records:
        if not isinstance(row, dict) or row.get('ts_code') != code:
            continue
        start, end, name = row.get('start_date'), row.get('end_date'), row.get('name')
        if not _day(start) or start > day:
            continue
        if end not in ('', None) and (not _day(end) or day > end):
            continue
        if isinstance(name, str) and name.strip():
            candidates.add(name.strip())
    if len(candidates) != 1:
        return None
    name = candidates.pop()
    fragment = _compact(raw[2:])
    if (not fragment or _compact(name).startswith(MARKERS)
            or not _compact(name).startswith(fragment)):
        return None
    return name


def resolve_events(snapshot, lookup):
    """Only mutate a newly built or freshly decoded snapshot, before sharing it."""
    original = {}
    for row in snapshot['items']:
        code, raw, kind = row[:3]
        if (kind != 'stock' or row[5] != 'L' or code in snapshot.get('quoteNames', {})
                or not isinstance(raw, str) or not raw.startswith(MARKERS)
                or not SYMBOL.fullmatch(code)):
            continue
        name = verified_name(code, raw, snapshot['day'], lookup(code))
        if name:
            original[code] = raw
            row[1] = name
    if original:
        snapshot.setdefault('quoteNames', {}).update(original)
    return snapshot
