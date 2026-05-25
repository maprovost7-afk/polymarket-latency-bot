"""
price_feed.py — Real-time BTC price from Binance WebSocket.

Maintains a rolling 60-second price buffer. The strategy reads:
  - latest_price()     → current BTC/USDT price
  - price_60s_ago()    → price from 60 seconds ago
  - momentum_pct()     → % change over the momentum window
  - price_age_secs()   → seconds since last Binance update (freshness check)

The Binance aggTrade stream updates sub-100ms — far faster than
Polymarket's Chainlink oracle (2–10 second lag). That gap is our edge.
"""

import asyncio
import json
import logging
import time
from collections import deque

import websockets

from config import BINANCE_WS_URL, MOMENTUM_WINDOW_SECS

log = logging.getLogger("PriceFeed")


class BTCPriceFeed:
    """
    Async Binance WebSocket price feed.
    Maintains a rolling buffer of (timestamp, price) tuples.
    """

    def __init__(self):
        self._prices: deque = deque(maxlen=2000)  # ~2000 ticks = several minutes
        self._last_price: float = 0.0
        self._last_ts: float = 0.0
        self._running = False

    def latest_price(self) -> float:
        return self._last_price

    def price_age_secs(self) -> float:
        return time.time() - self._last_ts if self._last_ts else 999.0

    def price_n_seconds_ago(self, n: float) -> float:
        """Return the BTC price approximately n seconds ago."""
        cutoff = time.time() - n
        for ts, px in reversed(self._prices):
            if ts <= cutoff:
                return px
        # If buffer doesn't go back far enough, return oldest known
        if self._prices:
            return self._prices[0][1]
        return self._last_price

    def momentum_pct(self, window_secs: float = MOMENTUM_WINDOW_SECS) -> float:
        """
        % change in BTC price over the last `window_secs` seconds.
        Positive = price rose. Negative = price fell.
        """
        now_px = self._last_price
        old_px = self.price_n_seconds_ago(window_secs)
        if old_px <= 0:
            return 0.0
        return (now_px - old_px) / old_px * 100

    async def run(self):
        """Connect to Binance WebSocket and stream BTC prices indefinitely."""
        self._running = True
        while self._running:
            try:
                log.info("🔌 Connecting to Binance WebSocket...")
                async with websockets.connect(
                    BINANCE_WS_URL,
                    ping_interval=20,
                    ping_timeout=10,
                ) as ws:
                    log.info("✅ Binance feed connected")
                    async for raw in ws:
                        data = json.loads(raw)
                        price = float(data.get("p", 0))
                        if price > 0:
                            ts = time.time()
                            self._prices.append((ts, price))
                            self._last_price = price
                            self._last_ts = ts
            except Exception as e:
                log.warning("Binance WS error: %s — reconnecting in 3s", e)
                await asyncio.sleep(3)

    def stop(self):
        self._running = False
