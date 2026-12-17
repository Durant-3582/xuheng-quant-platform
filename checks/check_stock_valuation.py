"""Exercise the exact same monthly lookup used by the Streamlit stock page."""
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
import tempfile
from unittest import TestCase, main
from unittest.mock import patch

from xuheng.desk_api import dispatch, SnapshotChanged
from xuheng.stock_valuation import valuation_history
from xuheng.study_store import bucket, encode, valuation_key
from ops.build_studies import collect_valuations, publish_valuations


class StockHistoryTests(TestCase):
    def test_precomputed_history_uses_only_required_shards_and_resolves_aliases(self):
        old, code, other = '830001.BJ', '920001.BJ', '600519.SH'
        histories = defaultdict(list)
        collect_valuations(histories, {
            '20211231': {old: [3, 13, 6], code: [4, 14, 5], other: [9, 21, 4]},
            '20211112': {old: [1, 10, 3]},
            '20211130': {old: [2, None, 5], other: [8, 19, 6]}})
        collect_valuations(histories, {'20220128': {code: [8, 20, 1], other: [None, 22, 8]}})
        files = {}
        publish_valuations(histories, files.__setitem__)
        index = dict(day='20220128', files=files)
        store = SimpleNamespace(day=index['day'], manifest={}, snapshot={'aliases': {old:code}},
            service='test', catalog={c:[c, '样本', 'stock', None, None, 'L', '20190101', None]
                                    for c in (code, other)})
        store.catalog[code][7] = '20220101'
        with patch('xuheng.stock_valuation.edition', return_value=index), \
                patch('xuheng.stock_valuation.content', side_effect=lambda i,k,r:files[k]) as read, \
                patch('xuheng.stock_valuation.history', side_effect=AssertionError):
            self.assertEqual(valuation_history(store, other)['rows'],
                             [['20211130',19,8], ['20211231',21,9], ['20220128',22,None]])
            read.assert_called_once_with(index, valuation_key(bucket(other)), 'test')
            read.reset_mock()
            self.assertEqual(valuation_history(store, code)['rows'], [['20211130',None,2],['20211231',14,4]])
            self.assertEqual(read.call_count, len({bucket(code), bucket(old)}))

    def test_cloud_edition_dates_aliases_and_thread_safe_reuse(self):
        code = '920001.BJ'
        old = '830001.BJ'
        data = encode({'20211112': {old: [1, 10, 3]}, '20211130': {old: [2, None, 3]},
                       '20211231': {old: [3, 13, 3], code: [4, 14, 3]}})
        edition = {'day': '20211231', 'files': {'values/2021': 'a'*64}}
        with tempfile.TemporaryDirectory() as folder:
            class Store:
                day = '20220105'
                root = Path(folder)
                manifest = {}
                catalog = {code: [code, '样本', 'stock', None, None, 'L', '20190101', None],
                           '000300.SH': ['000300.SH', '基准', 'index']}
                snapshot = {'aliases': {old: code}}
            store = Store()
            with patch('xuheng.stock_valuation.edition', return_value=edition), patch('xuheng.stock_valuation.content',return_value=data) as source:
                with ThreadPoolExecutor(max_workers=3) as pool:
                    result = list(pool.map(lambda _: valuation_history(store,code), range(3)))
                expected = {'day':store.day,'edition':'20211231','rows':[['20211130',None,2],['20211231',14,4]]}
                self.assertEqual(result, [expected]*3)
                self.assertEqual(source.call_count,1)
                self.assertEqual(dispatch(store,'/api/stock-valuation?symbol='+old+'&asOf='+store.day,None,b''),expected)
                with self.assertRaises(SnapshotChanged):
                    dispatch(store,'/api/stock-valuation?symbol='+code+'&asOf=20220104',None,b'')
                with self.assertRaises(ValueError):
                    dispatch(store,'/api/stock-valuation?symbol=000300.SH',None,b'')
                store.manifest={'sample':True}
                self.assertEqual(valuation_history(store,code)['rows'],[])


if __name__=='__main__':
    main()
