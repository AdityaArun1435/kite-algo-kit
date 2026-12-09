"""Live paper trading worker: swing strategies S1-S15 daily, intraday S16-S19 every 5 minutes.

Run: python -m kitealgo.live            (scheduler, runs forever)
     python -m kitealgo.live --once     (settle up to the latest trading day now)
"""
import argparse
import os
from datetime import date, datetime

import pandas as pd

from kitealgo.config import ROOT, load_config
from kitealgo.data import live as live_data
from kitealgo.engine import Engine
from kitealgo.store import Store
from kitealgo.telegram import Telegram

MODE = "paper"


def ALL_SWING():
    from kitealgo.strategies import ALL_STRATEGIES
    return ALL_STRATEGIES


def make_executor(cfg, store, tg):
    """OpenAlgo executor for the promoted strategy, or None if not configured."""
    import os
    oa = cfg.get("openalgo", {})
    if not oa.get("enabled") or not os.environ.get("OPENALGO_API_KEY"):
        return None
    from kitealgo.broker.openalgo import OpenAlgoBroker
    from kitealgo.executor import LiveExecutor
    from kitealgo.strategies import ALL_STRATEGIES
    sid = oa.get("strategy", "S1")
    strategy = next(cls() for cls in ALL_STRATEGIES if cls.id == sid)
    ex = LiveExecutor(cfg, store, OpenAlgoBroker(cfg, store, strategy_id=sid), tg, strategy)
    tg.executor = ex
    return ex


def make_intraday(cfg, store, tg):
    """Intraday paper runner, or None if disabled / no OpenAlgo key."""
    import os
    if not cfg.get("intraday", {}).get("enabled") or not os.environ.get("OPENALGO_API_KEY"):
        return None
    from kitealgo.intraday import IntradayRunner
    return IntradayRunner(cfg, store, tg=tg)


def send_report(store, tg):
    try:
        tg.send(tg.day_report(MODE))
        from kitealgo.intraday import ist_now
        store.set_state("report:last_sent", str(ist_now().date()))
    except Exception as exc:
        tg.send(f"⚠️ Day report failed: {exc}")


def report_catch_up(cfg, store, tg):
    """Bot started after report time on a weekday and today's report wasn't sent: send it now."""
    from kitealgo.intraday import ist_now
    now = ist_now()                 # WSL clock is UTC
    h, m = cfg["schedule"].get("eod_report", "16:05").split(":")
    if now.weekday() < 5 and (now.hour, now.minute) >= (int(h), int(m)) and store.get_state("report:last_sent") != str(now.date()):
        send_report(store, tg)


def refresh_fundamentals(cfg, store):
    symbols = list(live_data.load_universe(cfg["data"]["cache_dir"]))
    live_data.load_fundamentals(symbols, store)


def complete_days(days):
    """Only sessions that have finished. Yahoo shows today's row from 9 AM with pre-open prices;
    settling on it would record a fake close. Today counts only after 3:35 PM IST."""
    from kitealgo.intraday import ist_now
    now = ist_now()
    today = str(now.date())
    done_today = (now.hour, now.minute) >= (15, 35)
    return [d for d in days if str(d)[:10] < today or (str(d)[:10] == today and done_today)]


