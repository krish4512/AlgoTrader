"""Read-only Alpaca REST client: one GET method, client-side rate limiting, backoff and typed errors."""
from __future__ import annotations

import asyncio
import logging
import random
import time
from collections import deque
from collections.abc import AsyncIterator, Iterable
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any

import httpx

from .config import Config

log = logging.getLogger(__name__)
RETRIES = 5
# Set in a task (the backtest) whose requests should leave room for the live scanner.
BACKGROUND: ContextVar[bool] = ContextVar('background', default=False)
BACKGROUND_SHARE = 0.5


class AlpacaError(Exception):
    """Request failed after retries, or was rejected."""


class AuthError(AlpacaError):
    """Missing or rejected credentials."""


class SubscriptionError(AlpacaError):
    """The account's data plan does not include what was requested."""


def chunks(items: Iterable[str], n: int) -> list[list[str]]:
    xs = list(items)
    return [xs[i:i + n] for i in range(0, len(xs), n)]


def iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


class AlpacaClient:
    # There is deliberately no post/patch/delete here: this application cannot submit orders.
    def __init__(self, cfg: Config, transport: httpx.AsyncBaseTransport | None = None):
        self.cfg = cfg
        self.http = httpx.AsyncClient(
            timeout=30, transport=transport, limits=httpx.Limits(max_connections=8),
            headers={'APCA-API-KEY-ID': cfg.apca_api_key_id.get_secret_value(),
                     'APCA-API-SECRET-KEY': cfg.apca_api_secret_key.get_secret_value()})
        self._sent: deque[float] = deque()
        self._lock = asyncio.Lock()
        self.last_ok: datetime | None = None
        self.last_error: str | None = None
        self.state = 'ok' if cfg.configured else 'unconfigured'
        self.remaining: int | None = None

    async def close(self) -> None:
        await self.http.aclose()

    async def _slot(self) -> None:
        """Sliding one-minute window, so a burst never trips Alpaca's per-minute limit."""
        async with self._lock:
            now = time.monotonic()
            while self._sent and now - self._sent[0] > 60:
                self._sent.popleft()
            cap = self.cfg.apca_rate_limit_per_min * (BACKGROUND_SHARE if BACKGROUND.get() else 1)
            while len(self._sent) >= cap:
                await asyncio.sleep(max(0.0, 60 - (now - self._sent[0])) + 0.05)
                now = time.monotonic()
                while self._sent and now - self._sent[0] > 60:
                    self._sent.popleft()
            self._sent.append(time.monotonic())

    async def get(self, url: str, params: dict[str, Any] | None = None) -> Any:
        if not self.cfg.configured:
            raise AuthError('APCA_API_KEY_ID and APCA_API_SECRET_KEY are not set')
        path = httpx.URL(url).path
        for attempt in range(RETRIES + 1):
            await self._slot()
            wait = min(30.0, 2 ** attempt * 0.5) * random.uniform(0.75, 1.25)
            try:
                r = await self.http.get(url, params=params)
            except httpx.HTTPError as e:
                err = f'{type(e).__name__} on {path}'
            else:
                if (rem := r.headers.get('x-ratelimit-remaining', '')).isdigit():
                    self.remaining = int(rem)
                if r.status_code == 200:
                    self.last_ok, self.state, self.last_error = datetime.now(timezone.utc), 'ok', None
                    return r.json()
                msg = self._message(r)
                if r.status_code in (401, 403):
                    # A plan that lacks a feed answers 403 "subscription does not permit ...".
                    sub = 'subscription' in msg.lower()
                    self.state, self.last_error = 'error', f'{r.status_code} on {path}: {msg}'
                    raise (SubscriptionError if sub else AuthError)(self.last_error)
                err = f'{r.status_code} on {path}: {msg}'
                if r.status_code == 429:
                    reset = r.headers.get('x-ratelimit-reset', '')
                    if reset.isdigit():
                        wait = min(65.0, max(wait, int(reset) - time.time() + 0.5))
                elif r.status_code < 500:
                    self.last_error = err  # a bad request is our bug, not an outage: no retry, state unchanged
                    raise AlpacaError(err)
            self.state, self.last_error = 'degraded', err
            if attempt < RETRIES:
                log.warning('alpaca retry', extra={'error': err, 'attempt': attempt + 1, 'wait_s': round(wait, 1)})
                await asyncio.sleep(wait)
        self.state = 'error'
        raise AlpacaError(f'gave up after {RETRIES + 1} attempts: {err}')

    @staticmethod
    def _message(r: httpx.Response) -> str:
        try:
            return str(r.json().get('message', ''))[:200]
        except Exception:
            return r.reason_phrase

    # --- trading API (read-only reference data) ---
    async def assets(self, status: str = 'active') -> list[dict[str, Any]]:
        return await self.get(f'{self.cfg.apca_api_base_url}/v2/assets',
                              {'status': status, 'asset_class': 'us_equity'})

    async def calendar(self, start: str, end: str) -> list[dict[str, Any]]:
        return await self.get(f'{self.cfg.apca_api_base_url}/v2/calendar', {'start': start, 'end': end})

    async def clock(self) -> dict[str, Any]:
        return await self.get(f'{self.cfg.apca_api_base_url}/v2/clock')

    # --- market data API ---
    async def bars(self, symbols: list[str], timeframe: str, start: datetime, end: datetime, feed: str,
                   ) -> AsyncIterator[dict[str, list[dict[str, Any]]]]:
        """Yield pages of split-adjusted bars. `t` is the start of each bar."""
        for group in chunks(symbols, 200):
            params: dict[str, Any] = {'symbols': ','.join(group), 'timeframe': timeframe, 'start': iso(start),
                                      'end': iso(end), 'limit': 10_000, 'adjustment': 'split', 'feed': feed}
            while True:
                r = await self.get(f'{self.cfg.apca_data_url}/v2/stocks/bars', params)
                yield r.get('bars') or {}
                if not r.get('next_page_token'):
                    break
                params['page_token'] = r['next_page_token']

    async def snapshots(self, symbols: list[str], feed: str) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for group in chunks(symbols, 400):
            r = await self.get(f'{self.cfg.apca_data_url}/v2/stocks/snapshots',
                               {'symbols': ','.join(group), 'feed': feed})
            out.update({s: v for s, v in (r.get('snapshots', r)).items() if v})
        return out

    async def news(self, symbols: list[str], start: datetime, max_pages: int = 4) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for group in chunks(symbols, 40):
            params: dict[str, Any] = {'symbols': ','.join(group), 'start': iso(start), 'limit': 50, 'sort': 'desc'}
            for _ in range(max_pages):
                r = await self.get(f'{self.cfg.apca_data_url}/v1beta1/news', params)
                out += r.get('news') or []
                if not r.get('next_page_token'):
                    break
                params['page_token'] = r['next_page_token']
        return out

    async def split_symbols(self, day: str) -> set[str]:
        """Symbols whose split takes effect on `day`: prior closes and volumes are not comparable that day."""
        r = await self.get(f'{self.cfg.apca_data_url}/v1/corporate-actions',
                           {'types': 'forward_split,reverse_split,unit_split', 'start': day, 'end': day, 'limit': 1000})
        out: set[str] = set()
        for group in (r.get('corporate_actions') or {}).values():
            for a in group:
                if a.get('ex_date', a.get('effective_date')) == day:
                    out |= {a[k] for k in ('symbol', 'old_symbol', 'new_symbol') if a.get(k)}
        return out
