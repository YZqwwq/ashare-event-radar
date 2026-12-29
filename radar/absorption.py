"""Evidence of continuing demand. No inference about the identity of a buyer."""
from __future__ import annotations

from math import isfinite
from statistics import median

REVIEW = "retest-confirmation"


def _extreme(path, i, column):
    return round(path[i - 1][5] * (1 + path[i][column] / 100), 3)


def _broad(o, threshold):
    n = o.get("covered")
    size, up = o.get("total"), o.get("up")
    return bool(n and size and size > 0 and .8 * size <= n <= size
                and up is not None and threshold * n <= up <= n)


def _outside(b, threshold):
    size, up = b.get("outside_total"), b.get("outside_up")
    return bool(size and size == b["covered"] - 5 and size > 0 and up is not None
                and threshold * size <= up <= min(size, b["up"]) and b["up"] - up <= 5)


def _turn(value):
    return value if isinstance(value, (int, float)) and isfinite(value) and 0 < value < 1000 else None


def inspect(s, f, book, *, strict=False):
    """Read only the past three complete sessions. A test is never its own confirmation."""
    path = s["daily"]
    prior = {o["day"]: o for o in s.get("observations", []) if o["day"] < f["day"]}
    yesterday = prior.get(path[-2][0], {})
    b = s["basket"]
    current = f["price"]
    weak_close = 2 * current < f["floor"] + _extreme(path, -1, 6)
    new_low = f["floor"] <= _extreme(path, -2, 7)
    still_down = f["prev"] < path[-3][5] and current < path[-3][5]
    heavy = (yesterday.get("turnover_pct") or 0) > (f["turnover"] or 0) and (
        yesterday.get("down") or 0) >= .6 * (yesterday.get("covered") or float("inf"))
    fading = still_down and new_low and (weak_close or heavy)
    # Downside pressure stays visible but no mechanical switch to the runner-up.
    result = dict(probe_ok=not (strict and fading), add_ok=False, test_day=None)

    def verdict(label, why):
        return dict(result, label=label, why=why)

    if fading:
        return verdict("仍在下探", "前一天下跌后再探低点，还没收回跌幅。")
    if book["code"] != s["code"] or book["batches"] != 1:
        if f["low_zone"] and f["support"]:
            return verdict("初步止跌", "价格暂时稳住，还需观察回踩时是否有人接。")
        return verdict("观察", "还没有形成可验证的低位回踩。")

    anchor = book["anchor"]
    # The purchase day has an unknown intraday low time. Only use full sessions after it.
    window = min(3, max(0, book["age"] - 2))
    today = _turn(f["turnover"])
    # A failed test can be reclaimed, but only after a complete close below the anchor.
    # Require a close above the entire prior range, expanding turnover and broad participation.
    if not strict and window and f["prev"] < anchor["target"] <= current:
        result["test_day"] = path[-2][0]
        strong = _broad(b, .6) and _outside(b, .6)
        yturn = _turn(yesterday.get("turnover_pct"))
        increased = bool(yturn and today and today > yturn)
        if (not weak_close and f["low_zone"] and current > _extreme(path, -2, 6)
                and increased and strong and _broad(yesterday, 0)):
            result.update(add_ok=True, expanded=True, spread=True)
            return verdict("跌破后收复", "收复参考价和昨日高点，换手增加，权重之外也有六成上涨。")
        return verdict("收复待确认", "跌破参考价后反弹，价格、换手和上涨范围还没同时恢复。")
    tests = [i for i in range(-2, -2-window, -1)
             if _extreme(path, i, 7) <= anchor["retest"] and path[i][5] >= anchor["target"]]
    if not tests:
        return verdict("等待回踩", "先等回踩参考价并守住，回踩当天不加仓。")
    i = tests[0]
    test = path[i]
    result["test_day"] = test[0]
    if not all(row[0] in prior for row in path[i:-1]):
        return verdict("缺少连续观察", "回踩后的收盘记录不全，暂不加仓。")
    floor = _extreme(path, i, 7)
    if any(_extreme(path, j, 7) < floor or path[j][5] < anchor["target"] for j in range(i + 1, 0)):
        return verdict("回踩失守", "回踩后再破低点或跌回参考价下方，等下一次确认。")
    if current <= test[5] or current <= f["prev"] or weak_close or not f["low_zone"]:
        return verdict("反弹待确认", "还没在低位收得比回踩当天和前一日更强。")

    # Require breadth beyond leaders and a second day of participation, not a one-day spike.
    sustained = any(_broad(prior[r[0]], .4) for r in path[i:-1])
    spread = _broad(b, .5) and _outside(b, .5) and sustained
    turnover = _turn(prior[test[0]].get("turnover_pct"))
    preceding = [_turn(prior.get(r[0], {}).get("turnover_pct")) for r in path[i-3:i]]
    dry = bool(turnover and all(preceding) and turnover < median(preceding))
    expansion = bool(turnover and today and today > turnover)
    relative = any(r[4] is not None and r[4] < 0 and r[1] > r[4] for r in path[i:])
    result.update(spread=spread, contracted=dry, expanded=expansion, resilient=relative)
    if not sustained:
        return verdict("单日反弹", "回踩到昨天，没有一天能确认至少四成成分股上涨。")
    if not spread:
        return verdict("买盘未扩散", "整体或前五大权重之外，上涨过半的证据还不够。")
    if not turnover or not today or not (dry or expansion or relative):
        return verdict("承接待确认", "缺少换手证据，或还看不到缩量回踩、回升放量或相对抗跌。")
    result["add_ok"] = True
    reason = "回踩缩量" if dry else "回升时换手增加" if expansion else "大盘下跌时相对抗跌"
    return verdict("承接延续", f"{reason}，低点守住后价格回升，买盘扩散到权重之外。")
