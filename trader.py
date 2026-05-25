"""
trader.py — Polymarket CLOB order placement.

Uses the official py-clob-client library to place limit orders
(approximating market orders by posting at aggressive prices).

Authentication flow:
  - L1 auth: private key signs requests (Polygon wallet)
  - L2 auth: API key/secret/passphrase (from Polymarket dashboard)
"""

import logging
import time
from typing import Optional

from config import (
    POLY_CLOB_URL, POLY_API_KEY, POLY_API_SECRET, POLY_PASSPHRASE,
    POLY_PRIVATE_KEY, POLY_WALLET,
)

log = logging.getLogger("Trader")


def _build_client():
    """Build the py-clob-client ClobClient with L2 auth."""
    try:
        from py_clob_client.client import ClobClient
        from py_clob_client.clob_types import ApiCreds

        creds = ApiCreds(
            api_key=POLY_API_KEY,
            api_secret=POLY_API_SECRET,
            api_passphrase=POLY_PASSPHRASE,
        )
        client = ClobClient(
            host=POLY_CLOB_URL,
            chain_id=137,  # Polygon mainnet
            key=POLY_PRIVATE_KEY,
            creds=creds,
            signature_type=2,  # POLY_GNOSIS_SAFE
        )
        return client
    except ImportError:
        log.error("py-clob-client not installed. Run: pip install py-clob-client")
        return None
    except Exception as e:
        log.error("Failed to build CLOB client: %s", e)
        return None


_client_instance = None


def _clob():
    global _client_instance
    if _client_instance is None:
        _client_instance = _build_client()
    return _client_instance


def get_bankroll() -> float:
    """Return current USDC balance on Polygon."""
    try:
        client = _clob()
        if not client:
            return 0.0
        bal = client.get_balance()
        return float(bal.get("usdc", 0))
    except Exception as e:
        log.warning("Could not fetch bankroll: %s", e)
        return 0.0


def place_bet(
    token_id: str,
    direction: str,       # "YES" or "NO"
    size_usdc: float,
    market_question: str = "",
) -> Optional[dict]:
    """
    Place a bet on a Polymarket market.

    token_id: the YES or NO token ID for the market
    direction: "YES" if BTC is moving up, "NO" if moving down
    size_usdc: USDC amount to risk

    Returns the order response dict or None on failure.
    """
    client = _clob()
    if not client:
        return None

    if size_usdc < 1.0:
        log.warning("Bet size $%.2f too small — skipping", size_usdc)
        return None

    try:
        from py_clob_client.clob_types import OrderArgs, OrderType, MarketOrderArgs

        # Get current best ask price for the token
        book = client.get_order_book(token_id)
        asks = book.get("asks", [])
        bids = book.get("bids", [])

        if direction == "YES":
            # Buying YES tokens: take the best ask (pay up slightly for fill)
            if not asks:
                log.warning("No asks for %s — skipping", token_id[:8])
                return None
            price = min(float(asks[0]["price"]) * 1.005, 0.99)  # 0.5% above ask, capped at 0.99
        else:
            # Buying NO tokens
            if not asks:
                log.warning("No asks for NO token — skipping")
                return None
            price = min(float(asks[0]["price"]) * 1.005, 0.99)

        # Convert USDC to token quantity (Polymarket prices are in 0-1 range)
        quantity = round(size_usdc / price, 2)

        order_args = OrderArgs(
            token_id=token_id,
            price=round(price, 4),
            size=quantity,
            side="BUY",
        )

        response = client.create_and_post_order(order_args)

        log.info(
            "🎯 Order placed: %s %s @ $%.4f | size: %.2f tokens ($%.2f) | market: %s",
            direction, token_id[:8], price, quantity, size_usdc,
            market_question[:50],
        )
        return response

    except Exception as e:
        log.error("Order placement failed: %s", e)
        return None


def cancel_all_open_orders():
    """Cancel any resting limit orders (cleanup after position resolves)."""
    try:
        client = _clob()
        if client:
            client.cancel_all()
            log.info("🧹 All open orders cancelled")
    except Exception as e:
        log.warning("Cancel failed: %s", e)
