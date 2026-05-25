"""
main.py — Polymarket Latency Arb Bot entry point.

Architecture:
  ┌─────────────────────────────────────────────────────────┐
  │  Binance WebSocket  →  BTCPriceFeed (real-time, <100ms) │
  │  Polymarket REST    →  OracleMonitor (polled every 2s)  │
  │  Strategy.tick()    →  called every 1s                  │
  │  Trader             →  CLOB order placement              │
  │  Notifier           →  Discord alerts                   │
  └─────────────────────────────────────────────────────────┘

Deploy on Fly.io (Stockholm region) or Hetzner (Helsinki):
  fly deploy --region arn    ← Stockholm, Sweden
"""

import asyncio
import logging
import os
import sys

import uvicorn

from config import POLY_API_KEY, MIN_DRIFT_PCT, BET_FRACTION, MAX_BET_USDC
from price_feed import BTCPriceFeed
from oracle_monitor import OracleMonitor
from strategy import LatencyArbStrategy
from notifier import notify
from dashboard.api import app as dashboard_app, inject_state, broadcast_loop

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("Main")

PORT = int(os.getenv("PORT", "8080"))


async def strategy_loop(strategy: LatencyArbStrategy):
    """Tick the strategy every 1 second."""
    while True:
        try:
            strategy.tick()
        except Exception as e:
            log.error("Strategy tick error: %s", e)
        await asyncio.sleep(1)


async def status_loop(strategy: LatencyArbStrategy, feed: BTCPriceFeed):
    """Log status every 30 seconds."""
    while True:
        await asyncio.sleep(30)
        btc = feed.latest_price()
        status = strategy.status()
        log.info(
            "📊 BTC $%,.2f | Positions: %d | Trades: %d | Risked: $%.2f",
            btc, status["open_positions"], status["trade_count"], status["total_risked_usdc"],
        )


async def run_web():
    """Run FastAPI dashboard server."""
    config = uvicorn.Config(
        dashboard_app,
        host="0.0.0.0",
        port=PORT,
        log_level="warning",
    )
    server = uvicorn.Server(config)
    await server.serve()


async def main():
    log.info("=" * 60)
    log.info("🎯 Polymarket Latency Arb Bot — Starting")
    log.info("   Deploy: Fly.io arn (Stockholm) | PORT %d", PORT)
    log.info("   Focus: BTC UP/DOWN directional markets only")
    log.info("   Min drift: %.2f%% | Bet: %.1f%% bankroll | Cap: $%.0f",
             MIN_DRIFT_PCT, BET_FRACTION * 100, MAX_BET_USDC)
    if not POLY_API_KEY:
        log.warning("⚠️  POLY_API_KEY not set — running in WATCH-ONLY mode")
    log.info("=" * 60)

    feed = BTCPriceFeed()
    oracle = OracleMonitor()
    strategy = LatencyArbStrategy(feed, oracle)

    # Wire live state into dashboard
    inject_state(feed, oracle, strategy)

    notify("🚀 Polymarket Bot + Dashboard started — Stockholm server")

    await asyncio.gather(
        feed.run(),
        oracle.run(),
        strategy_loop(strategy),
        status_loop(strategy, feed),
        broadcast_loop(),    # WebSocket push to dashboard
        run_web(),           # FastAPI dashboard server
    )


if __name__ == "__main__":
    asyncio.run(main())