def settle(cfg, store, tg, executor=None):
    """Pull fresh prices and run the engine for every trading day not yet processed."""
    if store.get_state("kill_switch", False):
        tg.send("Kill switch is ON, skipping today's run.")
        return
    md = live_data.build_market(cfg, store)
    last = store.get_state(f"{MODE}:last_date")
    days = complete_days(md.trading_days())
    if last is None:
        # First run: start paper trading from the latest completed session.
        todo = days[-1:]
        store.set_state(f"{MODE}:started", str(days[-1])[:10])
        store.set_state(f"{MODE}:data_source", "live (yfinance + Screener.in)")
    else:
        todo = [d for d in days if str(d)[:10] > last]
    if not todo:
        print("No new trading day to process (holiday or data not updated yet).")
        return
    engine = Engine(cfg, store, md, mode=MODE)
    for d in todo:
        engine.run_day(d)
    print(f"Settled {len(todo)} day(s) up to {str(todo[-1])[:10]}.")
    if executor:
        try:
            executor.trail(md, todo[-1])
            executor.plan(todo[-1], engine.ledgers[executor.st.id])
        except Exception as exc:
            tg.send(f"⚠️ Executor planning failed: {exc}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--fundamentals", action="store_true", help="scrape fundamentals now")
    args = parser.parse_args()

    cfg = load_config()
    from kitealgo.strategies import load_plugins
    load_plugins(cfg)
    store = Store(cfg["data"]["db_path"])
    tg = Telegram(cfg, store)

    if args.fundamentals:
        refresh_fundamentals(cfg, store)
    executor = make_executor(cfg, store, tg)
    intraday = make_intraday(cfg, store, tg)
    if args.once:
        settle(cfg, store, tg, executor)
        return

    from apscheduler.schedulers.blocking import BlockingScheduler

    tg.start_polling()
    if executor:
        executor.resend_pending()
    # A job that starts late (laptop busy or just woken) still runs instead of being skipped.
    sched = BlockingScheduler(timezone="Asia/Kolkata", job_defaults={"misfire_grace_time": 3 * 3600, "coalesce": True})
    h, m = cfg["schedule"]["eod_signals"].split(":")
    sched.add_job(lambda: settle(cfg, store, tg, executor), "cron", day_of_week="mon-fri", hour=int(h), minute=int(m), id="settle")

    def heartbeat():
        from kitealgo.intraday import ist_now
        store.set_state("heartbeat", ist_now().isoformat())
    heartbeat()
    sched.add_job(heartbeat, "interval", minutes=1, id="heartbeat")
    # second attempt in case Yahoo's daily data was late at 15:45 (settle skips days already done)
    sched.add_job(lambda: settle(cfg, store, tg, None), "cron", day_of_week="mon-fri", hour=18, minute=30, id="settle_retry")
    h2, m2 = cfg["schedule"].get("eod_report", "16:05").split(":")
    sched.add_job(lambda: send_report(store, tg), "cron", day_of_week="mon-fri", hour=int(h2), minute=int(m2), id="report")
    if intraday:
        def itick():
            try:
                intraday.tick()
            except Exception as exc:
                tg.send(f"⚠️ Intraday check failed: {exc}")
        def isquare():
            try:
                intraday.square_off()
            except Exception as exc:
                tg.send(f"⚠️ Intraday square-off failed: {exc}")
        every = int(cfg["intraday"].get("check_minutes", 5))
        sched.add_job(itick, "cron", day_of_week="mon-fri", hour="9-15", minute=f"*/{every}", id="intraday",
                      max_instances=1, coalesce=True, misfire_grace_time=every * 60 - 30)
        sqh, sqm = cfg["intraday"]["square_off"].split(":")
        sched.add_job(isquare, "cron", day_of_week="mon-fri", hour=int(sqh), minute=int(sqm), second=30, id="square_off")
    if executor:
        def safe(fn):
            def run():
                if store.get_state("kill_switch", False):
                    return
                try:
                    fn()
                except Exception as exc:
                    tg.send(f"⚠️ Executor {fn.__name__} failed: {exc}")
            return run
        sched.add_job(safe(executor.execute), "cron", day_of_week="mon-fri", hour=9, minute=30, id="execute")
        sched.add_job(safe(executor.expire), "cron", day_of_week="mon-fri", hour=10, minute=0, id="expire")
        sched.add_job(safe(executor.monitor), "cron", day_of_week="mon-fri", hour="9-15", minute="*/10", id="monitor")
        sched.add_job(safe(executor.end_of_day), "cron", day_of_week="mon-fri", hour=15, minute=35, id="eod")
    h, m = cfg["schedule"]["fundamentals_refresh"].split(":")
    sched.add_job(lambda: refresh_fundamentals(cfg, store), "cron", day_of_week="mon-fri", hour=int(h), minute=int(m), id="fundamentals")
    if intraday:
        try:
            intraday.square_off()       # no-op before 3:20 PM; after it, closes anything left open today
        except Exception as exc:
            tg.send(f"⚠️ Intraday catch-up square-off failed: {exc}")
    from kitealgo.intraday import INTRADAY_STRATEGIES
    n_swing, n_intra = len(ALL_SWING()), len(INTRADAY_STRATEGIES) if intraday else 0
    live = cfg.get("openalgo", {}).get("live_trading") and os.environ.get("ALGO_ALLOW_LIVE") == "yes"
    tg.send(f"kite-algo-kit started: {n_swing} swing + {n_intra} intraday strategies in paper mode. "
            f"Day report at {cfg['schedule'].get('eod_report', '16:05')} on weekdays, or send /report."
            + (f" {executor.st.id} sends orders to OpenAlgo ({'LIVE' if live else 'Analyze/sandbox'})." if executor else ""))
    report_catch_up(cfg, store, tg)
    print("Scheduler running. Ctrl+C to stop.")
    sched.start()


if __name__ == "__main__":
    main()
