"""kitealgo command line.

  kitealgo demo        try the dashboard on simulated data (no account needed)
  kitealgo init        set up a working folder: config.yaml, .env, my_strategies/
  kitealgo doctor      check config, secrets, OpenAlgo, Telegram and data sources
  kitealgo start       run the bot (scheduler) and the dashboard together
  kitealgo bot         run only the bot
  kitealgo dashboard   run only the dashboard
  kitealgo settle      process any finished trading days now, then exit
  kitealgo report      print today's report (and send it to Telegram with --send)
  kitealgo backtest    run all strategies over past data
  kitealgo strategies  list strategies and their ids
"""
import argparse
import os
import secrets
import subprocess
import sys
from pathlib import Path

ENV_TEMPLATE = """# kite-algo-kit secrets. Never commit this file.

# OpenAlgo (http://127.0.0.1:5000 > API Key page). Needed for intraday strategies,
# live prices on the dashboard and sending orders.
OPENALGO_API_KEY={openalgo}
OPENALGO_HOST=http://127.0.0.1:5000

# Telegram: create a bot with @BotFather, get your chat id from @userinfobot.
TELEGRAM_BOT_TOKEN={tg_token}
TELEGRAM_CHAT_ID={tg_chat}

# Needed to use the kill switch from the dashboard.
DASHBOARD_TOKEN={dash}

# Real orders need this AND live_trading: true in config.yaml AND OpenAlgo in Live mode.
ALGO_ALLOW_LIVE=no
"""

CONFIG_TEMPLATE = """# Your settings. Anything not listed here uses kitealgo/default_config.yaml.
capital_per_strategy: {capital}

strategies:
  disabled: []          # e.g. [S13, S15]

openalgo:
  strategy: S1          # the one strategy allowed to send orders to OpenAlgo
  live_trading: false   # keep false until a strategy passes every check on the dashboard
"""


def ask(q, default=""):
    v = input(f"{q}{f' [{default}]' if default else ''}: ").strip()
    return v or default


def cmd_init(args):
    home = Path(args.dir).resolve()
    home.mkdir(parents=True, exist_ok=True)
    print(f"Setting up kite-algo-kit in {home}\n")
    cfg_path, env_path = home / "config.yaml", home / ".env"
    if not cfg_path.exists():
        capital = ask("Virtual capital per strategy in rupees", "25000")
        cfg_path.write_text(CONFIG_TEMPLATE.format(capital=int(capital)))
        print(f"  wrote {cfg_path.name}")
    else:
        print(f"  {cfg_path.name} exists, left as is")
    if not env_path.exists():
        print("\nSecrets go into .env on this machine only. Press Enter to skip any and fill them in later.")
        env_path.write_text(ENV_TEMPLATE.format(
            openalgo=ask("OpenAlgo API key"), tg_token=ask("Telegram bot token"),
            tg_chat=ask("Telegram chat id"), dash=secrets.token_urlsafe(16)))
        try:
            os.chmod(env_path, 0o600)
        except OSError:
            pass
        print(f"  wrote {env_path.name} (a random DASHBOARD_TOKEN was generated)")
    else:
        print(f"  {env_path.name} exists, left as is")
    (home / "my_strategies").mkdir(exist_ok=True)
    example = home / "my_strategies" / "example_rsi_dip.py.txt"
    if not example.exists():
        src = Path(__file__).resolve().parent / "examples" / "example_rsi_dip.py"
        example.write_text(src.read_text())
    print(f"\nDone. Next:\n  cd {home}\n  kitealgo doctor\n  kitealgo start")


def _ok(flag, text, hint=""):
    print(f"  {'✅' if flag else '❌'} {text}" + (f"\n     → {hint}" if hint and not flag else ""))
    return flag


def cmd_doctor(args):
    import requests
    from kitealgo.config import HOME, load_config
    cfg = load_config()
    print(f"Working folder: {HOME}\n")
    _ok((HOME / "config.yaml").exists(), "config.yaml found", "run: kitealgo init")
    _ok((HOME / ".env").exists(), ".env found", "run: kitealgo init")
    key = os.environ.get("OPENALGO_API_KEY")
    host = os.environ.get("OPENALGO_HOST", cfg["openalgo"]["host"]).rstrip("/")
    if _ok(bool(key), "OpenAlgo API key set", "copy it from OpenAlgo > API Key into .env"):
        try:
            r = requests.post(f"{host}/api/v1/funds", json={"apikey": key}, timeout=8).json()
            _ok(r.get("status") == "success", f"OpenAlgo reachable at {host} and logged in to the broker",
                f"OpenAlgo said: {r.get('message', r)}. Log in to Zerodha at {host}")
            a = requests.post(f"{host}/api/v1/analyzer", json={"apikey": key}, timeout=8).json()
            analyze = (a.get("data") or {}).get("analyze_mode")
            _ok(analyze is not False or cfg["openalgo"].get("live_trading"),
                f"OpenAlgo mode: {'Analyze (sandbox)' if analyze else 'LIVE'}",
                "OpenAlgo is in LIVE mode but live_trading is false here. Switch OpenAlgo to Analyze.")
        except Exception as exc:
            _ok(False, f"OpenAlgo reachable at {host}", f"start OpenAlgo first ({exc.__class__.__name__})")
    tok = os.environ.get("TELEGRAM_BOT_TOKEN")
    if _ok(bool(tok and os.environ.get("TELEGRAM_CHAT_ID")), "Telegram token and chat id set", "optional, but you get no alerts without it"):
        try:
            r = requests.get(f"https://api.telegram.org/bot{tok}/getMe", timeout=8).json()
            _ok(r.get("ok"), f"Telegram bot @{(r.get('result') or {}).get('username', '?')} reachable", "check the token")
        except Exception:
            _ok(False, "Telegram reachable", "no internet, or api.telegram.org blocked")
    for name, url in [("NSE index lists", "https://archives.nseindia.com/content/indices/ind_nifty50list.csv"),
                      ("Yahoo Finance", "https://query1.finance.yahoo.com/v8/finance/chart/RELIANCE.NS?range=5d&interval=1d"),
                      ("Screener.in", "https://www.screener.in/company/TCS/")]:
        try:
            code = requests.get(url, timeout=10, headers={"User-Agent": "Mozilla/5.0"}).status_code
            _ok(code < 400, f"{name} reachable", f"HTTP {code}")
        except Exception as exc:
            _ok(False, f"{name} reachable", exc.__class__.__name__)
    live = cfg["openalgo"].get("live_trading") and os.environ.get("ALGO_ALLOW_LIVE") == "yes"
    print(f"\nTrading mode: {'LIVE ORDERS POSSIBLE' if live else 'paper / sandbox only'}")


