"""Export a fixed public HN snapshot for the static portfolio demo."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analytics.attention import attention, timestamp
from analytics.detector import detect, evaluate, RULES, VERSION
from analytics.store import observations


def export(as_of):
    end = timestamp(as_of)
    # Publish only public HN observation fields, never profile or prediction data.
    fields = ('event_id', 'story_id', 'title', 'url', 'observed_at', 'score', 'comments')
    rows = [{key: row.get(key) for key in fields} for row in observations(end, minutes=63)]
    report = detect(rows, end)
    report.pop('evaluated')
    by_story = defaultdict(list)
    for row in rows:
        by_story[int(row['story_id'])].append(row)
    stories = []
    result = {'health': {'status': 'snapshot'}, 'v1/radar': report}
    for story_id, evidence in by_story.items():
        evidence.sort(key=lambda row: timestamp(row['observed_at']))
        latest = evidence[-1]
        if (end - timestamp(latest['observed_at'])).total_seconds() > 22 * 60:
            continue
        stories.append(dict(story_id=story_id, title=latest['title'],
                            observed_at=latest['observed_at'], score=int(latest['score']),
                            comments=int(latest['comments']),
                            fresh=(end-timestamp(latest['observed_at'])).total_seconds() <= 120))
        prefix = f'v1/stories/{story_id}'
        result[prefix+'/history'] = dict(attention(evidence, end), evidence=evidence)
        result[prefix+'/explanation'] = dict(as_of=end.isoformat(), detector_version=VERSION,
                                            rules=RULES, story=evaluate(evidence, end))
        result[prefix+'/wikipedia'] = {'status': 'unavailable', 'note': 'Not included in the frozen demo.'}
    stories.sort(key=lambda row: (-timestamp(row['observed_at']).timestamp(), row['story_id']))
    result['v1/stories'] = dict(as_of=end.isoformat(), total=len(stories), stories=stories)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--as-of', default='2026-09-08T07:18:32Z')
    parser.add_argument('--output', type=Path, default=Path('frontend/demo/public/snapshot.json'))
    args = parser.parse_args()
    snapshot = export(args.as_of)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(snapshot, separators=(',', ':'))+'\n')
    print(f"Exported {len(snapshot['v1/stories']['stories'])} stories to {args.output}")
