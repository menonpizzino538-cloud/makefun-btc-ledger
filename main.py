#!/usr/bin/env python3
"""BTC Ledger bot (agent-fun/btc-ledger/v1).

Reads one candle line per asset on stdin, answers exactly one decision
line per candle on stdout, then exits at end of input.

Protocol (from the competition kit's protocol.schema.json and RULES.txt):
  in:  {"asset":"ETH","t":<close ms>,"open":"...","high":"...","low":"...",
        "close":"...","volume":"0"}   prices are integer strings in pBTC
        (10^-12 BTC) per whole unit; volume is always "0".
  out: {"action":"hold"} | {"action":"buy","pct":N} | {"action":"sell","pct":N}
        N is a whole percent of total holdings, 20..100.
  A buy/sell fills at the asset's next candle open with a 0.3% fee.
  An order decided on the last step never fills.

Scoring: score = final BTC x (1 - worst drawdown), so the strategy
protects the downside as hard as it chases upside.

Strategy (per asset, independent ledgers, one shared BTC balance):
  * Trend filter: fast EMA (span 12, 3 hours) vs slow EMA (span 48,
    12 hours) on closes. Enter on a fresh cross of fast above slow
    (with 0.2% hysteresis) and only while the slow EMA itself has
    risen over the last 4 candles, so entries follow an established
    uptrend, not a bounce. Exit when fast crosses back below slow.
  * Trailing stop: while holding, sell if the close falls 2% below the
    highest close seen since entry.
  * Drawdown guard: track total-holdings equity against its peak; if
    equity falls more than 2.5% below the peak, flatten every position
    (this step and the next, so each asset gets sold), rebase the peak
    at the flattened equity, and pause new entries for 16 steps
    (4 hours).
  * Position size: 30% of total holdings per entry, so up to three
    assets can be held at once without overdrawing the BTC balance.
  * The bot keeps its own exact integer ledger (same arithmetic as the
    rules: floor divisions, 0.3% fee) so its view of balance, positions
    and equity matches the harness.

Standard library only. No network, no randomness, no wall-clock use:
two runs on the same candles give byte-identical answers.
"""

import json
import sys

# --- constants -----------------------------------------------------------

START_BTC = 10 ** 12          # 1 BTC in pBTC
FEE_NUM = 9970                # keep 99.70% after the 0.3% fee
FEE_DEN = 10000
SCALE = 10 ** 12              # quantity is counted in 10^-12 units

FAST_SPAN = 12                # fast EMA span (candles, 3 hours)
SLOW_SPAN = 48                # slow EMA span (candles, 12 hours)
WARMUP = 48                   # closes needed before any entry
ENTRY_HYSTERESIS = 1.002      # fast must clear slow by 0.2% to enter
SLOPE_LOOKBACK = 4            # enter only if the slow EMA rose over
                              # the last 4 candles (0 disables the check)
ENTRY_PCT = 30                # percent of total holdings per entry
EXIT_PCT = 100                # a sell of 100 closes the whole position
TRAIL_PCT = 0.98              # trailing stop: 2% below peak close
DRAWDOWN_LIMIT_BPS = 250      # flatten + pause if equity drops 2.5%
COOLDOWN_STEPS = 16           # steps to pause entries after a flatten
STEP_MS = 900000              # 15 minutes per candle


def value_pbtc(qty, price):
    """Value of qty (1e-12 units) at price (pBTC per whole unit)."""
    return (qty * price) // SCALE


class AssetState:
    """Per-asset price history, signals and position."""

    __slots__ = ("closes", "ema_fast", "ema_slow", "slow_hist", "above",
                 "qty", "peak_close", "pending", "last_t")

    def __init__(self):
        self.closes = []        # recent closes, ints, oldest first
        self.ema_fast = None    # float EMA of closes, span 12
        self.ema_slow = None    # float EMA of closes, span 48
        self.slow_hist = []     # recent slow EMA values, oldest first
        self.above = False      # fast above slow (with hysteresis)
        self.qty = 0            # position, in 1e-12 units
        self.peak_close = 0     # highest close since entry
        self.pending = None     # ("buy", spend) | ("sell", amount) | None
        self.last_t = None      # t of the last line seen for this asset


