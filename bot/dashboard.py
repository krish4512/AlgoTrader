"""Local dashboard: python bot/dashboard.py -> http://127.0.0.1:8000"""
import asyncio
import json
import os
import threading
import requests
from datetime import datetime, timedelta, timezone
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import websockets
from alpaca_trade_api.rest import REST

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SECRETS = os.path.join(ROOT, 'config/secrets.json')

PORT = int(os.environ.get('PORT', 8000))
SYMBOLS = ['BTC/USD', 'ETH/USD', 'SOL/USD']
STREAM = 'wss://stream.data.alpaca.markets/v1beta3/crypto/us'
prices = {s: {} for s in SYMBOLS}               # symbol -> {bid, ask, last, t}
trades = deque(maxlen=20)  # newest last
status = {'stream': 'connecting'}
candles = {s: deque(maxlen=60) for s in SYMBOLS}  # 1-minute OHLC
lock = threading.Lock()
positions = []  # open positions with TP/SL, polled from Alpaca
account = {}  # live balance, polled from Alpaca REST


def _tick(sym, px, t):
    """Fold a price into the current 1-minute candle."""
    c, m = candles[sym], t[:16]
    if c and c[-1]['t'] == m:
        c[-1].update(h=max(c[-1]['h'], px), l=min(c[-1]['l'], px), c=px)
    else:
        c.append({'t': m, 'o': px, 'h': px, 'l': px, 'c': px})


def _seed():
    """Load the last hour of 1-minute bars so charts aren't empty on start."""
    with open(SECRETS) as f:
        k = json.load(f)
    start = (datetime.now(timezone.utc) - timedelta(minutes=90)).strftime('%Y-%m-%dT%H:%M:%SZ')
    r = requests.get('https://data.alpaca.markets/v1beta3/crypto/us/bars',
                     params={'symbols': ','.join(SYMBOLS), 'timeframe': '1Min', 'start': start, 'limit': 1000},
                     headers={'APCA-API-KEY-ID': k['api_key'], 'APCA-API-SECRET-KEY': k['api_secret']}, timeout=10)
    r.raise_for_status()
    with lock:
        for sym, bars in r.json()['bars'].items():
            candles[sym].clear()
            for b in bars[-60:]:
                candles[sym].append({'t': b['t'][:16], 'o': b['o'], 'h': b['h'], 'l': b['l'], 'c': b['c']})


async def _stream():
    with open(SECRETS) as f:
        k = json.load(f)
    async with websockets.connect(STREAM) as ws:
        await ws.recv()
        await ws.send(json.dumps({'action': 'auth', 'key': k['api_key'], 'secret': k['api_secret']}))
        if 'authenticated' not in await ws.recv():
            raise RuntimeError('Alpaca auth failed')
        await ws.send(json.dumps({'action': 'subscribe', 'trades': SYMBOLS, 'quotes': SYMBOLS}))
        status['stream'] = 'live'
        async for raw in ws:
            with lock:
                for m in json.loads(raw):
                    sym = m.get('S')
                    if m['T'] == 'q':
                        p = prices.setdefault(sym, {})
                        p.update(bid=m['bp'], ask=m['ap'], t=m['t'])
                        if 'last' not in p:  # no trade yet: chart the mid price, same as the card
                            _tick(sym, (m['bp'] + m['ap']) / 2, m['t'])
                    elif m['T'] == 't':
                        prices.setdefault(sym, {}).update(last=m['p'], t=m['t'])
                        _tick(sym, m['p'], m['t'])
                        trades.append({'s': sym, 'p': m['p'], 'q': m['s'], 't': m['t'], 'side': m.get('tks')})


def _norm(sym):
    """Alpaca position symbols are 'BTCUSD'; the stream uses 'BTC/USD'."""
    n = sym[:-3] + '/' + sym[-3:]
    return n if n in SYMBOLS else sym


