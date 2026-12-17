"""Ticker news from several free sources, merged, de-duplicated and newest first; plus the economic calendar.

Sources (each optional and reported separately, so one outage never hides the rest):
  alpaca   Alpaca news API (already used for the catalyst score)          no extra key
  yahoo    Yahoo Finance headline RSS: many publishers                   no key
  finnhub  Finnhub company news (free plan: 60 requests a minute)       FINNHUB_API_KEY
  sec      SEC EDGAR 8-K / 6-K filings: the company's own announcements  SEC_USER_AGENT (the SEC requires a contact)
The calendar is Forex Factory's own weekly JSON feed: free and keyless, current week only, forecast and previous
values but no actuals. It is rate limited, so it is cached and fetched at most every 30 minutes.
"""
from __future__ import annotations

import asyncio
import logging
import re
import xml.etree.ElementTree as ET
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit

import httpx

from .config import Config

log = logging.getLogger(__name__)
YAHOO = 'https://feeds.finance.yahoo.com/rss/2.0/headline'
FINNHUB = 'https://finnhub.io/api/v1/company-news'
FINNHUB_GENERAL = 'https://finnhub.io/api/v1/news'
SEC_TICKERS = 'https://www.sec.gov/files/company_tickers.json'
SEC_FILINGS = 'https://data.sec.gov/submissions/CIK{cik:010d}.json'
CALENDAR = 'https://nfs.faireconomy.media/ff_calendar_thisweek.json'
DAYS, LIMIT, FRESH = 7, 60, timedelta(minutes=2)
CALENDAR_FRESH = timedelta(minutes=30)
PUBLISHERS = {'finance.yahoo.com': 'Yahoo Finance', 'fool.com': 'Motley Fool', 'stocktwits.com': 'Stocktwits',
              'reuters.com': 'Reuters', 'bloomberg.com': 'Bloomberg', 'cnbc.com': 'CNBC', 'barrons.com': "Barron's",
              'wsj.com': 'WSJ', 'marketwatch.com': 'MarketWatch', 'investors.com': "Investor's Business Daily",
              'seekingalpha.com': 'Seeking Alpha', 'benzinga.com': 'Benzinga', '247wallst.com': '24/7 Wall St',
              'zacks.com': 'Zacks', 'thestreet.com': 'TheStreet', 'businesswire.com': 'Business Wire',
              'prnewswire.com': 'PR Newswire', 'globenewswire.com': 'GlobeNewswire', 'investopedia.com': 'Investopedia'}
# 8-K item numbers, in words (SEC Form 8-K General Instructions)
ITEMS = {'1.01': 'Material agreement', '1.02': 'Agreement terminated', '1.03': 'Bankruptcy', '1.05': 'Cybersecurity incident',
         '2.01': 'Acquisition or disposal', '2.02': 'Results of operations', '2.03': 'New debt obligation',
         '2.04': 'Debt acceleration', '2.05': 'Restructuring costs', '2.06': 'Impairment', '3.01': 'Delisting notice',
         '3.02': 'Unregistered share sale', '3.03': 'Change to shareholder rights', '4.01': 'Auditor change',
         '4.02': 'Restated financials', '5.01': 'Change in control', '5.02': 'Director or officer change',
         '5.03': 'Charter or bylaw change', '5.07': 'Shareholder vote results', '7.01': 'Regulation FD disclosure',
         '8.01': 'Other events', '9.01': 'Financial statements and exhibits'}


def publisher(url: str) -> str:
    host = (urlsplit(url).hostname or '').removeprefix('www.')
    return next((v for k, v in PUBLISHERS.items() if host == k or host.endswith('.' + k)), host or 'Unknown')


def item(provider: str, id: str, headline: str, source: str, url: str | None, at: datetime, summary: str = '',
         kind: str = 'news') -> dict[str, Any]:
    text = re.sub(r'<[^>]+>', '', summary or '').strip()
    return {'id': f'{provider}:{id}', 'headline': headline.strip(), 'source': source, 'provider': provider, 'url': url or None,
            'published_at': at.astimezone(timezone.utc), 'summary': text[:400] or None, 'kind': kind}


