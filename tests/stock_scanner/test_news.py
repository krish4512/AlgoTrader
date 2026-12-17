import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from scanner import news
from scanner.config import Config

NOW = datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc)
RSS = """<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Chewy (CHWY) Gets 28% Boost</title><link>https://finance.yahoo.com/a/1</link><guid>g1</guid>
<description>&lt;p&gt;Shares jumped.&lt;/p&gt;</description><pubDate>Wed, 09 Dec 2026 23:27:22 +0000</pubDate></item>
<item><title>Chewy Raises Full-Year Sales Outlook and Authorizes $1.25 Billion Share Buyback</title>
<link>https://www.fool.com/b</link><guid>g2</guid><pubDate>Wed, 09 Dec 2026 19:10:00 +0000</pubDate></item>
<item><title>Old story</title><link>https://www.reuters.com/c</link><pubDate>Mon, 23 Nov 2026 10:00:00 +0000</pubDate></item>
</channel></rss>"""
ALPACA = [{'id': 7, 'headline': 'Chewy Raises Full-Year Sales Outlook and Authorizes $1.25 Billion Share Buyback',
           'source': 'fiscal.ai', 'url': 'https://x/7', 'created_at': '2026-12-09T19:03:36Z', 'summary': ''}]
FINNHUB = [{'id': 9, 'headline': 'Analyst lifts Chewy target', 'source': 'Benzinga', 'url': 'https://b/9',
            'datetime': int(datetime(2026, 12, 10, 12, tzinfo=timezone.utc).timestamp()), 'summary': 'Up 10%'}]
SEC = {'filings': {'recent': {'form': ['8-K', '10-Q', '8-K'], 'accessionNumber': ['0001-26-000001', 'x', '0001-26-000002'],
                              'acceptanceDateTime': ['2026-12-09T16:05:00.000Z', '2026-12-09T16:00:00.000Z',
                                                     '2026-10-01T16:00:00.000Z'],
                              'primaryDocument': ['a.htm', 'q.htm', 'b.htm'], 'items': ['2.02,9.01', '', '5.02']}}}
FF = [{'title': 'CPI m/m', 'country': 'USD', 'date': '2026-12-10T08:30:00-05:00', 'impact': 'High', 'forecast': '0.2%',
       'previous': ''}, {'title': 'Bank Holiday', 'country': 'JPY', 'date': '2026-12-07T00:00:00-05:00', 'impact': 'Holiday'}]


def test_parsers():
    y = news.parse_yahoo(RSS)
    assert [a['source'] for a in y] == ['Yahoo Finance', 'Motley Fool', 'Reuters'] and y[0]['summary'] == 'Shares jumped.'
    assert y[0]['published_at'] == datetime(2026, 12, 9, 23, 27, 22, tzinfo=timezone.utc)
    s = news.parse_sec(SEC, 1766502, NOW - timedelta(days=7))
    assert [a['headline'] for a in s] == ['8-K filed: Results of operations'] and s[0]['kind'] == 'filing'
    assert s[0]['url'] == 'https://www.sec.gov/Archives/edgar/data/1766502/000126000001/a.htm'
    assert news.parse_finnhub(FINNHUB)[0]['source'] == 'Benzinga'
    cal = news.parse_calendar(FF)
    assert [e['title'] for e in cal] == ['Bank Holiday', 'CPI m/m']
    assert cal[1]['at'] == datetime(2026, 12, 10, 13, 30, tzinfo=timezone.utc) and cal[1]['previous'] is None


def test_merge_dedupes_and_keeps_window():
    out = news.merge([news.parse_alpaca(ALPACA), news.parse_yahoo(RSS)], NOW - timedelta(days=7))
    assert [a['provider'] for a in out] == ['yahoo', 'alpaca']  # the buyback story once, from the earlier source
    assert all(a['headline'] != 'Old story' for a in out)


def test_only_articles_about_the_company_are_kept():
    about = news.mentions('JBL', 'Jabil Inc.')
    keep = ['Jabil Soars 22% on Blowout Guidance', 'JBL Q1 Earnings Beat', 'Credo Soars 8% as Jabil Sees AI Revenue']
    drop = ['Nasdaq Surges Over 300 Points As Chip Stocks Gain', 'US Stock Market Today: S&P 500 Futures Climb', 'JBLX rallies']
    assert all(about({'kind': 'news', 'headline': h}) for h in keep)
    assert not any(about({'kind': 'news', 'headline': h}) for h in drop)
    assert about({'kind': 'filing', 'headline': '8-K filed: Other events'})
    short = news.mentions('AG', 'First Majestic Silver Corp')  # a two-letter ticker is also a word
    assert not short({'kind': 'news', 'headline': 'Siemens AG rallies'})
    assert short({'kind': 'news', 'headline': 'Silver miner (AG) jumps'})
    assert short({'kind': 'news', 'headline': 'First Majestic jumps'})


