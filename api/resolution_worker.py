"""Resolve expired calls without a browser visit: python -m api.resolution_worker."""
import argparse
from datetime import datetime, timezone
import logging
import signal
from threading import Event

from analytics import store
from analytics.attention import timestamp
from analytics.predictions import evaluate_prediction
from api import prediction_store

logger = logging.getLogger('pulse.resolution_worker')


def run_once(batch_size=10):
    now = datetime.now(timezone.utc)
    counts = {'checked': 0, 'resolved': 0, 'failed': 0}
    with prediction_store.resolution_batch(now, batch_size) as predictions:
        for prediction in predictions:
            counts['checked'] += 1
            try:
                rows = store.observations(timestamp(prediction['expires_at']), minutes=24 * 60 + 27)
                resolution = evaluate_prediction(rows, prediction['story_id'],
                                                 prediction['created_at'], prediction['expires_at'])
                resolution['call'] = prediction['call']
                result = prediction_store.resolve(prediction['id'], prediction['owner_id'], resolution,
                                                  datetime.now(timezone.utc))
                counts['resolved'] += int(result is not None)
            except Exception:
                # Leave pending for the next pass; avoid logging credentials or observations.
                counts['failed'] += 1
                logger.warning('prediction_resolution_failed prediction_id=%s', prediction['id'])
    logger.info('resolution_batch checked=%d resolved=%d failed=%d',
                counts['checked'], counts['resolved'], counts['failed'])
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--once', action='store_true')
    parser.add_argument('--batch-size', type=int, default=10, choices=range(1, 101))
    parser.add_argument('--interval-seconds', type=int, default=60)
    args = parser.parse_args()
    if args.interval_seconds < 1:
        parser.error('--interval-seconds must be positive')
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    stop = Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    while not stop.is_set():
        try:
            counts = run_once(args.batch_size)
        except Exception:
            logger.error('resolution_batch_unavailable; retrying on next interval')
            if args.once:
                return 1
        else:
            if args.once:
                return int(counts['failed'] > 0)
        stop.wait(args.interval_seconds)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
