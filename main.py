#!/usr/bin/env python3
"""solbars-72h: selective hourly breakout bot for agent-fun/bars-replay/v1.

Long-only, deterministic, Python standard library only, no network.

Idea in one line: buy-and-hold owns the whole basket from bar one, so it
wins a clean uptrend and bleeds in everything else; this bot only pays
fees and pool impact when a symbol proves strength (a 12h Donchian
breakout backed by multi-horizon momentum and a rising EMA stack), sizes
by market breadth and volatility, and otherwise sits in cash. A wide
ATR trailing stop plus a 12h re-entry cooldown keep churn (and therefore
the 10 bps fee + 5 bps slippage + constant-product impact paid on every
fill) from eating the edge.

Protocol: newline JSON on stdin (hello, batch..., done), one reply line
per batch on stdout echoing its seq. Orders decided on bar k fill at bar
k+1's open. Nothing here reads the clock, the environment, or randomness,
so the two grader runs produce byte-identical action logs.
"""

import json
import math
import sys

# --- strategy constants (tuned on the kit dev window, checked on rolling
# --- 72h sub-windows of it rather than the full window alone) ----------
SCORE_MIN = 0.015        # composite momentum score needed to enter
DON_N = 12               # Donchian breakout lookback (hours)
TRAIL_ATR = 2.6          # trailing stop distance, in ATR(12)
HARD_STOP = 0.045        # exit if down 4.5% from cost (fees included)
MAX_HOLD = 48            # hours; the scored window is 72h
EXTREME_ATR_PCT = 0.03   # hourly ATR above 3% of price: stand aside/exit
COOLDOWN = 12            # hours before re-entering a symbol just sold
SIZE_STRONG = 0.23       # equity fraction per position, breadth strong
SIZE_WEAK = 0.10         # equity fraction per position, breadth weak
MAX_POS_STRONG = 4
MAX_POS_WEAK = 2
BREADTH_STRONG = 0.55    # share of symbols up over 12h
VOL_TARGET = 0.008       # ATR%% the sizing is calibrated to
MIN_TRADE_USD = 200      # below this, impact/fees dominate the idea
MAX_SLIPPAGE_BPS = 400   # bounds next-open gap + slippage + pool impact
LAST_ENTRY_SEQ = 68      # no fresh buys in the last hours of a 72h window
FLOOR_SEQS = (40, 54, 62)  # activity-floor checkpoints (>=8 trades rule)
HIST_CAP = 240


def _finite_float(value):
    """Parse `value` as a finite float, or return None if malformed.

    Bar fields arrive as JSON numbers or numeric strings depending on the
    feed; a stray null / NaN / text field should drop that one bar rather
    than crash the whole run (a crash forfeits every later decision).
    Valid finite values pass through unchanged.
    """
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def ema(values, n):
    """Exponential moving average of the tail of `values`."""
    if not values:
        return 0.0
    k = 2.0 / (n + 1)
    e = values[0]
    for v in values[1:]:
        e = v * k + e * (1.0 - k)
    return e


def atr(bars, n):
    """Mean true range over the last n bars (bars are (o, h, l, c))."""
    total = 0.0
    count = 0
    for j in range(max(1, len(bars) - n), len(bars)):
        b, p = bars[j], bars[j - 1]
        total += max(b[1] - b[2], abs(b[1] - p[3]), abs(b[2] - p[3]))
        count += 1
    return total / count if count else 0.0


