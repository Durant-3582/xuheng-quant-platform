"""Verified additions to one immutable release, until the next nightly build."""
import gzip
from hashlib import sha256
import json
import math
import re


def attach(store, pointer):
    if not pointer.is_file() or hasattr(store, 'index_additions'):
        return
    ref = json.loads(pointer.read_bytes())
    if ref['base'] != store.release_id or ref['day'] != store.day:
        return
    key = ref['sha256']
    if not re.fullmatch('[a-f0-9]{64}', key):
        raise ValueError('无效的指数补录标识')
    raw = store._cached(key)
    if raw is None:
        raw = store._download(key)
        store._save(key, raw)
    if sha256(raw).hexdigest() != key:
        raise ValueError('指数补录校验失败')
    extra = json.loads(gzip.decompress(raw))
    if extra['base'] != store.release_id or extra['day'] != store.day:
        raise ValueError('指数补录版本不匹配')
    changes = extra['changes']
    records = {r[0]: r for r in store.coverage}
    latest = {}
    updated = {}
    count = 0
    for code, rows in changes.items():
        cov = records[code]
        item = store.catalog[code]
        if cov[1] != 'index' or item[2] != 'index' or not rows:
            raise ValueError('补录仅限指数')
        dates = [r[0] for r in rows]
        if (sorted(set(dates)) != dates or dates[-1] > store.day
                or any(not re.fullmatch('20[0-9]{6}', d) for d in dates)
                or any(len(r) != 9 or not math.isfinite(r[4]) or r[4] <= 0 for r in rows)):
            raise ValueError('指数补录日期或价格无效')
        if dates[-1] == store.day:
            if item[9] is not None or cov[5] == store.day:
                raise ValueError('已有收盘价不可覆盖')
            last = rows[-1]
            latest[code] = [last[4], last[6], last[8]]
        updated[code] = ['ready', cov[3] + len(rows), min(cov[4] or dates[0], dates[0]),
                         max(cov[5] or dates[-1], dates[-1])]
        count += len(rows)
    revisions = {}
    for code, pairs in extra.get('revisions', {}).items():
        item = store.catalog[code]
        if item[2] != 'index' or records[code][1] != 'index':
            raise ValueError('修订仅限指数')
        seen = {r[0] for r in changes.get(code, [])}
        by_day = {}
        for old, new in pairs:
            day = old[0]
            if (len(old) != 9 or len(new) != 9 or day in seen or day in by_day
                    or new[0] != day or not re.fullmatch('20[0-9]{6}', day) or day > store.day
                    or not math.isfinite(new[4]) or new[4] <= 0
                    or any(a is not None and b is None for a, b in zip(old, new))):
                raise ValueError('无效的指数修订')
            by_day[day] = (old, new)
            if day == store.day:
                if item[9] != old[4]:
                    raise ValueError('修订前指数快照与原始日线不匹配')
                latest[code] = [new[4], new[6], new[8]]
        revisions[code] = by_day
    if count != ref['added'] or sum(r[3] for r in records.values()) != store.manifest['bars']:
        raise ValueError('指数补录条数与目录不符')
    # Do not change any visible value until the entire supplement validates.
    for code, values in updated.items():
        records[code][2:] = values
    for code, values in latest.items():
        store.catalog[code][9:12] = values
    store.index_additions = changes
    store.index_revisions = revisions
    store.original_bars = store.manifest['bars']
    store.manifest = dict(store.manifest, bars=store.original_bars + count,
                          ready=sum(r[2] == 'ready' for r in records.values()))
