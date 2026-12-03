from unittest import TestCase
from unittest.mock import Mock, patch

from redis import ConnectionError

from apps.api import SnapshotCache


class SnapshotCacheTests(TestCase):
    def test_writes_a_shared_snapshot_and_another_instance_reads_it(self):
        redis = Mock()
        redis.get.return_value = None
        state = {"devices": [], "station": {"current_kw": 3}}
        with patch("apps.api.read_snapshot", return_value=state) as database:
            self.assertEqual(SnapshotCache(redis).get(), state)
            self.assertEqual(redis.set.call_args.kwargs["px"], 500)
            redis.get.return_value = redis.set.call_args.args[1]
            self.assertEqual(SnapshotCache(redis).get(), state)
            database.assert_called_once()

    def test_redis_unavailability_preserves_database_snapshot(self):
        redis = Mock()
        redis.get.side_effect = ConnectionError
        redis.set.side_effect = ConnectionError
        state = {"devices": [], "station": {"current_kw": 0}}
        with patch("apps.api.read_snapshot", return_value=state):
            self.assertEqual(SnapshotCache(redis).get(), state)
