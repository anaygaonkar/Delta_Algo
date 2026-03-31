"""
Trade Engine — orchestrates strategy, exchange client, and safety logic.
Main loop that checks for signals and executes trades.
"""

import logging
import time
from typing import Any

import config

logger = logging.getLogger("trade_engine")


class TradeEngine:
    """Core trading engine that runs the strategy loop."""

    def __init__(self, client: Any) -> None:
        self.client = client
        self.last_trade_time = 0.0
        self.consecutive_losses = 0
        self.active_order: dict | None = None
        self.stopped = False

        # Paper trading balance tracking
        if config.PAPER_TRADING:
            self.virtual_balance = config.INITIAL_BALANCE

    # ─── Validation ────────────────────────────────────

    def validate_balance(self) -> bool:
        """Check that balance meets minimum trading requirement."""
        info = self.client.get_balance()
        balance = info.get("balance", 0)
        logger.info("Current balance: %.2f USDT (min required: %.2f)", balance, config.MIN_BALANCE)
        if balance < config.MIN_BALANCE:
            logger.error("Balance %.2f below minimum %.2f — cannot trade", balance, config.MIN_BALANCE)
            return False
        return True

    # ─── Trade Entry ───────────────────────────────────

    def open_position(self, signal) -> bool:
        """
        Open a new position based on a trading signal.

        Returns True if trade was placed, False if rejected.
        """
        # Cooldown check
        elapsed = time.time() - self.last_trade_time
        if elapsed < config.TRADE_COOLDOWN_SECONDS and self.last_trade_time > 0:
            logger.info("Cooldown — %d seconds remaining", int(config.TRADE_COOLDOWN_SECONDS - elapsed))
            return False

        # Max trades check
        if self.consecutive_losses >= config.MAX_CONSECUTIVE_LOSSES:
            logger.error(
                "Trading stopped — %d consecutive losses reached",
                self.consecutive_losses,
            )
            self.stopped = True
            return False

        entry_price = signal.price
        side = signal.direction

        # Volatility filter
        if signal.atr_percent < config.MIN_ATR_PERCENT:
            logger.info(
                "FILTER: ATR %.3f%% below minimum %.2f%% — skipping %s",
                signal.atr_percent,
                config.MIN_ATR_PERCENT,
                side,
            )
            return False

        # Position size calculation
        balance_info = self.client.get_balance()
        balance = balance_info.get("balance", config.INITIAL_BALANCE)
        margin = balance * config.POSITION_SIZE_PERCENT
        quantity = (margin * config.LEVERAGE) / entry_price

        # TP / SL calculation
        if side == "buy":
            tp_price = entry_price * (1 + config.TP_PERCENT)
            sl_price = entry_price * (1 - config.SL_PERCENT)
        else:
            tp_price = entry_price * (1 - config.TP_PERCENT)
            sl_price = entry_price * (1 + config.SL_PERCENT)

        # Safety: liquidation check
        safe, reason = self.client.check_trade_safety(side, entry_price) if hasattr(self.client, "check_trade_safety") else (True, "no check available")
        if not safe:
            logger.error("TRADE SAFETY: %s — skipping %s", reason, side)
            return False

        # Place the order
        try:
            order_result = self.client.market_order(side, quantity)
        except Exception as e:
            logger.error("Order failed: %s", e)
            return False

        self.active_order = {
            "side": side,
            "entry_price": entry_price,
            "quantity": quantity,
            "margin": margin,
            "tp_price": tp_price,
            "sl_price": sl_price,
            "order_result": order_result,
            "signal_atr": signal.atr,
            "supertrend_value": signal.supertrend_value,
        }
        self.last_trade_time = time.time()

        mode = "PAPER" if config.PAPER_TRADING else "LIVE"
        logger.info(
            "[%s] OPENED %s @ %.2f | qty=%.6f | margin=%.2f | TP=%.2f | SL=%.2f | leverage=%dx",
            mode,
            side.upper(),
            entry_price,
            quantity,
            margin,
            tp_price,
            sl_price,
            config.LEVERAGE,
        )
        return True

    # ─── Trade Exit ────────────────────────────────────

    def close_position(self, reason: str = "signal_exit") -> dict | None:
        """Close the active position."""
        if not self.active_order:
            return None

        order = self.active_order
        pos = self.client.get_position()

        mode = "PAPER" if config.PAPER_TRADING else "LIVE"

        if config.PAPER_TRADING:
            # Paper client handles close internally
            result = self.client.close_position()
            if result:
                pnl = result.get("pnl", 0)
                self.virtual_balance = result.get("balance", self.virtual_balance)
                if pnl < 0:
                    self.consecutive_losses += 1
                    if config.LOSS_RESET_ON_WIN:
                        pass  # don't reset on loss
                else:
                    self.consecutive_losses = 0
                    logger.info("Reset consecutive loss counter on win")

                if self.consecutive_losses >= config.MAX_CONSECUTIVE_LOSSES:
                    logger.error(
                        "Max consecutive losses (%d) reached — stopping trading",
                        self.consecutive_losses,
                    )
                    self.stopped = True

                logger.info(
                    "[%s] CLOSED %s (%s) | PnL: %.2f | Balance: %.2f | Losses: %d",
                    mode,
                    order["side"].upper(),
                    reason,
                    pnl,
                    self.virtual_balance,
                    self.consecutive_losses,
                )
                return result
        else:
            # Real trading — send close order
            close_side = "sell" if order["side"] == "buy" else "buy"
            try:
                result = self.client.market_order(close_side, order["quantity"])
                self.active_order = None
                logger.info(
                    "[%s] CLOSED %s (%s)",
                    mode,
                    close_side.upper(),
                    reason,
                )
                return result
            except Exception as e:
                logger.error("Close order failed: %s", e)
                return None

        self.active_order = None
        return None

    # ─── Main Loop ─────────────────────────────────────

    def on_new_price(self, price: float) -> None:
        """Called by WebSocket or polling loop when new price arrives."""
        if self.stopped:
            return

        if config.PAPER_TRADING and hasattr(self.client, "set_price"):
            self.client.set_price(price)

    def tick(self, candles: list[dict]) -> None:
        """
        Called each bar/candle cycle to evaluate strategy.

        Args:
            candles: latest candle data (must include current in-progress candle)
        """
        if self.stopped:
            return

        from strategy.supertrend import Supertrend

        st = Supertrend(config.SUPERTREND_PERIOD, config.SUPERTREND_MULTIPLIER)
        signal = st.get_signal(candles)

        if signal:
            logger.info("Signal detected: %s @ %.2f", signal.direction.upper(), signal.price)

            if self.active_order:
                logger.info("Already in position — ignoring new signal")
                return

            self.open_position(signal)

    # ─── Status ────────────────────────────────────────

    def status_report(self) -> dict:
        """Return current trading status summary."""
        bal = self.client.get_balance()
        return {
            "balance": bal.get("balance", 0),
            "available": bal.get("available", 0),
            "position": self.active_order["side"].upper() if self.active_order else "flat",
            "consecutive_losses": self.consecutive_losses,
            "stopped": self.stopped,
            "paper_mode": config.PAPER_TRADING,
            "leverage": config.LEVERAGE,
        }
