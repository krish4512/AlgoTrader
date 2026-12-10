"""Short-lived state that should survive a restart but is worthless tomorrow. Redis if configured, else memory."""
from __future__ import annotations

import json
import logging
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError

log = logging.getLogger(__name__)


class Cache:
    def __init__(self, url: str):
        self.redis: Redis | None = Redis.from_url(url, decode_responses=True, socket_timeout=5) if url else None
        self.mem: dict[str, str] = {}
        self.ok = False

    async def open(self) -> None:
        await self.ping()

    async def ping(self) -> bool:
        if self.redis:
            try:
                await self.redis.ping()
                self.ok = True
            except (RedisError, OSError) as e:
                self._down(e)
        return self.ok

    def _down(self, e: Exception) -> None:
        if self.ok or not self.mem:
            log.warning('redis unavailable, using memory', extra={'error': str(e)})
        self.ok = False

    async def get(self, key: str) -> Any:
        raw = None
        if self.redis:
            try:
                raw = await self.redis.get(f'scanner:{key}')
                self.ok = True
            except (RedisError, OSError) as e:
                self._down(e)
        raw = raw or self.mem.get(key)
        return json.loads(raw) if raw else None

    async def set(self, key: str, value: Any, ttl: int) -> None:
        raw = json.dumps(value, default=str)
        self.mem[key] = raw
        if self.redis:
            try:
                await self.redis.set(f'scanner:{key}', raw, ex=ttl)
                self.ok = True
            except (RedisError, OSError) as e:
                self._down(e)

    async def close(self) -> None:
        if self.redis:
            await self.redis.aclose()
