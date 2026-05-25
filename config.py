"""
config.py — Polymarket Latency Arb Bot
Deploy on Swedish/EU server only (Fly.io arn region or Hetzner Helsinki).
Polymarket is geofenced from US IPs.

Required env vars:
  POLY_API_KEY       — Polymarket CLOB API key
  POLY_API_SECRET    — Polymarket CLOB API secret
  POLY_PASSPHRASE    — Polymarket CLOB API passphrase
  POLY_PRIVATE_KEY   — Ethereum private key (Polygon USDC wallet)
  POLY_WALLET        — Ethereum wallet address
  DISCORD_WEBHOOK    — (optional) trade notifications
  MIN_DRIFT_PCT      — Minimum oracle drift to trigger (default: 0.18)
  BET_FRACTION       — Fraction of bankroll per bet (default: 0.03)
  MAX_BET_USDC       — Hard cap per bet in USDC (default: 25)
"""

import os

# ── Exchange / oracle sources ─────────────────────────────────────────────────
BINANCE_WS_URL = "wss://stream.binance.com:9443/ws/btcusdt@aggTrade"
COINBASE_WS_URL = "wss://advanced-trade-api.coinbase.com"
POLY_CLOB_URL   = "https://clob.polymarket.com"
POLY_WS_URL     = "wss://ws-subscriptions-clob.polymarket.com/ws/"

# ── Auth ──────────────────────────────────────────────────────────────────────
POLY_API_KEY    = os.getenv("POLY_API_KEY", "")
POLY_API_SECRET = os.getenv("POLY_API_SECRET", "")
POLY_PASSPHRASE = os.getenv("POLY_PASSPHRASE", "")
POLY_PRIVATE_KEY = os.getenv("POLY_PRIVATE_KEY", "")
POLY_WALLET     = os.getenv("POLY_WALLET", "")

# ── Notifications ─────────────────────────────────────────────────────────────
DISCORD_WEBHOOK = os.getenv("DISCORD_WEBHOOK", "")

# ── Strategy parameters ───────────────────────────────────────────────────────
# Minimum % drift between Binance spot and Polymarket oracle before trading
MIN_DRIFT_PCT   = float(os.getenv("MIN_DRIFT_PCT", "0.18"))

# Fraction of bankroll risked per bet (Kelly-inspired, conservative)
BET_FRACTION    = float(os.getenv("BET_FRACTION", "0.03"))

# Hard cap per individual bet in USDC (protects against edge-case sizing)
MAX_BET_USDC    = float(os.getenv("MAX_BET_USDC", "25"))

# Oracle staleness threshold: if oracle hasn't updated in this many seconds,
# the drift window is likely open
ORACLE_STALE_SECS = float(os.getenv("ORACLE_STALE_SECS", "4.0"))

# Only bet on BTC markets resolving within this many hours (shorter = higher edge)
MAX_HOURS_TO_RESOLVE = float(os.getenv("MAX_HOURS_TO_RESOLVE", "3.0"))

# Markets resolving within this many minutes = skip (oracle won't move enough)
MIN_MINUTES_TO_RESOLVE = float(os.getenv("MIN_MINUTES_TO_RESOLVE", "8.0"))

# Binance price momentum window (seconds): BTC must move MIN_DRIFT_PCT in this window
MOMENTUM_WINDOW_SECS = float(os.getenv("MOMENTUM_WINDOW_SECS", "45.0"))

# Skip 5-minute markets — dominated by HFT bots
SKIP_5MIN_MARKETS = True

# Minimum market liquidity (total USDC in order book) to enter
MIN_MARKET_LIQUIDITY = float(os.getenv("MIN_MARKET_LIQUIDITY", "5000"))
