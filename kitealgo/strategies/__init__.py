"""Strategy registry.

Built in: swing strategies S1-S15 (library.py) and intraday S16-S19 (kitealgo/intraday.py).
Your own: drop a .py file into the folder named by `strategies.plugin_dir` (default
`my_strategies/` in your working folder) with a class that subclasses `Strategy` or
`IntradayStrategy`. It is picked up on the next start. See docs/strategies.md.
"""
import importlib.util
import inspect
from pathlib import Path

from kitealgo.strategies.base import Strategy
from kitealgo.strategies.library import ALL_STRATEGIES

__all__ = ["ALL_STRATEGIES", "Strategy", "every_strategy", "load_plugins"]
_loaded = False


def _intraday():
    from kitealgo.intraday import INTRADAY_STRATEGIES, IntradayStrategy
    return INTRADAY_STRATEGIES, IntradayStrategy


def load_plugins(cfg):
    """Register strategies from the plugin folder and drop disabled ones. Safe to call twice."""
    global _loaded
    if _loaded:
        return
    _loaded = True
    from kitealgo.config import HOME
    scfg = cfg.get("strategies", {}) or {}
    intraday_list, IntradayStrategy = _intraday()
    folder = Path(scfg.get("plugin_dir", "my_strategies"))
    folder = folder if folder.is_absolute() else HOME / folder
    known = {c.id for c in ALL_STRATEGIES + intraday_list}
    for path in sorted(folder.glob("*.py")) if folder.exists() else []:
        spec = importlib.util.spec_from_file_location(f"kitealgo_plugin_{path.stem}", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for _, cls in inspect.getmembers(mod, inspect.isclass):
            if cls in (Strategy, IntradayStrategy) or cls.__module__ != mod.__name__:
                continue
            if cls.id in known:
                raise ValueError(f"{path.name}: strategy id {cls.id} is already used")
            if issubclass(cls, IntradayStrategy):
                intraday_list.append(cls)
            elif issubclass(cls, Strategy):
                ALL_STRATEGIES.append(cls)
            else:
                continue
            known.add(cls.id)
    disabled = set(scfg.get("disabled", []) or [])
    disabled.discard("S6")                       # the Nifty benchmark always runs
    for lst in (ALL_STRATEGIES, intraday_list):
        lst[:] = [c for c in lst if c.id not in disabled]


def every_strategy():
    """Swing strategies (daily engine) plus intraday strategies (5-minute runner)."""
    intraday_list, _ = _intraday()
    return list(ALL_STRATEGIES) + list(intraday_list)