# --- parsers (pure, so tests can feed them saved responses) ---
def parse_alpaca(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [item('alpaca', str(a['id']), a['headline'], a.get('source') or 'Alpaca', a.get('url'),
                 datetime.fromisoformat(a['created_at']), a.get('summary') or '') for a in rows]


def parse_yahoo(xml: str) -> list[dict[str, Any]]:
    out = []
    for i in ET.fromstring(xml).iter('item'):
        link, title, when = i.findtext('link') or '', i.findtext('title'), i.findtext('pubDate')
        if title and when:
            out.append(item('yahoo', i.findtext('guid') or link, title, publisher(link), link, parsedate_to_datetime(when),
                            i.findtext('description') or ''))
    return out


def parse_finnhub(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [item('finnhub', str(a['id']), a['headline'], a.get('source') or 'Finnhub', a.get('url'),
                 datetime.fromtimestamp(a['datetime'], timezone.utc), a.get('summary') or '') for a in rows if a.get('headline')]


def parse_sec(doc: dict[str, Any], cik: int, since: datetime) -> list[dict[str, Any]]:
    r = doc.get('filings', {}).get('recent', {})
    out = []
    for i, form in enumerate(r.get('form', [])):
        if form not in ('8-K', '8-K/A', '6-K', '6-K/A'):
            continue
        at = datetime.fromisoformat(r['acceptanceDateTime'][i].replace('Z', '+00:00'))
        if at < since:
            continue
        codes = [c.strip() for c in (r.get('items') or [''] * len(r['form']))[i].split(',') if c.strip()]
        what = '; '.join(ITEMS.get(c, f'Item {c}') for c in codes if c != '9.01') or 'Current report'
        acc = r['accessionNumber'][i]
        url = f'https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace("-", "")}/{r["primaryDocument"][i]}'
        out.append(item('sec', acc, f'{form} filed: {what}', 'SEC EDGAR', url, at, kind='filing'))
    return out


SUFFIX = re.compile(r'[,.]?\s+(inc|corp|corporation|co|company|ltd|limited|plc|holdings?|group|n\.?v|s\.?a|se|ag|lp|l\.p|'
                    r'trust|incorporated)\.?$', re.I)
COMMON = {'first', 'american', 'united', 'general', 'national', 'global', 'international', 'new', 'great', 'the', 'big',
          'north', 'south', 'east', 'west', 'western', 'eastern', 'energy', 'bank', 'royal', 'advanced', 'applied'}


def mentions(sym: str, name: str) -> Callable[[dict[str, Any]], bool]:
    """Whether an article is about this company: a filing, or a headline naming the ticker or the company.

    Ticker feeds also carry market roundups that only tag the stock; this keeps those out.
    """
    clean = name
    while (shorter := SUFFIX.sub('', clean).strip(' ,')) != clean:
        clean = shorter
    words = clean.split()
    key = ' '.join(words[:2] if words and words[0].lower() in COMMON else words[:1])  # "Jabil", "First Majestic"
    # Short tickers (F, AG) are real words, so they count only as "(AG)", "$AG" or "NYSE:AG".
    tick = re.compile(rf'(?<![\w$]){re.escape(sym)}(?!\w)' if len(sym) > 2 else rf'[($:]{re.escape(sym)}\b')
    names = [rf'\b{re.escape(n)}\b' for n in {clean, key} if len(n) >= 4]
    named = re.compile('|'.join(names) or r'(?!)', re.I)
    return lambda a: a['kind'] == 'filing' or bool(tick.search(a['headline']) or named.search(a['headline']))


def merge(groups: list[list[dict[str, Any]]], since: datetime, limit: int = LIMIT) -> list[dict[str, Any]]:
    """Newest first. The same story from two sources is shown once, keeping the earliest copy that has a link."""
    seen: dict[str, dict[str, Any]] = {}
    for a in sorted((a for g in groups for a in g if a['published_at'] >= since), key=lambda a: a['published_at']):
        key = re.sub(r'[^a-z0-9]', '', a['headline'].lower())[:70]
        if key and (key not in seen or (not seen[key]['url'] and a['url'])):
            seen[key] = a
    return sorted(seen.values(), key=lambda a: a['published_at'], reverse=True)[:limit]


def parse_calendar(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = [{'title': r['title'], 'country': r['country'], 'impact': r.get('impact') or 'Low',
            'at': datetime.fromisoformat(r['date']).astimezone(timezone.utc),
            'forecast': r.get('forecast') or None, 'previous': r.get('previous') or None} for r in rows]
    return sorted(out, key=lambda e: e['at'])


class NewsHub:
    def __init__(self, cfg: Config, alpaca: Callable[[str, datetime], Awaitable[list[dict[str, Any]]]],
                 transport: httpx.AsyncBaseTransport | None = None):
        self.cfg, self.alpaca = cfg, alpaca
        self.http = httpx.AsyncClient(timeout=10, transport=transport, follow_redirects=True,
                                      headers={'User-Agent': 'Mozilla/5.0 (compatible; stock-scanner)'})
        self._cache: dict[str, tuple[datetime, dict[str, Any]]] = {}
        self._ciks: dict[str, int] | None = None
        self.calendar_doc: dict[str, Any] | None = None

    async def close(self) -> None:
        await self.http.aclose()

    async def _get(self, url: str, **kw: Any) -> httpx.Response:
        r = await self.http.get(url, **kw)
        if r.status_code == 429:
            raise RuntimeError('rate limited, try again shortly')
        r.raise_for_status()
        return r

    async def _cik(self, sym: str) -> int | None:
        if self._ciks is None:
            r = await self._get(SEC_TICKERS, headers={'User-Agent': self.cfg.sec_user_agent})
            self._ciks = {v['ticker'].replace('-', '.'): int(v['cik_str']) for v in r.json().values()}
        return self._ciks.get(sym)

    async def for_symbol(self, sym: str, now: datetime, name: str = '') -> dict[str, Any]:
        if (hit := self._cache.get(sym)) and now - hit[0] < FRESH:
            return hit[1]
        since = now - timedelta(days=DAYS)
        finnhub_key = self.cfg.finnhub_api_key.get_secret_value()

        async def alpaca() -> list[dict[str, Any]]:
            return parse_alpaca(await self.alpaca(sym, since))

        async def yahoo() -> list[dict[str, Any]]:
            return parse_yahoo((await self._get(YAHOO, params={'s': sym, 'region': 'US', 'lang': 'en-US'})).text)

        async def finnhub() -> list[dict[str, Any]]:
            r = await self._get(FINNHUB, params={'symbol': sym, 'from': str(since.date()), 'to': str(now.date()),
                                                 'token': finnhub_key})
            return parse_finnhub(r.json())

        async def sec() -> list[dict[str, Any]]:
            cik = await self._cik(sym)
            if cik is None:
                return []
            r = await self._get(SEC_FILINGS.format(cik=cik), headers={'User-Agent': self.cfg.sec_user_agent})
            return parse_sec(r.json(), cik, since)
        jobs = {'alpaca': ('Alpaca', alpaca, ''), 'yahoo': ('Yahoo Finance', yahoo, ''),
                'finnhub': ('Finnhub', finnhub, '' if finnhub_key else 'Add a free FINNHUB_API_KEY to .env to include it'),
                'sec': ('SEC filings', sec, '' if self.cfg.sec_user_agent else 'Set SEC_USER_AGENT in .env to include 8-K filings')}
        if self.cfg.simulated:  # real headlines for simulated tickers would be misleading
            jobs = {k: (n, f, off or 'Not used with simulated data') if k != 'alpaca' else (n, f, off)
                    for k, (n, f, off) in jobs.items()}
        run = {k: asyncio.wait_for(fn(), 12) for k, (_, fn, off) in jobs.items() if not off}
        got = dict(zip(run, await asyncio.gather(*run.values(), return_exceptions=True)))
        about = mentions(sym, name)
        groups, sources = [], []
        for k, (label, _, off) in jobs.items():
            r = got.get(k)
            if off:
                sources.append({'name': label, 'state': 'off', 'detail': off, 'count': 0})
            elif isinstance(r, BaseException):
                why = 'timed out' if isinstance(r, TimeoutError) else str(r)[:160] or type(r).__name__
                log.warning('news source failed', extra={'source': k, 'symbol': sym, 'error': why})
                sources.append({'name': label, 'state': 'error', 'detail': why, 'count': 0})
            else:
                assert isinstance(r, list)
                r = [a for a in r if about(a)]
                groups.append(r)
                sources.append({'name': label, 'state': 'ok', 'detail': '', 'count': len([a for a in r if a['published_at'] >= since])})
        out = {'articles': merge(groups, since), 'sources': sources}
        if len(self._cache) > 200:
            self._cache.pop(min(self._cache, key=lambda k: self._cache[k][0]))
        self._cache[sym] = (now, out)
        return out

    async def market(self, now: datetime) -> dict[str, Any]:
        """General market headlines: Finnhub's curated feed (Reuters, CNBC and others) with a key, else Yahoo's S&P 500 feed."""
        if (hit := self._cache.get('^market')) and now - hit[0] < FRESH:
            return hit[1]
        key = self.cfg.finnhub_api_key.get_secret_value()
        if self.cfg.simulated:
            return {'articles': [], 'source': 'Off with simulated data'}
        try:
            if key:
                rows = parse_finnhub((await self._get(FINNHUB_GENERAL, params={'category': 'general', 'token': key})).json())
                source = 'Finnhub general news'
            else:
                rows = parse_yahoo((await self._get(YAHOO, params={'s': '^GSPC', 'region': 'US', 'lang': 'en-US'})).text)
                source = 'Yahoo Finance S&P 500 headlines'
        except (httpx.HTTPError, RuntimeError, ValueError, ET.ParseError) as e:
            log.warning('market news failed', extra={'error': str(e)[:160]})
            if hit:
                return hit[1]
            raise LookupError('Market news is unavailable right now') from e
        out = {'articles': merge([rows], now - timedelta(days=2), 30), 'source': source}
        self._cache['^market'] = (now, out)
        return out

    async def calendar(self, now: datetime, load: Callable[[], Awaitable[Any]], save: Callable[[Any], Awaitable[None]],
                       ) -> dict[str, Any]:
        """The week's events. A saved copy is used while fresh, and kept (marked stale) if a refresh fails."""
        doc = self.calendar_doc or await load()
        fetched = datetime.fromisoformat(doc['fetched_at']) if doc else None
        note = None
        if fetched is None or now - fetched >= CALENDAR_FRESH:
            try:
                rows = (await self._get(CALENDAR)).json()
                doc = {'fetched_at': now.isoformat(), 'rows': rows}
                await save(doc)
            except (httpx.HTTPError, RuntimeError, ValueError) as e:
                note = f'Could not refresh the calendar ({str(e)[:120] or type(e).__name__}); showing the last saved copy.'
                log.warning('calendar refresh failed', extra={'error': str(e)})
        self.calendar_doc = doc
        if not doc:
            raise LookupError(note or 'Economic calendar unavailable')
        return {'events': parse_calendar(doc['rows']), 'fetched_at': datetime.fromisoformat(doc['fetched_at']),
                'stale': note is not None, 'note': note,
                'source': 'Forex Factory weekly calendar feed (nfs.faireconomy.media). Current week; no actual values.'}
