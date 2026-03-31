"""
Backtesting engine — runs Supertrend strategy against historical candles
and reports PnL, win rate, and trade statistics.
"""

import logging

import config

logger = logging.getLogger("backtest")


class BacktestTrade:
    def __init__(
        self,
        entry_idx: int,
        exit_idx: int,
        side: str,
        entry_price: float,
        exit_price: float,
        size: float,
        pnl: float,
        pnl_percent: float,
    ) -> None:
        self.entry_idx = entry_idx
        self.exit_idx = exit_idx
        self.side = side
        self.entry_price = entry_price
        self.exit_price = exit_price
        self.size = size
        self.pnl = pnl
        self.pnl_percent = pnl_percent


class BacktestResult:
    def __init__(self) -> None:
        self.trades: list[BacktestTrade] = []
        self.total_pnl: float = 0.0
        self.win_count: int = 0
        self.loss_count: int = 0
        self.max_consecutive_losses: int = 0

    @property
    def total_trades(self) -> int:
        return len(self.trades)

    @property
    def win_rate(self) -> float:
        if self.total_trades == 0:
            return 0.0
        return self.win_count / self.total_trades * 100

    @property
    def avg_pnl(self) -> float:
        if self.total_trades == 0:
            return 0.0
        return self.total_pnl / self.total_trades

    def summary(self) -> str:
        lines = [
            "=" * 60,
            "  BACKTEST RESULTS",
            "=" * 60,
            f"  Total trades:           {self.total_trades}",
            f"  Wins:                   {self.win_count}",
            f"  Losses:                 {self.loss_count}",
            f"  Win rate:               {self.win_rate:.1f}%",
            f"  Total PnL:              {self.total_pnl:+.4f}",
            f"  Average PnL per trade:  {self.avg_pnl:+.4f}",
            f"  Max consecutive losses: {self.max_consecutive_losses}",
            "=" * 60,
        ]
        if self.trades:
            lines.append("")
            lines.append(f"  {'#':>3} {'Dir':>4}  {'Entry':>10}  {'Exit':>10}  {'Size':>10}  {'PnL':>9}  {'PnL%':>6}")
            lines.append(f"  {'-'*3}  {'-'*4}  {'-'*10}  {'-'*10}  {'-'*10}  {'-'*9}  {'-'*6}")
            for i, t in enumerate(self.trades):
                lines.append(
                    f"  {i+1:>3} {t.side:>4}  {t.entry_price:>10.2f}  {t.exit_price:>10.2f}  "
                    f"{t.size:>10.4f}  {t.pnl:>+9.4f}  {t.pnl_percent:>+5.1f}%"
                )
        return "\n".join(lines)


