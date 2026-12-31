#!/usr/bin/env python3
"""Mobile BTC 15-minute tracker dashboard for Kalshi BRTI.

Install: python -m pip install aiohttp websockets cryptography
Run:     python btc15m_mobile.py YOUR_KALSHI_KEY_ID /path/to/private_key.pem
Open:    http://YOUR_SERVER_IP:8080 on your iPhone (same network),
         or use a secure tunnel/HTTPS host for access away from home.

Read-only: this app does not place trades. Keep your private key on the server.
"""
import argparse
import asyncio
import base64
import json
import time
import urllib.request
from datetime import datetime, timezone

from aiohttp import web
import websockets
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

WS_PATH = "/trade-api/ws/v2"
WS_URL = "wss://external-api-ws.kalshi.com" + WS_PATH
MARKETS_URL = ("https://api.elections.kalshi.com/trade-api/v2/markets"
               "?series_ticker=KXBTC15M&status=open")

HTML = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><meta name="theme-color" content="#090d16"><title>BTC15M Live</title>
<style>
:root{color-scheme:dark;--bg:#090d16;--panel:#111827;--muted:#8b98ad;--line:#263247;--green:#31d69a;--red:#ff667a;--blue:#75a7ff;--white:#f4f7fb}*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at 50% -20%,#1a2b46 0,transparent 55%),var(--bg);color:var(--white);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;padding:env(safe-area-inset-top) 16px calc(22px + env(safe-area-inset-bottom));max-width:720px;margin-inline:auto}.top{display:flex;align-items:center;justify-content:space-between;padding:18px 2px 16px}.brand{font-size:13px;letter-spacing:1.7px;font-weight:800}.sub{font-size:11px;color:var(--muted);margin-top:5px}.status{font-size:11px;font-weight:800;border:1px solid var(--line);border-radius:99px;padding:7px 10px;color:var(--muted)}.status.live{color:var(--green);border-color:#24684f;background:#10251f}.status.bad{color:var(--red);border-color:#713344;background:#29151d}.card{background:linear-gradient(145deg,rgba(22,32,49,.97),rgba(14,21,34,.97));border:1px solid var(--line);border-radius:20px;padding:19px;margin-bottom:13px;box-shadow:0 12px 35px #0003}.eyebrow{color:var(--muted);font-size:11px;font-weight:750;letter-spacing:1.2px}.price{font-size:clamp(36px,11vw,54px);font-weight:800;letter-spacing:-2px;margin:8px 0 2px;font-variant-numeric:tabular-nums}.change{font-size:13px;color:var(--muted)}.grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}.metric{background:#0b1220;border:1px solid #202d42;border-radius:15px;padding:15px;min-width:0}.value{font-size:clamp(20px,6vw,27px);font-weight:800;margin-top:9px;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}.green{color:var(--green)}.red{color:var(--red)}.muted{color:var(--muted)}.timer{font-size:36px;letter-spacing:1px}.bar{height:8px;background:#263247;border-radius:20px;overflow:hidden;margin:15px 0 8px}.fill{height:100%;width:0;background:linear-gradient(90deg,#438bff,#31d69a);border-radius:20px;transition:width .4s}.ends{display:flex;justify-content:space-between;color:var(--muted);font-size:10px}.direction{display:flex;justify-content:space-between;align-items:center}.pill{font-size:12px;font-weight:800;border-radius:9px;padding:8px 11px;background:#18243a;color:var(--muted)}.pill.up{background:#103326;color:var(--green)}.pill.down{background:#351923;color:var(--red)}.feed{font-family:ui-monospace,SFMono-Regular,monospace;font-size:11px;line-height:1.8;color:#a9b7ca;max-height:130px;overflow:auto}.feed div{border-bottom:1px solid #202b3d;padding:3px 0}.foot{text-align:center;color:#68758a;font-size:10px;line-height:1.6;padding:8px 12px}.small{font-size:12px;color:var(--muted);line-height:1.5}.target-note{font-size:11px;color:var(--muted);margin-top:7px}@media(min-width:560px){body{padding-top:25px}.card{padding:22px}}
</style></head><body>
<header class="top"><div><div class="brand">BTC <span style="color:var(--blue)">15M</span> TRACKER</div><div class="sub">KALSHI · BRTI REFERENCE FEED</div></div><div id="status" class="status">CONNECTING</div></header>
<section class="card"><div class="eyebrow">LIVE BITCOIN PRICE</div><div id="price" class="price">—</div><div id="priceTime" class="change">Waiting for market data…</div></section>
<section class="card"><div class="grid"><div class="metric"><div class="eyebrow">TIME LEFT</div><div id="timer" class="value timer">--:--</div></div><div class="metric"><div class="eyebrow">MARKET TARGET</div><div id="target" class="value">—</div><div id="targetType" class="target-note">Waiting for target</div></div><div class="metric"><div class="eyebrow">PRICE GAP</div><div id="gap" class="value">—</div></div><div class="metric"><div class="eyebrow">DIRECTION VS TARGET</div><div class="value"><span id="direction" class="pill">WAITING</span></div></div></div><div class="bar"><div id="progress" class="fill"></div></div><div class="ends"><span>15-minute window</span><span id="windowEnd">—</span></div></section>
<section class="card"><div class="eyebrow">FINAL 60-SECOND AVERAGE</div><div id="average" class="value">Not in final minute</div><div id="averageNote" class="small">The feed's rolling final-minute average will appear here when available.</div></section>
<section class="card"><div class="direction"><div><div class="eyebrow">DATA CONNECTION</div><div id="connectionDetail" class="small" style="margin-top:7px">Starting feed…</div></div><div id="lag" class="pill">LAG —</div></div></section>
<section class="card"><div class="eyebrow" style="margin-bottom:10px">RECENT UPDATES</div><div id="feed" class="feed">No updates yet.</div></section>
<div class="foot">Read-only market monitor · Not a trade signal or financial advice.<br>Keep this page open while the tracker server is running.</div>
<script>
const $=id=>document.getElementById(id);let last=null;const fmt=n=>Number(n).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});function addFeed(s){const f=$('feed');if(f.textContent==='No updates yet.')f.textContent='';const d=document.createElement('div');d.textContent=s;f.prepend(d);while(f.children.length>7)f.lastChild.remove()}
function render(d){last=d;$('price').textContent=d.price==null?'—':'$'+fmt(d.price);$('priceTime').textContent=d.time_label||'Waiting for market data';$('timer').textContent=d.time_left||'--:--';$('target').textContent=d.target==null?'—':'$'+fmt(d.target);$('targetType').textContent=d.target_source||'Waiting for target';$('gap').textContent=d.gap==null?'—':(d.gap>=0?'+':'')+'$'+fmt(d.gap);$('gap').className='value '+(d.gap==null?'':d.gap>=0?'green':'red');$('direction').textContent=d.direction||'WAITING';$('direction').className='pill '+(d.direction==='UP'?'up':d.direction==='DOWN'?'down':'');$('progress').style.width=(d.progress||0)+'%';$('windowEnd').textContent=d.window_end||'—';$('average').textContent=d.average==null?'Not in final minute':'$'+fmt(d.average);$('averageNote').textContent=d.average_note||'The feed average appears during the final 60 seconds.';$('lag').textContent=d.lag==null?'LAG —':'LAG '+d.lag.toFixed(1)+'s';$('connectionDetail').textContent=d.detail||'Receiving live BRTI updates';if(d.price!=null)addFeed((d.time_label||'')+' · $'+fmt(d.price)+(d.gap==null?'':' · gap '+(d.gap>=0?'+':'')+fmt(d.gap)));}
function connect(){const proto=location.protocol==='https:'?'wss':'ws';const ws=new WebSocket(proto+'://'+location.host+'/live');ws.onopen=()=>{$('status').textContent='CONNECTED';$('status').className='status live'};ws.onmessage=e=>{const d=JSON.parse(e.data);render(d);if(d.connection==='live'){$('status').textContent='LIVE';$('status').className='status live'}else{$('status').textContent=d.connection||'WAITING';$('status').className='status bad'}};ws.onclose=()=>{$('status').textContent='RECONNECTING';$('status').className='status bad';$('connectionDetail').textContent='Dashboard connection lost; retrying…';setTimeout(connect,2000)};ws.onerror=()=>ws.close()}
connect();setInterval(()=>{if(last&&last.received_at){const age=(Date.now()/1000)-last.received_at;if(age>8){$('status').textContent='STALE DATA';$('status').className='status bad';$('connectionDetail').textContent='No fresh price update. Treat displayed values as stale.'}}},1000);
</script></body></html>'''

class Tracker:
    def __init__(self, key_id, key):
        self.key_id, self.key = key_id, key
        self.clients = set()
        self.official, self.estimate = {}, {}
        self.lookup = None
        self.tried = 0.0
        self.latest = {"connection": "STARTING", "detail": "Connecting to Kalshi…"}

    def auth_headers(self):
        ts = str(int(time.time() * 1000))
        sig = self.key.sign((ts + "GET" + WS_PATH).encode(),
            padding.PSS(mgf=padding.MGF1(hashes.SHA256()),
                        salt_length=padding.PSS.DIGEST_LENGTH), hashes.SHA256())
        return {"KALSHI-ACCESS-KEY": self.key_id,
                "KALSHI-ACCESS-TIMESTAMP": ts,
                "KALSHI-ACCESS-SIGNATURE": base64.b64encode(sig).decode()}

    async def fetch_target(self, close):
        try:
            def fetch():
                with urllib.request.urlopen(MARKETS_URL, timeout=8) as r:
                    return json.load(r).get("markets", [])
            markets = await asyncio.to_thread(fetch)
            for m in markets:
                end = datetime.fromisoformat(m["close_time"].replace("Z", "+00:00"))
                if abs(end.timestamp() - close) < 60 and m.get("floor_strike"):
                    self.official[close] = float(m["floor_strike"])
                    return
        except Exception as e:
            self.latest["detail"] = "Target lookup unavailable: " + str(e)[:100]

    def want_target(self, close):
        busy = self.lookup and not self.lookup.done()
        if close in self.official or busy or time.time() - self.tried < 3:
            return
        self.tried = time.time()
        self.lookup = asyncio.create_task(self.fetch_target(close))

    async def broadcast(self, data):
        self.latest = data
        dead = []
        payload = json.dumps(data)
        for ws in self.clients:
            try: await ws.send_str(payload)
            except Exception: dead.append(ws)
        for ws in dead: self.clients.discard(ws)

    async def show(self, msg):
        # Kalshi sends the upstream CF Benchmarks frame in msg["data"]
        # as a JSON-encoded STRING, not as a nested Python object.
        raw_frame = msg.get("data")
        if isinstance(raw_frame, str):
            data = json.loads(raw_frame)
        elif isinstance(raw_frame, dict):
            data = raw_frame
        else:
            raise ValueError("Unexpected CF Benchmarks data format")

        stamp = int(data["time"]) / 1000
        price = float(data["value"])
        now = time.time()
        close = ((int(stamp) - 1) // 900 + 1) * 900
        left = max(0, int(close - stamp))
        self.want_target(close)
        target = self.official.get(close, self.estimate.get(close))
        source = "OFFICIAL KALSHI TARGET" if close in self.official else ("ESTIMATED · PREVIOUS AVG" if target is not None else "LOOKING UP TARGET…")
        gap = price - target if target is not None else None
        direction = ("UP" if gap >= 0 else "DOWN") if gap is not None else "WAITING"
        final = msg.get("last_60s_windowed_average_15min")
        average = None
        if isinstance(final, dict) and final.get("value") is not None and left < 60:
            average = float(final["value"])
        avg_note = ""
        if average is not None and target is not None and left > 0:
            need = (60 * target - average * (60 - left)) / left
            avg_note = f"Average so far is {average-target:+,.2f} vs target. Remaining {left}s needs avg ${need:,.2f}."
        elif average is not None and left == 0:
            avg_note = "Window complete. Result is an estimate based on the feed average."
            self.estimate[close + 900] = round(average, 2)
        local = datetime.fromtimestamp(stamp).astimezone()
        payload = {
            "connection": "LIVE", "detail": "Receiving live BRTI benchmark updates",
            "price": price, "time_label": local.strftime("%I:%M:%S %p").lstrip("0"),
            "time_left": f"{left//60:02d}:{left%60:02d}", "target": target,
            "target_source": source, "gap": gap, "direction": direction,
            "progress": max(0, min(100, (900-left)/9)),
            "window_end": datetime.fromtimestamp(close).astimezone().strftime("%I:%M %p"),
            "average": average, "average_note": avg_note,
            "lag": max(0, now-stamp), "received_at": now
        }
        await self.broadcast(payload)

    async def run_feed(self):
        while True:
            try:
                await self.broadcast({**self.latest, "connection": "CONNECTING", "detail": "Connecting to Kalshi benchmark feed…"})
                async with websockets.connect(WS_URL, additional_headers=self.auth_headers(), ping_interval=20, ping_timeout=20) as ws:
                    await ws.send(json.dumps({"id": 1, "cmd": "subscribe", "params": {"channels": ["cfbenchmarks_value"], "index_ids": ["BRTI"]}}))
                    await self.broadcast({**self.latest, "connection": "WAITING", "detail": "Connected; waiting for first BRTI update…"})
                    while True:
                        raw = await asyncio.wait_for(ws.recv(), timeout=12)
                        m = json.loads(raw)
                        if m.get("type") == "cfbenchmarks_value":
                            await self.show(m["msg"])
                        elif m.get("type") == "error":
                            raise RuntimeError("Kalshi error: " + str(m.get("msg")))
            except asyncio.CancelledError:
                raise
            except Exception as e:
                await self.broadcast({**self.latest, "connection": "RECONNECTING", "detail": "Feed interrupted: " + str(e)[:130] + " · retrying in 3s"})
                await asyncio.sleep(3)

async def index(_):
    return web.Response(text=HTML, content_type="text/html")

async def live(request):
    ws = web.WebSocketResponse(heartbeat=25)
    await ws.prepare(request)
    tracker = request.app["tracker"]
    tracker.clients.add(ws)
    await ws.send_str(json.dumps(tracker.latest))
    try:
        async for _ in ws: pass
    finally:
        tracker.clients.discard(ws)
    return ws

async def startup(app):
    app["feed_task"] = asyncio.create_task(app["tracker"].run_feed())
async def cleanup(app):
    app["feed_task"].cancel()
    try: await app["feed_task"]
    except asyncio.CancelledError: pass

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("key_id", help="Kalshi API key ID")
    p.add_argument("private_key", help="Path to Kalshi RSA private key PEM")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8080)
    args = p.parse_args()
    with open(args.private_key, "rb") as f:
        key = serialization.load_pem_private_key(f.read(), password=None)
    app = web.Application()
    app["tracker"] = Tracker(args.key_id, key)
    app.router.add_get("/", index)
    app.router.add_get("/live", live)
    app.on_startup.append(startup)
    app.on_cleanup.append(cleanup)
    print(f"Dashboard server starting at http://{args.host}:{args.port}")
    web.run_app(app, host=args.host, port=args.port)

if __name__ == "__main__":
    main()
