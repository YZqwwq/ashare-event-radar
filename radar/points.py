"""Evaluate the selected fund on its own. No portfolio, allocations or execution state."""
from __future__ import annotations

from math import isfinite
from statistics import median

from . import cycle, tracking
from .config import BJ_TZ
from .research import long_trend


def enabled(watchlist):
    return watchlist.get("analysis_mode") == "single"


def _positive(value):
    return isinstance(value, (float, int)) and isfinite(value) and value > 0


def _breadth(row):
    n = row.get("covered")
    total = row.get("total")
    up, down = row.get("up"), row.get("down")
    return (all(type(x) is int for x in (n, total, up, down)) and total > 0
            and .8 * total <= n <= total and min(up, down) >= 0 and up + down <= n)


def assess(s, at):
    """Anchor the range before today's move. A fresh low must not reset the support test."""
    at = at.astimezone(BJ_TZ)
    day = at.date().isoformat()
    path = s.get("daily") or []
    tick, b = s.get("intraday") or {}, s.get("basket") or {}
    price = s.get("price")
    missing = dict(action="等待确认", allowed=["等待确认"], reason="当日行情或历史收盘数据不足。",
                   trigger="等待有效报价和完整历史。", buy="暂无法判断", sell="暂无法判断")
    if (not s.get("current") or not s.get("usable") or not _positive(price)
            or s.get("price_day") != day or tick.get("trade_date") != day
            or tick.get("etf_code", s["code"]) != s["code"]
            or not "09:30" <= tick.get("checkpoint", "") <= min("15:00", at.strftime("%H:%M"))
            or any(len(r) < 8 or not _positive(r[5]) or r[0] > day for r in path)
            or [r[0] for r in path] != sorted({r[0] for r in path})):
        return missing
    closed = at.hour >= 15 and tick["checkpoint"] == "15:00"
    prior = [r for r in path if r[0] < day][-20:]
    if (len(prior) < 20 or (closed and (path[-1][0] != day or path[-1][5] != price))
            or (not closed and path[-1][0] == day)):
        return missing
    if at.hour >= 15 and not closed:
        return missing
    low, high = min(r[5] for r in prior), max(r[5] for r in prior)
    prev = prior[-1][5]
    if low == high:
        return dict(missing, reason="过去二十个收盘价没有拉开区间。")
    # Use only the fund's own, already completed observations, once per date.
    days = {r[0] for r in prior[-10:]}
    observed = {o["day"]: o for o in s.get("observations", []) if o.get("day") in days}
    history = [o["turnover_pct"] for o in observed.values() if _positive(o.get("turnover_pct"))]
    turnover = s.get("turnover_pct")
    multiple = (round(turnover / median(history), 2)
                if closed and _positive(turnover) and len(history) >= 3 else None)
    volume = tick.get("vol_ratio") if tick.get("volume_basis") == "同期" else None
    active = (multiple is not None and multiple >= 1.3) or (_positive(volume) and volume >= 1.15)
    broad = b.get("as_of") == b.get("quote_day") == day and _breadth(b)
    prior_basket = observed.get(prior[-1][0], {})
    continued = _breadth(prior_basket) and prior_basket["up"] >= .4 * prior_basket["covered"]
    outside = b.get("outside_total")
    spread = (broad and b["up"] >= .5*b["covered"] and outside == b["covered"] - 5
              and outside > 0 and isinstance(b.get("outside_up"), int)
              and outside * .5 <= b["outside_up"] <= min(b["up"], outside)
              and b["up"] - b["outside_up"] <= 5)
    weak = broad and b["down"] >= .6*b["covered"]
    near_low = price <= low + .3*(high-low)
    near_high = max(price, prev) >= high - .3*(high-low)
    # These are reference closes, not order prices. Always give both sides of the question.
    buy = f"看回落能否守住 {low:.3f}，随后有更多成分股一起回升。"
    sell = f"留意 {high:.3f} 附近放量回落，或收盘跌破 {low:.3f}。"
    action, reason, trigger = "继续观察", "价格在近期区间内，买卖信号都不明显。", buy
    options = []
    if price < low:
        action, reason = "警惕破位", f"价格低于此前二十日最低收盘价 {low:.3f}。"
        buy = f"先看能否重新站上 {low:.3f}，不要把新低当成买点。"
        sell = "跌破前低，观察下跌是否放量，板块是否同步走弱。"
        trigger = buy
        if closed and weak and active:
            sell = "收盘跌破前低，成交活跃且多数成分股下跌。"
            options.append("考虑卖出")
    elif near_high and price < prev:
        action, reason = "留意卖点", "价格从近期高位回落，关注卖压能否消化。"
        trigger = f"若重新站上 {prev:.3f} 且板块转强，回落风险减轻。"
        if closed and weak and active:
            sell = "高位回落时成交活跃，板块也在走弱。"
            options.append("考虑卖出")
    elif near_low:
        action, reason = "等待企稳", "接近近期低点，还缺少持续回升的证据。"
        if price > prev and spread:
            action = "留意买点"
            reason = "低位回升，前五大权重之外也有至少一半上涨。"
            if not continued:
                trigger = buy = "还缺少连续承接，等下一次回踩守稳再看。"
            elif not closed:
                trigger = buy = "盘中回升，等收盘核实板块和成交是否仍在配合。"
            elif not active:
                trigger = buy = "观察回升时成交是否转强。"
            else:
                buy = "低位回升伴随成交转强，板块连续两天有较多股票上涨。"
                trigger = f"若收盘跌破 {low:.3f} 或板块再度普跌，买点失效。"
                options.append("考虑买入")
    elif near_high:
        reason, trigger = "价格接近近期高位，暂未出现明显回落。", sell
    if not broad:
        reason = "缺少当日成分股数据，价格变化还没有板块印证。"
    allowed = list(dict.fromkeys([action, "继续观察", *options]))
    return dict(action=action, allowed=allowed, reason=reason, trigger=trigger, buy=buy, sell=sell,
                low=low, high=high, through=prior[-1][0], closed=closed, turnover_multiple=multiple,
                active=active, spread=spread if broad else None, continued=continued if _breadth(prior_basket) else None)


def prepare(s, at):
    for key in ("day_rank", "day_rel_label", "past_intent", "intent_history", "paper", "ladder_view"):
        s.pop(key, None)
    # Prior closing rows may come from the previous strategy. Reuse observed values only.
    day = at.astimezone(BJ_TZ).date().isoformat()
    s["observations"] = [
        {k: o[k] for k in ("day", "turnover_pct", "total", "covered", "up", "down",
                            "outside_up", "outside_total", "units_change", "member_turnover_pct",
                            "cycle_state", "cycle_code") if k in o}
        for o in s.get("observations", []) if o.get("day") and o["day"] < day
    ]
    if s.get("intraday"):
        s["intraday"] = {k: v for k, v in s["intraday"].items() if k != "price_1000"}
    s["trend"] = long_trend(s["trend"])
    s["benchmark"] = long_trend(s["benchmark"])
    p = s["points"] = assess(s, at)
    basket = s.get("basket") or {}
    cycle.apply(s, p, at, basket if p.get("spread") is not None else None)
    tracking.apply(s, p, at)
    if p.get("cycle"):
        cycle.link_close(s, p["cycle"])
    for key in ("cycle_events", "cycle_volumes", "cycle_funds"):
        s.pop(key, None)
