"""
strategy.py — Latency Arbitrage Strategy Engine.

Core insight from the Gravia_001 bot and research:
  Polymarket's oracle updates 2–10 seconds AFTER the real BTC price moves.
  We watch Binance (sub-100ms updates) and bet in the direction of the move
  BEFORE the oracle catches up.

This is not prediction — it's detection. The outcome is already known
when we place the bet. The oracle just hasn't confirmed it yet.

Signal conditions (all must be true):
  1. |momentum_pct over 45s| > MIN_DRIFT_PCT (price moved meaningfully)
  2. Oracle staleness > ORACLE_STALE_SECS (oracle hasn't updated yet)
  3. |oracle_drift_pct| > MIN_DRIFT_PCT (Binance and oracle are diverged)
  4. Market resolves in 8–180 minutes (sweet spot for edge)
  5. We don't already have an open position in this market
  6. Market liquidity > MIN_MARKET_LIQUIDITY

Position management:
  - No stop loss (binary outcome — market resolves at 0 or 1)
  - Exit only on market resolution
  - Max 3 concurrent positions (diversify across markets)
"""

import logging
import time
from dataclasses import dataclass, field
from typing import Optional

from config import (
    MIN_DRIFT_PCT, BET_FRACTION, MAX_BET_USDC,
    ORACLE_STALE_SECS, MOMENTUM_WINDOW_SECS,
)
from price_feed import BTCPriceFeed
from oracle_monitor import OracleMonitor, Market
from trader import place_bet, get_bankroll, cancel_all_open_orders
from notifier import notify

log = logging.getLogger("Strategy")

MAX_CONCURRENT_POSITIONS = 3
COOLDOWN_SECS = 30  # Seconds to wait after placing a bet before evaluating again


@dataclass
class Position:
    condition_id: str
    market_question: str
    direction: str          # "YES" or "NO"
    token_id: str
    size_usdc: float
    entry_price: float
    entry_btc: float        # BTC price at entry
    entry_ts: float = field(default_factory=time.time)
    oracle_at_entry: float = 0.0

    def age_secs(self) -> float:
        return time.time() - self.entry_ts


