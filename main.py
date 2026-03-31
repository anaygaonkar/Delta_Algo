#!/usr/bin/env python3
"""
Delta Exchange India — Supertrend Trading Bot

Usage:
    python main.py              Run live/paper trading (based on config.PAPER_TRADING)
    python main.py --backtest   Run backtest on historical data
"""

import argparse
import logging
import sys
import time
from datetime import datetime

import config
from exchange import DeltaClient, PaperClient
from trade_engine import TradeEngine
from utils.logger import setup_logging

logger = logging.getLogger("delta_bot")


# ─────────────────────────────────────────────────────────
# Paper Trading Entry Point
# ─────────────────────────────────────────────────────────

def run_paper_trading() -> None:
    """Run the bot in paper trading mode using public Delta API for market data."""
    logger.info("=" * 60)
    logger.info("  DELTA EXCHANGE BOT — PAPER TRADING MODE")
    logger.info("=" * 60)

    # Use a read-only DeltaClient for market data (no auth needed)
    market_client = DeltaClient(api_key="", api_secret="")
    trader = PaperClient(initial_balance=config.INITIAL_BALANCE)
    engine = TradeEngine(trader)

    # Validate balance
    if not engine.validate_balance():
        logger.error("Insufficient balance for paper trading — exiting")
        sys.exit(1)

    logger.info("Starting paper trading with %.2f USDT", config.INITIAL_BALANCE)
    logger.info("Strategy: Supertrend (%d, %.1f) | Leverage: %dx | TP: %.1f%% | SL: %.1f%%",
                 config.SUPERTREND_PERIOD, config.SUPERTREND_MULTIPLIER,
                 config.LEVERAGE, config.TP_PERCENT * 100, config.SL_PERCENT * 100)

    tick_cycle = 0
    while not engine.stopped:
        try:
            tick_cycle += 1

            # Fetch latest candles from Delta public API
            candles = market_client.get_candles(
                symbol=config.SYMBOL,
                interval=config.INTERVAL,
                count=config.CANDLE_COUNT,
            )

            if not candles:
                logger.warning("No candles fetched — retrying in 10s")
                time.sleep(10)
                continue

            latest_price = candles[-1]["close"]
            trader.set_price(latest_price)

            # Status every 30 ticks
            if tick_cycle % 30 == 0:
                status = engine.status_report()
                logger.info(
                    "STATUS: balance=%.2f | position=%s | losses=%d | mode=%s",
                    status["balance"],
                    status["position"],
                    status["consecutive_losses"],
                    "PAPER",
                )

            # Run strategy tick
            engine.tick(candles)

            # Wait before next cycle (1 candle = 1 minute for 'minute' interval)
            time.sleep(5)  # Polling interval (faster than candle timeframe for responsiveness)

        except KeyboardInterrupt:
            logger.info("Paper trading stopped by user")
            break
        except Exception as e:
            logger.error("Paper trading error: %s", e, exc_info=True)
            time.sleep(10)

    # Final report
    balance = trader.get_balance()
    pnl = balance["balance"] - config.INITIAL_BALANCE
    logger.info("")
    logger.info("=" * 60)
    logger.info(f"  PAPER TRADING COMPLETE — PnL: {pnl:+.4f} USDT")
    logger.info(f"  Final Balance: {balance['balance']:.2f} USDT")
    logger.info("=" * 60)


# ─────────────────────────────────────────────────────────
# Live Trading Entry Point
# ─────────────────────────────────────────────────────────

