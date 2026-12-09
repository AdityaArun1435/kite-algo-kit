# Safety, rules and limits

## This is not investment advice

kite-algo-kit is software for testing and running your own trading rules. It does not recommend securities. Paper and backtest results are simulations and do not predict future returns. Most systematic strategies, including the ones shipped here, fail to beat a simple Nifty 50 index fund after costs. You are responsible for every order placed from your account.

## Paper first, always

- Every strategy starts in **paper mode** on real prices.
- The one strategy wired to OpenAlgo (`openalgo.strategy`) sends orders to **OpenAlgo's Analyze sandbox** by default.
- **Real orders need all three locks:**
  1. `openalgo.live_trading: true` in `config.yaml`
  2. `ALGO_ALLOW_LIVE=yes` in `.env`
  3. OpenAlgo itself switched from Analyze to Live
- The live strategy can never commit more than `live_capital_cap`. This is checked in code before every buy.
- Orders are **limit** orders only, CNC (delivery), long only. No F&O, no short selling, no leverage.
- Every buy gets a stop loss. On Zerodha, the stop and target sit in a single GTT OCO order on the broker's side, so they still trigger if your machine is off.
- **Kill switch:** `/kill` on Telegram, or the button on the dashboard (needs `DASHBOARD_TOKEN`).
- A strategy pauses new buys after a 15% drawdown.

## SEBI retail algo framework (effective 1 April 2026)

Summarised from broker and exchange guidance. Check the current rules with your broker.

- **Static IP:** API order placement only works from a static IP whitelisted on your Kite app. A home connection usually has a dynamic IP, hence [deploy.md](deploy.md).
- **10 orders per second:** below 10 orders per second per exchange, a self-built algo needs no exchange registration. kite-algo-kit places a handful of orders a day, far below this.
- **Daily login:** Kite sessions expire every day, and you log in yourself with 2FA. Don't try to automate around this.
- **Your own account only.** The framework covers you running your own algo on your own (or immediate family's) account. Running this for other people, or offering it as a paid or hosted service, makes you an algo provider. That needs exchange empanelment and registered strategies, which this project does not provide.
- **Market orders** may be converted to market-price-protection orders by brokers. kite-algo-kit only places limit orders.

## Your data and secrets

- Secrets live only in `.env` in your working folder, which is git-ignored. The tool never sends them anywhere except to OpenAlgo and Telegram.
- Secrets are stripped from log lines and Telegram messages.
- The dashboard binds to `127.0.0.1` by default. Don't expose ports 5000 or 8000 to the internet.

## Known limits

- **Fundamental strategies** (S1 to S5, S8, S14) depend on scraping Screener.in, which can break if the site changes. Backtests over past years use today's fundamentals unless you've been collecting daily snapshots, so they look better than reality.
- **Paper fills are estimates:**
  - Swing fills happen at the next day's open.
  - Intraday fills happen at 5-minute candle closes.
  - Slippage is modelled at 0.10% for swing and 0.03% for intraday.
  - Real fills on illiquid stocks can be worse.
- **Some strategies are idle by default:** S13 needs a results calendar and S15 needs a news sentiment source. Both are stubs you can extend.
- **Yahoo Finance daily data** is unofficial and occasionally late. The bot never settles a day before 3:35 PM, and it retries at 6:30 PM.
