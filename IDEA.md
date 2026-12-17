# Idea: be in cash unless strength is proven

The baseline to beat is buy-and-hold: equal slices of all seven symbols
from the first bar, flattened at the end of 72 hours. It has exactly one
regime where it shines (a broad, clean rally) and it pays full drawdown
in every other regime.

This entry inverts the default. Cash is the position; exposure has to be
earned symbol by symbol:

1. A symbol must break its 12h high with multi-horizon momentum
   (6h/12h/24h) and a rising EMA stack behind it. One green hour is not
   evidence; a breakout plus trend alignment is.
2. Position size follows market breadth. If most of the complex is up
   over 12h, the bot invests like it means it (up to 4 × 23%). If
   breadth is weak, the same signal only earns a 10% probe, because a
   lone breakout in a falling complex is usually a trap.
3. Exits are patient: a 2.6·ATR trailing stop, a −4.5% hard stop, 48h
   max hold. Hourly Solana noise stops out tight trails constantly, and
   every round trip costs roughly 35–50 bps in fee, slippage and pool
   impact at these sizes, so churn is the main enemy.
4. A 12h cooldown after every sale prevents the classic
   sell-the-dip/buy-the-rebound-higher loop.

The expected shape: in flat/down tapes, finish near cash and comfortably
above a bleeding buy-and-hold; in rallies, breadth scaling gets most of
the capital working while the trailing stop keeps the worst symbol from
giving it back. The 8-trade guardrail is covered by small momentum
probes late in the window if selectivity kept the bot too quiet.
