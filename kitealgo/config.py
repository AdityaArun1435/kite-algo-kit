"""Settings: packaged defaults, overridden by config.yaml in your working folder, plus .env secrets.

Your working folder is $KITEALGO_HOME if set, otherwise the current directory. It holds
config.yaml, .env, the SQLite database and the price cache.
"""
import os
from pathlib import Path

import yaml

PACKAGE = Path(__file__).resolve().parent
HOME = Path(os.environ.get("KITEALGO_HOME", Path.cwd())).resolve()
ROOT = HOME                      # kept for older imports

SECRET_KEYS = ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "OPENALGO_API_KEY", "KITE_API_KEY",
               "KITE_API_SECRET", "ANTHROPIC_API_KEY")


def _merge(base, over):
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v
    return base


def load_env(path=None):
    env_file = Path(path) if path else HOME / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                if value.strip():               # skip empty placeholder lines
                    os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def load_config(path=None):
    with open(PACKAGE / "default_config.yaml") as f:
        cfg = yaml.safe_load(f)
    user = Path(path) if path else HOME / "config.yaml"
    if user.exists():
        with open(user) as f:
            _merge(cfg, yaml.safe_load(f) or {})
    load_env()
    for key in ("cache_dir", "db_path"):
        p = Path(cfg["data"][key])
        cfg["data"][key] = str(p if p.is_absolute() else HOME / p)
    cfg["env"] = {k: os.environ.get(k, "") for k in SECRET_KEYS}
    return cfg


def redact(text):
    """Remove any secret values (bot token, API keys) from a string before it is logged."""
    text = str(text)
    for k in SECRET_KEYS:
        v = os.environ.get(k)
        if v and len(v) > 6:
            text = text.replace(v, f"<{k}>")
    return text
