"""Redis outage and single-use state contracts; no database required."""

from unittest import TestCase
from unittest.mock import patch

from django.core.cache.backends.redis import RedisCache
from redis.exceptions import ConnectionError

from config.cache_backends import ResilientRedisCache


class ResilientRedisCacheTests(TestCase):
    def setUp(self):
        self.cache = ResilientRedisCache("redis://127.0.0.1:1/0", {"TIMEOUT": 30})

    def test_unavailable_reads_miss_without_local_fallback(self):
        with patch.object(RedisCache, "get", side_effect=ConnectionError("down")):
            self.assertEqual(self.cache.get("value", "default"), "default")
            self.assertGreater(self.cache._degraded_until, 0)

    def test_unavailable_writes_and_locks_raise(self):
        for method, args in (("set", ("k", 1)), ("add", ("k", 1)),
                             ("delete", ("k",)), ("incr", ("k",))):
            with self.subTest(method=method), patch.object(RedisCache, method, side_effect=ConnectionError("down")):
                with self.assertRaises(ConnectionError):
                    getattr(self.cache, method)(*args)

    def test_atomic_nonce_consume_does_not_fall_back_on_outage(self):
        with patch.object(self.cache._cache, "get_client") as get_client:
            get_client.return_value.getdel.side_effect = ConnectionError("down")
            with self.assertRaises(ConnectionError):
                self.cache.get_and_delete("calendar-oauth-nonce:test")
