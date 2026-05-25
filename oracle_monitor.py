"""
oracle_monitor.py — Tracks Polymarket's BTC oracle price and staleness.

Polymarket resolves BTC markets using Chainlink oracle feeds pushed to
the Polygon blockchain. The REST API exposes the last oracle price for
each market. We poll this every 2 seconds to detect when the oracle
lags behind the Binance spot price.

Key signal:
  oracle_drift_pct = (binance_price - oracle_price) / oracle_price * 100
  If |oracle_drift_pct| > MIN_DRIFT_PCT AND oracle_age > ORACLE_STALE_SECS:
    → edge exists, direction = sign(oracle_drift_pct)
"""

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Optional

import httpx

from config import POLY_CLOB_URL, ORACLE_STALE_SECS, MAX_HOURS_TO_RESOLVE, MIN_MINUTES_TO_RESOLVE, SKIP_5MIN_MARKETS, MIN_MARKET_LIQUIDITY

log = logging.getLogger("OracleMonitor")


class Market:
    def __init__(self, data: dict):
        self.condition_id: str = data.get("condition_id", "")
        self.question: str = data.get("question", "")
        self.end_date_iso: str = data.get("end_date_iso", "")
        self.tokens: list = data.get("tokens", [])  # [{token_id, outcome}]
        self.active: bool = data.get("active", False)
        self.liquidity: float = float(data.get("liquidity", 0))
        self._end_ts: Optional[float] = None

    def end_timestamp(self) -> float:
        if self._end_ts:
            return self._end_ts
        try:
            dt = datetime.fromisoformat(self.end_date_iso.replace("Z", "+00:00"))
            self._end_ts = dt.timestamp()
        except Exception:
            self._end_ts = 0.0
        return self._end_ts

    def minutes_to_resolve(self) -> float:
        return (self.end_timestamp() - time.time()) / 60

    def hours_to_resolve(self) -> float:
        return self.minutes_to_resolve() / 60

    def yes_token_id(self) -> Optional[str]:
        for t in self.tokens:
            if t.get("outcome", "").upper() == "YES":
                return t.get("token_id")
        return None

    def no_token_id(self) -> Optional[str]:
        for t in self.tokens:
            if t.get("outcome", "").upper() == "NO":
                return t.get("token_id")
        return None

    def __repr__(self):
        return f"Market({self.question[:60]}... | {self.minutes_to_resolve():.0f}min | ${self.liquidity:.0f})"


class OracleMonitor:
    """
    Polls Polymarket REST API for:
    1. Active BTC markets with upcoming resolution
    2. Last oracle price update time per market
    """

    def __init__(self):
        self._markets: list[Market] = []
        self._oracle_prices: dict[str, float] = {}   # condition_id → last oracle BTC price
        self._oracle_ts: dict[str, float] = {}        # condition_id → timestamp of last oracle update
        self._last_scan = 0.0
        self._client = httpx.AsyncClient(timeout=10)

    async def refresh_markets(self):
        """Fetch and filter active BTC resolution markets."""
        try:
            # Polymarket CLOB markets endpoint — filter by BTC keyword
            resp = await self._client.get(
                f"{POLY_CLOB_URL}/markets",
                params={"active": "true", "closed": "false"},
            )
            resp.raise_for_status()
            raw = resp.json()
            markets_data = raw.get("data", raw) if isinstance(raw, dict) else raw

            btc_markets = []
            for m_data in markets_data:
                q = m_data.get("question", "").upper()

                # ONLY target BTC up/down directional markets.
                # These resolve on whether BTC is UP or DOWN over the window —
                # perfect for latency arb since the direction is knowable from CEX.
                # Skip "will BTC be above $X" price-point markets (different structure).
                is_btc = "BTC" in q or "BITCOIN" in q
                is_directional = any(kw in q for kw in [
                    "WILL BTC GO UP", "WILL BTC GO DOWN",
                    "BTC UP", "BTC DOWN",
                    "BTC HIGHER", "BTC LOWER",
                    "BTC PUMP", "BTC DUMP",
                    "BITCOIN UP", "BITCOIN DOWN",
                    "BTC RISE", "BTC FALL",
                    "BTC PRICE INCREASE", "BTC PRICE DECREASE",
                ])
                # Also accept 1h/15min price resolution markets (common on Polymarket)
                is_price_resolution = is_btc and any(kw in q for kw in [
                    "1H", "1 HOUR", "15 MIN", "15MIN", "30 MIN", "30MIN",
                    "HOURLY", "END OF HOUR",
                ])

                if not (is_directional or is_price_resolution):
                    continue

                m = Market(m_data)
                if not m.active:
                    continue
                if m.liquidity < MIN_MARKET_LIQUIDITY:
                    continue

                hrs = m.hours_to_resolve()
                mins = m.minutes_to_resolve()
                if hrs > MAX_HOURS_TO_RESOLVE or mins < MIN_MINUTES_TO_RESOLVE:
                    continue
                if SKIP_5MIN_MARKETS and mins < 7:
                    continue

                btc_markets.append(m)

            self._markets = btc_markets
            log.info("📋 %d active BTC markets found", len(btc_markets))
        except Exception as e:
            log.warning("Market refresh failed: %s", e)

    async def update_oracle_prices(self):
        """
        Poll oracle price for each tracked market.
        Polymarket exposes last_trade_price and the oracle resolution price
        via the market detail endpoint.
        """
        for m in self._markets:
            try:
                resp = await self._client.get(f"{POLY_CLOB_URL}/markets/{m.condition_id}")
                resp.raise_for_status()
                data = resp.json()

                # Oracle price embedded in market data
                oracle_px = float(data.get("last_trade_price", 0) or 0)
                if oracle_px > 0:
                    old = self._oracle_prices.get(m.condition_id, oracle_px)
                    if oracle_px != old:
                        self._oracle_ts[m.condition_id] = time.time()
                    self._oracle_prices[m.condition_id] = oracle_px
                    if m.condition_id not in self._oracle_ts:
                        self._oracle_ts[m.condition_id] = time.time()
            except Exception as e:
                log.debug("Oracle update failed for %s: %s", m.condition_id[:8], e)

    def oracle_staleness(self, condition_id: str) -> float:
        """Seconds since the oracle last updated for this market."""
        ts = self._oracle_ts.get(condition_id)
        if not ts:
            return 999.0
        return time.time() - ts

    def get_markets(self) -> list[Market]:
        return self._markets

    def get_oracle_price(self, condition_id: str) -> float:
        return self._oracle_prices.get(condition_id, 0.0)

    async def run(self):
        """Background loop: refresh markets every 60s, oracle prices every 2s."""
        await self.refresh_markets()
        tick = 0
        while True:
            await asyncio.sleep(2)
            tick += 1
            await self.update_oracle_prices()
            if tick % 30 == 0:  # every 60s
                await self.refresh_markets()