async def test_market_news_uses_finnhub_general_with_a_key_and_yahoo_without():
    seen = []

    def handler(r):
        seen.append((r.url.host, r.url.path, r.url.params.get('s') or r.url.params.get('category')))
        return httpx.Response(200, json=FINNHUB) if r.url.host == 'finnhub.io' else httpx.Response(200, text=RSS)
    h = hub(handler, finnhub_api_key='FKEY')
    assert [a['headline'] for a in (await h.market(NOW))['articles']] == ['Analyst lifts Chewy target']
    await h.market(NOW + timedelta(seconds=30))
    assert seen == [('finnhub.io', '/api/v1/news', 'general')]  # second call cached
    await h.close()
    h = hub(handler)
    assert (await h.market(NOW))['source'].startswith('Yahoo') and seen[-1][2] == '^GSPC'
    await h.close()


def hub(handler, **cfg):
    async def alpaca(sym, since):
        if cfg.pop('alpaca_down', False):
            raise RuntimeError('alpaca down')
        return ALPACA
    c = Config(_env_file=None, **cfg)
    return news.NewsHub(c, alpaca, httpx.MockTransport(handler))


async def test_sources_are_optional_and_failures_are_isolated():
    calls = []

    def handler(r):
        calls.append(r.url.host)
        if r.url.host == 'feeds.finance.yahoo.com':
            return httpx.Response(503)
        if r.url.host == 'finnhub.io':
            assert r.url.params['token'] == 'FKEY'
            return httpx.Response(200, json=FINNHUB)
        if r.url.path.endswith('company_tickers.json'):
            assert r.headers['user-agent'] == 'Me me@x.com'
            return httpx.Response(200, json={'0': {'cik_str': 1766502, 'ticker': 'CHWY'}})
        return httpx.Response(200, json=SEC)
    h = hub(handler, finnhub_api_key='FKEY', sec_user_agent='Me me@x.com')
    r = await h.for_symbol('CHWY', NOW, 'Chewy, Inc.')
    state = {s['name']: s['state'] for s in r['sources']}
    assert state == {'Alpaca': 'ok', 'Yahoo Finance': 'error', 'Finnhub': 'ok', 'SEC filings': 'ok'}
    assert {a['provider'] for a in r['articles']} == {'alpaca', 'finnhub', 'sec'}
    n = len(calls)
    await h.for_symbol('CHWY', NOW + timedelta(seconds=30))
    assert len(calls) == n  # cached
    await h.close()


async def test_keyless_sources_only_by_default():
    hosts = []

    def handler(r):
        hosts.append(r.url.host)
        return httpx.Response(200, text=RSS)
    h = hub(handler)
    r = await h.for_symbol('CHWY', NOW)
    assert set(hosts) == {'feeds.finance.yahoo.com'}
    assert [s['state'] for s in r['sources']] == ['ok', 'ok', 'off', 'off']
    await h.close()


async def test_calendar_is_cached_and_survives_outages():
    saved, calls = {}, []

    def handler(r):
        calls.append(1)
        return httpx.Response(200, json=FF) if len(calls) == 1 else httpx.Response(429)

    async def load():
        return saved.get('d')

    async def save(d):
        saved['d'] = json.loads(json.dumps(d))
    h = hub(handler)
    a = await h.calendar(NOW, load, save)
    assert len(a['events']) == 2 and not a['stale']
    await h.calendar(NOW + timedelta(minutes=10), load, save)
    assert len(calls) == 1
    h.calendar_doc = None  # as after a restart
    b = await h.calendar(NOW + timedelta(hours=1), load, save)
    assert b['stale'] and 'rate limited' in b['note'] and len(b['events']) == 2
    with pytest.raises(LookupError):
        await hub(lambda r: httpx.Response(500)).calendar(NOW, lambda: _none(), save)
    await h.close()


async def _none():
    return None


def test_finnhub_key_is_scrubbed_from_logs(monkeypatch):
    import scanner.api
    seen = {}
    monkeypatch.setattr(scanner.api.logs, 'setup', lambda level, secrets: seen.setdefault('s', secrets))
    scanner.api.create_app(Config(_env_file=None, finnhub_api_key='FKEY'))
    assert 'FKEY' in seen['s']
