"""Collect a bounded HN sample and publish an atomic, cached investigation bundle."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
from urllib.request import Request, urlopen
from uuid import uuid4

from analytics.attention import attention, timestamp
from analytics.detector import detect, evaluate
from ingestion.hacker_news import fetch, normalize

VERSION = 'hn-hosted-15m-v1'
RULES = {
    'recent_minutes': 15, 'baseline_minutes': 45,
    'boundary_tolerance_seconds': 420, 'max_gap_seconds': 420,
    'min_recent_samples': 3, 'min_baseline_samples': 7,
    'minimum_rate_multiple': 2.0,
    'channels': {
        'comments': {'min_recent_change': 15, 'min_excess_change': 9, 'baseline_rate_floor': 0.2},
        'score': {'min_recent_change': 30, 'min_excess_change': 15, 'baseline_rate_floor': 0.5},
    },
}
FIELDS = ('event_id', 'story_id', 'title', 'url', 'observed_at', 'score', 'comments')
STATE_KEY = 'pulse:observations:v1'
REPORT_KEY = 'pulse:report:v1'
LOCK_KEY = 'pulse:collector-lock:v1'


def redis(*command):
    request = Request(os.environ['KV_REST_API_URL'], data=json.dumps(command).encode(),
                      headers={'Authorization': 'Bearer '+os.environ['KV_REST_API_TOKEN'],
                               'Content-Type': 'application/json'})
    with urlopen(request, timeout=20) as response:
        data = json.load(response)
    if 'error' in data:
        raise RuntimeError('Hosted storage rejected the command')
    return data['result']


def bundle(rows, end):
    rows = [row for row in rows if end-timedelta(minutes=90) <= timestamp(row['observed_at']) <= end]
    report = detect(rows, end, RULES, VERSION)
    report.pop('evaluated')
    groups = defaultdict(list)
    for row in rows:
        if end-timedelta(minutes=90) <= timestamp(row['observed_at']) <= end:
            groups[int(row['story_id'])].append(row)
    latest_at = max((timestamp(row['observed_at']) for row in rows), default=None)
    result = {'v1/radar': report, 'health': {
        'status': 'live', 'latest_observed_at': latest_at.isoformat() if latest_at else None,
        'as_of': end.isoformat(), 'target_interval_seconds': 300, 'detector_version': VERSION,
    }}
    stories = []
    for story_id, evidence in groups.items():
        evidence.sort(key=lambda row: timestamp(row['observed_at']))
        latest = evidence[-1]
        if (end-timestamp(latest['observed_at'])).total_seconds() > 67*60:
            continue
        fresh = (end-timestamp(latest['observed_at'])).total_seconds() <= 420
        stories.append(dict(story_id=story_id, title=latest['title'], observed_at=latest['observed_at'],
                            score=latest['score'], comments=latest['comments'], fresh=fresh))
        prefix = f'v1/stories/{story_id}'
        # Longer tolerance suits a scheduled sample; gaps are still explicit.
        history_rows = [row for row in evidence if timestamp(row['observed_at']) >= end-timedelta(minutes=67)]
        h = attention(history_rows, end, horizons=(15, 30, 60), tolerance_seconds=420)
        result[prefix+'/history'] = dict(h, evidence=history_rows, gap_seconds=420)
        result[prefix+'/explanation'] = dict(as_of=end.isoformat(), detector_version=VERSION,
                                            rules=RULES, story=evaluate(evidence, end, RULES))
        result[prefix+'/wikipedia'] = {'status': 'unavailable', 'note': 'Not collected by the hosted service.'}
    stories.sort(key=lambda row: (-timestamp(row['observed_at']).timestamp(), row['story_id']))
    result['v1/stories'] = dict(as_of=end.isoformat(), total=len(stories), stories=stories)
    return result


def collect(fetcher=fetch):
    ids = list(dict.fromkeys((fetcher('newstories') or [])[:20]+(fetcher('topstories') or [])[:20]))
    def item(story_id):
        try:
            event = normalize(fetcher(f'item/{story_id}'), datetime.now(timezone.utc))
            return {key: event[key] for key in FIELDS} if event else None
        except (OSError, ValueError, TypeError):
            return None
    with ThreadPoolExecutor(max_workers=8) as pool:
        return [row for row in pool.map(item, ids) if row]


def run(storage=redis, collector=collect, now=None):
    token = str(uuid4())
    if storage('SET', LOCK_KEY, token, 'NX', 'EX', 180) != 'OK':
        return {'status': 'busy'}
    try:
        previous = json.loads(storage('GET', STATE_KEY) or '[]')
        rows = collector()
        if not rows:
            raise RuntimeError('No observations collected; preserving previous report')
        end = now or datetime.now(timezone.utc)
        unique = {row['event_id']: row for row in previous+rows
                  if end-timedelta(minutes=90) <= timestamp(row['observed_at']) <= end}
        retained = list(unique.values())
        report = bundle(retained, end)
        encoded = json.dumps(report, separators=(',', ':'))
        # One atomic script prevents a lease-expired writer from overwriting a newer batch.
        script = '''if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
        redis.call('SET', KEYS[2], ARGV[2], 'EX', 7200)
        redis.call('SET', KEYS[3], ARGV[3], 'EX', 7200)
        redis.call('SET', KEYS[4], ARGV[3], 'EX', 7200)
        return 1'''
        published = storage('EVAL', script, 4, LOCK_KEY, STATE_KEY, REPORT_KEY,
                            REPORT_KEY+':'+end.isoformat(), token,
                            json.dumps(retained, separators=(',', ':')), encoded)
        if published != 1:
            raise RuntimeError('Collector lease expired; result was not published')
        return {'status': 'published', 'observations': len(rows), 'retained': len(retained),
                'as_of': end.isoformat(), 'stories': report['v1/radar']['summary']['stories_evaluated']}
    finally:
        storage('EVAL', "if redis.call('GET',KEYS[1]) == ARGV[1] then return redis.call('DEL',KEYS[1]) end return 0",
                1, LOCK_KEY, token)


if __name__ == '__main__':
    try:
        print(json.dumps(run()))
    except Exception as error:
        # Never print storage URLs, credentials, or upstream response bodies in Actions logs.
        print(json.dumps({'status': 'failed', 'error_type': type(error).__name__}))
        raise SystemExit(1)