def run_backtest(candles: list[dict]) -> BacktestResult:
    """
    Run Supertrend strategy on historical candles.

    Walks the candle array once, detecting every Supertrend flip.
    Opens a new position on each flip, exits at TP or SL.
    """
    from strategy.supertrend import Supertrend

    st = Supertrend(config.SUPERTREND_PERIOD, config.SUPERTREND_MULTIPLIER)
    # Pre-compute all signals
    all_signals = st.find_all_signals(candles)

    result = BacktestResult()
    balance = config.INITIAL_BALANCE
    consec_losses = 0

    in_position = False
    entry_signal: dict | None = None
    pos_side = ""
    pos_size = 0.0

    for sig_idx, signal in enumerate(all_signals):
        # Skip if already in a position
        if in_position:
            # Need to check if this signal happens *after* our current candle
            continue

        # Stop if consecutive losses exceeded
        if consec_losses >= config.MAX_CONSECUTIVE_LOSSES:
            logger.warning(
                "Max consecutive losses reached (%d) — stopping backtest",
                consec_losses,
            )
            break

        # Volatility filter
        # Compute ATR at this point
        window = candles[: signal["index"] + 1]
        if len(window) < config.SUPERTREND_PERIOD + 2:
            continue

        import numpy as np
        hs = np.array([c["high"] for c in window[-config.SUPERTREND_PERIOD - 1:]])
        ls = np.array([c["low"] for c in window[-config.SUPERTREND_PERIOD - 1:]])
        cs = np.array([c["close"] for c in window[-config.SUPERTREND_PERIOD - 1:]])
        atrs = st._compute_atr(hs, ls, cs, config.SUPERTREND_PERIOD, aligned=True)
        atr = atrs[-1]
        price = signal["price"]
        atr_pct = (atr / price * 100) if price > 0 else 0

        if atr_pct < config.MIN_ATR_PERCENT:
            logger.info(
                "FILTER: ATR %.3f%% below %.2f%% — skipping %s @ %.2f",
                atr_pct, config.MIN_ATR_PERCENT, signal["direction"], price,
            )
            continue

        # Safety: liquidation distance vs SL
        side = signal["direction"]
        entry_price = price
        # Safety: SL must be inside liquidation distance
        liq_distance = 1.0 / config.LEVERAGE  # 0.01 with 100x
        sl_distance = config.SL_PERCENT         # 0.0075 (0.75%)
        if sl_distance >= liq_distance:
            logger.info("SAFETY: SL (%.3f%%) beyond/at liquidation (%.2f%%) — skipping %s",
                         sl_distance * 100, liq_distance * 100, side)
            continue

        # Position sizing
        margin = balance * config.POSITION_SIZE_PERCENT
        quantity = (margin * config.LEVERAGE) / entry_price

        tp = entry_price * (1 + config.TP_PERCENT) if side == "buy" else entry_price * (1 - config.TP_PERCENT)

        in_position = True
        entry_signal = signal
        pos_side = side
        pos_size = quantity

        logger.info(
            "BACKTEST %s #%d @ %.2f | size=%.4f | TP=%.2f | SL=%.2f",
            pos_side.upper(),
            len(result.trades) + 1,
            entry_price,
            pos_size,
            tp,
            sl,
        )

        # Walk forward: check if price hits TP or SL before the NEXT flip
        exit_price = None
        next_sig_idx = sig_idx + 1 if sig_idx + 1 < len(all_signals) else None
        search_end = len(candles) if next_sig_idx is None else all_signals[next_sig_idx]["index"]

        for i in range(signal["index"] + 1, search_end):
            px = candles[i]["close"]
            if side == "buy":
                if px <= sl:
                    exit_price = sl
                    break
                elif px >= tp:
                    exit_price = tp
                    break
            else:
                if px >= sl:
                    exit_price = sl
                    break
                elif px <= tp:
                    exit_price = tp
                    break

        # If exit not reached, close at next signal price
        if exit_price is None:
            exit_price = price  # fallback (should not happen in normal flow)

        # Compute PnL
        if pos_side == "buy":
            pnl = (exit_price - entry_price) * pos_size
        else:
            pnl = (entry_price - exit_price) * pos_size

        pnl_pct = (exit_price - entry_price) / entry_price * 100 if pos_side == "buy" else (entry_price - exit_price) / entry_price * 100
        balance += pnl

        trade = BacktestTrade(
            entry_idx=signal["index"],
            exit_idx=search_end if exit_price is None else signal["index"] + (exit_price - entry_price if True else 0),
            side=pos_side,
            entry_price=entry_price,
            exit_price=exit_price,
            size=pos_size,
            pnl=pnl,
            pnl_percent=pnl_pct,
        )
        result.trades.append(trade)
        result.total_pnl += pnl

        if pnl > 0:
            result.win_count += 1
            consec_losses = 0
        else:
            result.loss_count += 1
            consec_losses += 1
            if consec_losses > result.max_consecutive_losses:
                result.max_consecutive_losses = consec_losses

        in_position = False
        entry_signal = None

    # Final stats
    result.total_pnl = sum(t.pnl for t in result.trades) if result.trades else 0.0
    return result
