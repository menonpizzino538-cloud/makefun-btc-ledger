# Strategy: Slow EMA trend-following with a drawdown guard

## Idea

The score is `final BTC x (1 - worst drawdown)`, so a trade is only
worth taking if it earns more than the drawdown it risks. The bot
therefore trades rarely, only in established uptrends against BTC,
and flattens fast when equity slips.

## Signals (per asset: ETH, SOL, RAY, each independent)

- **Trend:** fast EMA (span 12, 3 hours) vs slow EMA (span 48,
  12 hours) on the close prices quoted in BTC.
- **Entry:** a fresh cross of the fast EMA above the slow EMA, with
  0.2% hysteresis, and only while the slow EMA itself has risen over
  the last 4 candles. No entry before 48 closes of warmup, and no
  entry while the drawdown cooldown is active.
- **Size:** 30% of total holdings per entry, so up to three assets can
  be held at once without overdrawing the BTC balance.
- **Exits:** sell the whole position when the fast EMA crosses back
  below the slow EMA, or when the close falls 2% below the highest
  close since entry (trailing stop).
- **Drawdown guard:** track total holdings (BTC balance + positions
  at latest closes) against its peak. If equity falls more than 2.5%
  below the peak, sell every position (this step and the next, so each
  asset's line gets a sell), rebase the peak at the flattened equity,
  and pause new entries for 16 steps (4 hours).

## Ledger

The bot keeps its own exact integer ledger mirroring the rules: buys
spend `floor(E x N / 100)`, fill at the next candle's open with a
0.3% fee, sells are capped at the position held, and an order decided
on the last step never fills. It never holds more than one pending
order per asset, and a buy is only placed when the BTC balance covers
it after pending buys.

## What it does not do

No leverage, no shorting, no martingale, no randomness, no network,
no reading of any file. The only inputs are the candle lines on
stdin; the only outputs are the decision lines on stdout. Two runs on
the same candles give byte-identical answers.

## Local result (dev window, 2026-12-01 to 2026-12-04)

Official kit grading (`grade-local`, process driver):

- Score **1,021,807,818,772 pBTC** (1.0218 BTC)
- Final BTC **1.0419** (+4.19%), worst drawdown **1.9297%**
- 11 filled trades (ETH 1, SOL 4, RAY 6), 0 of 864 decisions rejected
- Two runs reproduced byte for byte
