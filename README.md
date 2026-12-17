# solbars-72h
[![make.fun bounty](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e?utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-free-solana-e325f39e)
[![rank](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e/WaterRainCat/solbars-72h/rank.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-free-solana-e325f39e)
[![reward](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e/WaterRainCat/solbars-72h/reward.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-free-solana-e325f39e)

Selective hourly breakout bot for the make.fun `bars-replay/v1` replay:
72h forward window, 7 Solana symbols (FARTCOIN, JITOSOL, POPCAT, RAY,
SOL, WETH, WIF), $10,000 USDC, 25% max weight per symbol, 10 bps fee +
5 bps slippage + constant-product pool impact per fill, at least 8
trades, at most 25% drawdown, and a prize only for finishing above the
house buy-and-hold baseline. Long only, deterministic, Python 3 standard
library only, no network.

## Why not just hold the basket?

Buy-and-hold owns every symbol from the first bar. That is hard to beat
in a clean uptrend and a slow bleed in a flat or falling tape — and over
any given 72 hours, flat-or-falling is the more common tape for these
assets. So this bot's default state is cash, and it only pays the
round-trip cost (fee + slippage + impact, roughly 35–50 bps at these
sizes) when a symbol has already proven strength. In a broad rally it
scales up toward full investment; in a weak tape it takes only small
probes, so most of the capital never participates in the drawdown that
buy-and-hold is forced to eat.

## Strategy

- **Entry** (all must hold): close breaks the prior 12h Donchian high;
  composite momentum score `mom6 + 0.7·mom12 + 0.4·mom24 +
  1.5·(EMA8/EMA21 − 1)` exceeds 0.015; 6h momentum positive; EMA8 above
  EMA21; hourly ATR(10) at most 3% of price (extreme volatility is stood
  aside). Simultaneous candidates are ranked by score, symbol name
  breaking ties.
- **Breadth-scaled sizing**: when at least 55% of symbols are up over
  12h, up to 4 positions at 23% of equity each; otherwise at most 2
  positions at 10%. Size is further scaled by volatility (calmer symbols
  carry slightly more, jumpy ones less, bounded to a 0.74×–1.07× band)
  and cut to 65% after two consecutive losing trades. The 25% weight
  cap and available cash are always respected, and trades under $200 are
  skipped because impact and fees would dominate them.
- **Exits**: a wide 2.6·ATR(12) trailing stop from the peak close (wide
  on purpose — a tight trail in hourly crypto noise mostly manufactures
  fees), a −4.5% hard stop from cost, an extreme-volatility exit
  (ATR > 3% of price), or 48h maximum hold. A sold symbol cannot be
  re-entered for 12h, which kills the sell-low/buy-back-high churn loop.
- **Activity floor**: if fills plus open positions are still below the
  8-trade guardrail at hours 40/54/62, small 10% probes in the strongest
  6h-momentum symbols are taken rather than ranking below every
  qualifying entry. No fresh buys after hour 68 of the window, so no
  position is opened just to be flattened at the end.

## Tuning notes

Parameters were chosen on the kit's dev window (136 hourly bars, a
falling tape: the basket lost roughly 9%) and sanity-checked on rolling
72h sub-windows of it, not on the full window alone, to avoid fitting
one path. The dev window punishes overtrading hard — loosening the entry
score or tightening the trailing stop both raised trade count and
lowered PnL — which is why the shipped configuration is deliberately
selective: fewer, larger, longer-held positions. A mirrored (rising)
version of the dev tape was also checked: the bot captures part of the
upside through breadth scaling while keeping drawdown in low single
digits, accepting that a vertical melt-up is buy-and-hold's home turf.

## Layout

- `main.py` — the whole bot: bars-replay/v1 line protocol plus strategy,
  standard library only.
- `IDEA.md` — the short version of the idea.
- `LICENSE` — MIT.
