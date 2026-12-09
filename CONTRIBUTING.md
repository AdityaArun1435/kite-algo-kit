# Contributing

Thanks for helping. A few ground rules keep this safe for people running it with real money.

1. **Tests first.** `pip install -e ".[dev]" && pytest -q` must pass. Every new strategy or fill rule needs a test with a fake price feed (see `tests/test_intraday.py`).
2. **No look-ahead.** A strategy may only use data available at the moment it decides. Settled bars only, and point-in-time fundamentals.
3. **Conservative fills.** If a candle could have hit both the stop and the target, assume the stop. Gap through a stop fills at the open.
4. **Safety defaults don't change.** Paper and sandbox by default, three locks for live trading, limit orders only, hard capital cap.
5. **No performance claims** in the README or docs. Show methodology, not returns.
6. **No secrets** in code, tests, fixtures or screenshots.

New strategies: start as a plugin in `my_strategies/`, then open a PR moving it into the library with rules text and tests.
