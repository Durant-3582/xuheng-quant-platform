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
from xuheng import factor_studies, industry_study


def industries(day='20261207'):
    return [dict(code=f'{801000+i}.SI', name=f'行业{i}', through=day,
                 bars=[['20261127', 100., 101.], [day, 102., 103.]]) for i in range(31)]


class IndustryUpdateTests(unittest.TestCase):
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
                sources.fetch_industries(home,'20261208')
            got = [sources.sync.read(home/'industries'/(x['code']+'.gz')) for x in items]
            self.assertEqual(industry_study.industry_cutoff(got,'20261208'),'20261207')
            self.assertEqual(got[0]['bars'],[['20261127',100.,101.5],['20261207',102.,103.]])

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
                     counts={},periods=[],defaultPeriod='latest')
        store=Mock()
        with patch.object(factor_studies,'edition',return_value=index), \
                patch.object(industry_study,'market_data') as data, \
                patch.object(industry_study,'ranking',return_value=[]):
            sector=factor_studies.analyze(store,{'action':'sectors'})
            self.assertEqual(sector['cutoff'],'20261207')
            self.assertEqual(data.call_args.args[2],'20261207')
            self.assertEqual(factor_studies.analyze(store,{'action':'meta'})['cutoff'],'20261208')
            with self.assertRaisesRegex(ValueError,'截止日'):
                factor_studies.analyze(store,{'action':'rotation','from':'20260101','to':'20261208'})


if __name__ == '__main__':
    unittest.main()
