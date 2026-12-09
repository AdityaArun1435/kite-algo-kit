"""Strategy interface and shared fundamental helpers."""
import math

import pandas as pd


def quality_pass(f):
    """Quality filter: ROE and ROCE over 15% (ROE only for financials),
    promoter holding stable or rising over 3 years, low pledge."""
    if not f:
        return False
    roe, roce = f.get("roe"), f.get("roce")
    if roe is None or roe <= 15:
        return False
    if not f.get("is_financial") and (roce is None or roce <= 15):
        return False
    if (f.get("promoter_change_3y") or 0) < -1.0:
        return False
    if (f.get("pledge_pct") or 0) > 5:
        return False
    return True


def manual_framework_pass(f):
    """PEG quality framework (S2): PEG < 1.5, ROE/ROCE > 15%,
    receivables flat or improving, promoter stable."""
    if not quality_pass(f):
        return False
    peg = f.get("peg")
    if peg is None or peg <= 0 or peg >= 1.5:
        return False
    if (f.get("debtor_days_change") or 0) > 5:
        return False
    return True


def quality_score(f):
    """Higher is better. Combines ROCE, 3-year profit growth and PEG."""
    if not f:
        return 0.0
    roce = f.get("roce") or f.get("roe") or 0
    growth = f.get("profit_growth_3y") or 0
    peg = f.get("peg")
    peg_part = 1 / peg if peg and peg > 0 else 0
    return round(roce / 30 + max(min(growth, 60), -20) / 30 + min(peg_part, 2), 3)


def valid(x):
    return x is not None and not (isinstance(x, float) and math.isnan(x))


class Strategy:
    id = "S0"
    name = "Base"
    family = "base"
    description = ""
    rules = []                   # human-readable rules for the dashboard

    stop_pct = 10
    trailing = True
    target_pct = None
    max_hold_days = None         # time exit (paper: auto, live: asks)
    time_exit_band = 5           # "no real move" = within +/- this % of entry
    use_market_filter = False
    avoid_results_days = 0
    rebalance = None             # None | "monthly" | "quarterly"
    max_positions = 4
    needs_news = False

    def order_params(self):
        return {"stop_pct": self.stop_pct, "trailing": self.trailing,
                "target_pct": self.target_pct, "max_hold_days": self.max_hold_days}

    def entries(self, md, date, ctx):
        """Return [(symbol, score, reason)] candidates to buy at next session."""
        return []

    def exits(self, md, date, ledger, ctx):
        """Return [(symbol, reason)] discretionary exits (beyond stops/targets)."""
        return []

    def target_portfolio(self, md, date, ctx):
        """Rebalancing strategies return [(symbol, score)]; others return None."""
        return None

    def meta(self):
        return {"id": self.id, "name": self.name, "family": self.family, "description": self.description,
                "rules": self.rules, "stop_pct": self.stop_pct, "trailing": self.trailing,
                "target_pct": self.target_pct, "max_hold_days": self.max_hold_days,
                "market_filter": self.use_market_filter, "rebalance": self.rebalance,
                "needs_news": self.needs_news}


def is_rebalance_day(date, prev_date, freq):
    if prev_date is None:
        return True
    d, p = pd.Timestamp(date), pd.Timestamp(prev_date)
    if freq == "monthly":
        return d.month != p.month
    if freq == "quarterly":
        return d.quarter != p.quarter
    return False
