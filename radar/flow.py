"""Multi-session evidence for a single account. Input is restricted to known facts."""
from __future__ import annotations

import math

from . import regime
from .feeds import percent

LEGACY = "swing-5-10-v1"
POLICY = "regime-5-10-v2"
MIN_HOLD = 5
LONG_PHASES = ("持续布局", "趋势回踩")


def _breadth(basket):
    if not basket or not basket.get("covered"):
        return None
    n = basket["covered"]
    if (n < .8 * basket.get("total", n) or min(basket["up"], basket["down"]) < 0
            or basket["up"] + basket["down"] > n):
        return None
    return basket["up"] / n, basket["down"] / n


def _observation(bar, basket, volume, point):
    breadth = _breadth(basket)
    up, down = breadth or (None, None)
    change, index, close = bar[1], bar[4], bar[5]
    excess = change - index if index is not None else None
    # A flat day in a falling market may be constructive. A smaller loss on
    # broad selling alone isn't evidence of absorption.
    resilient = (index is not None and index < 0 and excess > 0
                 and close >= point["ma5"] and (bar[2] or 0) > 0)
    strong = resilient or (change > 0 and excess is not None and excess > 0)
    broad = up is not None and up >= .6 and (basket.get("median_pct") is None or basket["median_pct"] > 0)
    weak = down is not None and down >= .65
    return dict(strong=strong, resilient=resilient, known=bool(breadth), broad=broad,
                backing=strong and (broad or (resilient and down is not None and not weak)),
                weak=weak, lagging=excess is not None and excess < 0,
                pressure=bool(weak and change < 0 and close < point["ma5"]
                              and volume is not None and volume >= 1.2))


def _review(prior, status, failed, evidence, warning):
    """Evaluate the prior phase against the new close, not against an AI vote."""
    if not prior:
        return "无相邻判断"
    phase = prior.get("phase")
    if phase in LONG_PHASES:
        return "推翻" if failed else "受挑战" if warning else "支持" if evidence else "待验证"
    if phase == "持续撤退":
        return "支持" if failed else "推翻" if evidence and not warning else "待验证"
    if phase == "短期情绪":
        return "推翻" if status == "启动获确认" else "支持" if failed else "待验证"
    return "待验证"