class LatencyArbStrategy:
    """
    Main strategy loop. Called every 1 second by main.py.
    """

    def __init__(self, price_feed: BTCPriceFeed, oracle: OracleMonitor):
        self.feed = price_feed
        self.oracle = oracle
        self._positions: dict[str, Position] = {}  # condition_id → Position
        self._last_bet_ts: float = 0.0
        self._trade_count: int = 0
        self._total_risked: float = 0.0
        self._session_pnl: float = 0.0  # Estimated (actual settled on-chain)

    def _in_cooldown(self) -> bool:
        return time.time() - self._last_bet_ts < COOLDOWN_SECS

    def _has_position(self, condition_id: str) -> bool:
        return condition_id in self._positions

    def _compute_bet_size(self, bankroll: float) -> float:
        """Kelly-inspired fractional sizing, hard-capped at MAX_BET_USDC."""
        size = bankroll * BET_FRACTION
        return min(size, MAX_BET_USDC)

    def _evaluate_market(
        self, market: Market, btc_price: float, momentum: float
    ) -> Optional[tuple[str, str, float]]:
        """
        Returns (direction, token_id, drift_pct) if edge exists, else None.
        direction = "YES" if BTC up / "NO" if BTC down.
        """
        oracle_px = self.oracle.get_oracle_price(market.condition_id)
        if oracle_px <= 0:
            return None

        staleness = self.oracle.oracle_staleness(market.condition_id)
        if staleness < ORACLE_STALE_SECS:
            return None  # Oracle just updated — no lag window

        # Drift = how far is Binance ahead of the oracle
        drift_pct = (btc_price - oracle_px) / oracle_px * 100

        if abs(drift_pct) < MIN_DRIFT_PCT:
            return None  # Not enough drift

        if abs(momentum) < MIN_DRIFT_PCT * 0.8:
            return None  # Price movement not sustained

        # Both drift and momentum point in the same direction
        if drift_pct > 0 and momentum > 0:
            # BTC rising — YES token will appreciate if BTC ends above strike
            token_id = market.yes_token_id()
            direction = "YES"
        elif drift_pct < 0 and momentum < 0:
            # BTC falling — NO token wins
            token_id = market.no_token_id()
            direction = "NO"
        else:
            return None  # Conflicting signals — skip

        if not token_id:
            return None

        log.info(
            "🎯 EDGE: %s | drift=%.3f%% oracle_age=%.1fs momentum=%.3f%% dir=%s | %dmin to resolve",
            market.question[:50], drift_pct, staleness, momentum,
            direction, market.minutes_to_resolve(),
        )
        return direction, token_id, drift_pct

    def tick(self):
        """Evaluate all markets for edge opportunities. Called every ~1 second."""
        btc_price = self.feed.latest_price()
        if btc_price <= 0:
            return  # Feed not ready

        if self.feed.price_age_secs() > 5:
            log.warning("Binance feed stale (%.1fs) — skipping tick", self.feed.price_age_secs())
            return

        momentum = self.feed.momentum_pct(MOMENTUM_WINDOW_SECS)

        # Clean up expired positions
        expired = [cid for cid, pos in self._positions.items()
                   if pos.age_secs() > 60 * 180]  # 3h max
        for cid in expired:
            del self._positions[cid]

        if len(self._positions) >= MAX_CONCURRENT_POSITIONS:
            return  # Max positions reached

        if self._in_cooldown():
            return

        bankroll = get_bankroll()
        if bankroll < 2.0:
            log.warning("💸 Bankroll too low: $%.2f — pausing", bankroll)
            return

        bet_size = self._compute_bet_size(bankroll)

        for market in self.oracle.get_markets():
            if self._has_position(market.condition_id):
                continue

            result = self._evaluate_market(market, btc_price, momentum)
            if not result:
                continue

            direction, token_id, drift_pct = result

            resp = place_bet(
                token_id=token_id,
                direction=direction,
                size_usdc=bet_size,
                market_question=market.question,
            )

            if resp:
                pos = Position(
                    condition_id=market.condition_id,
                    market_question=market.question,
                    direction=direction,
                    token_id=token_id,
                    size_usdc=bet_size,
                    entry_price=self.feed.latest_price(),
                    entry_btc=btc_price,
                    oracle_at_entry=self.oracle.get_oracle_price(market.condition_id),
                )
                self._positions[market.condition_id] = pos
                self._last_bet_ts = time.time()
                self._trade_count += 1
                self._total_risked += bet_size

                msg = (
                    f"🎯 **Polymarket Bet Placed**\n"
                    f"Direction: **{direction}**\n"
                    f"Market: {market.question[:80]}\n"
                    f"BTC @ ${btc_price:,.2f} | Oracle was ${self.oracle.get_oracle_price(market.condition_id):,.2f}\n"
                    f"Drift: {drift_pct:+.3f}% | Momentum: {momentum:+.3f}%\n"
                    f"Size: ${bet_size:.2f} USDC | Resolves in {market.minutes_to_resolve():.0f}min\n"
                    f"Session: {self._trade_count} trades | ${self._total_risked:.2f} risked"
                )
                notify(msg)
                log.info(msg)

                # One bet per tick
                break

    def status(self) -> dict:
        return {
            "open_positions": len(self._positions),
            "trade_count": self._trade_count,
            "total_risked_usdc": round(self._total_risked, 2),
            "positions": [
                {
                    "market": p.market_question[:60],
                    "direction": p.direction,
                    "size_usdc": p.size_usdc,
                    "age_min": round(p.age_secs() / 60, 1),
                    "entry_btc": p.entry_btc,
                }
                for p in self._positions.values()
            ],
        }
