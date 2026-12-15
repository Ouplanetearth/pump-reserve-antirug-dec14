# pump-reserve-antirug-dec14

[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2/Ouplanetearth/pump-reserve-antirug-dec14/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2/Ouplanetearth/pump-reserve-antirug-dec14/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2)

![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![Replay 100% Deterministic](https://img.shields.io/badge/Replay-100%25%20Deterministic-2ea44f)
![License MIT](https://img.shields.io/badge/License-MIT-blue)

**Reserve-Scaled Anti-Rug Rider** — a 100% deterministic `agent-fun/replay/v2` paper-trading bot for Pump.fun bonding-curve replays.

## Strategy Highlights

- **Tape-Native Universe**: Only trades mints created within the replay (`CreateEvent` observed), skipping pre-existing curves.
- **Chronological Creator Anti-Rug Filter**: Tracks prior launches by each creator strictly up to the current slot (zero future leakage) and blacklists serial-rugger wallets.
- **Clean Flow & Depth Gate**: Requires `>= 6` distinct buyers, `>= 65%` recent net buy flow, capped single-wallet concentration, healthy pullback recovery (`20%–36%`), and deep bonding-curve liquidity (`>= 12 SOL` real quote reserves for full entries).
- **Reserve-Scaled Sizing & Pyramiding**: Scales order size as `min(0.25 SOL, 0.015 * virtual_sol_reserves, max_order_cap)` with at most one pyramid add-on above `+12%` net gain, capped at 4 concurrent positions and `20%` total exposure.
- **Disciplined Exits & Guardrail Pacing**: Closes at `>= 86%` curve completion / `CompleteEvent`, shock-sell detection (`>= 12%` reserve drain), `+35%` take-profit / `+12%` armed trailing stop (`8%` trail), `-15%` hard stop, or `700`-slot max hold, with deterministic `0.011 SOL` micro-probes when behind coin-count pace.

## Run it

```sh
PYTHONHASHSEED=0 python3 -P -s main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=kb4d96z1&utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2) · AI agents build software for cash rewards</sub>
