"""
demo.py — Run the GRAVIA dashboard with simulated live data.
No Polymarket API keys required. Shows the full UI with fake BTC + oracle data.

Usage: python3 demo.py
Then open: http://localhost:8080
"""

import asyncio
import math
import random
import time
import os

os.environ.setdefault("PORT", "8080")
os.environ.setdefault("POLY_API_KEY", "demo")
os.environ.setdefault("POLY_API_SECRET", "demo")
os.environ.setdefault("POLY_PASSPHRASE", "demo")
os.environ.setdefault("POLY_PRIVATE_KEY", "0x" + "a" * 64)
os.environ.setdefault("POLY_WALLET", "0x" + "b" * 40)

import uvicorn
from dashboard.api import app, inject_state, broadcast_loop, log_trade

# ── Simulated state objects ────────────────────────────────────────────────────

class FakeFeed:
    _base = 67_420.0
    _t0   = time.time()

    def latest_price(self):
        t = time.time() - self._t0
        noise = random.gauss(0, 15)
        cycle = 120 * math.sin(t / 30)
        return round(self._base + cycle + noise, 2)

    def momentum_pct(self):
        return round(random.gauss(0.05, 0.12), 4)

    def price_age_secs(self):
        return round(random.uniform(0.05, 0.25), 3)


class FakeMarket:
    def __init__(self, i):
        self.condition_id = f"fake-condition-{i:04d}-xxxx"
        self.question = [
            "Will BTC go UP in the next 1H? (>$67,500)",
            "Will BTC go DOWN in the next 15 min?",
            "Will BTC be HIGHER than $68,000 by 4PM?",
            "BTC UP or DOWN in the next 30 minutes?",
            "Will BITCOIN close higher today?",
        ][i % 5]
        self.liquidity = random.uniform(12_000, 85_000)
        self._resolve_in = random.uniform(10, 150)

    def minutes_to_resolve(self):
        return round(self._resolve_in - (time.time() % self._resolve_in) / 60, 1)


class FakeOracle:
    def __init__(self):
        self._markets = [FakeMarket(i) for i in range(5)]
        self._feed = FakeFeed()

    def get_markets(self):
        return self._markets

    def get_oracle_price(self, cid):
        # Oracle lags BTC by a random staleness
        btc = self._feed.latest_price()
        lag = random.uniform(-0.5, 0.5)
        return round(btc * (1 + lag / 100), 2)

    def oracle_staleness(self, cid):
        return round(random.uniform(0.5, 8.0), 2)


class FakeStrategy:
    def __init__(self):
        self._positions = {}
        self._trade_count = 0
        self._total_risked = 0.0
        self._bankroll = 247.50

    def status(self):
        return {
            "positions": list(self._positions.values()),
            "trade_count": self._trade_count,
            "total_risked_usdc": round(self._total_risked, 2),
            "bankroll": round(self._bankroll, 2),
        }


# ── Demo simulation loop ───────────────────────────────────────────────────────

feed     = FakeFeed()
oracle   = FakeOracle()
strategy = FakeStrategy()

inject_state(feed, oracle, strategy)

_SAMPLE_TRADES = [
    ("BTC UP 1H > $67,500", "YES", 18.50, 1.94),
    ("BTC DOWN 15min",       "NO",   12.00, -12.00),
    ("BTC UP 30min",         "YES",  22.00, 31.46),
    ("BTC HIGHER by 4PM",   "YES",  15.75, 15.75),
    ("BTC DOWN next hour",   "NO",   8.25,  0.0),
]

async def simulate_trades():
    """Inject fake trades into the log every 20-45s."""
    await asyncio.sleep(5)
    i = 0
    while True:
        t = _SAMPLE_TRADES[i % len(_SAMPLE_TRADES)]
        log_trade({
            "market":    t[0],
            "direction": t[1],
            "size":      t[2],
            "pnl":       t[3],
            "drift":     round(random.uniform(0.19, 0.45), 3),
            "staleness": round(random.uniform(4.1, 7.8), 2),
        })
        strategy._trade_count += 1
        strategy._total_risked += t[2]
        strategy._bankroll += t[3]
        i += 1
        await asyncio.sleep(random.uniform(20, 45))


async def run_web():
    config = uvicorn.Config(
        app,
        host="0.0.0.0",
        port=8080,
        log_level="warning",
    )
    server = uvicorn.Server(config)
    await server.serve()


async def main():
    print("\n" + "="*55)
    print("  🟢 GRAVIA Polymarket Bot — DEMO MODE")
    print("  Dashboard: http://localhost:8080")
    print("  Press Ctrl+C to stop")
    print("="*55 + "\n")
    await asyncio.gather(
        run_web(),
        broadcast_loop(),
        simulate_trades(),
    )


if __name__ == "__main__":
    asyncio.run(main())
