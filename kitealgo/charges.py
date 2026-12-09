"""Zerodha equity delivery (CNC) charges for one order."""


def order_charges(side, value, cfg):
    """Return total charges in INR for a buy or sell of `value` rupees.

    side: "BUY" or "SELL". The DP charge is applied once per sell order here,
    which slightly overstates cost if one stock is sold in several orders the
    same day. Overstating is the safe direction for a backtest.
    """
    c = cfg["charges"]
    brokerage = value * c["brokerage_pct"] / 100
    stt = value * c["stt_pct"] / 100
    exchange = value * c["exchange_txn_pct"] / 100
    sebi = value * c["sebi_per_crore"] / 1e7
    gst = (brokerage + exchange + sebi) * c["gst_pct"] / 100
    stamp = value * c["stamp_buy_pct"] / 100 if side == "BUY" else 0.0
    dp = c["dp_charge_per_sell"] if side == "SELL" else 0.0
    return round(brokerage + stt + exchange + sebi + gst + stamp + dp, 2)


def intraday_charges(side, value, cfg):
    """Zerodha equity intraday (MIS) charges for one order."""
    c = cfg["charges_intraday"]
    brokerage = min(value * c["brokerage_pct"] / 100, c["brokerage_max"])
    stt = value * c["stt_sell_pct"] / 100 if side == "SELL" else 0.0
    exchange = value * c["exchange_txn_pct"] / 100
    sebi = value * c["sebi_per_crore"] / 1e7
    gst = (brokerage + exchange + sebi) * c["gst_pct"] / 100
    stamp = value * c["stamp_buy_pct"] / 100 if side == "BUY" else 0.0
    return round(brokerage + stt + exchange + sebi + gst + stamp, 2)
