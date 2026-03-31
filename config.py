import os

# ─────────────────────────────────────────────
# 🔐 Delta Exchange India API Credentials
# ─────────────────────────────────────────────
API_KEY = os.environ.get("DELTA_API_KEY", "YOUR_API_KEY_HERE")
API_SECRET = os.environ.get("DELTA_API_SECRET", "YOUR_API_SECRET_HERE")

# API Endpoints
BASE_URL = "https://public.delta.exchange"
AUTH_URL = "https://api.delta.exchange"
WS_URL = "wss://ws.delta.exchange/socket.io/?EIO=3&transport=websocket"

# ─────────────────────────────────────────────
# 📊 Trading Instrument
# ─────────────────────────────────────────────
SYMBOL = "btc_usdt"          # Default trading pair
PRODUCT_ID = 2047              # BTC_USDT perpetual on Delta India (verify in Delta docs)
INTERVAL = "minute"            # Candle timeframe: minute, minute_5, minute_15, hour, hour_4

# ─────────────────────────────────────────────
# 📈 Strategy Config (Supertrend)
# ─────────────────────────────────────────────
SUPERTREND_PERIOD = 19
SUPERTREND_MULTIPLIER = 5
CANDLE_COUNT = 100             # Number of historical candles to fetch

# Smart Filters
# Minimum ATR % of price to avoid sideways markets
MIN_ATR_PERCENT = 0.05         # ATR must be at least 0.05% of price
# Confirmation: need confirmation candle after crossover signal
CONFIRMATION_CANDLES = 1       # Wait N candles after signal to confirm trend

# ─────────────────────────────────────────────
# 💰 Trading Configuration
# ─────────────────────────────────────────────
INITIAL_BALANCE = 10.0         # Starting balance in USDT (for paper trading)
MIN_BALANCE = 10.0             # Minimum balance required to trade
LEVERAGE = 100                 # 1-100x leverage

# Position Sizing
POSITION_SIZE_PERCENT = 0.15   # 15% of balance per trade (0.10 – 0.20)

# Take Profit & Stop Loss
TP_PERCENT = 0.15              # 15% take profit (0.10 – 0.20)
SL_PERCENT = 0.0075            # 0.75% stop loss (0.005 – 0.01)

# Safety: liquidation must be at least this far from SL
LIQUIDATION_SAFETY_MARGIN = 2  # SL must be >= 2x away from liquidation vs entry

# ─────────────────────────────────────────────
# ⏱ Trade Control
# ─────────────────────────────────────────────
MAX_OPEN_TRADES = 1            # Max concurrent trades
TRADE_COOLDOWN_SECONDS = 45   # Seconds between trades (30–60)

# ─────────────────────────────────────────────
# 🛡 Safety Mechanism
# ─────────────────────────────────────────────
MAX_CONSECUTIVE_LOSSES = 3     # Stop trading after this many losses in a row
LOSS_RESET_ON_WIN = True       # Reset consecutive loss counter on win

# ─────────────────────────────────────────────
# ☁️ Paper Trading Toggle
# ─────────────────────────────────────────────
PAPER_TRADING = True           # True = simulate, False = real API trades

# ─────────────────────────────────────────────
# 📊 Logging Configuration
# ─────────────────────────────────────────────
LOG_DIR = "logs"
LOG_FILE = "trading_bot.log"
LOG_LEVEL = "INFO"
