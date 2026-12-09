<div align="center">

# kite-algo-kit

**Test trading strategies with fake money on real NSE prices. Watch them compete on a live dashboard. Only move real money through Zerodha Kite once a strategy has proved itself.**

[![tests](https://github.com/AdityaArun1435/kite-algo-kit/actions/workflows/tests.yml/badge.svg)](https://github.com/AdityaArun1435/kite-algo-kit/actions/workflows/tests.yml)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![license](https://img.shields.io/badge/license-MIT-green)
![mode](https://img.shields.io/badge/default-paper%20trading-orange)

![Dashboard demo](docs/demo.gif)
<sub>The dashboard in demo mode. Every number is simulated. Try it yourself with `kitealgo demo`.</sub>

</div>

> **Not investment advice.** kite-algo-kit is a tool for testing your own trading rules. It starts in paper mode, where no real money is used. Most strategies, the ones shipped here included, do **not** beat simply holding the Nifty 50. Read [Safety](docs/safety.md) before you ever turn on real orders.

---

## What it does

1. **18 strategies run at the same time**, each with its own pretend ₹25,000, measured against a Nifty 50 benchmark.
2. They trade on **real market prices** every day, paying realistic Zerodha charges.
3. A **live dashboard** and a **daily Telegram report** show who is winning, and whether anyone beats the Nifty 50.
4. When one strategy passes every check (30+ trades, beats Nifty, small losses), **you** can choose to let it place real orders, with strict safety limits.

| | |
|---|---|
| **18 strategies + a benchmark** | 14 swing (hold days to weeks) and 4 intraday (in and out the same day), all measured against Nifty 50 buy-and-hold |
| **Live dashboard** | Live P&L every 5 seconds, race chart, leaderboard, risk, trade log, kill switch |
| **Telegram** | 4:05 PM daily report, `/report`, `/positions`, `/kill`, and an alarm if the bot stops |
| **Real costs** | STT, exchange fees, GST, stamp duty, DP charges and slippage are all included |
| **Safe by default** | Paper mode, sandbox orders, three separate locks before any real order, hard ₹ cap |
| **Add your own** | Drop a Python file in `my_strategies/` and it joins the race |

---

## Try it in one minute (no account needed)

```bash
pip install https://github.com/AdityaArun1435/kite-algo-kit/archive/refs/heads/main.zip
kitealgo demo
```

Your browser opens the full dashboard on simulated data. No Zerodha account, no OpenAlgo and no keys are needed. Click around, open a strategy, watch the prices move. When you want to run it for real, follow the setup below.

If your terminal says `kitealgo` is not found, use `python -m kitealgo demo` instead. This works for every command in this README.

---

## How much money?

- **₹25,000 per strategy is only a starting point**, and in paper mode it's pretend money. Change it with `capital_per_strategy` in `config.yaml`.
- **Going live, start small:** put real money behind one strategy, the one that passed every check, with a hard cap of ₹25,000 (`live_capital_cap`). A bug or a bad week then costs you at most that much.
- **Scale up in steps,** for example ₹25k, then ₹1 lakh, then several lakhs, and only after each step matches its paper results for a few weeks. Larger orders move prices more in small and mid-cap stocks, so real fills get worse as you grow. Recheck before every step up.
- **Why OpenAlgo shows ₹1 lakh:** OpenAlgo's Analyze (sandbox) mode won't accept virtual funds below ₹1 lakh. That's a setting of OpenAlgo's practice account, not a trading rule. kite-algo-kit still caps the strategy at your own limit, ₹25,000 by default, however much the sandbox holds.

---

## What you need

| | Why | Cost |
|---|---|---|
| A **Zerodha** trading account | Your broker | Your existing account |
| **Kite Connect** API app | Gives the bot prices and order access | ₹500 / month |
| **OpenAlgo** | Free open-source app that connects the bot to Kite | Free |
| **Python 3.10+** | Runs the bot | Free |
| A computer that stays on 9:15 AM to 4:15 PM, **or** a small cloud server | The bot only trades while it's running | Free, or about ₹500/month for a server |
| Telegram (optional) | Daily reports and alerts on your phone | Free |

---

## Setup, step by step

About 30 minutes the first time.

### Step 1: Create your Kite Connect app

1. Go to **[developers.kite.trade](https://developers.kite.trade)** and log in with Zerodha.
2. Click **Create new app** and choose the **Connect** plan (₹500/month).
3. Fill in:
   - **App name:** anything, e.g. `my-algo`
   - **Redirect URL:** `http://127.0.0.1:5000/zerodha/callback`
4. Save. Keep the **API key** and **API secret** handy for Step 2.

### Step 2: Install OpenAlgo and connect it to Zerodha

OpenAlgo is the bridge between this bot and your Zerodha account.

1. Install it by following the official guide: **[docs.openalgo.in](https://docs.openalgo.in)**.
2. Give OpenAlgo your Kite API key and secret from Step 1. Either enter them on OpenAlgo's broker page (**Broker Configuration**, then Zerodha), or put them in OpenAlgo's `.env` file:
   ```
   BROKER_API_KEY = 'your-kite-api-key'
   BROKER_API_SECRET = 'your-kite-api-secret'
   REDIRECT_URL = 'http://127.0.0.1:5000/zerodha/callback'
   ```
3. Start OpenAlgo and open **http://127.0.0.1:5000**.
4. Create your OpenAlgo login, then click **Login with Zerodha** and finish the Kite login.
5. Switch on **Analyze mode** with the toggle at the top right. All orders now go to a practice sandbox.
6. Open **API Key** in the menu:
   - copy your **API key**
   - set **Order Execution Mode** to **Auto**

### Step 3: Install kite-algo-kit

Open a terminal (Windows users: PowerShell, or WSL for the smoothest experience):

```bash
# 1. Create a clean Python environment
python -m venv algo-env
# Windows:      algo-env\Scripts\activate
# Mac / Linux:  source algo-env/bin/activate

# 2. Install
pip install https://github.com/AdityaArun1435/kite-algo-kit/archive/refs/heads/main.zip

# 3. Make a folder for your bot and set it up
mkdir my-algo
cd my-algo
kitealgo init
```

`kitealgo init` asks you a few questions:

- **Capital per strategy:** press Enter for ₹25,000.
- **OpenAlgo API key:** paste it from Step 2.
- **Telegram:** press Enter to skip for now (see Step 4).

It creates three things in your folder: `config.yaml` (settings), `.env` (your keys, kept private) and `my_strategies/` (for your own strategies).

### Step 4: Telegram alerts (optional, recommended)

1. In Telegram, message **[@BotFather](https://t.me/BotFather)**, send `/newbot` and follow the prompts. Copy the **token** it gives you.
2. Open your new bot and tap **Start**.
3. Message **[@userinfobot](https://t.me/userinfobot)** and copy your **Id** number.
4. Open the `.env` file in your `my-algo` folder and fill in:
   ```
   TELEGRAM_BOT_TOKEN=paste-the-token-here
   TELEGRAM_CHAT_ID=paste-your-id-here
   ```

### Step 5: Check everything

```bash
kitealgo doctor
```

Every line should show a tick: config, OpenAlgo, Telegram and the data sources. Anything with a cross comes with a line telling you how to fix it.

### Step 6: Start

```bash
kitealgo start
```

Open **http://127.0.0.1:8000** in your browser. That's your dashboard.

- **Swing strategies** show their first results after the next market close (3:45 PM).
- **Intraday strategies** start trading at 9:30 AM on the next market day.

Leave the terminal open. Closing it stops the bot.

---

## Your daily routine

| When | What you do |
|---|---|
| **Before 9:15 AM** | Open http://127.0.0.1:5000 and click **Login with Zerodha**. Kite logins expire every night; that's Zerodha's rule. |
| **During the day** | Nothing. Keep the computer **on and awake** (turn off sleep and lid-close sleep while plugged in). |
| **4:05 PM** | Read the Telegram report, or check the dashboard. |

> If your laptop sleeps, the bot misses that day. To run it 24/7 without your laptop, follow **[Run it on a server](docs/deploy.md)**.

---

## What happens each day

| Time (IST) | What the bot does |
|---|---|
| 9:30 to 3:20, every 5 min | Intraday strategies scan the Nifty 50 and buy or sell |
| 3:20 PM | All intraday positions are closed. Nothing is held overnight. |
| 3:45 PM | Swing strategies read the day's closing prices, move stop losses, find new buys |
| 4:05 PM | Telegram report: every strategy's result for the day, plus the leader |
| 7:00 PM | Company fundamentals refresh (ROE, ROCE, promoter holding) |

---

## Reading the dashboard

- **Total P&L:** profit or loss across all strategies since you started, after charges.
- **Leaderboard:** click any strategy to see its rules, what it holds right now, its trades, and which real-money checks it passes or fails.
- **Progress bar:** completed trades out of the 30 needed for a fair verdict.
- **Nifty 50 (benchmark):** what you'd have made by just buying the index. A strategy that can't beat this isn't worth running.
- **Kill switch:** stops all new trades instantly. It uses the `DASHBOARD_TOKEN` from your `.env`.

**When is a strategy good enough for real money?** When it passes all four checks:

1. 30 or more completed trades
2. Beats the Nifty 50 after charges
3. Worst drop under 15%
4. Profit factor above 1.3

Expect this to take **2 to 3 months** for swing strategies and a few weeks for intraday. A leader after one week is mostly luck.

---

## How results are kept honest

Paper results are only useful if they are close to what real trading would give. So:

- **No look-ahead:** a day is processed only after it closes (3:35 PM or later), and orders fill at the next session's prices.
- **Pessimistic fills:** if a candle touched both the stop and the target, the stop counts. If a stock gaps below its stop, it fills at the worse opening price.
- **Every cost counted:** Zerodha's STT, exchange fees, SEBI fee, GST, stamp duty and DP charges, plus slippage on every order.
- **Fundamentals by date:** company data is saved daily, so strategies only see what was known on that day.
- **Tested:** the fill, charge and timing rules have automated tests that run on every change.

Real trading will still differ: small-cap fills can be worse, and the market can behave differently from the test period.

---

## Going live (only when a strategy has earned it)

Real orders need **all three** of these. Leave any one off and nothing real happens:

1. In `config.yaml`: `openalgo: live_trading: true` and `strategy: <the id that passed>`
2. In `.env`: `ALGO_ALLOW_LIVE=yes`
3. In OpenAlgo: switch **Analyze** mode **off**

You also need a **static IP** registered on your Kite app. That's a SEBI rule for API orders, and the [server guide](docs/deploy.md) covers it. The bot only places limit orders, never commits more than `live_capital_cap` (₹25,000 by default), and sets a stop loss on every buy.

---

## Commands

| Command | What it does |
|---|---|
| `kitealgo demo` | Try the dashboard on simulated data, no account needed |
| `kitealgo init` | Set up a new bot folder |
| `kitealgo doctor` | Check that everything is connected |
| `kitealgo start` | Run the bot and the dashboard |
| `kitealgo strategies` | List all strategies |
| `kitealgo report` | Print today's report (`--send` also sends it to Telegram) |
| `kitealgo settle` | Process finished trading days right now |

Telegram commands: `/report` `/leaderboard` `/positions` `/status` `/kill` `/resume`

---

## The strategies

| Swing (hold days to weeks) | Intraday (same day, Nifty 50) |
|---|---|
| S1 Quality Pullback · S2 PEG Quality · S3 Quality Breakout · S4 Quality RSI Bounce · S5 Quality Basket · S7 Momentum Top 4 · S8 Quality Value · S9 Golden Cross · S10 Donchian Breakout · S11 Bollinger Reversion · S12 Volume Breakout · S13 Earnings Momentum · S14 Sector Rotation · S15 News Sentiment | S16 Opening Range Breakout · S17 VWAP Bounce · S18 Intraday Momentum · S19 Small-Profit Scalper |

**S6 Nifty 50 Buy and Hold** is the benchmark. **S13** (needs a results calendar) and **S15** (needs a news sentiment source) stay idle until you plug those in, so 16 strategies actively trade out of the box. Full rules and how to write your own: **[docs/strategies.md](docs/strategies.md)**.

Turn strategies off in `config.yaml`:

```yaml
strategies:
  disabled: [S13, S15]
```

---

## Run everything with Docker (optional)

If you prefer Docker, this runs OpenAlgo, the bot and the dashboard together:

```bash
git clone https://github.com/AdityaArun1435/kite-algo-kit.git
cd kite-algo-kit
mkdir -p data openalgo
cp .env.example data/.env              # fill in your keys
# put OpenAlgo's settings in openalgo/.env (see docs.openalgo.in)
docker compose up -d --build
```

The dashboard is at http://127.0.0.1:8000 and OpenAlgo at http://127.0.0.1:5000.

---

## Troubleshooting

<details>
<summary><b>The dashboard says "Bot silent" or "Bot not started"</b></summary>

The bot isn't running, or the computer went to sleep. Run `kitealgo start` again and turn off sleep while plugged in. On a server this doesn't happen.
</details>

<details>
<summary><b>Intraday strategies make no trades / "can't get prices" on Telegram</b></summary>

You haven't logged in to Zerodha in OpenAlgo today. Open http://127.0.0.1:5000 and click **Login with Zerodha**. Also check that `OPENALGO_API_KEY` in `.env` matches OpenAlgo's API Key page.
</details>

<details>
<summary><b>No swing results after 3:45 PM</b></summary>

Yahoo's daily data is sometimes late. The bot retries at 6:30 PM. You can also run `kitealgo settle` later in the evening.
</details>

<details>
<summary><b>Zerodha login gets stuck after entering the code</b></summary>

The browser must be able to open `http://127.0.0.1:5000/zerodha/callback`. Use a normal browser on the same machine as OpenAlgo (or an SSH tunnel to a server), and check the Redirect URL in your Kite app matches exactly.
</details>

<details>
<summary><b>No Telegram messages</b></summary>

Run `kitealgo doctor`. Make sure you pressed **Start** on your bot in Telegram, and that `TELEGRAM_CHAT_ID` is your number from @userinfobot.
</details>

---

## Docs

- [Quick start (detailed)](docs/quickstart.md)
- [Strategies and writing your own](docs/strategies.md)
- [Run 24/7 on a server, with static IP](docs/deploy.md)
- [Safety, SEBI rules and limits](docs/safety.md)

## Contributing

Ideas, bug reports and new strategies are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

[MIT](LICENSE). Free to use and modify. Provided as is, without warranty. **You are responsible for every order placed from your account.**
