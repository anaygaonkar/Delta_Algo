"""
Delta Exchange India REST + WebSocket client.
Handles authentication, orders, market data, and real-time price feeds.
"""

import hashlib
import hmac
import json
import logging
import time
from datetime import datetime
from typing import Any

import requests
import websocket

import config
from exchange.order import Order

logger = logging.getLogger("delta_client")


class DeltaClient:
    """REST + WebSocket client for Delta Exchange India."""

    def __init__(self, api_key: str = "", api_secret: str = "") -> None:
        self.api_key = api_key or config.API_KEY
        self.api_secret = api_secret or config.API_SECRET
        self.base_url = config.BASE_URL
        self.auth_url = config.AUTH_URL
        self.ws_url = config.WS_URL
        self.ws: websocket.WebSocketApp | None = None
        self.last_price: float = 0.0
        self._callbacks: list = []
        self._ws_connected = False

    # ─── Authentication Helpers ───────────────────────────

    def _sign(self, method: str, path: str, body: str = "") -> dict[str, str]:
        """Generate HMAC-SHA256 signature for authenticated requests."""
        timestamp = str(int(time.time()))
        message = f"{timestamp}{method}{path}{body}"
        signature = hmac.new(
            self.api_secret.encode(), message.encode(), hashlib.sha256
        ).hexdigest()
        return {
            "api-key": self.api_key,
            "timestamp": timestamp,
            "signature": signature,
            "Content-Type": "application/json",
        }

    def _get(
        self, path: str, params: dict | None = None, auth: bool = False
    ) -> Any:
        """Send authenticated or public GET request."""
        url = f"{self.auth_url if auth else self.base_url}{path}"
        headers = {}
        if auth:
            headers = self._sign("GET", path)
        resp = requests.get(url, headers=headers, params=params, timeout=15)
        resp.raise_for_status()
        result = resp.json()
        if result.get("success"):
            return result.get("result")
        raise RuntimeError(f"Delta GET error: {result}")

    def _post(
        self, path: str, payload: dict | None = None, auth: bool = True
    ) -> Any:
        """Send authenticated POST request."""
        url = f"{self.auth_url}{path}"
        body = json.dumps(payload or {})
        headers = self._sign("POST", path, body)
        resp = requests.post(url, headers=headers, data=body, timeout=15)
        resp.raise_for_status()
        result = resp.json()
        if result.get("success"):
            return result.get("result")
        raise RuntimeError(f"Delta POST error: {result}")

    # ─── Market Data (public) ───────────────────────────

    def get_markets(self) -> dict:
        """Fetch all listed contracts."""
        return self._get("/v2/products/options-and-futures?group=perpetual")

    def get_ticker(self, symbol: str | None = None) -> dict:
        """Get latest ticker for symbol."""
        sym = symbol or config.SYMBOL
        return self._get(f"/v2/public/mark_price/{sym}")

    def get_candles(
        self,
        symbol: str | None = None,
        interval: str = "",
        count: int = config.CANDLE_COUNT,
    ) -> list[dict]:
        """
        Fetch OHLCV candles.
        Returns list of dicts with keys: timestamp, open, high, low, close, volume.
        """
        sym = symbol or config.SYMBOL
        tf = interval or config.INTERVAL
        path = (
            f"/v2/public/candle/{sym}/{tf}?count={count}"
        )
        resp_data = self._get(path)
        # Delta returns list of dicts
        candles = []
        for c in resp_data or []:
            candles.append(
                {
                    "timestamp": c.get("close", 0),
                    "open": float(c.get("open", 0)),
                    "high": float(c.get("high", 0)),
                    "low": float(c.get("low", 0)),
                    "close": float(c.get("close", 0)),
                    "volume": float(c.get("volume", 0)),
                }
            )
        return candles

    # ─── Account (authenticated) ────────────────────────

    def get_balance(self) -> dict:
        """Return account balance info for USDT wallet."""
        result = self._get("/v2/wallet/portfolio?asset=usdt", auth=True)
        return {
            "balance": float(result.get("total_margin_balance", 0)),
            "available": float(result.get("available_balance", 0)),
            "margin_used": float(result.get("margin_balance", 0)),
        }

    def get_position(self, symbol: str | None = None) -> dict | None:
        """Return current position dict for symbol, or None if flat."""
        sym = symbol or config.SYMBOL
        positions = self._get("/v2/positions", auth=True) or []
        for p in positions:
            if p.get("contract_symbol") == sym:
                return {
                    "direction": p.get("direction", "long"),
                    "size": float(p.get("size", 0)),
                    "entry_price": float(p.get("average_fill_price", 0)),
                    "liq_price": float(p.get("estimated_liquidation_price", 0)),
                    "unrealised_pnl": float(p.get("unrealised_pnl", 0)),
                }
        return None

    # ─── Order Placement (authenticated) ────────────────

    def place_order(
        self,
        side: str,           # "buy" or "sell"
        quantity: float,
        price: float = 0.0,  # used for limit orders
        order_type: str = "market",
        product_id: int = config.PRODUCT_ID,
    ) -> dict:
        """
        Place order.
        Returns order details dict.
        """
        payload: dict[str, Any] = {
            "product_id": product_id,
            "order_type": order_type,
            "size": quantity,
            "side": side,
            "symbol": config.SYMBOL,
        }
        if order_type == "limit":
            payload["limit_price"] = str(round(price, 2))

        result = self._post("/v2/orders", payload)
        logger.info(
            "Order placed: %s %s %.4f @ %s",
            side.upper(),
            order_type,
            quantity,
            price if order_type == "limit" else "market",
        )
        return result

    def market_order(
        self, side: str, quantity: float, product_id: int = config.PRODUCT_ID
    ) -> dict:
        """Place a market order (simple wrapper)."""
        return self.place_order(side, quantity, order_type="market", product_id=product_id)

    def limit_order(
        self,
        side: str,
        quantity: float,
        price: float,
        product_id: int = config.PRODUCT_ID,
    ) -> dict:
        """Place a limit order (simple wrapper)."""
        return self.place_order(
            side, quantity, price=price, order_type="limit", product_id=product_id
        )

    def cancel_order(self, order_id: int) -> dict:
        """Cancel an open order by ID."""
        return self._post("/v2/orders", {"id": str(order_id), "action": "cancel"})

    def cancel_all(self) -> dict:
        """Cancel all open orders for all products."""
        return self._post("/v2/products/cancel_all_orders")

    def get_open_orders(self) -> list:
        """List all open orders."""
        return self._get("/v2/orders?order_state=open") or []

    # ─── Leverage ───────────────────────────────────────

    def set_leverage(self, leverage: int = config.LEVERAGE) -> None:
        """Set leverage multiplier for the current product."""
        self._post(
            "/v2/products/change_product_leverage",
            {"product_id": config.PRODUCT_ID, "leverage": leverage},
        )
        logger.info("Leverage set to %dx for product %s", leverage, config.PRODUCT_ID)

    # ─── WebSocket ──────────────────────────────────────

    def connect_ws(self, on_price: Any = None) -> None:
        """
        Connect to Delta WebSocket for real-time price.
        `on_price(new_price)` callback fires on each new tick.
        """
        def _on_open(ws):
            logger.info("WebSocket connected to Delta")
            # Subscribe to order book / trades for the symbol
            sub_msg = json.dumps({
                "type": "subscribe",
                "channel": f"l2_orderbook_{config.SYMBOL}",
                "market_identifiers": [config.PRODUCT_ID],
            })
            ws.send(sub_msg)

        def _on_message(ws, message):
            try:
                data = json.loads(message)
                if isinstance(data, dict) and "data" in data:
                    bid = data["data"].get("buy_price", 0)
                    ask = data["data"].get("sell_price", 0)
                    if bid and ask:
                        self.last_price = (bid + ask) / 2
                        if on_price:
                            on_price(self.last_price)
            except (json.JSONDecodeError, KeyError):
                pass

        def _on_error(ws, error):
            logger.error("WebSocket error: %s", error)

        def _on_close(ws, *args):
            logger.warning("WebSocket disconnected — reconnecting in 5s")
            self._ws_connected = False
            time.sleep(5)
            self.connect_ws(on_price)

        self.ws = websocket.WebSocketApp(
            self.ws_url,
            on_open=_on_open,
            on_message=_on_message,
            on_error=_on_error,
            on_close=_on_close,
        )
        self._ws_connected = True
        self.ws.run_forever(reconnect=5)

    def start_ws_background(self, on_price: Any = None) -> None:
        """Start WebSocket in a daemon thread (non-blocking)."""
        import threading

        thread = threading.Thread(
            target=self.connect_ws, args=(on_price,), daemon=True
        )
        thread.start()
        return

    def close_ws(self) -> None:
        """Gracefully close WebSocket connection."""
        if self.ws:
            self.ws.close()
            self._ws_connected = False
            logger.info("WebSocket closed")
