"""
dashboard/api.py — FastAPI backend for the Polymarket live dashboard.

Serves the dark live trading UI and exposes WebSocket + REST endpoints
so the frontend updates in real time (BTC price, oracle drift, positions,
trade log, P&L curve).

Runs alongside main.py in the same process via asyncio.
"""

import asyncio
import json
import logging
import time
from typing import Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware

log = logging.getLogger("Dashboard")

app = FastAPI(title="Polymarket Live Dashboard")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

# ── Shared state (injected from main.py at startup) ───────────────────────────
_feed = None       # BTCPriceFeed
_oracle = None     # OracleMonitor
_strategy = None   # LatencyArbStrategy

# Trade log ring buffer (last 100 trades for execution log)
_trade_log: list[dict] = []
_connected_ws: list[WebSocket] = []

# P&L curve: list of {ts, bankroll}
_pnl_curve: list[dict] = []
_bankroll_history: list[dict] = []


def inject_state(feed, oracle, strategy):
    global _feed, _oracle, _strategy
    _feed = feed
    _oracle = oracle
    _strategy = strategy


def log_trade(trade: dict):
    """Called by strategy.py when a trade is placed."""
    _trade_log.insert(0, {**trade, "ts": time.time()})
    if len(_trade_log) > 200:
        _trade_log.pop()


async def broadcast(data: dict):
    """Push a JSON message to all connected WebSocket clients."""
    if not _connected_ws:
        return
    msg = json.dumps(data)
    dead = []
    for ws in _connected_ws:
        try:
            await ws.send_text(msg)
        except Exception:
            dead.append(ws)
    for ws in dead:
        _connected_ws.remove(ws)


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    _connected_ws.append(ws)
    log.info("WS client connected (%d total)", len(_connected_ws))
    try:
        while True:
            await ws.receive_text()  # Keep alive
    except WebSocketDisconnect:
        _connected_ws.remove(ws)
        log.info("WS client disconnected")


@app.get("/api/state")
async def get_state():
    """Full dashboard state snapshot."""
    if not _feed or not _oracle or not _strategy:
        return {"ok": False, "error": "Bot not initialized"}

    btc = _feed.latest_price()
    momentum = _feed.momentum_pct()
    status = _strategy.status()
    markets = []
    for m in _oracle.get_markets():
        oracle_px = _oracle.get_oracle_price(m.condition_id)
        staleness = _oracle.oracle_staleness(m.condition_id)
        drift = (btc - oracle_px) / oracle_px * 100 if oracle_px > 0 else 0
        markets.append({
            "condition_id": m.condition_id[:12],
            "question": m.question[:70],
            "minutes_to_resolve": round(m.minutes_to_resolve(), 1),
            "liquidity": round(m.liquidity, 2),
            "oracle_price": round(oracle_px, 2),
            "oracle_staleness_s": round(staleness, 1),
            "drift_pct": round(drift, 4),
            "has_position": m.condition_id in _strategy._positions,
        })

    return {
        "ok": True,
        "btc_price": round(btc, 2),
        "btc_age_s": round(_feed.price_age_secs(), 2),
        "momentum_pct": round(momentum, 4),
        "markets": markets,
        "positions": status["positions"],
        "trade_count": status["trade_count"],
        "total_risked_usdc": status["total_risked_usdc"],
        "trade_log": _trade_log[:50],
        "ts": time.time(),
    }


@app.get("/health")
async def health():
    return {"ok": True, "service": "polymarket-latency-bot"}


@app.get("/api/trades")
async def get_trades():
    return {"ok": True, "trades": _trade_log}


@app.get("/", response_class=HTMLResponse)
async def serve_dashboard():
    import os
    html_path = os.path.join(os.path.dirname(__file__), "index.html")
    with open(html_path) as f:
        return f.read()


# Mount static files
import os
static_dir = os.path.join(os.path.dirname(__file__), "static")
if os.path.isdir(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")


async def broadcast_loop():
    """Push live state to all WebSocket clients every second."""
    while True:
        await asyncio.sleep(1)
        if _connected_ws and _feed and _oracle and _strategy:
            try:
                state = await get_state()
                await broadcast({"type": "state", "data": state})
            except Exception as e:
                log.debug("Broadcast error: %s", e)
