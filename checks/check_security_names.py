"""Exercise incoming, already packed, and subsequently renamed securities offline."""
import unittest
from unittest.mock import patch

from ingest import sync
from ingest.security_names import resolve_events, verified_name
from xuheng.archive import Archive, ArchiveError
from xuheng.assistant_tools import resolve
from xuheng.desk_api import coverage
from xuheng.details import member_labels
from xuheng.news import from_catalog, mentions

CODE = '600519.SH'
DAY = '20261218'


def record(name='贵州茅台', start='20061009', end=None, code=CODE):
    return dict(ts_code=code, name=name, start_date=start, end_date=end)


def row(name='XD贵州茅', code=CODE, kind='stock', status='L'):
    return [code, name, kind, 'SSE', '白酒', status, '20010827', None, kind]


def market(*rows):
    return dict(day=DAY, items=list(rows), aliases={})


class SecurityNames(unittest.TestCase):
    def test_qualified_as_of_day(self):
        records = [record('旧名称', end='20261217'), record('贵州茅台', DAY, DAY),
                   record('新名称', '20261219'), record('同名异股', code='000001.SZ')]
        self.assertEqual(verified_name(CODE, 'XD贵州茅', DAY, records), '贵州茅台')
        self.assertIsNone(verified_name(CODE, 'XD贵州茅', '20261219', records))
        self.assertIsNone(verified_name(CODE, 'XD贵州茅', DAY, records + [record('贵州茅酒')]))

    def test_never_complete_an_unverified_label(self):
        for records in ([], None, [record(start='')], [record(end='20261131')],
                        [record('贵州酒业')], [record('XD贵州茅')], [record('*ST贵州茅')],
                        [record(code='600519.SZ')], [record(start='20261219')]):
            self.assertIsNone(verified_name(CODE, 'XD贵州茅', DAY, records))

    def test_markers_and_venues(self):
        rows = [row('XD贵州茅'), row('XR中纺标', '920122.BJ'), row('DR平安银', '000001.SZ')]
        names = dict(zip([r[0] for r in rows], ['贵州茅台', '中纺标', '平安银行']))
        original = {r[0]: r[1] for r in rows}
        data = market(*rows)
        resolve_events(data, lambda c: [record(names[c], code=c)])
        self.assertEqual({r[0]: r[1] for r in rows}, names)
        self.assertEqual(data['quoteNames'], original)
        resolve_events(data, lambda _: self.fail('already verified'))

    def test_normal_name_risk_status_delisting_and_index(self):
        data = market(row('新名称'), row('ST示例'), row('*ST示例'), row('N示例'), row('C示例'),
                      row('XD证券', status='D'), row('DR指数', kind='index'))
        resolve_events(data, lambda _: self.fail('ordinary name must not be looked up'))
        self.assertNotIn('quoteNames', data)

    def test_daily_build_preserves_original_and_price(self):
        directory = market(row())
        quote = {CODE: [DAY, 100, 108, 99, 105, 100, 5, 55, 5700]}
        with patch.object(sync, 'listing', return_value=[]), patch.object(sync, 'api', return_value=[record()]) as api:
            data = sync.one_day(DAY, directory, quote)
            self.assertEqual(api.call_args.args[:2], ('namechange', {'ts_code': CODE}))
        self.assertEqual(directory['items'][0][1], 'XD贵州茅')
        self.assertEqual(data['items'][0][1], '贵州茅台')
        self.assertEqual(data['items'][0][9:12], [105, 5, 5700])
        with patch.object(sync, 'listing', return_value=[]), patch.object(sync, 'api') as api:
            after = sync.one_day('20261221', market(row('新名称')), {})
            api.assert_not_called()
        self.assertNotIn('quoteNames', after)
        self.assertEqual(after['items'][0][1], '新名称')

    def test_legacy_catalog_search_ai_news_and_index(self):
        s = Archive.__new__(Archive)
        s.snapshot = market(row())
        s.coverage = [[CODE, 'stock', 'ready', 12, '20261201', DAY]]
        s.day = DAY
        cached = dict(day=DAY, items=[[CODE, 'XD贵州茅', 3.9], [CODE, '历史原名', 3.8]])
        with patch('xuheng.details.tushare', return_value=[record()]) as fetch:
            s.prepare_names('fixture').prepare_names('fixture')
            self.assertEqual(fetch.call_count, 1)
        for label in ['贵州茅台', 'XD贵州茅', 'xd贵州茅台', CODE, '600519']:
            self.assertEqual(resolve(s, label)[0], CODE)
        for label in ['茅台', '贵州茅台', 'XD贵州茅', '600519']:
            self.assertEqual(coverage(s, {'q': label})['total'], 1)
        for label in ['贵州茅台', 'XD贵州茅']:
            self.assertIn(CODE, mentions(label + '发布公告', [], from_catalog(s)))
        self.assertEqual(member_labels(s, cached)['items'], [[CODE, '贵州茅台', 3.9], [CODE, '历史原名', 3.8]])
        self.assertEqual(cached['items'][0][1], 'XD贵州茅')

    def test_no_credential_or_provider_failure(self):
        s = Archive.__new__(Archive)
        s.snapshot = market(row(), row('XD中纺标', '920122.BJ'))
        with patch('xuheng.details.tushare', side_effect=ArchiveError('offline')) as fetch:
            s.prepare_names(None)
            fetch.assert_not_called()
            s.prepare_names('fixture')
            self.assertEqual(fetch.call_count, 1)
        self.assertNotIn('quoteNames', s.snapshot)
        self.assertEqual(s.catalog[CODE][1], 'XD贵州茅')
        with patch.object(sync, 'listing', return_value=[]), patch.object(sync, 'api', side_effect=sync.Denied):
            self.assertEqual(sync.one_day(DAY, market(row()), {})['items'][0][1], 'XD贵州茅')


if __name__ == '__main__':
    unittest.main()
