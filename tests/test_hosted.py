from datetime import datetime, timedelta, timezone
import json
import unittest
from unittest.mock import Mock

from analytics.detector import RULES as ORIGINAL_RULES, detect
from hosted.collector import bundle, collect, run, RULES, VERSION, STATE_KEY

NOW = datetime(2026, 12, 8, tzinfo=timezone.utc)


def series():
    return [dict(event_id=str(i), story_id=42, title='Example', url='https://example.com',
                 observed_at=(NOW-timedelta(minutes=60-i)).isoformat(), score=100+i,
                 comments=20+i if i<=45 else 65+(i-45)*3) for i in range(0,61,5)]


class HostedTests(unittest.TestCase):
    def test_separate_rules_support_scheduled_samples(self):
        report=bundle(series(), NOW)
        self.assertEqual(report['v1/radar']['detector_version'], VERSION)
        self.assertEqual(report['v1/radar']['candidates'][0]['story_id'],42)
        self.assertEqual(ORIGINAL_RULES['recent_minutes'],5)
        self.assertEqual(detect(series(),NOW)['summary']['eligible'],0)
        self.assertEqual([x['minutes'] for x in report['v1/stories/42/history']['windows']],[15,30,60])

    def test_missing_batch_is_excluded_and_chart_gap_retained(self):
        rows=series(); del rows[8]
        report=bundle(rows,NOW)
        self.assertEqual(report['v1/radar']['summary']['exclusions'],{'sampling_gap':1})
        self.assertEqual(report['v1/stories/42/history']['gap_seconds'],420)

    def test_no_future_samples_in_history(self):
        rows=series()+[dict(series()[-1],event_id='future',observed_at=(NOW+timedelta(minutes=5)).isoformat())]
        report=bundle(rows,NOW)
        self.assertEqual(len(report['v1/stories/42/history']['evidence']),13)

    def test_empty_collection_does_not_replace_previous_report(self):
        storage=Mock(side_effect=['OK','[]',1])
        with self.assertRaises(RuntimeError): run(storage,lambda:[],NOW)
        self.assertEqual(storage.call_count,3)
        self.assertEqual(storage.call_args.args[0],'EVAL')
        self.assertIn('DEL',storage.call_args.args[1])

    def test_lock_contention_does_not_collect(self):
        collector=Mock()
        self.assertEqual(run(Mock(return_value=None),collector,NOW),{'status':'busy'})
        collector.assert_not_called()

    def test_expired_lease_does_not_publish(self):
        storage=Mock(side_effect=['OK','[]',0,0])
        with self.assertRaisesRegex(RuntimeError,'lease expired'):run(storage,series,NOW)

    def test_retention_dedup_and_atomic_publish(self):
        old=dict(series()[0],event_id='old',observed_at=(NOW-timedelta(hours=3)).isoformat())
        storage=Mock(side_effect=['OK',json.dumps([old]+series()),1,1])
        result=run(storage,series,NOW)
        self.assertEqual(result['retained'],13)
        publish=storage.call_args_list[2].args
        self.assertEqual(publish[0],'EVAL')
        self.assertEqual(publish[4],STATE_KEY)
        self.assertIn('ARGV[1]',publish[1])

    def test_collector_deduplicates_and_bounds_ids(self):
        seen=[]
        def fetch(path):
            if path in ['newstories','topstories']:return list(range(1,100))
            seen.append(path)
            return {'id':int(path.split('/')[1]),'title':'Sample','type':'story','time':1}
        rows=collect(fetch)
        self.assertEqual(len(rows),20)
        self.assertEqual(len(seen),20)
        self.assertNotIn('created_at_epoch',rows[0])


if __name__=='__main__':unittest.main()