def _build_positions(pos, orders):
    """Attach TP/SL from open exit orders: sell limit = TP, sell stop = SL (reverse for shorts)."""
    flat = []
    for o in orders:  # bracket/OCO exit legs can arrive nested under the parent
        flat.append(o)
        flat.extend(o.get('legs') or [])
    live = [o for o in flat if o['status'] in ('new', 'accepted', 'held', 'partially_filled', 'pending_new')]
    out = []
    for p in pos:
        sym, long_ = _norm(p['symbol']), p['side'] == 'long'
        exits = [o for o in live if _norm(o['symbol']) == sym and o['side'] == ('sell' if long_ else 'buy')]
        tps = [float(o['limit_price']) for o in exits if o['type'] == 'limit' and o.get('limit_price')]
        sls = [float(o['stop_price']) for o in exits if o['type'] in ('stop', 'stop_limit') and o.get('stop_price')]
        out.append({'s': sym, 'side': p['side'], 'qty': abs(float(p['qty'])), 'entry': float(p['avg_entry_price']),
                    'px': float(p['current_price']), 'pl': float(p['unrealized_pl']),
                    'tp': (min(tps) if long_ else max(tps)) if tps else None,   # ponytail: nearest of several exits
                    'sl': (max(sls) if long_ else min(sls)) if sls else None})
    return out


def _account_forever():
    with open(SECRETS) as f:
        k = json.load(f)
    api = REST(k['api_key'], k['api_secret'], 'https://paper-api.alpaca.markets', api_version='v2')
    while True:  # 3s poll = 20 req/min, well under Alpaca's 200/min limit
        try:
            a = api.get_account()._raw
            account.update(equity=a['equity'], cash=a['cash'], buying_power=a['buying_power'],
                           pnl=float(a['equity']) - float(a['last_equity']), error=None)
            built = _build_positions([p._raw for p in api.list_positions()],
                                     [o._raw for o in api.list_orders(status='open', nested=True)])
            with lock:
                positions[:] = built
        except Exception as e:
            account['error'] = str(e)
        time.sleep(3)


def _stream_forever():
    try:
        _seed()
    except Exception as e:
        status['stream'] = f'no history ({e})'
    while True:  # reconnect on any drop
        try:
            asyncio.run(_stream())
        except Exception as e:
            status['stream'] = f'reconnecting ({e})'
        time.sleep(3)


