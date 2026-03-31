"""
Paper trading client — mirrors the DeltaClient interface
but simulates all trades with virtual balance.
"""

import logging
import time
from typing import Any

import config

logger = logging.getLogger("paper_client")


class PaperClient:
    """Simulated exchange client for paper trading."""

    def __init__(self, initial_balance: float = config.INITIAL_BALANCE) -> None:
        self.api_key = "PAPER"
        self.api_secret = "PAPER"
        self.base_url = "PAPER"
        self.auth_url = "PAPER"
        self.ws_url = "PAPER"

        self.balance = initial_balance
        self.initial_balance = initial_balance
        self.last_price: float = 0.0
        self.ws = None

        # Paper position tracking
        self.position: dict[str, Any] = {}         # empty = no position
        self._order_counter = 0
        self.order_history: list[dict] = []
        self.tp_order_id: int | None = None
        self.sl_order_id: int | None = None

    # ─── Balance ────────────────────────────────────────

    def get_balance(self) -> dict:
        unrealised = 0.0
        if self.position:
            unrealised = self.position.get("unrealised_pnl", 0.0)
        return {
            "balance": self.balance + unrealised,
            "available": self.balance if not self.position else self.balance,
            "margin_used": self.balance - (self.balance - self.position.get("margin", 0) if self.position else self.balance),
        }

    # ─── Market Data (delegate to Delta public API) ─────
    # PaperClient delegates candle/price fetching to the real public Delta API.
    # These methods are implemented by the parent using exchange API or
    # by main.py calling a separate real REST client for market data only.

    def _not_implemented(self):
        raise RuntimeError(
            "PaperClient does not implement market data. "
            "Use a separate DeltaClient (no auth) for candle/price fetching, "
            "or pass price directly via set_price()."
        )

    def get_candles(self, *args, **kwargs):
        return self._not_implemented()

    def get_ticker(self, *args, **kwargs):
        return self._not_implemented()

    # ─── Simulated Orders ──────────────────────────────

    def market_order(self, side: str, quantity: float, product_id: int = 1) -> dict:
        """Simulate a market order at current price."""
        if not self.last_price:
            raise RuntimeError("No last_price set — cannot simulate market_order")
        self._order_counter += 1
        oid = self._order_counter

        entry_price = self.last_price
        margin = (entry_price * quantity) / config.LEVERAGE

        # Check if enough balance
        if margin > self.balance * config.POSITION_SIZE_PERCENT * 2:
            raise RuntimeError(
                f"Paper margin {margin:.2f} exceeds safe balance usage"
            )

        self.position = {
            "order_id": oid,
            "side": side,
            "size": quantity,
            "entry_price": entry_price,
            "margin": margin,
            "liquidation_price": self._calc_liq_price(side, entry_price, config.LEVERAGE),
            "unrealised_pnl": 0.0,
            "open_time": time.time(),
        }

        # Auto place simulated TP / SL
        sl_price = self._calc_sl_price(side, entry_price)
        tp_price = self._calc_tp_price(side, entry_price)

        self.order_history.append(
            {
                "id": oid,
                "side": side,
                "size": quantity,
                "price": entry_price,
                "sl": sl_price,
                "tp": tp_price,
                "time": time.time(),
                "type": "market",
                "status": "filled",
            }
        )

        logger.info(
            "[PAPER] %s %.4f @ %.2f | margin=%.2f | SL=%.2f | TP=%.2f | liq=%.2f",
            side.upper(),
            quantity,
            entry_price,
            margin,
            sl_price,
            tp_price,
            self.position["liquidation_price"],
        )
        return {"id": oid, "status": "filled", "side": side, "size": quantity, "price": entry_price}

    def limit_order(self, side: str, quantity: float, price: float, product_id: int = 1) -> dict:
        """Simulate a limit order — fills immediately if price is at or past limit."""
        if not self.last_price:
            raise RuntimeError("No last_price set")
        # Simple fill logic: if market price crosses limit, fill
        fills = (
            (side == "buy" and self.last_price <= price)
            or (side == "sell" and self.last_price >= price)
        )
        if fills:
            old_price = self.last_price
            self.last_price = price
            result = self.market_order(side, quantity, product_id)
            self.last_price = old_price
            return result
        logger.info("[PAPER] Limit order @ %.2f not filled — current %.2f", price, self.last_price)
        return {"id": 0, "status": "pending"}

    def place_order(self, side, quantity, price=0, order_type="market", product_id=1):
        if order_type == "limit":
            return self.limit_order(side, quantity, price, product_id)
        return self.market_order(side, quantity, product_id)

    def close_position(self) -> dict | None:
        """Close the open position at current market price."""
        if not self.position:
            return None
        pos = self.position
        side = pos["side"]
        close_side = "sell" if side == "buy" else "buy"
        exit_price = self.last_price

        # Calculate PnL
        if side == "buy":
            pnl = (exit_price - pos["entry_price"]) * pos["size"]
        else:
            pnl = (pos["entry_price"] - exit_price) * pos["size"]

        self.balance += pnl

        self.order_history.append(
            {
                "id": pos["order_id"],
                "side": side,
                "exit_side": close_side,
                "entry_price": pos["entry_price"],
                "exit_price": exit_price,
                "size": pos["size"],
                "pnl": pnl,
                "margin": pos["margin"],
                "time": time.time(),
                "status": "closed",
            }
        )

        logger.info(
            "[PAPER] CLOSED %s | entry=%.2f | exit=%.2f | PnL=%.2f | balance=%.2f",
            side.upper(),
            pos["entry_price"],
            exit_price,
            pnl,
            self.balance,
        )

        self.position = {}
        return {"pnl": pnl, "balance": self.balance, "status": "closed"}

    def cancel_order(self, order_id: int) -> dict:
        return {"status": "cancelled", "id": order_id}

    def cancel_all(self) -> dict:
        return {"status": "cancelled_all"}

    def get_open_orders(self) -> list:
        return []

    def get_position(self, symbol: str | None = None) -> dict | None:
        if self.position:
            return self.position.copy()
        return None

    # ─── Price update (called by strategy loop) ────────

    def set_price(self, price: float) -> None:
        """Update current market price and check TP/SL triggers."""
        self.last_price = price
        self._check_tp_sl()
        # Update unrealised PnL
        if self.position:
            pos = self.position
            if pos["side"] == "buy":
                pos["unrealised_pnl"] = (price - pos["entry_price"]) * pos["size"]
            else:
                pos["unrealised_pnl"] = (pos["entry_price"] - price) * pos["size"]

    # ─── Internal TP/SL check ──────────────────────────

    def _check_tp_sl(self) -> None:
        """Check if current price hits TP or SL and close position if so."""
        if not self.position:
            return
        pos = self.position
        price = self.last_price
        entry = pos["entry_price"]
        sl = self._calc_sl_price(pos["side"], entry)
        tp = self._calc_tp_price(pos["side"], entry)

        triggered = False
        reason = ""
        if pos["side"] == "buy":
            if price <= sl:
                triggered = True
                reason = "STOP LOSS"
            elif price >= tp:
                triggered = True
                reason = "TAKE PROFIT"
        else:
            if price >= sl:
                triggered = True
                reason = "STOP LOSS"
            elif price <= tp:
                triggered = True
                reason = "TAKE PROFIT"

        if triggered:
            logger.info("[PAPER] %s triggered @ %.2f", reason, price)
            self.close_position()

    # ─── Helper calculations ───────────────────────────

    def _calc_liq_price(self, side: str, entry: float, leverage: int) -> float:
        """Estimate liquidation price."""
        margin_ratio = 1.0 / leverage
        if side == "buy":
            return entry * (1 - margin_ratio)
        else:
            return entry * (1 + margin_ratio)

    def _calc_sl_price(self, side: str, entry: float) -> float:
        if side == "buy":
            return entry * (1 - config.SL_PERCENT)
        return entry * (1 + config.SL_PERCENT)

    def _calc_tp_price(self, side: str, entry: float) -> float:
        if side == "buy":
            return entry * (1 + config.TP_PERCENT)
        return entry * (1 - config.TP_PERCENT)

    def check_trade_safety(self, side: str, entry: float) -> tuple[bool, str]:
        """Check if SL is safely away from liquidation price."""
        liq = self._calc_liq_price(side, entry, config.LEVERAGE)
        sl = self._calc_sl_price(side, entry)
        dist_liq = abs(entry - liq) / entry
        dist_sl = abs(entry - sl) / entry
        # SL must be at most 90% of liquidation distance
        if dist_sl > dist_liq * 0.9:
            return False, (
                f"Unsafe: SL {dist_sl*100:.3f}% too close to "
                f"liquidation {dist_liq*100:.2f}%"
            )
        return True, f"Safe — SL {dist_sl*100:.2f}%, liq at {dist_liq*100:.2f}%"
