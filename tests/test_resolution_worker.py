from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import MagicMock, patch

from api import prediction_store, resolution_worker as worker


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.end = datetime(2026, 9, 12, tzinfo=timezone.utc)
        self.prediction = dict(id='call-1', owner_id='owner-1', story_id=42, call='yes',
                               created_at=self.end - timedelta(hours=24), expires_at=self.end)

    @contextmanager
    def batch(self, *args):
        yield [self.prediction, dict(self.prediction, id='call-2')]

    def test_uses_deadline_and_owner_and_handles_concurrent_resolution(self):
        with patch.object(prediction_store, 'resolution_batch', self.batch), \
             patch.object(worker.store, 'observations', return_value=[]) as read, \
             patch.object(worker, 'evaluate_prediction', return_value={'status': 'unverifiable'}) as evaluate, \
             patch.object(prediction_store, 'resolve', side_effect=[{}, None]) as resolve:
            result = worker.run_once()
        self.assertEqual(result, dict(checked=2, resolved=1, failed=0))
        read.assert_called_with(self.end, minutes=1467)
        evaluate.assert_called_with([], 42, self.prediction['created_at'], self.end)
        self.assertEqual(resolve.call_args.args[:2], ('call-2', 'owner-1'))
        self.assertEqual(resolve.call_args.args[2]['call'], 'yes')

    def test_transient_failure_leaves_call_pending_and_continues_batch(self):
        with patch.object(prediction_store, 'resolution_batch', self.batch), \
             patch.object(worker.store, 'observations', side_effect=[OSError('offline'), []]), \
             patch.object(worker, 'evaluate_prediction', return_value={'status': 'unverifiable'}), \
             patch.object(prediction_store, 'resolve', return_value={}) as resolve, \
             self.assertLogs(worker.logger, level='WARNING'):
            result = worker.run_once()
        self.assertEqual(result, dict(checked=2, resolved=1, failed=1))
        self.assertEqual(resolve.call_count, 1)
        self.assertEqual(resolve.call_args.args[0], 'call-2')

    def test_lock_contention_skips_database_scan(self):
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = {'acquired': False}
        with patch.object(prediction_store, '_connect') as connect:
            connect.return_value.__enter__.return_value = connection
            with prediction_store.resolution_batch(self.end) as rows:
                self.assertEqual(rows, [])
        self.assertEqual(cursor.execute.call_count, 1)

    def test_lock_released_on_batch_failure(self):
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = {'acquired': True}
        cursor.fetchall.return_value = []
        with patch.object(prediction_store, '_connect') as connect:
            connect.return_value.__enter__.return_value = connection
            with self.assertRaises(RuntimeError):
                with prediction_store.resolution_batch(self.end, 4):
                    raise RuntimeError('interrupted')
        self.assertEqual(cursor.execute.call_args.args, ('SELECT pg_advisory_unlock(724851902)',))
        self.assertEqual(cursor.execute.call_args_list[1].args[1], (self.end, 4))


if __name__ == '__main__':
    unittest.main()
