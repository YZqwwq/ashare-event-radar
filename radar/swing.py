"""Closed-session evidence for multi-day sector rotation. No execution prices here."""
from __future__ import annotations

import math
from statistics import mean

from .feeds import percent

PHASES = ("持续布局", "趋势回踩", "短期情绪", "持续撤退", "尚待确认")


def describe(path):
    """Rebuild both averages at each close. Changes use only prior complete bars."""
    bars = path[-15:]
    if len(bars) < 15 or any(a[0] >= b[0] for a, b in zip(bars, bars[1:])):
        raise ValueError("15 distinct completed sessions required")
    prices = [row[5] for row in bars]
    if any(not math.isfinite(p) or p <= 0 for p in prices):
        raise ValueError("invalid close")
    series = []
    for end in range(10, 16):
        close = prices[end - 1]
        fast = round(mean(prices[end - 5:end]), 6)
        slow = round(mean(prices[end - 10:end]), 6)
        series.append(dict(day=bars[end - 1][0], close=close, ma5=fast, ma10=slow,
                           gap5_pct=percent(close, fast), gap10_pct=percent(close, slow)))
    prev, last = series[-2:]
    slopes = {k: {str(n): percent(last[k], series[-n-1][k]) for n in (1, 3, 5)}
              for k in ("ma5", "ma10")}
    # A first bounce and a stretched acceleration both require more evidence.
    supported = (prev["close"] >= prev["ma10"] and last["close"] >= last["ma10"]
                 and last["ma5"] > series[-4]["ma5"] and last["ma10"] >= prev["ma10"])
    stretched = (last["gap5_pct"] > max(0, *(x["gap5_pct"] for x in series[:-1]))
                 and bars[-1][1] > max(0, *(x[1] for x in bars[-5:-1])))
    broken = (last["close"] < last["ma10"] and prev["close"] < prev["ma10"]
              and last["ma5"] < prev["ma5"] and last["ma10"] <= prev["ma10"])
    intact = (not broken and last["ma10"] >= series[-4]["ma10"]
              and prev["close"] >= prev["ma10"] and last["ma5"] >= last["ma10"])
    return dict(closes=series, slope_pct=slopes, supported=supported, stretched=stretched,
                intact=intact, broken=broken)


def resolve(plan, funds, cash):
    """An AI thesis is required to buy. A single hot or weak close cannot force a flip."""
    ideas = plan["ideas"]
    proposed = plan["target"]
    reason = ""
    if proposed != cash:
        state = funds[proposed]["swing"]
        if ideas[proposed]["phase"] not in ("持续布局", "趋势回踩"):
            reason = "缺少连续布局的依据，先不新开仓。"
        elif not state["supported"]:
            reason = "短期回升还没得到两日收盘和均线方向的共同确认，先不新开仓。"
        elif state["stretched"]:
            reason = "当日涨幅和偏离五日线的幅度同时扩大，等第二次确认。"
        if reason:
            plan["target"] = cash
            plan["rotation"] = reason
    for code, idea in ideas.items():
        state = funds[code]["swing"]
        if state["broken"]:
            idea["held"] = "退出"
        elif idea["held"] == "跟随首选" and (reason or proposed == code):
            # Blocking a destination must not turn a switch into an accidental liquidation.
            idea["held"] = "持有"
        if state["intact"] and idea["phase"] != "持续撤退":
            idea["held"] = "持有"
    return plan