class LedgerBot:
    def __init__(self):
        self.balance = START_BTC     # BTC balance, pBTC
        self.assets = {}             # symbol -> AssetState
        self.peak_equity = START_BTC
        self.cooldown_until = -1     # step index; entries paused below it
        self.flatten_until = -1      # step index; sell any holding up to it
        self.step = 0                # current step index (t // STEP_MS)
        self.reserved = 0            # spend of pending buys, pBTC

    # -- ledger helpers ---------------------------------------------------

    def latest_close(self, symbol):
        st = self.assets[symbol]
        if st.closes:
            return st.closes[-1]
        return 0

    def total_holdings(self):
        """E: BTC balance + every position at its latest close, no fee."""
        total = self.balance
        for symbol, st in self.assets.items():
            if st.qty and st.closes:
                total += value_pbtc(st.qty, st.closes[-1])
        return total

    def process_fill(self, symbol, open_price):
        """Apply the asset's pending order at this candle's open."""
        st = self.assets[symbol]
        pending = st.pending
        st.pending = None
        if pending is None:
            return
        kind, amount = pending
        if kind == "buy":
            spend = amount
            self.reserved -= spend
            qty = ((spend * FEE_NUM // FEE_DEN) * SCALE) // open_price
            if qty <= 0:
                return  # rejected at the fill: takes no BTC
            self.balance -= spend
            st.qty += qty
            st.peak_close = 0  # set from the fill line's close below
        else:  # sell
            qty = amount
            if qty <= 0 or st.qty <= 0:
                return
            qty = min(qty, st.qty)
            proceeds = value_pbtc(qty, open_price) * FEE_NUM // FEE_DEN
            self.balance += proceeds
            st.qty -= qty
            if st.qty == 0:
                st.peak_close = 0

    # -- decision ---------------------------------------------------------

    def decide(self, symbol, line):
        st = self.assets[symbol]
        close = int(line["close"])
        open_price = int(line["open"])
        t = int(line["t"])
        self.step = t // STEP_MS

        # A new candle for this asset: the previous step's order fills
        # at this candle's open, before anything else.
        if st.last_t is not None and t != st.last_t:
            self.process_fill(symbol, open_price)
        st.last_t = t

        # Update price history and EMAs.
        st.closes.append(close)
        if len(st.closes) > 64:
            del st.closes[0]
        alpha_fast = 2.0 / (FAST_SPAN + 1)
        alpha_slow = 2.0 / (SLOW_SPAN + 1)
        if st.ema_fast is None:
            st.ema_fast = float(close)
            st.ema_slow = float(close)
        else:
            st.ema_fast += alpha_fast * (close - st.ema_fast)
            st.ema_slow += alpha_slow * (close - st.ema_slow)
        st.slow_hist.append(st.ema_slow)
        if len(st.slow_hist) > SLOPE_LOOKBACK + 1:
            del st.slow_hist[0]
        if st.qty:
            if close > st.peak_close:
                st.peak_close = close

        # Equity, peak and drawdown guard.
        equity = self.total_holdings()
        if equity > self.peak_equity:
            self.peak_equity = equity
        drawdown_bps = 0
        if self.peak_equity > 0:
            drawdown_bps = (self.peak_equity - equity) * 10000 // self.peak_equity
        if drawdown_bps > DRAWDOWN_LIMIT_BPS and self.step > self.flatten_until:
            # Flatten everything, rebase the peak at the flattened
            # equity, and pause new entries for a while. The rebase
            # matters: while flat the equity is constant, so without
            # it the old peak would keep the guard tripped and block
            # entries forever. The flatten window covers this step
            # and the next, so assets whose line already passed this
            # step still get sold on their next line.
            self.peak_equity = equity
            self.cooldown_until = self.step + COOLDOWN_STEPS
            self.flatten_until = self.step + 1
        if self.step <= self.flatten_until and st.qty:
            return self._sell(symbol, EXIT_PCT)

        # Trend state.
        above_now = st.ema_fast > st.ema_slow * ENTRY_HYSTERESIS
        crossed_up = above_now and not st.above
        crossed_down = (not above_now) and st.above and \
            st.ema_fast < st.ema_slow
        st.above = above_now

        if st.qty:
            # Holding: trailing stop first, then trend exit.
            if st.peak_close and close < st.peak_close * TRAIL_PCT:
                return self._sell(symbol, EXIT_PCT)
            if crossed_down:
                return self._sell(symbol, EXIT_PCT)
            return {"action": "hold"}

        # Flat: only a fresh cross enters, after warmup and cooldown,
        # and only while the slow trend itself is rising.
        if self.step < self.cooldown_until:
            return {"action": "hold"}
        if len(st.closes) < WARMUP:
            return {"action": "hold"}
        if not crossed_up:
            return {"action": "hold"}
        if SLOPE_LOOKBACK > 0:
            if len(st.slow_hist) <= SLOPE_LOOKBACK:
                return {"action": "hold"}
            if st.ema_slow <= st.slow_hist[0]:
                return {"action": "hold"}
        return self._buy(symbol, ENTRY_PCT)

    def _buy(self, symbol, pct):
        st = self.assets[symbol]
        equity = self.total_holdings()
        spend = equity * pct // 100
        if spend <= 0:
            return {"action": "hold"}
        if spend > self.balance - self.reserved:
            return {"action": "hold"}
        st.pending = ("buy", spend)
        self.reserved += spend
        return {"action": "buy", "pct": pct}

    def _sell(self, symbol, pct):
        st = self.assets[symbol]
        if st.qty <= 0:
            return {"action": "hold"}
        equity = self.total_holdings()
        close = st.closes[-1]
        amount = (equity * pct // 100) * SCALE // close
        if amount <= 0:
            return {"action": "hold"}
        if amount >= st.qty:
            amount = st.qty
        st.pending = ("sell", amount)
        return {"action": "sell", "pct": pct}


def main():
    bot = LedgerBot()
    out = sys.stdout
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
            symbol = msg["asset"]
            int(msg["close"])
            int(msg["open"])
            int(msg["t"])
        except (ValueError, KeyError, TypeError):
            out.write('{"action":"hold"}\n')
            out.flush()
            continue
        if symbol not in bot.assets:
            bot.assets[symbol] = AssetState()
        try:
            decision = bot.decide(symbol, msg)
        except Exception:
            decision = {"action": "hold"}
        out.write(json.dumps(decision, separators=(",", ":")) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
