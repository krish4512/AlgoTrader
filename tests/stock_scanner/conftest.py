from __future__ import annotations

import asyncio
import os
import socket
import threading
import time
from datetime import datetime

import pytest
import uvicorn
from simulator import ET, KEY, SECRET, World, create

from scanner.config import Config

_wiped: set[str] = set()


def fresh_database(key: str) -> str | None:
    """TEST_DATABASE_URL runs the suite on PostgreSQL. The schema is wiped first, so point it at a scratch database."""
    url = os.environ.get('TEST_DATABASE_URL')
    if url and key not in _wiped:
        _wiped.add(key)
        import asyncpg

        async def wipe():
            c = await asyncpg.connect(url.replace('+asyncpg', ''))
            await c.execute('DROP SCHEMA public CASCADE; CREATE SCHEMA public')
            await c.close()
        t = threading.Thread(target=lambda: asyncio.run(wipe()))
        t.start()
        t.join()
    return url


class Sim:
    """A simulator on a real port, with its clock frozen unless the test lets it run."""

    def __init__(self, at: str, **kw):
        self.world = World(datetime.fromisoformat(at).replace(tzinfo=ET), **{'stocks': 30, 'days': 60, **kw})
        self.world.frozen = True
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            self.port = s.getsockname()[1]
        self.server = uvicorn.Server(uvicorn.Config(create(self.world), port=self.port, log_level='error'))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        while not self.server.started:
            time.sleep(0.01)

    def config(self, tmp_path, **kw) -> Config:
        base = f'http://127.0.0.1:{self.port}'
        return Config(_env_file=None, **{
            'apca_api_key_id': KEY, 'apca_api_secret_key': SECRET, 'apca_api_base_url': base, 'apca_data_url': base,
            'apca_stream_url': base.replace('http', 'ws'), 'symbol_directory_url': f'{base}/symdir', 'sec_user_agent': '',
            'database_url': fresh_database(str(tmp_path)) or f'sqlite+aiosqlite:///{tmp_path}/t.db', 'redis_url': '',
            'apca_rate_limit_per_min': 10_000, **kw})

    def stop(self):
        self.server.should_exit = self.server.force_exit = True
        self.thread.join(5)


@pytest.fixture
def sim():
    made = []

    def make(at='2026-12-08T10:45', **kw) -> Sim:
        made.append(Sim(at, **kw))
        return made[-1]
    yield make
    for s in made:
        s.stop()
