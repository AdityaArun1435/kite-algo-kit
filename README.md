# kite-algo-kit

**Paper-test 19 trading strategies side by side on real NSE prices, watch them on a live dashboard, and only send real orders through Zerodha Kite once one of them has earned it.**

Built for small, self-run setups: one laptop or a ₹500/month server, ₹25,000 per strategy, delivery and intraday equity. It runs on top of [OpenAlgo](https://github.com/marketcalls/openalgo), which handles the Kite connection.

![Dashboard](docs/dashboard.png)
<sub>Dashboard with demo data.</sub>

> ⚠️ **Not investment advice.** This is a research and execution tool. It ships in paper mode, and most strategies lose to simply holding the Nifty 50. Read [docs/safety.md](docs/safety.md) before connecting real money.

## What you get

- **19 strategies racing in parallel**, each with its own virtual ₹25k:
  - 15 swing strategies that hold for days to weeks: pullbacks, breakouts, momentum, value, mean reversion, sector rotation and more.
  - 4 intraday strategies on the Nifty 50 that check every 5 minutes and sell everything by 3:20 PM: opening range breakout, VWAP bounce, momentum and a small-profit scalper.
  - A Nifty 50 buy-and-hold benchmark that every strategy must beat.
- **Realistic paper fills:**
  - Zerodha delivery and intraday charges (STT, exchange fees, GST, stamp duty, DP charges) plus slippage.
  - Stop losses filled at the worse price when a stock gaps through them.
  - No look-ahead: a trading day is only settled after it closes.
- **A real-time dashboard:**
  - Live P&L on open positions using Kite prices, updated every 5 seconds.
  - A strategy race chart and a leaderboard showing win rate, drawdown, Sharpe and return vs Nifty.
  - A per-strategy breakdown and a risk panel.
  - A trade log with CSV export, and a kill switch.
- **Telegram:**
  - A per-strategy report at 4:05 PM every weekday.
  - Commands: `/report`, `/leaderboard`, `/positions`, `/kill` and `/resume`.
  - A silence alarm if the bot stops checking in during market hours.
- **A promotion rule.** A strategy becomes a candidate for real money only after all of these:
  - 30+ completed trades
  - beats the Nifty after charges
  - maximum drawdown under 15%
  - profit factor above 1.3
- **Three locks on real money.** Real orders need `live_trading: true`, `ALGO_ALLOW_LIVE=yes` and OpenAlgo switched to Live. Until then, every order goes to OpenAlgo's sandbox.
- **Your own strategies:** drop a Python file into `my_strategies/`. See [docs/strategies.md](docs/strategies.md).

## Quick start

You need Python 3.10+, a Zerodha account with the Kite Connect API, and OpenAlgo running. [docs/quickstart.md](docs/quickstart.md) walks through every step, including OpenAlgo and Telegram.

```bash
pip install git+https://github.com/AdityaArun1435/kite-algo-kit.git
mkdir my-algo && cd my-algo
kitealgo init        # creates config.yaml, .env and my_strategies/
kitealgo doctor      # checks OpenAlgo, Telegram and the data sources
kitealgo start       # bot + dashboard at http://127.0.0.1:8000
```

Or run everything, OpenAlgo included, with Docker:

```bash
git clone https://github.com/AdityaArun1435/kite-algo-kit.git && cd kite-algo-kit
docker compose up -d --build
```

**Every trading morning:** log in to Zerodha inside OpenAlgo (http://127.0.0.1:5000) before 9:15. Kite sessions expire daily, and that's an exchange rule.

## How a day runs

| Time (IST) | What happens |
|---|---|
| 9:30 to 15:20, every 5 min | Intraday strategies check Nifty 50 candles, enter and exit |
| 9:30 | Orders planned last evening go to OpenAlgo (sandbox, or live if unlocked) |
| 15:20 | Every intraday position is closed |
| 15:45 | Swing strategies process the day's close: exits, trailing stops, new signals |
| 16:05 | Telegram day report |
| 19:00 | Fundamentals refresh (ROE, ROCE, promoter holding) from Screener.in |

## Commands

| Command | Does |
|---|---|
| `kitealgo init` | Set up a working folder |
| `kitealgo doctor` | Check the whole setup |
| `kitealgo start` | Run the bot and the dashboard |
| `kitealgo strategies` | List all strategies |
| `kitealgo report --send` | Print the day report and send it to Telegram |
| `kitealgo settle` | Process finished trading days now |
| `kitealgo backtest --synthetic` | Backtest every strategy on simulated data |

## Running it 24/7

A laptop that sleeps loses trading days, and Kite needs a static IP before you can place real API orders. [docs/deploy.md](docs/deploy.md) sets up an AWS Lightsail server in Mumbai (about $5 to $7 a month) with a static IP, Docker and an SSH tunnel, so nothing is exposed to the internet.

## Project layout

```
kitealgo/
  engine.py, broker/paper.py   daily swing engine and paper ledger
  intraday.py                  5-minute intraday runner and strategies S16 to S19
  strategies/library.py        swing strategies S1 to S15
  executor.py, broker/openalgo.py   sends one strategy's orders to OpenAlgo
  api.py, web/                 dashboard (FastAPI and a live SSE stream)
  telegram.py, report.py       alerts and the day report
  cli.py                       the kitealgo command
```

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md). New strategies are best added as a plugin first, with a test.

## Licence

MIT. See [LICENSE](LICENSE). This software is provided as is, without warranty. You are responsible for every order placed from your account.
