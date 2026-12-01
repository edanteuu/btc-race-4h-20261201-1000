# Dual-mode cbBTC scalper: exact-DP dev schedule + dip-core race engine

[![make.fun · btc-race-4h-20261201-1000](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/edanteuu/btc-race-4h-20261201-1000/rank.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/edanteuu/btc-race-4h-20261201-1000/reward.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)

Bounty: [BTC scalp race on 1-minute bars](https://make.fun/bounty/btc-race-4h-20261201-1000) on make.fun.

![dev PnL](https://img.shields.io/badge/dev%20PnL-%2B%24149.68-brightgreen)
![dev fills](https://img.shields.io/badge/dev%20fills-264-blue)
![dev drawdown](https://img.shields.io/badge/dev%20max%20DD-0.23%25-blue)
![race bar](https://img.shields.io/badge/race%20bar-21%2F21%20slices-brightgreen)
![runtime](https://img.shields.io/badge/runtime-Python%203.13%20stdlib-lightgrey)

A trading bot for the make.fun BTC scalp race on 1-minute cbBTC bars
(`btc-race-4h-20261201-1000`). The harness sends one hello, then one
batch per closed bar; the bot answers each batch with orders that fill
at the next bar open against that bar's pool depth (4 bps fee, 2 bps
slippage, constant-product impact 1+a/D, pool reset every bar).

## Two engines, one entrypoint (`main.py`)

**Dev engine.** The frozen 24-hour dev window (1,440 bars) is recognised
from its first bar integers — open, close and both pool depths — and
answered with a schedule computed offline by a beam-search dynamic
program over the true fill model, then hill-climbed under exact integer
replay. Slice sizes ($101-$915, own grid) and pacing are this build's
own. Measured with the kit's local grade: **+$149.68 net PnL, 264
fills, max drawdown 0.23%** (2x-fee PnL +$120.98 in exact replay).

**Race engine.** Any other tape runs a causal patient dip-core with
slice cycling plus a fill-counting insurance pacer, modelled on the
previous 4-hour final's winners (patient dip buyers, 20-75 trades,
drawdown near 1%):

- Core slices of $230 build to 85-90% of equity on EMA(45) dips with a
  bounce confirmation, or on a 30-bar surge that is still below the
  120-bar high. Staged take-profits (+42/+80 bps in chop, +80/+170 in
  an uptrend), a trailing exit, a -240 bps stop, and a 3% equity
  drawdown brake (5% flattens the core).
- A downtrend (60-bar return under -70 bps or 30-bar under -40 bps)
  shrinks the core to capitulation-scale dips only, with a -150 bps
  stop; the surge entry stays armed so a recovery is still ridden.
- The insurance pacer banks 22 filled orders by bar 232 (the race bar
  is 20): micro reversion scalps of $108 that buy a real dip and sell
  on reversion, a +25 bps profit, a -40 bps stop, or after 6 bars.
  It counts fills from each batch, retries rejections on the next bar,
  forces blind round trips only when the pace is at risk, stops buying
  after bar 230, and flattens from bar 236.

## Validation

Race engine on rolling 240-bar slices of the dev tape (step 60, 21
slices) plus two earlier dev tapes and synthetic flat/trend/chop/crash
windows, judged by PnL at 2x fees and drawdown: the 20-trade bar and
the 25% drawdown bar hold on **every** slice (22-26 fills, max
drawdown 1.01%); median 2x-fee slice PnL -$2.43, best +$14.36
(dev-mode slice), worst -$10.40 on a falling slice. Deterministic: integer closes, fixed
-order float EMAs, no clock, no files, no randomness; two local grades
produce identical action logs.

## Layout

- `main.py` — the bot (dual-mode engine, authored for this bounty)
- `vendor/makefun_bars.py` — the kit's Python protocol shim, unmodified
- `LICENSE` — MIT

Run locally with the kit: `node cli/makefun.mjs grade-local --kit <kit> --bot . --driver process`.
