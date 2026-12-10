"""Persistent Alpaca stock data stream with automatic reconnect and plan-aware subscriptions."""
from __future__ import annotations

import asyncio
import json
import logging
import random
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

import websockets

from .config import Config

log = logging.getLogger(__name__)
CHANNELS = ('trades', 'quotes', 'bars', 'updatedBars', 'statuses')
FATAL = {402: 'Alpaca rejected the credentials', 409: 'The account\'s data plan does not include this feed'}


class StreamError(Exception):
    def __init__(self, code: int, msg: str):
        super().__init__(f'{code} {msg}')
        self.code = code


class Stream:
    """`on_message` receives each data message. `want` is called with symbols in priority order."""

    def __init__(self, cfg: Config, on_message: Callable[[dict[str, Any]], None]):
        self.cfg, self.on_message = cfg, on_message
        self.url = f'{cfg.apca_stream_url}/v2/{cfg.feed.name}'
        self.limit = cfg.apca_stream_symbol_limit
        self.state, self.detail = 'disabled', 'Not started'
        self.since: datetime | None = None
        self.last_message: datetime | None = None
        self.wanted: list[str] = []
        self.active: dict[str, set[str]] = {c: set() for c in CHANNELS}
        self._changed = asyncio.Event()

    @property
    def symbols(self) -> int:
        return len(set().union(*self.active.values()) - {'*'})

    def want(self, symbols: list[str]) -> None:
        if symbols != self.wanted:
            self.wanted = symbols
            self._changed.set()

    def plan(self) -> dict[str, set[str]]:
        """Split the allowance. With a limit (free plan: 30), count every channel against it: 1-minute bars and
        trades for the top symbols. Without one: bars for everything, trades and quotes for the top 100."""
        if not self.limit:
            top = set(self.wanted[:100])
            return {'trades': top, 'quotes': top, 'bars': set(self.wanted), 'updatedBars': set(self.wanted),
                    'statuses': {'*'}}
        n = set(self.wanted[:self.limit // 2])
        return {'trades': n, 'quotes': set(), 'bars': n, 'updatedBars': set(), 'statuses': set()}

    async def run(self) -> None:
        attempt = 0
        while True:
            self.state, self.detail = 'connecting' if attempt == 0 else 'reconnecting', self.detail if attempt else ''
            wait = min(60.0, 2 ** attempt) * random.uniform(0.75, 1.25)
            started = asyncio.get_running_loop().time()
            try:
                await self._session()
                self.detail = 'Connection closed by Alpaca'
            except asyncio.CancelledError:
                raise
            except StreamError as e:
                self.detail = FATAL.get(e.code, f'Alpaca stream error: {e}')
                if e.code in FATAL:
                    self.state, wait = 'error', 300  # only a config or plan change can fix it
                elif e.code == 406:
                    self.detail = 'Another program is using this account\'s one allowed stream connection'
                    wait = max(wait, 30)
            except (OSError, websockets.WebSocketException, ValueError) as e:
                self.detail = f'{type(e).__name__}: {e}'[:200]
            for s in self.active.values():
                s.clear()
            self.since = None
            attempt = 1 if asyncio.get_running_loop().time() - started > 60 else attempt + 1
            if self.state != 'error':
                self.state = 'reconnecting'
            log.warning('stream down', extra={'detail': self.detail, 'retry_s': round(wait, 1)})
            await asyncio.sleep(wait)

    async def _session(self) -> None:
        async with websockets.connect(self.url, ping_interval=20, ping_timeout=20, max_queue=1024, open_timeout=20) as ws:
            await self._expect(ws, 'connected')
            await ws.send(json.dumps({'action': 'auth', 'key': self.cfg.apca_api_key_id.get_secret_value(),
                                      'secret': self.cfg.apca_api_secret_key.get_secret_value()}))
            await self._expect(ws, 'authenticated')
            self.state, self.since, self.detail = 'connected', datetime.now(timezone.utc), ''
            log.info('stream connected', extra={'feed': self.cfg.feed.name})
            self._changed.set()
            sub = asyncio.create_task(self._subscriptions(ws))
            try:
                async for raw in ws:
                    self._handle(json.loads(raw))
            finally:
                sub.cancel()

    async def _expect(self, ws: Any, what: str) -> None:
        for m in json.loads(await asyncio.wait_for(ws.recv(), 15)):
            if m.get('T') == 'error':
                raise StreamError(m['code'], m['msg'])
            if m.get('msg') == what:
                return
        raise StreamError(0, f'expected "{what}"')

    async def _subscriptions(self, ws: Any) -> None:
        while True:
            await self._changed.wait()
            self._changed.clear()
            want = self.plan()
            for action, diff in (('unsubscribe', {c: self.active[c] - want[c] for c in CHANNELS}),
                                 ('subscribe', {c: want[c] - self.active[c] for c in CHANNELS})):
                body = {c: sorted(s) for c, s in diff.items() if s}
                if body:
                    await ws.send(json.dumps({'action': action, **body}))
            await asyncio.sleep(5)  # rankings move every scan; do not churn subscriptions faster than this

    def _handle(self, msgs: list[dict[str, Any]]) -> None:
        self.last_message = datetime.now(timezone.utc)
        for m in msgs:
            kind = m.get('T')
            if kind == 'subscription':
                self.active = {c: set(m.get(c) or []) for c in CHANNELS}
            elif kind == 'error':
                if m['code'] != 405:
                    raise StreamError(m['code'], m['msg'])
                # Symbol limit: Alpaca left the subscriptions unchanged. Ask for fewer.
                self.limit = max(2, (self.limit or 2 * len(self.wanted)) // 2)
                self.detail = f'Plan symbol limit reached; streaming fewer symbols ({self.limit // 2})'
                log.warning('stream symbol limit', extra={'new_limit': self.limit})
                self._changed.set()
            elif kind != 'success':
                self.on_message(m)
