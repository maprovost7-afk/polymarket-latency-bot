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
import signal
import sys
import time

from config import POLY_API_KEY, MIN_DRIFT_PCT, BET_FRACTION, MAX_BET_USDC
from price_feed import BTCPriceFeed
from oracle_monitor import OracleMonitor
from strategy import LatencyArbStrategy
from notifier import notify

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("Main")


async def strategy_loop(strategy: LatencyArbStrategy):
    """Tick the strategy every 1 second."""
    while True:
        try:
            strategy.tick()
        except Exception as e:
            log.error("Strategy tick error: %s", e)
        await asyncio.sleep(1)


async def status_loop(strategy: LatencyArbStrategy, feed: BTCPriceFeed):
    """Print status every 30 seconds."""
    while True:
        await asyncio.sleep(30)
        btc = feed.latest_price()
        status = strategy.status()
        log.info(
            "📊 STATUS | BTC $%,.2f | Positions: %d | Trades: %d | Risked: $%.2f",
            btc, status["open_positions"], status["trade_count"], status["total_risked_usdc"],
        )


async def main():
    log.info("=" * 60)
    log.info("🎯 Polymarket Latency Arb Bot — Starting")
    log.info("   Deploy region: Stockholm (fly arn) or Hetzner Helsinki")
    log.info("   Min drift: %.2f%% | Bet fraction: %.1f%% | Max bet: $%.0f",
             MIN_DRIFT_PCT, BET_FRACTION * 100, MAX_BET_USDC)
    if not POLY_API_KEY:
        log.error("❌ POLY_API_KEY not set — set env vars before running")
        sys.exit(1)
    log.info("=" * 60)

    feed = BTCPriceFeed()
    oracle = OracleMonitor()
    strategy = LatencyArbStrategy(feed, oracle)

    notify("🚀 Polymarket Bot started — Stockholm server active")

    # Run all async tasks concurrently
    await asyncio.gather(
        feed.run(),            # Binance WebSocket (never returns)
        oracle.run(),          # Polymarket oracle poller (never returns)
        strategy_loop(strategy),
        status_loop(strategy, feed),
    )


if __name__ == "__main__":
    asyncio.run(main())
