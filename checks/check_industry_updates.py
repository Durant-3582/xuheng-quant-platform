"""Keep stock research current when the independent SW feed lags or regresses."""
import copy
import gzip
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from ingest import study_sources as sources
from ops import build_studies
from xuheng import factor_studies, industry_study, study_store


def industries(day='20261207'):
    return [dict(code=f'{801000+i}.SI', name=f'行业{i}', through=day,
                 bars=[['20261127', 100., 101.], [day, 102., 103.]]) for i in range(31)]


class IndustryUpdateTests(unittest.TestCase):
    def test_fill_sessions_only_for_missing_codes_and_preserve_published_bars(self):
        items = industries()
        sessions = ['20261127', '20261130', '20261207', '20261208']
        items[0]['bars'].insert(1, ['20261130', 101., 102.])
        def reply(name, args, fields):
            self.assertEqual(name, 'sw_daily')
            self.assertEqual(fields, 'ts_code,trade_date,open,close')
            return [dict(ts_code=c, trade_date=args['trade_date'], open=101., close=102.)
                    for c in [x['code'] for x in items] + ['L2.SI']]
        with patch.object(sources.sync, 'api', side_effect=reply) as read:
            self.assertEqual(sources.supplement_industries(items, sessions), [])
            self.assertEqual(read.call_count, 2)
            self.assertEqual(sources.supplement_industries(items, sessions), [])
            self.assertEqual(read.call_count, 2)
        self.assertEqual(items[0]['swDaily'], ['20261208'])
        self.assertEqual(items[1]['swDaily'], ['20261130', '20261208'])
        self.assertEqual(industry_study.industry_cutoff(items, sessions[-1]), sessions[-1])
        for item in items:
            self.assertEqual([r[0] for r in item['bars']], sessions)
            self.assertEqual(item['bars'][2], ['20261207', 102., 103.])

    def test_supplement_rejects_bad_batches_and_keeps_retryable_gaps(self):
        day = '20261208'
        original = industries()
        rows = [dict(ts_code=x['code'], trade_date=day, open=103., close=104.) for x in original]
        for result in [rows[:-1], rows+[rows[0]], rows[:-1]+[dict(rows[-1], trade_date='20261207')],
                       rows[:-1]+[dict(rows[-1], open=0)], rows[:-1]+[dict(rows[-1], close=None)]]:
            items = copy.deepcopy(original)
            with patch.object(sources.sync, 'api', return_value=result):
                self.assertEqual(sources.supplement_industries(items, [day]), [day])
                self.assertEqual(items, original)
        for error in [sources.sync.Denied('sw_daily'), RuntimeError('network'), sources.requests.Timeout()]:
            items = copy.deepcopy(original)
            with patch.object(sources.sync, 'api', side_effect=error):
                self.assertEqual(sources.supplement_industries(items, [day]), [day])
                self.assertEqual(items, original)

    def test_previous_edition_is_only_current_if_complete(self):
        day = '20261207'
        files = {'breadth/state': 'a'*64, 'industries': 'c'*64}
        index = dict(day=day, industryDay=day, industryMissing=[], files=files)
        self.assertFalse(build_studies.research_current(index, day))
        build_studies.publish_valuations({}, files.__setitem__)
        self.assertTrue(build_studies.research_current(index, day))
        self.assertFalse(build_studies.research_current(index, '20261208'))
        self.assertFalse(build_studies.research_current(dict(index, industryMissing=['20220331']), day))

    def test_stale_pointer_cannot_undo_same_day_repair(self):
        original = dict(day='20261207', files={'industries': 'a'*64})
        repaired = dict(original, industryMissing=[], files=dict(original['files']))
        build_studies.publish_valuations({}, repaired['files'].__setitem__)
        self.assertTrue(study_store.can_replace(original, repaired))
        self.assertFalse(study_store.can_replace(repaired, original))
        self.assertFalse(study_store.can_replace(repaired, dict(repaired, industryMissing=['20220331'])))
        self.assertFalse(study_store.can_replace(repaired, dict(repaired, day='20261204')))
        self.assertTrue(study_store.can_replace(repaired, dict(repaired, day='20261208')))
        self.assertFalse(study_store.can_replace(repaired, dict(original, industryMissing=[])))

    def test_reject_conflicting_quote_without_filling_rest(self):
        items = industries()
        items[0]['bars'].append(['20261208', 100., 101.])
        items[0]['through'] = '20261208'
        snapshot = copy.deepcopy(items)
        rows = [dict(ts_code=x['code'], trade_date='20261208', open=103., close=104.) for x in items]
        with patch.object(sources.sync, 'api', return_value=rows):
            self.assertEqual(sources.supplement_industries(items, ['20261208']), ['20261208'])
            self.assertEqual(items, snapshot)

    def test_common_date_does_not_follow_market_or_one_fast_sector(self):
        items = industries()
        items[0]['bars'].append(['20261208', 103., 104.])
        items[0]['through'] = '20261208'
        self.assertEqual(industry_study.industry_cutoff(items,'20261208'), '20261207')
        with self.assertRaises(ValueError):
            industry_study.industry_cutoff(items[:-1],'20261208')
        with self.assertRaises(ValueError):
            industry_study.industry_cutoff(items,'20261204')

    def test_upstream_stale_response_preserves_published_later_days(self):
        items = industries()
        items[0]['swDaily'] = ['20261127','20261207']
        directory = [dict(index_code=x['code'],industry_name=x['name']) for x in items]
        def response(*args, **kwargs):
            r = Mock()
            r.json.return_value = {'data':[dict(swindexcode=kwargs['params']['swindexcode'],
                bargaindate='2026-11-27',openindex=100.,closeindex=101.5)]}
            return r
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            for item in items:
                sources.sync.save(home/'industries'/(item['code']+'.gz'), item)
            with patch.object(sources.sync,'api',return_value=directory), \
                    patch.object(sources.requests,'get',side_effect=response), \
                    patch.object(sources,'issuer_bundle',return_value=True):
                sources.fetch_industries(home,'20261207',recheck=True)
            got = [sources.sync.read(home/'industries'/(x['code']+'.gz')) for x in items]
            self.assertEqual(industry_study.industry_cutoff(got,'20261208'),'20261207')
            self.assertEqual(got[0]['bars'],[['20261127',100.,101.5],['20261207',102.,103.]])
            self.assertEqual(got[0]['swDaily'], ['20261207'])

    def test_network_failure_retains_verified_archive_but_cannot_fake_first_load(self):
        items = industries()
        directory = [dict(index_code=x['code'],industry_name=x['name']) for x in items]
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            for item in items:
                sources.sync.save(home/'industries'/(item['code']+'.gz'), item)
            with patch.object(sources.sync,'api',return_value=directory), \
                    patch.object(sources.requests,'get',side_effect=sources.requests.Timeout), \
                    patch.object(sources,'issuer_bundle',return_value=True), patch.object(sources.time,'sleep'):
                sources.fetch_industries(home,'20261208')
                with self.assertRaises(sources.requests.Timeout):
                    sources.fetch_industries(home/'empty','20261208')
            self.assertEqual(sources.sync.read(home/'industries'/(items[0]['code']+'.gz')),items[0])

    def test_cloud_restore_includes_industry_history(self):
        items = industries()
        previous = dict(day='20261207',files={'industries':'a'*64})
        with tempfile.TemporaryDirectory() as temp, patch.object(build_studies,'content',
                return_value=gzip.compress(json.dumps(items).encode())):
            home=Path(temp)
            build_studies.restore(previous,'reader',home,home/'out')
            self.assertEqual(sources.sync.read(home/'industries'/(items[0]['code']+'.gz')),items[0])

    def test_api_uses_industry_date_without_staling_financial_date(self):
        index = dict(day='20261208',industryDay='20261207',files={'industries':'a'*64},
                     counts={},periods=[],defaultPeriod='latest',industrySupplement=1,
                     industryMissing=['20261204','20261208'])
        store=Mock()
        with patch.object(factor_studies,'edition',return_value=index), \
                patch.object(industry_study,'market_data') as data, \
                patch.object(industry_study,'ranking',return_value=[]):
            sector=factor_studies.analyze(store,{'action':'sectors'})
            self.assertEqual(sector['cutoff'],'20261207')
            self.assertEqual(sector['supplementSessions'], 1)
            self.assertEqual(sector['incompleteSessions'], ['20261204'])
            self.assertEqual(data.call_args.args[2],'20261207')
            self.assertEqual(factor_studies.analyze(store,{'action':'meta'})['cutoff'],'20261208')
            with self.assertRaisesRegex(ValueError,'截止日'):
                factor_studies.analyze(store,{'action':'rotation','from':'20260101','to':'20261208'})


if __name__ == '__main__':
    unittest.main()
