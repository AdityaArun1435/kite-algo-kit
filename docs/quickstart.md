# Quick start

This takes about 30 minutes the first time. Everything runs in paper mode until you deliberately unlock live trading.

## 1. Zerodha Kite Connect

1. Sign in at [developers.kite.trade](https://developers.kite.trade) and create an app on the **Connect** plan. It costs ₹500 a month and includes market data.
2. Set the **Redirect URL** to `http://127.0.0.1:5000/zerodha/callback`.
3. Note the **API key** and **API secret**. They go into OpenAlgo, never into this project.

## 2. OpenAlgo

OpenAlgo is the open-source bridge between your code and Kite. Install it by following [docs.openalgo.in](https://docs.openalgo.in), or use this repo's `docker-compose.yml`.

1. Put your Kite API key and secret into OpenAlgo's `.env`, start it, and open http://127.0.0.1:5000.
2. Create your OpenAlgo user and log in with Zerodha.
3. Switch OpenAlgo to **Analyze** mode, the toggle at the top right. Every order then goes to a sandbox with virtual funds.
4. Copy your key from **API Key**. On the same page, set **Order Execution Mode** to **Auto** so orders aren't held for manual approval.

## 3. Install kite-algo-kit

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install https://github.com/AdityaArun1435/kite-algo-kit/archive/refs/heads/main.zip
mkdir my-algo && cd my-algo
kitealgo init
```

`init` asks for:
- your capital per strategy
- the OpenAlgo API key
- optionally, Telegram details

It writes `config.yaml` and `.env` in this folder. That folder is your **working folder**: the database, price cache and your strategies all live here.

## 4. Telegram (optional, recommended)

1. Message [@BotFather](https://t.me/BotFather), send `/newbot` and copy the token.
2. Open your new bot and press **Start**.
3. Message [@userinfobot](https://t.me/userinfobot) to get your chat id.
4. Put both into `.env` as `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.

The bot only obeys messages from that chat id.

## 5. Check and start

```bash
kitealgo doctor
kitealgo start
```

Open http://127.0.0.1:8000. The first swing results appear after the next market close. Intraday strategies start at 9:30 on the next trading day.

## Every trading day

- **Before 9:15:** log in to Zerodha inside OpenAlgo. Kite tokens expire every day.
- **Keep the machine awake** from 9:15 to 16:15, or run it on a server ([deploy.md](deploy.md)).
- **Read the 4:05 PM Telegram report**, or open the dashboard.

## Settings you might change (`config.yaml`)

```yaml
capital_per_strategy: 25000
strategies:
  disabled: [S13, S15]        # switch strategies off
intraday:
  enabled: true
  check_minutes: 5
  max_positions: 2
openalgo:
  strategy: S1                # the one strategy allowed to send orders
  live_trading: false
```

All the defaults, with comments, are in [`kitealgo/default_config.yaml`](../kitealgo/default_config.yaml).