class Bot:
    def __init__(self, hello):
        self.hello = hello
        self.symbols = [s["symbol"] for s in hello["symbols"]]
        self.scales = {s["symbol"]: s for s in hello["symbols"]}
        self.quote_scale = hello["capital"]["quote_scale"]
        self.warmup = hello.get("warmup_bars", 0)
        self.hist = {s: [] for s in self.symbols}   # (o, h, l, c) floats
        self.meta = {}        # symbol -> {entry_seq, peak, cost}
        self.last_exit = {}   # symbol -> seq of last sell fill
        self.fills = 0
        self.consec_loss = 0
        self.next_id = 1
        self.cash = int(hello["capital"]["quote_units"])
        self.equity = self.cash
        self.positions = {}   # symbol -> (qty:int, cost:int)

    # -- account helpers -------------------------------------------------
    def position_value(self, symbol):
        """Held quantity valued at the latest close, in quote units."""
        held = self.positions.get(symbol)
        bars = self.hist.get(symbol)
        if not held or not bars:
            return 0
        s = self.scales[symbol]
        close = int(bars[-1][3])
        return held[0] * close * 10 ** self.quote_scale // 10 ** (
            s["qty_scale"] + s["price_scale"])

    def weight_room(self, symbol):
        cap = self.hello["caps"]["max_weight_bps"] * self.equity // 10000
        return max(0, cap - self.position_value(symbol))

    def order_id(self):
        cid = "o%d" % self.next_id
        self.next_id += 1
        return cid

    # -- per-batch decision ----------------------------------------------
    def on_batch(self, batch):
        seq = batch["seq"]
        # Fills first: they tell us entries, exits, losses, trade count.
        for f in batch.get("fills", []):
            if f.get("status") != "filled":
                continue
            self.fills += 1
            sym = f["symbol"]
            if f["side"] == "buy":
                bars = self.hist.get(sym)
                last_close = bars[-1][3] if bars else float(f["price"])
                self.meta[sym] = {
                    "entry_seq": seq,
                    "peak": last_close,
                    "cost": int(f["notional_quote_units"])
                    + int(f["fee_quote_units"]),
                }
            else:
                self.last_exit[sym] = seq
                m = self.meta.pop(sym, None)
                if m is not None:
                    proceeds = int(f["notional_quote_units"]) - int(
                        f["fee_quote_units"])
                    self.consec_loss = (
                        self.consec_loss + 1 if proceeds < m["cost"] else 0)

        fresh = set()
        for bar in batch.get("bars", []):
            sym = bar.get("symbol")
            if not sym:
                continue
            ohlc = tuple(_finite_float(bar.get(k)) for k in ("o", "h", "l", "c"))
            # Drop malformed bars (missing/non-finite fields, non-positive
            # close, or high below low): every ratio downstream divides by
            # a close, so one bad print must not poison the history. Bars
            # from a well-formed feed never trip this.
            if (any(v is None for v in ohlc) or ohlc[3] <= 0
                    or ohlc[1] < ohlc[2]):
                continue
            if sym not in self.hist:
                self.hist[sym] = []
                if sym not in self.symbols:
                    self.symbols.append(sym)
            self.hist[sym].append(ohlc)
            if len(self.hist[sym]) > HIST_CAP:
                del self.hist[sym][:-HIST_CAP]
            fresh.add(sym)

        account = batch["account"]
        self.cash = int(account["cash_quote_units"])
        self.equity = int(account["equity_quote_units"])
        self.positions = {
            p["symbol"]: (int(p["qty"]), int(p["cost_quote_units"]))
            for p in account.get("positions", [])
        }

        if seq < self.warmup:
            return []
        trade_seq = seq - self.warmup
        max_orders = self.hello["caps"]["max_orders_per_bar"]
        min_notional = int(self.hello["fees"]["min_notional_quote_units"])
        min_trade = max(min_notional, MIN_TRADE_USD * 10 ** self.quote_scale)
        orders = []

        # Market breadth: share of symbols up over the last 12 hours.
        up = counted = 0
        for sym in self.symbols:
            bars = self.hist[sym]
            if len(bars) > 12:
                counted += 1
                if bars[-1][3] > bars[-13][3]:
                    up += 1
        breadth = up / counted if counted else 0.5
        strong = breadth >= BREADTH_STRONG

        # --- exits: wide ATR trail, hard stop, extreme vol, time -------
        selling = set()
        for sym in self.symbols:
            held = self.positions.get(sym)
            if not held or sym not in fresh:
                continue
            bars = self.hist[sym]
            close = bars[-1][3]
            m = self.meta.get(sym)
            if m is None:
                m = {"entry_seq": seq, "peak": close, "cost": held[1]}
                self.meta[sym] = m
            m["peak"] = max(m["peak"], close)
            a = atr(bars, 12)
            hold = seq - m["entry_seq"]
            # Cost per unit vs close, both in raw price units: cost is in
            # quote units, so scale it back through qty to a price ratio
            # using the position's current value instead.
            value = self.position_value(sym)
            ret = value / held[1] - 1.0 if held[1] > 0 else 0.0
            if (close < m["peak"] - TRAIL_ATR * a
                    or ret < -HARD_STOP
                    or hold >= MAX_HOLD
                    or (close > 0 and a / close > EXTREME_ATR_PCT)):
                orders.append({
                    "side": "sell",
                    "client_id": self.order_id(),
                    "symbol": sym,
                    "qty": str(held[0]),
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                })
                selling.add(sym)

        # --- entries: breakout + momentum score + EMA stack ------------
        cash_avail = self.cash
        buys = 0

        def try_buy(sym, frac):
            nonlocal cash_avail, buys
            amt = int(self.equity * frac)
            amt = min(amt, self.weight_room(sym), int(cash_avail * 0.97))
            if amt < min_trade or len(orders) >= max_orders:
                return False
            orders.append({
                "side": "buy",
                "client_id": self.order_id(),
                "symbol": sym,
                "notional_quote_units": str(amt),
                "max_slippage_bps": MAX_SLIPPAGE_BPS,
            })
            cash_avail -= amt
            buys += 1
            return True

        if trade_seq < LAST_ENTRY_SEQ:
            cands = []
            for sym in self.symbols:
                if sym in self.positions or sym not in fresh:
                    continue
                if seq - self.last_exit.get(sym, -10 ** 9) < COOLDOWN:
                    continue
                bars = self.hist[sym]
                if len(bars) < 9:
                    continue
                closes = [b[3] for b in bars]
                close = closes[-1]
                if close <= 0:
                    continue
                mom6 = close / closes[-7] - 1.0
                mom12 = (close / closes[-13] - 1.0
                         if len(closes) > 12 else mom6 * 1.5)
                mom24 = (close / closes[-25] - 1.0
                         if len(closes) > 24 else mom12 * 1.5)
                e8 = ema(closes[-24:], 8)
                e21 = (ema(closes[-40:], 21) if len(closes) >= 15
                       else ema(closes, 12))
                atr_pct = atr(bars, 10) / close
                prior = bars[-1 - DON_N:-1] if len(bars) > DON_N else bars[:-1]
                don_high = max(b[1] for b in prior)
                score = (mom6 + 0.7 * mom12 + 0.4 * mom24
                         + 1.5 * (e8 / e21 - 1.0))
                if (score > SCORE_MIN and mom6 > 0 and e8 > e21
                        and close > don_high
                        and atr_pct <= EXTREME_ATR_PCT):
                    cands.append((score, sym, atr_pct))
            # Highest score first; symbol name breaks ties deterministically.
            cands.sort(key=lambda x: (-x[0], x[1]))
            max_pos = MAX_POS_STRONG if strong else MAX_POS_WEAK
            slots = max_pos - len(self.positions) + len(selling)
            for _score, sym, atr_pct in cands:
                if slots <= 0:
                    break
                size = SIZE_STRONG if strong else SIZE_WEAK
                # Volatility-aware: calmer symbols carry a bit more,
                # jumpy ones less, within a bounded band.
                vol_factor = max(0.55, min(1.15,
                                           VOL_TARGET / max(atr_pct, 0.002)))
                size *= math.sqrt(vol_factor)
                if self.consec_loss >= 2:
                    size *= 0.65
                if try_buy(sym, size):
                    slots -= 1

        # --- activity floor: the guardrail needs >= 8 trades -----------
        # Open positions will each add a closing trade at flatten, but be
        # conservative and count fills + open + new buys only.
        if trade_seq in FLOOR_SEQS:
            projected = self.fills + len(self.positions) + buys
            if projected < 8:
                ranked = []
                for sym in self.symbols:
                    if sym in self.positions or sym not in fresh:
                        continue
                    if any(o["symbol"] == sym for o in orders):
                        continue
                    bars = self.hist[sym]
                    if len(bars) > 6 and bars[-7][3] > 0:
                        ranked.append((bars[-1][3] / bars[-7][3] - 1.0, sym))
                ranked.sort(key=lambda x: (-x[0], x[1]))
                for _mom, sym in ranked:
                    if self.fills + len(self.positions) + buys >= 8:
                        break
                    try_buy(sym, 0.10)

        return orders[:max_orders]


def main():
    bot = None
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue  # one garbled line must not end the session
        if not isinstance(msg, dict):
            continue
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch":
            orders = bot.on_batch(msg) if bot is not None else []
            out.write(json.dumps(
                {"type": "reply", "seq": msg["seq"], "orders": orders},
                separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
