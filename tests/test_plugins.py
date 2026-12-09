import importlib
import shutil
from pathlib import Path


def test_plugin_strategy_loads_and_disabled_are_dropped(tmp_path, monkeypatch):
    monkeypatch.setenv("KITEALGO_HOME", str(tmp_path))
    import kitealgo.config as config
    importlib.reload(config)
    import kitealgo.strategies as strategies
    import kitealgo.strategies.library as library
    import kitealgo.intraday as intraday
    importlib.reload(library)
    importlib.reload(intraday)
    importlib.reload(strategies)
    (tmp_path / "my_strategies").mkdir()
    src = Path(config.PACKAGE) / "examples" / "example_rsi_dip.py"
    shutil.copy(src, tmp_path / "my_strategies" / "rsi_dip.py")
    cfg = config.load_config()
    cfg["strategies"]["disabled"] = ["S13", "S6"]
    strategies.load_plugins(cfg)
    ids = [c.id for c in strategies.every_strategy()]
    assert "S20" in ids and "S13" not in ids and "S6" in ids and "S16" in ids
    # restore the real registry for other tests
    monkeypatch.delenv("KITEALGO_HOME")
    importlib.reload(config)
    importlib.reload(library)
    importlib.reload(intraday)
    importlib.reload(strategies)


def test_redact_hides_secrets(monkeypatch):
    from kitealgo.config import redact
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "12345:ABCDEFsecret")
    assert "ABCDEF" not in redact("https://api.telegram.org/bot12345:ABCDEFsecret/getUpdates failed")