def cmd_start(args):
    from kitealgo.config import load_config
    cfg = load_config()
    d = cfg.get("dashboard", {})
    py = sys.executable
    procs = [subprocess.Popen([py, "-m", "kitealgo.live"]),
             subprocess.Popen([py, "-m", "uvicorn", "kitealgo.api:app", "--host", str(d.get("host", "127.0.0.1")),
                               "--port", str(d.get("port", 8000)), "--log-level", "warning"])]
    print(f"Bot and dashboard running. Dashboard: http://{d.get('host', '127.0.0.1')}:{d.get('port', 8000)}  (Ctrl+C to stop)")
    import time
    try:
        while all(p.poll() is None for p in procs):
            time.sleep(5)
        print("A process exited; stopping. Check the output above.")
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs:
            p.terminate()


def cmd_demo(args):
    from kitealgo import demo
    demo.main(port=args.port, open_browser=not args.no_browser)


def cmd_bot(args):
    from kitealgo import live
    sys.argv = ["kitealgo.live"] + (["--once"] if args.once else [])
    live.main()


def cmd_dashboard(args):
    import uvicorn
    from kitealgo.config import load_config
    d = load_config().get("dashboard", {})
    uvicorn.run("kitealgo.api:app", host=args.host or d.get("host", "127.0.0.1"), port=args.port or d.get("port", 8000))


def cmd_settle(args):
    from kitealgo import live
    sys.argv = ["kitealgo.live", "--once"]
    live.main()


def cmd_report(args):
    from kitealgo.config import load_config
    from kitealgo.report import day_report
    from kitealgo.store import Store
    from kitealgo.strategies import load_plugins
    cfg = load_config()
    load_plugins(cfg)
    store = Store(cfg["data"]["db_path"])
    text = day_report(store, cfg["capital_per_strategy"])
    print(text.replace("<b>", "").replace("</b>", ""))
    if args.send:
        from kitealgo.telegram import Telegram
        Telegram(cfg, store).send(text)


def cmd_backtest(args):
    from kitealgo import backtest
    sys.argv = ["kitealgo.backtest"] + args.rest
    backtest.main()


def cmd_strategies(args):
    from kitealgo.config import load_config
    from kitealgo.strategies import every_strategy, load_plugins
    load_plugins(load_config())
    for cls in every_strategy():
        m = cls().meta()
        kind = "intraday" if m.get("intraday") else "swing"
        print(f"{m['id']:>4}  {kind:8}  {m['name']:32}  {m.get('description', '')}")


def main():
    p = argparse.ArgumentParser(prog="kitealgo", description="Paper-test and run small algo strategies on Zerodha Kite via OpenAlgo.")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("demo", help="try the dashboard on simulated data"); s.add_argument("--port", type=int, default=8000)
    s.add_argument("--no-browser", action="store_true"); s.set_defaults(fn=cmd_demo)
    s = sub.add_parser("init", help="set up a working folder"); s.add_argument("dir", nargs="?", default="."); s.set_defaults(fn=cmd_init)
    sub.add_parser("doctor", help="check the setup").set_defaults(fn=cmd_doctor)
    sub.add_parser("start", help="run bot + dashboard").set_defaults(fn=cmd_start)
    s = sub.add_parser("bot", help="run only the bot"); s.add_argument("--once", action="store_true"); s.set_defaults(fn=cmd_bot)
    s = sub.add_parser("dashboard", help="run only the dashboard"); s.add_argument("--host"); s.add_argument("--port", type=int); s.set_defaults(fn=cmd_dashboard)
    sub.add_parser("settle", help="process finished trading days now").set_defaults(fn=cmd_settle)
    s = sub.add_parser("report", help="print the day report"); s.add_argument("--send", action="store_true"); s.set_defaults(fn=cmd_report)
    s = sub.add_parser("backtest", help="backtest all strategies"); s.add_argument("rest", nargs=argparse.REMAINDER); s.set_defaults(fn=cmd_backtest)
    sub.add_parser("strategies", help="list strategies").set_defaults(fn=cmd_strategies)
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