PAGE = r"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>AlgoTrader</title>
<style>
:root{--panel:rgba(16,21,36,.78);--txt:#e8ecf6;--mut:#8591aa;--up:#2ee59d;--dn:#ff5d7a;--acc:#5b9dff}
*{box-sizing:border-box}
body{margin:0;height:100vh;display:flex;flex-direction:column;color:var(--txt);font:14px/1.4 system-ui,-apple-system,sans-serif;
  background:radial-gradient(1100px 600px at 8% -10%,#1b2a6b 0,transparent 60%),radial-gradient(900px 520px at 100% 0,#3a1a6b 0,transparent 55%),radial-gradient(800px 500px at 50% 120%,#0f3a4a 0,transparent 60%),#070a13;background-attachment:fixed}
header{display:flex;justify-content:space-between;align-items:center;gap:16px;padding:12px 24px;position:sticky;top:0;z-index:10;
  background:rgba(8,11,20,.82);backdrop-filter:blur(10px);border-bottom:1px solid rgba(91,157,255,.35);box-shadow:0 4px 30px rgba(91,157,255,.12)}
.brand{display:flex;align-items:center;gap:12px;font-size:1.3em;font-weight:800;letter-spacing:.02em;text-shadow:0 0 18px rgba(91,157,255,.6)}
.pill{font-size:.55em;font-weight:600;color:var(--mut);border:1px solid rgba(255,255,255,.14);border-radius:99px;padding:3px 10px;display:flex;align-items:center;gap:6px;text-shadow:none}
.dot{width:8px;height:8px;border-radius:50%;background:var(--mut)}.live .dot{background:var(--up);box-shadow:0 0 10px var(--up)}.live{color:var(--up)}
#bal{text-align:right;font-variant-numeric:tabular-nums;padding:6px 14px;border-radius:12px;border:1px solid rgba(46,229,157,.4);box-shadow:0 0 22px rgba(46,229,157,.18),inset 0 0 18px rgba(46,229,157,.06)}
#bal .e{font-size:1.5em;font-weight:800;line-height:1.1;text-shadow:0 0 14px rgba(46,229,157,.45)}#bal small{color:var(--mut)}
main{flex:1;min-height:0;overflow:auto;display:grid;grid-template-rows:auto minmax(200px,1fr) minmax(130px,auto);gap:20px;padding:20px 24px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:20px}
.glow{--c:#5b9dff;background:linear-gradient(160deg,rgba(255,255,255,.05),rgba(255,255,255,.01)),var(--panel);border-radius:16px;
  border:1px solid color-mix(in srgb,var(--c) 60%,transparent);
  box-shadow:0 0 26px color-mix(in srgb,var(--c) 30%,transparent),inset 0 0 40px color-mix(in srgb,var(--c) 7%,transparent);transition:box-shadow .25s}
.glow:hover{box-shadow:0 0 38px color-mix(in srgb,var(--c) 50%,transparent),inset 0 0 50px color-mix(in srgb,var(--c) 10%,transparent)}
.card{padding:16px 18px 12px}
.card .top{display:flex;justify-content:space-between;align-items:center;color:var(--mut)}
.card .top b{display:flex;align-items:center;color:var(--txt);font-size:1.1em}
.card .p{font-size:2.4em;font-weight:800;font-variant-numeric:tabular-nums;margin:6px 0 2px;transition:color .25s;text-shadow:0 0 20px color-mix(in srgb,var(--c) 45%,transparent)}
.sub{display:flex;justify-content:space-between;color:var(--mut);font-size:.88em;font-variant-numeric:tabular-nums}
svg{width:100%;height:170px;margin:10px 0 6px;display:block;border-radius:10px;background:rgba(0,0,0,.25)}
.up{color:var(--up)}.dn{color:var(--dn)}
.panel{display:flex;flex-direction:column;min-height:0;overflow:hidden}
.panel h2{margin:0;padding:12px 18px;font-size:.8em;letter-spacing:.1em;text-transform:uppercase;color:var(--acc);border-bottom:1px solid rgba(255,255,255,.08);text-shadow:0 0 10px rgba(91,157,255,.6)}
.body{flex:1;overflow:auto;padding:4px 18px 10px;font:13px/1.9 ui-monospace,Menlo,monospace;font-variant-numeric:tabular-nums}
.row{display:grid;grid-template-columns:120px 120px 1fr 1fr 70px;gap:8px;align-items:center;border-bottom:1px solid rgba(255,255,255,.05)}
.row.pr{grid-template-columns:1.2fr .7fr .8fr 1fr 1fr 1.6fr 1.3fr 1.3fr}
.pbody{max-height:240px}
.hd{padding:8px 18px 0;color:var(--mut);font-size:.72em;letter-spacing:.1em;text-transform:uppercase;border:0}
.row .sd{font-weight:800;text-shadow:0 0 10px currentColor}
.ico{display:inline-flex;align-items:center;justify-content:center;width:1.7em;height:1.7em;border-radius:50%;color:#fff;font-weight:700;font-size:.85em;margin-right:8px;box-shadow:0 0 12px currentColor}
.mut{color:var(--mut)}
.empty{color:var(--mut);padding:14px 0}
@media(max-width:900px){body{height:auto}.panel{height:340px}main{overflow:visible}}
</style>
<header>
  <div class=brand>AlgoTrader <span class=pill id=pill><span class=dot></span><span id=st>connecting</span></span></div>
  <div id=bal>loading balance...</div>
</header>
<main>
  <div class=cards id=cards></div>
  <div class="panel glow">
    <h2>Live trades</h2>
    <div class="row hd"><span>Time (UTC)</span><span>Coin</span><span>Price</span><span>Amount</span><span>Side</span></div>
    <div class=body id=feed><div class=empty>Waiting for trades (quiet markets can take a while)...</div></div>
  </div>
  <div class="panel glow" id=pos style="--c:#2ee59d">
    <h2>Open positions</h2>
    <div class="row pr hd"><span>Symbol</span><span>Side</span><span>Qty</span><span>Entry</span><span>Price</span><span>Live P&amp;L</span><span>Take profit</span><span>Stop loss</span></div>
    <div class="body pbody" id=plist><div class=empty>No open positions</div></div>
  </div>
</main>
<script>
const $=id=>document.getElementById(id);
const esc=s=>s.replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
const money=n=>Number(n).toLocaleString(undefined,{style:'currency',currency:'USD'});
const dec=p=>p<10?4:p<1000?3:2;
const fmt=p=>Number(p).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:dec(p)});
const first={}, prev={}, SLOTS=60;
const COIN={BTC:['\u20bf','#f7931a'],ETH:['\u039e','#627eea'],SOL:['\u25ce','#9945ff']};
const col=s=>(COIN[s.split('/')[0]]||['?','#5b9dff'])[1];
const icon=s=>{const [g,c]=COIN[s.split('/')[0]]||['?','#555'];return '<span class=ico style="background:'+c+';color:'+c+'"><span style="color:#fff">'+g+'</span></span>'};

function card(s){
  const id=s.replace('/','_'), el=document.createElement('div');
  el.className='card glow'; el.style.setProperty('--c',col(s));
  el.innerHTML='<div class=top><b>'+icon(s)+s+'</b><span id=c_'+id+'>--</span></div><div class=p id=p_'+id+'>waiting...</div>'+
    '<div class=sub><span id=b_'+id+'></span><span id=a_'+id+'></span></div>'+
    '<svg id=g_'+id+' viewBox="0 0 600 170" preserveAspectRatio="none"></svg>'+
    '<div class=sub><span id=lo_'+id+'></span><span>1-minute candles</span><span id=hi_'+id+'></span></div>';
  $('cards').appendChild(el);
}

function candles(id,list){
  if(!list.length)return;
  const W=600,H=170,P=10,slot=W/SLOTS,bw=slot*.62;
  const hi=Math.max(...list.map(c=>c.h)), lo=Math.min(...list.map(c=>c.l)), r=(hi-lo)||hi*.0005||1;
  const y=v=>P+(hi-v)/r*(H-2*P);
  let out='';
  for(let i=1;i<4;i++)out+='<line x1=0 x2='+W+' y1='+(H*i/4)+' y2='+(H*i/4)+' stroke="rgba(255,255,255,.06)" vector-effect="non-scaling-stroke" />';
  list.forEach((c,i)=>{
    const x=(SLOTS-list.length+i)*slot+slot/2, up=c.c>=c.o, k=up?'#2ee59d':'#ff5d7a';
    const top=y(Math.max(c.o,c.c)), h=Math.max(Math.abs(y(c.o)-y(c.c)),1.5);
    out+='<line x1='+x+' x2='+x+' y1='+y(c.h)+' y2='+y(c.l)+' stroke="'+k+'" stroke-width=1.3 vector-effect="non-scaling-stroke" />'+
         '<rect x='+(x-bw/2)+' y='+top+' width='+bw+' height='+h+' fill="'+k+'" />';
  });
  const last=list[list.length-1], ly=y(last.c);
  out+='<line x1=0 x2='+W+' y1='+ly+' y2='+ly+' stroke="'+(last.c>=last.o?'#2ee59d':'#ff5d7a')+'" stroke-dasharray="4 4" opacity=.6 vector-effect="non-scaling-stroke" />';
  $('g_'+id).innerHTML=out;
  $('lo_'+id).textContent='Low $'+fmt(lo); $('hi_'+id).textContent='High $'+fmt(hi);
}

async function live(){
  try{
    const d=await (await fetch('/api/live')).json();
    $('st').textContent=d.status; $('pill').className='pill '+(d.status=='live'?'live':'');
    for(const [s,p] of Object.entries(d.prices).sort()){
      const id=s.replace('/','_');
      if(!$('p_'+id))card(s);
      const px=p.last??(p.bid!=null?(p.bid+p.ask)/2:null);
      if(px==null)continue;
      first[s]??=px;
      const el=$('p_'+id);
      el.textContent='$'+fmt(px);
      if(prev[s]!=null&&px!=prev[s])el.className='p '+(px>prev[s]?'up':'dn');
      prev[s]=px;
      const ch=(px/first[s]-1)*100;
      $('c_'+id).innerHTML='<span class="'+(ch>=0?'up':'dn')+'">'+(ch>=0?'+':'')+ch.toFixed(3)+'%</span> since opened';
      $('b_'+id).textContent='bid '+fmt(p.bid??px); $('a_'+id).textContent='ask '+fmt(p.ask??px);
      candles(id,d.candles[s]||[]);
    }
    const a=d.account;
    $('bal').innerHTML=a.equity==null?(a.error?'balance error: '+esc(a.error):'loading balance...'):
      '<small>ACCOUNT EQUITY</small><div class=e>'+money(a.equity)+'</div><small>cash '+money(a.cash)+' &middot; buying power '+money(a.buying_power)+
      ' &middot; today <span class="'+(a.pnl>=0?'up':'dn')+'">'+(a.pnl>=0?'+':'')+money(a.pnl)+'</span></small>';
    $('plist').innerHTML=d.positions.length?d.positions.map(p=>{
      const px=prev[p.s]??p.px, sgn=p.side=='long'?1:-1, pl=(px-p.entry)*p.qty*sgn, pct=pl/(p.entry*p.qty)*100, c=pl>=0?'up':'dn';
      const lvl=v=>v==null?'<span class=mut>not set</span>':'$'+fmt(v)+' <small class=mut>('+((v/px-1)*100>=0?'+':'')+((v/px-1)*100).toFixed(2)+'%)</small>';
      return '<div class="row pr"><span>'+icon(p.s)+p.s.split('/')[0]+'</span><span class="'+(sgn>0?'up':'dn')+'">'+p.side.toUpperCase()+'</span><span>'+p.qty+'</span><span>$'+fmt(p.entry)+'</span><span>$'+fmt(px)+
        '</span><span class="sd '+c+'">'+(pl>=0?'+':'-')+money(Math.abs(pl))+' ('+(pct>=0?'+':'')+pct.toFixed(2)+'%)</span><span class=up>'+lvl(p.tp)+'</span><span class=dn>'+lvl(p.sl)+'</span></div>';}).join(''):
      '<div class=empty>No open positions</div>';
    if(d.trades.length)$('feed').innerHTML=d.trades.slice().reverse().map(t=>
      '<div class=row><span>'+t.t.slice(11,23)+'</span><span>'+icon(t.s)+t.s.split('/')[0]+'</span><span class="'+(t.side=='B'?'up':t.side=='S'?'dn':'')+'">$'+fmt(t.p)+'</span><span>'+t.q+'</span><span class="sd '+(t.side=='B'?'up':'dn')+'">'+(t.side=='B'?'Buy':t.side=='S'?'Sell':'')+'</span></div>').join('');
  }catch(e){$('st').textContent='server unreachable';$('pill').className='pill'}
  setTimeout(live,100);
}
live();
</script>
"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/api/live':
            with lock:
                snap = {'prices': dict(prices), 'trades': list(trades), 'status': status['stream'], 'account': dict(account),
                        'candles': {k: list(v) for k, v in candles.items()}, 'positions': list(positions)}
            body, kind = json.dumps(snap).encode(), 'application/json'
        elif self.path == '/':
            body, kind = PAGE.encode(), 'text/html'
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header('Content-Type', kind + '; charset=utf-8')
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


if __name__ == '__main__':
    threading.Thread(target=_stream_forever, daemon=True).start()
    threading.Thread(target=_account_forever, daemon=True).start()
    print(f'Dashboard on http://127.0.0.1:{PORT}')
    ThreadingHTTPServer(('127.0.0.1', PORT), Handler).serve_forever()
