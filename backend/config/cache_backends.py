"""Shared Redis cache with bounded, fail-closed outage behaviour.

Only reads can become misses when Redis is unavailable. Writes, invalidation,
atomic adds, and counters raise: pretending that a process-local cache is
shared would break OAuth nonce use, rate limits, and cross-worker locks.
Callers of optional projections may recompute a missing value from PostgreSQL.
"""

import logging
import time

from django.core.cache.backends.redis import RedisCache
from redis.exceptions import ConnectionError, TimeoutError


logger = logging.getLogger(__name__)


class ResilientRedisCache(RedisCache):
    """Treat transport errors on cache reads as misses, never local writes."""

    def __init__(self, server, params):
        super().__init__(server, params)
        self._degraded_until = 0.0

    def _miss(self, operation, exc):
        now = time.monotonic()
        if now >= self._degraded_until:
            logger.warning("Redis %s unavailable; cache read is a miss: %s", operation, exc)
        self._degraded_until = now + 1.0

    def get(self, key, default=None, version=None):
        try:
            return super().get(key, default=default, version=version)
        except (ConnectionError, TimeoutError) as exc:
            self._miss("get", exc)
            return default

    def get_many(self, keys, version=None):
        try:
            return super().get_many(keys, version=version)
        except (ConnectionError, TimeoutError) as exc:
            self._miss("get_many", exc)
            return {}

    def has_key(self, key, version=None):
        try:
            return super().has_key(key, version=version)
        except (ConnectionError, TimeoutError) as exc:
            self._miss("has_key", exc)
            return False

    def get_and_delete(self, key, version=None):
        """Consume a single-use value atomically, including across workers.

        Transport errors propagate so OAuth callbacks cannot redeem a nonce
        when the shared store is unavailable.
        """
        encoded_key = self.make_and_validate_key(key, version=version)
        client = self._cache.get_client(encoded_key, write=True)
        value = client.getdel(encoded_key)
        return None if value is None else self._cache._serializer.loads(value)