def assess(fund):
    """Read only completed closes. Missing earlier baskets stay unknown."""
    bars = fund["daily"][-6:]
    avgs = fund["swing"]["closes"]
    prior = {p["as_of"][:10]: p for p in fund["previous"]}
    observed = {o["day"]: o for o in fund.get("observations", [])}
    tape = fund["tape"]
    obs = []
    for bar, point in zip(bars, avgs):
        earlier = observed.get(bar[0]) or prior.get(bar[0], {}).get("observed", {})
        if bar[0] == bars[-1][0]:
            basket = fund["basket"]
            volume = tape.get("vol_ratio") if tape.get("volume_basis") == "同期" else None
        else:
            basket = earlier
            volume = earlier.get("volume") if earlier.get("volume_basis") == "同期" else None
        obs.append(_observation(bar, basket, volume, point))

    now, prev = obs[-1], obs[-2]
    last, before = avgs[-1], avgs[-2]
    ma5, ma10, price = last["ma5"], last["ma10"], last["close"]
    prior_days = obs[-5:-1]
    outperformed = sum(o["strong"] for o in prior_days)
    breadth_days = sum(o["known"] for o in prior_days)
    backed = sum(o["backing"] for o in prior_days)
    # Do not let today's breakout be evidence of its own preparation.
    prepared = backed >= 2 or (outperformed >= 3 and breadth_days < 2)
    shrinking = now["weak"] and price < ma5 and ma5 < before["ma5"]
    # Rolling out a low close can lift both averages during a sell-off.
    # Test repair against prices and breadth, independently of average slopes.
    failed_repair = prev["pressure"] and now["weak"] and price < ma5 and price <= before["close"]
    weak_twice = (prev["weak"] and shrinking and before["close"] < before["ma5"]
                  and price < ma10 and now["lagging"])
    failed = bool(fund["swing"]["broken"] or failed_repair or weak_twice)
    warning = now["pressure"] or shrinking
    wide = now["broad"] and bars[-1][1] > 0
    jump = fund["swing"]["stretched"] or (wide and bars[-1][1] > max(b[1] for b in bars[-5:-1]))
    rebound = (prev["broad"] and bars[-2][1] > 0 and wide and now["backing"] and price >= before["close"]
               and ma5 > before["ma5"] and price >= ma10 and before["close"] >= before["ma10"])
    yesterday_jump = bars[-2][1] > max(0, *(b[1] for b in bars[-6:-2]))
    confirmed = rebound and yesterday_jump and not jump and backed >= 1
    support = fund["swing"]["supported"]
    pullback = (bars[-1][1] <= 0 and tape.get("volume_basis") == "同期"
                and (tape.get("vol_ratio") or 0) > 0 and tape["vol_ratio"] < 1
                and price >= ma10 and not now["weak"])
    continuing = (prepared and support and (now["backing"] or pullback) and not jump)
    # Avoid switching to today's leader just because the incumbent paused.
    fading = (sum(o["lagging"] for o in obs[-5:]) >= 3
              and price < ma5 and ma5 < before["ma5"] and (prev["weak"] or now["weak"]))
    if failed:
        status = "原支撑失效"
        reason = ("前日放量普跌，今天仍普跌且未收复五日线。" if failed_repair else
                  "连续两天多数成分股下跌，收盘弱于十日线。" if weak_twice else
                  "连续两个收盘低于十日线，五日线下降，十日线未回升。")
    elif warning:
        status = "撤退预警"
        reason = ("放量普跌并跌破五日线，观察下一次收盘能否修复。" if now["pressure"] else
                  "多数成分股下跌，价格和五日线同步转弱。")
    elif confirmed:
        status, reason = "启动获确认", "连续两天多数成分股上涨，今天跑赢大盘，五日线回升。"
    elif jump:
        status = "启动待确认" if prepared and wide else "单日冲高"
        reason = ("此前已有承接，等待后续收盘确认。" if status == "启动待确认" else
                  "涨幅扩大，尚缺多日承接或上涨范围的确认。")
    elif continuing:
        status = "缩量回踩" if pullback else "承接延续"
        reason = ("前期有承接，回落缩量且收盘守住十日线。" if pullback else
                  "前期多日相对强，今天仍有承接且均线支持。")
    elif fading:
        status, reason = "相对转弱", "近五日至少三天跑输大盘，五日线和成分股表现转弱。"
    else:
        status, reason = "等待确认", "多日量价和成分股表现还没有共同确认。"
    entry = status in ("启动获确认", "缩量回踩", "承接延续")
    previous = prior.get(bars[-2][0])
    excess = None
    if all(b[4] is not None for b in bars[-5:]):
        excess = round(100 * (price / avgs[0]["close"] - math.prod(1 + b[4] / 100 for b in bars[-5:])), 3)
    if "regime" in fund and entry:
        block = regime.entry_block(fund, backed, excess)
        if block:
            status, reason, entry = "暂缓入场", block, False
    verdict = _review(previous, status, failed, entry, warning or fading)
    return dict(status=status, reason=reason, invalidated=failed, warning=warning and not failed, entry=entry,
                fading=fading, prepared=prepared, prior_strength=outperformed, breadth_days=breadth_days,
                prior_backing=backed, resilient_days=sum(o["resilient"] for o in prior_days),
                relative_5d=excess,
                prior_day=bars[-2][0] if previous else None, verdict=verdict,
                ma5_day="上行" if ma5 > before["ma5"] else "下行" if ma5 < before["ma5"] else "走平",
                ma10_day="上行" if ma10 > before["ma10"] else "下行" if ma10 < before["ma10"] else "走平")


def resolve(plan, funds, cash, policy=POLICY):
    """Validate AI choices against the evidence. Never manufacture a buy."""
    target = plan["target"]
    ideas = plan["ideas"]
    if target != cash:
        f = funds[target]["flow"]
        if not f["entry"] or ideas[target]["phase"] not in LONG_PHASES:
            plan["target"] = cash
            plan["rotation"] = f["reason"] if not f["entry"] else "资金假设尚未确认持续性，暂不开仓。"
    exits = []
    for code, idea in ideas.items():
        f = funds[code]["flow"]
        if f["invalidated"]:
            exits.append(code)
            idea["held"] = "退出"
        elif (not f["fading"] or idea["phase"] in LONG_PHASES or code == plan["target"]
              or (idea["held"] == "跟随首选" and target != cash and plan["target"] == cash)):
            idea["held"] = "持有"
    plan["discipline"] = dict(policy=policy, min_sessions=MIN_HOLD, exits=sorted(exits))
    return plan


def mature(previous, bars):
    """Give the model the last available 5-session test, never a partial outcome."""
    by_day = {bar[0]: i for i, bar in enumerate(bars)}
    for prior in previous:
        idx = by_day.get(prior["as_of"][:10])
        if idx is not None and idx + MIN_HOLD < len(bars) and prior.get("horizon") == MIN_HOLD:
            end = bars[idx + MIN_HOLD]
            actual = percent(end[5], bars[idx][5])
            expected = prior["direction"]
            direction = "涨" if actual > 0 else "跌" if actual < 0 else "平"
            return dict(as_of=prior["as_of"], direction=expected, test=prior["test"],
                        session=end[0], actual=actual, horizon=MIN_HOLD,
                        matched=None if expected == "不明" else expected == direction)
    return None
