"""
Order dataclass for tracking active trades.
"""

from dataclasses import dataclass, field
from time import time


@dataclass
class Order:
    order_id: str | int
    side: str              # "buy" or "sell"
    symbol: str
    size: float
    entry_price: float
    margin: float
    tp_price: float
    sl_price: float
    liq_price: float
    open_time: float = field(default_factory=time)
    close_price: float | None = None
    pnl: float = 0.0
    status: str = "open"   # open / closed / stopped

    @property
    def is_open(self) -> bool:
        return self.status == "open"

    @property
    def hold_time(self) -> float:
        close = self.close_time if self.close_price else time()
        return close - self.open_time