def run_live_trading() -> None:
    """Run the bot in live trading mode with real API orders."""
    logger.info("=" * 60)
    logger.info("  DELTA EXCHANGE BOT — LIVE TRADING MODE")
    logger.info("=" * 60)

    client = DeltaClient()
    engine = TradeEngine(client)

    # Validate API credentials
    if client.api_key == "YOUR_API_KEY_HERE" or not client.api_key:
        logger.error("API key not configured — set DELTA_API_KEY env var or edit config.py")
        sys.exit(1)

    try:
        # Authenticate and validate balance
        balance = client.get_balance()
        logger.info("Connected to Delta Exchange — Balance: %.2f USDT", balance["balance"])

        if balance["balance"] < config.MIN_BALANCE:
            logger.error("Balance %.2f below minimum %.2f — cannot trade",
                         balance["balance"], config.MIN_BALANCE)
            sys.exit(1)

        # Set leverage
        client.set_leverage(config.LEVERAGE)

    except Exception as e:
        logger.error("Failed to connect to Delta Exchange: %s", e)
        logger.info("Falling back to paper trading mode")
        run_paper_trading()
        return

    logger.info("Strategy: Supertrend (%d, %.1f) | Leverage: %dx | TP: %.1f%% | SL: %.1f%%",
                 config.SUPERTREND_PERIOD, config.SUPERTREND_MULTIPLIER,
                 config.LEVERAGE, config.TP_PERCENT * 100, config.SL_PERCENT * 100)

    tick_cycle = 0
    polling_interval = 30  # seconds between full strategy ticks

    while not engine.stopped:
        try:
            tick_cycle += 1

            candles = client.get_candles(
                symbol=config.SYMBOL,
                interval=config.INTERVAL,
                count=config.CANDLE_COUNT,
            )

            if not candles:
                logger.warning("No candles fetched — retrying in 10s")
                time.sleep(10)
                continue

            # Status every 10 ticks
            if tick_cycle % 10 == 0:
                status = engine.status_report()
                logger.info(
                    "STATUS: balance=%.2f | position=%s | losses=%d | mode=LIVE",
                    status["balance"],
                    status["position"],
                    status["consecutive_losses"],
                )

            engine.tick(candles)

            # Sleep until next tick
            time.sleep(polling_interval)

        except KeyboardInterrupt:
            logger.info("Live trading stopped by user")
            break
        except Exception as e:
            logger.error("Live trading error: %s", e, exc_info=True)
            time.sleep(30)

    # Cleanup
    engine.close_position("bot_stopped")
    client.close_ws()

    balance = client.get_balance()
    logger.info("")
    logger.info("=" * 60)
    logger.info(f"  LIVE TRADING COMPLETE")
    logger.info(f"  Final Balance: {balance['balance']:.2f} USDT")
    logger.info("=" * 60)


# ─────────────────────────────────────────────────────────
# Backtesting Entry Point
# ─────────────────────────────────────────────────────────

def run_backtest() -> None:
    """Run backtest on historical data."""
    logger.info("=" * 60)
    logger.info("  BACKTEST MODE")
    logger.info("=" * 60)

    # Use public API to fetch historical candles
    market_client = DeltaClient(api_key="", api_secret="")

    try:
        candles = market_client.get_candles(
            symbol=config.SYMBOL,
            interval=config.INTERVAL,
            count=500,  # Fetch more for backtesting
        )
    except Exception as e:
        logger.error("Failed to fetch historical data: %s", e)
        logger.info("Using synthetic data for demonstration")
        candles = _generate_synthetic_candles(count=500)

    if len(candles) < config.SUPERTREND_PERIOD + 5:
        logger.error("Not enough candles for backtest (need %d, got %d)",
                     config.SUPERTREND_PERIOD + 5, len(candles))
        sys.exit(1)

    from backtest import run_backtest as execute

    result = execute(candles)

    # Display report
    logger.info("")
    print(result.summary())

    mode = "PAPER" if config.PAPER_TRADING else "LIVE"
    logger.info("[%s] Backtest complete.", mode)


def _generate_synthetic_candles(count: int = 500) -> list[dict]:
    """Generate synthetic OHLCV data for testing when API is unavailable."""
    import random

    price = 30000.0  # Starting BTC price
    candles = []
    for i in range(count):
        change = random.uniform(-0.003, 0.003)
        open_p = price
        close_p = price * (1 + change)
        high_p = max(open_p, close_p) * (1 + random.uniform(0, 0.001))
        low_p = min(open_p, close_p) * (1 - random.uniform(0, 0.001))
        volume = random.uniform(10, 100)
        candles.append({
            "timestamp": i,
            "open": open_p,
            "high": high_p,
            "low": low_p,
            "close": close_p,
            "volume": volume,
        })
        price = close_p
    logger.info("Generated %d synthetic candles, range %.2f–%.2f",
                 count, min(c["low"] for c in candles), max(c["high"] for c in candles))
    return candles


# ─────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Delta Exchange Supertrend Trading Bot")
    parser.add_argument("--backtest", action="store_true", help="Run backtest instead of live/paper trading")
    parser.add_argument("--mode", choices=["paper", "live"], default=None, help="Override config.PAPER_TRADING")
    args = parser.parse_args()

    # Override paper trading from CLI
    if args.mode == "live":
        config.PAPER_TRADING = False
    elif args.mode == "paper":
        config.PAPER_TRADING = True

    setup_logging()

    if args.backtest:
        run_backtest()
    elif config.PAPER_TRADING:
        run_paper_trading()
    else:
        run_live_trading()


if __name__ == "__main__":
    main()
