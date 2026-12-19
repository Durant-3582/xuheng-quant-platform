"""Replay post-close gaps against immutable and ongoing archives."""
import gzip
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ingest import index_reconcile as job
from ingest import sync
from xuheng.archive import Archive, ArchiveError
from xuheng.late_indices import attach


def bar(day, price):
    return [day, None, None, None, price, None, 1.0, 2.0, 3.0]


class LateIndexTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.p = Path(folder.name)
        self.days = ['20261215', '20261216', '20261217', '20261218']
        self.i, self.stock = '123456.CSI', '123456.SH'
        self.store = object.__new__(Archive)
        s = self.store
        s.day, s.release_id = self.days[-1], 'a' * 64
        s.manifest = {'bars': 2, 'ready': 1}
        s.coverage = [[self.i, 'index', 'ready', 2, self.days[0], self.days[2]]]
        s.snapshot = {'day': s.day, 'items': [[self.i, 'abc', 'index'] + [None]*12,
                                              [self.stock, 'def', 'stock'] + [None]*12]}
        self.base = dict(symbol=self.i, status='ready', until=s.day,
                         bars=[bar(self.days[0], 10), bar(self.days[2], 11)])
        s.json = lambda key: self.base
        self.ptr = self.p / 'r.json'
        self.add = [bar(self.days[1], 8), bar(self.days[3], 12)]

    def make(self, code, rows, base=None, revised=None):
        s = self.store
        content = gzip.compress(sync.js(dict(day=s.day, base=s.release_id, changes={code: rows}, revisions=revised or {})))
        ref = dict(day=s.day, base=base or s.release_id, sha256=hashlib.sha256(content).hexdigest(), added=len(rows))
        self.ptr.write_text(json.dumps(ref))
        s._cached = lambda h: content

    def test_gap_and_latest(self):
        self.make(self.i, self.add)
        s = self.store
        attach(s, self.ptr)
        attach(s, self.ptr)
        self.assertEqual(s.catalog[self.i][9:12], [12, 1., 3.])
        self.assertEqual([r[0] for r in s.series(self.i)['bars']], self.days)
        self.assertEqual(s.manifest['bars'], 4)
        self.assertEqual(s.coverage[0][3:], [4, self.days[0], s.day])
        self.assertEqual(len(self.base['bars']), 2)
        self.assertEqual(s.original_bars, 2)

    def test_verified_revision_retains_raw(self):
        pair = [bar(self.days[0], 10), bar(self.days[0], 10.1)]
        self.make(self.i, self.add, revised={self.i: [pair]})
        attach(self.store, self.ptr)
        self.assertEqual(self.store.series(self.i)['bars'][0][4], 10.1)
        self.assertEqual(self.base['bars'][0][4], 10)

    def test_incorrect_original(self):
        pair = [bar(self.days[0], 99), bar(self.days[0], 10.1)]
        self.make(self.i, self.add, revised={self.i: [pair]})
        attach(self.store, self.ptr)
        with self.assertRaises(ArchiveError):
            self.store.series(self.i)

    def test_ignore_other_edition(self):
        self.make(self.i, self.add, 'b'*64)
        attach(self.store, self.ptr)
        self.assertFalse(hasattr(self.store, 'index_additions'))

    def test_corruption(self):
        self.make(self.i, self.add)
        self.store._cached = lambda h: b'bad'
        with self.assertRaises(ValueError):
            attach(self.store, self.ptr)
        self.assertEqual(self.store.manifest['bars'], 2)

    def test_reject_non_index_and_invalid_rows(self):
        for code, rows in [(self.stock, self.add), (self.i, self.add[::-1]),
                           (self.i, self.add*2), (self.i, [bar('20261221', 1)]),
                           (self.i, [bar(self.days[-1], 0)])]:
            self.make(code, rows)
            with self.assertRaises((ValueError, KeyError)):
                attach(self.store, self.ptr)
            self.assertEqual(self.store.coverage[0][3], 2)

    def test_no_replacing_existing_day(self):
        self.make(self.i, [bar(self.days[0], 200)])
        with self.assertRaises(ArchiveError):
            attach(self.store, self.ptr)
            self.store.series(self.i)

    def test_daily_idempotent(self):
        s = self.store
        old = self.days[-2]
        for day in [old, s.day]:
            sync.save(self.p/'snapshot'/(day+'.gz'), dict(s.snapshot, day=day))
        f = self.p/'series'/(self.i+'.gz')
        sync.save(f, self.base)
        def find(codes, dates):
            self.assertEqual(codes, {self.i})
            self.assertEqual(dates, self.days[:-1])
            return {self.i: {self.days[0]: bar(self.days[0], 10.1), self.days[1]: self.add[0]}}
        with patch.object(job, 'observations', side_effect=find):
            self.assertEqual(job.fill(self.p, old, self.days), 1)
            self.assertEqual(job.fill(self.p, old, self.days), 0)
        self.assertEqual([r[4] for r in sync.read(f)['bars']], [10.1, 8, 11])
        self.assertFalse((self.p/'series'/(self.stock+'.gz')).is_file())

    def test_first_rollover_during_provider_outage(self):
        s = self.store
        old = self.days[-2]
        for day in [old, s.day]:
            sync.save(self.p/'snapshot'/(day+'.gz'), dict(s.snapshot, day=day))
        f = self.p/'series'/(self.i+'.gz')
        sync.save(f, self.base)
        extra = dict(day=old, changes={self.i: self.add[:1]},
                     revisions={self.i: [[self.base['bars'][0], bar(self.days[0], 10.2)]]})
        sync.save(self.p/('index-repair-'+old+'.gz'), extra)
        with patch.object(job, 'observations', side_effect=RuntimeError):
            self.assertEqual(job.fill(self.p, old, self.days), 1)
            self.assertEqual(job.fill(self.p, old, self.days), 0)
        self.assertEqual([b[4] for b in sync.read(f)['bars']], [10.2, 8, 11])
        self.assertNotIn('indexRechecked', sync.read(self.p/'snapshot'/(s.day+'.gz')))

    def test_conflicts_and_source_units(self):
        row = dict(ts_code='1.SI', trade_date=self.days[0], close=101, pct_change=1, vol=2, amount=3)
        with patch.object(sync, 'listing', return_value=[row, dict(row, close=9)]):
            with self.assertRaises(ValueError):
                job.observations({'1.SI'}, self.days[:1])
        with patch.object(sync, 'listing', side_effect=[[dict(row, ts_code=self.i)], [row]]):
            out = job.observations({'1.SI'}, self.days[:1])
        self.assertEqual(out['1.SI'][self.days[0]][6:], [1, 200, 30])

if __name__ == '__main__':
    unittest.main()
