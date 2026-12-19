"""Revisit late Tushare index observations including post-close corrections."""
from collections import defaultdict

if __package__:
    from . import sync
else:
    import sync


def observations(codes, days):
    result = defaultdict(dict)
    endpoints = [('index_daily', sync.FIELDS)]
    for name, suffix in [('ci_daily', '.CI'), ('sw_daily', '.SI')]:
        if any(c.endswith(suffix) for c in codes):
            endpoints.append((name, sync.FIELDS.replace('pre_close,pct_chg', 'pct_change')))
    for day in days:
        for name, fields in endpoints:
            rows = sync.listing(name, {'trade_date': day}, fields, 4000)
            if not rows:
                raise ValueError('指数行情尚未返回')
            for row in rows:
                c = row['ts_code']
                if c not in codes:
                    continue
                if row['trade_date'] != day:
                    raise ValueError('指数行情日期不匹配')
                if 'pct_change' in row:
                    row['pct_chg'] = row['pct_change']
                bar = sync.bar(row, name)
                if bar and result[c].setdefault(day, bar) != bar:
                    raise ValueError('同一指数的当日报价冲突')
    return result


def fill(store, old, calendar):
    prev = sync.read(store / 'snapshot' / (old + '.gz'))
    day = calendar[-1]
    path = store / 'snapshot' / (day + '.gz')
    snap = sync.read(path)
    codes = {r[0] for r in snap['items'] if r[2] == 'index'}
    if not codes:
        return 0
    # Revisit a full first month on migration, then the previous four sessions.
    # On a delayed run include every new session except today's as well.
    supplement = store / ('index-repair-' + old + '.gz')
    history = defaultdict(dict)
    if supplement.is_file():
        extra = sync.read(supplement)
        if extra['day'] != old:
            raise ValueError('归档指数补录日期不匹配')
        for code, rows in extra['changes'].items():
            if code in codes:
                history[code].update((r[0], r) for r in rows)
        for code, pairs in extra.get('revisions', {}).items():
            if code in codes:
                history[code].update((r[0], r) for before, r in pairs)
    lookback = 4 if history or prev.get('indexRechecked') == old else 27
    dates = [d for d in calendar if d <= old][-lookback:] + [d for d in calendar if old < d < day]
    checked = False
    try:
        for code, rows in observations(codes, dates).items():
            history[code].update(rows)
        checked = True
    except (sync.Denied, RuntimeError, ValueError, KeyError, TypeError) as exc:
        print('指数补查延至下一次更新', type(exc).__name__, flush=True)
    count = revised = 0
    for c, rows in history.items():
        file = store / 'series' / (c + '.gz')
        obj = sync.read(file)
        if obj['symbol'] != c or obj['until'] != day:
            raise ValueError('待补指数代码或截止日不匹配')
        if not rows or max(rows) >= day:
            raise ValueError('指数回查只能补全已结束的历史交易日')
        start = min(rows)
        present = {b[0]: b for b in obj['bars'] if b[0] >= start}
        additions = [bar for d, bar in rows.items() if d not in present]
        # A new file must never erase a previously observed field.
        replacements = {d: bar for d, bar in rows.items()
                        if d in present and bar != present[d]
                        and all(x is None or y is not None for x, y in zip(present[d], bar))}
        if additions or replacements:
            bars = [replacements.get(b[0], b) for b in obj['bars']]
            obj['bars'] = sorted(bars + additions, key=lambda b: b[0])
            obj['status'] = 'ready'
            sync.save(file, obj)
            count += len(additions)
            revised += len(replacements)
    if checked:
        snap['indexRechecked'] = day
        sync.save(path, snap)
    print('指数回查交易日', len(dates), '新增日线', count, '修订', revised, flush=True)
    return count
