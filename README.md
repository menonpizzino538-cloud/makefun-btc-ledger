# BTC Ledger Bot

[![BTC Ledger](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![Rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/menonpizzino538-cloud/makefun-btc-ledger/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![Reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/menonpizzino538-cloud/makefun-btc-ledger/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

A trading bot for the make.fun bounty
[BTC Ledger: Trade 14 Assets, Keep the Most BTC](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
($50, closes 2026-12-11 20:00 CST).

It starts with 1 BTC of paper money and trades ETH, SOL and RAY
against BTC on 15-minute candles, judged on the BTC it keeps times
(1 - worst drawdown). The bot is a slow EMA trend-follower (fast 12 /
slow 48) with a 2% trailing stop and a 2.5% equity drawdown guard that
flattens everything and pauses entries. See
[STRATEGY.md](STRATEGY.md) for the full description.

## Run

```sh
python3 main.py < candles.ndjson > decisions.ndjson
```

`main.py` is Python 3.13, standard library only, no network, no
randomness. It reads one candle line per asset on stdin
(`{"asset":"ETH","t":...,"open":"...","high":"...","low":"...","close":"...","volume":"0"}`,
prices in pBTC) and answers each line with exactly one decision line
(`{"action":"hold"}` or `{"action":"buy","pct":N}` /
`{"action":"sell","pct":N}`, N a whole percent from 20 to 100), then
exits at end of input.

## Local verification

Graded with the competition kit's own `grade-local` on the dev window
(2026-12-01 to 2026-12-04, 288 steps, 864 candle lines):

- Score **1,021,807,818,772 pBTC**
- Final BTC **1.0419**, worst drawdown **1.9297%**
- 11 filled trades, 0 decisions rejected, two runs byte-identical
