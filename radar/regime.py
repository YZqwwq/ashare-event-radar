"""Closing evidence only. Separate a surge, its subsequent test and the account decision."""
from __future__ import annotations

from statistics import median, mean

from .feeds import percent

WINDOW = 10
FIELDS = ("up", "down", "total", "covered", "median_pct", "top5_contribution", "basket_pct",
          "outside_up", "outside_total", "member_turnover_pct", "turnover_covered")
SCALARS = ("turnover_pct", "units_change", "premium_pct", "units_day")


def units_change(reference, prior, position):
    """A missing adjacent record or possible split is an unknown, not a flow."""
    current = position.get("units")
    if (not prior or not current or not reference or reference[0] != prior.date
            or not reference[1] or not position.get("prev_close")
            or abs(position["prev_close"] - prior.close) > .00101):
        return None
    ratio = current / reference[1]
    return percent(current, reference[1]) if .5 < ratio < 2 else None


def snapshot(s):
    b, chk = s["basket"], s["intraday"]
    return dict(day=s["price_day"], volume=chk.get("vol_ratio"), volume_basis=chk.get("volume_basis"),
                **{k: b.get(k) for k in FIELDS}, **{k: s.get(k) for k in SCALARS})


def history(s, previous):
    """Recall facts even without a model response. No recursive judgement texts."""
    allowed = {row[0] for row in s["daily"][-WINDOW-1:-1]}
    rows = {}
    keys = (*FIELDS, *SCALARS, "volume", "volume_basis", "expectation")
    for day, obs in ([(p["as_of"][:10], p.get("observed") or {}) for p in previous]
                     + [(o["day"], o) for o in s.get("observations", ())]):
        if day in allowed and obs.get("covered") and obs.get("up") is not None:
            rows[day] = dict(day=day, **{k: obs.get(k) for k in keys})
    return [rows[d] for d in sorted(rows)]


def _benchmark(path):
    # Reconstruct an index of returns, without pretending to know market-wide breadth.
    prices = [1.]
    for row in path[-60:]:
        if row[4] is None:
            prices = [1.]
        else:
            prices.append(prices[-1] * (1 + row[4] / 100))
    returns = {str(n): percent(prices[-1], prices[-1-n]) for n in (5, 10, 20, 60) if len(prices) > n}
    label = "样本不足"
    if "20" in returns:
        r5, r10, r20 = (returns[str(n)] for n in (5, 10, 20))
        if r5 < 0 and r10 < 0 and r20 < 0 and prices[-1] < mean(prices[-10:]):
            label = "退潮"
        elif r5 > 0 and r10 > 0 and r20 > 0 and prices[-1] >= mean(prices[-10:]):
            label = "上行"
        elif r5 > 0 and r20 < 0:
            label = "下跌后修复"
        elif r5 < 0 and r20 > 0:
            label = "上涨后回落"
        else:
            label = "震荡"
    return dict(stage=label, returns=returns)


def _wide(o):
    if (not o or not o.get("covered") or o["covered"] < .8 * (o.get("total") or o["covered"])
            or o.get("up") is None):
        return None
    return o["up"] / o["covered"]


def _surge(path, timeline):
    # Measure a move against the volatility BEFORE it, never against the rest of the month.
    hits = []
    for i in range(len(path) - 1, max(len(path) - WINDOW - 2, 9), -1):
        bar = path[i]
        spread = _wide(timeline.get(bar[0]))
        typical = median(abs(b[1]) for b in path[max(0, i-20):i])
        if bar[1] >= max(4, 2.5 * typical) and spread is not None and spread >= .7:
            if hits and hits[-1] != i + 1:
                break
            hits.append(i)
    if not hits:
        return None
    bar = path[hits[0]]
    return dict(day=bar[0], age=len(path)-1-hits[0], gain=bar[1], close=bar[5],
                pre_close=path[hits[0]-1][5], breadth_pct=round(_wide(timeline[bar[0]])*100, 1),
                start_day=path[hits[-1]][0], streak=len(hits))


def _ratio(current, prior, field):
    base = [item[field] for item in prior if item.get(field) and item[field] > 0]
    if current.get(field) and len(base) >= 3:
        return round(current[field] / median(base), 3)
    return None


def describe(f):
    path, old = f["daily"], f["observations"]
    days = [b[0] for b in path]
    dates = [o["day"] for o in old]
    if (days != sorted(set(days)) or dates != sorted(set(dates))
            or not set(dates) <= set(days[-WINDOW-1:-1])):
        raise ValueError("invalid dated observations")
    current = dict(f["basket"], **f["capital"])
    rows = {o["day"]: o for o in old}
    rows[days[-1]] = current
    for obs in [*old, dict(current, day=days[-1])]:
        d = obs["day"]
        if obs.get("units_day") and obs["units_day"] not in (d, days[days.index(d)-1]):
            raise ValueError("nonadjacent or future units")
        if obs.get("member_turnover_pct") is not None and (
                not obs.get("turnover_covered") or obs["turnover_covered"] < .8 * obs["total"]):
            raise ValueError("thin turnover coverage")
    market = _benchmark(path)
    surge = _surge(path, rows)
    price = path[-1][5]
    closes = [r[5] for r in path]
    draws = {str(n): percent(price, max(closes[-n:])) for n in (20, 60) if len(path) >= n}
    recent = [rows.get(d, {}) for d in days[-6:-1]]
    turnover = _ratio(current, recent, "turnover_pct")
    members = _ratio(current, recent, "member_turnover_pct")
    wide = _wide(current)
    outside = (current["outside_up"] / current["outside_total"]
               if current.get("outside_total") and current.get("outside_up") is not None else None)
    spread = wide is not None and wide >= .6 and outside is not None and outside >= .5
    base = f["swing"]["closes"][-1]
    # A high relative to a depressed month need not be a long-term high.
    hot = (len(path) >= 20 and draws["20"] >= -5 and percent(price, min(closes[-20:])) >= 10)
    retained = None
    if surge and surge["close"] > surge["pre_close"]:
        retained = round(100 * (price - surge["pre_close"]) / (surge["close"] - surge["pre_close"]), 1)
    near = hot or (surge is not None and retained is not None and retained >= 70)
    no_progress = price <= max(closes[-4:-1])
    congested = near and no_progress and turnover is not None and turnover >= 1.2
    # Do not infer institutional buying from turnover or creations. Test the competing case.
    pressure = 0
    for i in range(len(path)-3, len(path)):
        o = rows.get(days[i], {})
        b = _wide(o)
        ratio = _ratio(o, [rows.get(d, {}) for d in days[i-5:i]], "turnover_pct")
        if b is not None and o["down"] > .6 * o["covered"] and path[i][1] < 0 and ratio is not None and ratio >= 1.2:
            pressure += 1
    prior_broad = _wide(recent[-1])
    rebound = (spread and price > max(closes[-4:-1]) and prior_broad is not None and prior_broad >= .5
               and price > base["ma5"] and members is not None and members >= 1)
    if f["swing"]["broken"] or (pressure >= 2 and price < base["ma5"]):
        stage, reason = "退潮", "连续跌破支撑或多日高换手普跌，持有依据减弱。"
    elif surge and surge["age"] <= 1:
        stage, reason = "放量待验" if turnover and turnover >= 1.2 else "普涨待验", "急涨后还没有经历足够的收盘检验。"
    elif surge and retained is not None and retained < 50 and price < base["ma5"]:
        stage, reason = "冲高回落", "普涨的涨幅已回吐过半，收盘仍在五日线下。"
    elif near and rebound:
        stage, reason = "再度扩散", "连续多数上涨，权重之外同步走强，成分股换手配合新高。"
    elif near and (congested or pressure and not spread):
        stage, reason = "高位分歧", "高换手未推动新高或近期出现高换手普跌，需防卖压。"
    elif near and no_progress and price >= base["ma10"] and turnover and turnover < .85:
        stage, reason = "缩量整理", "换手下降且十日线未破，仍要等多数成分股重新走强。"
    elif near and (no_progress or surge):
        stage, reason = "高位观察", "处于近期高位，持续性尚待验证。"
    elif f["swing"]["supported"] and spread:
        stage, reason = "趋势延续", "多日支撑仍在，前五大以外也有多数股票上涨。"
    elif price >= base["ma5"] and price < base["ma10"]:
        stage, reason = "试探修复", "已收回五日线，十日线仍有压力。"
    else:
        stage, reason = "震荡观察", "尚未形成持续扩散或连续撤退的证据。"
    intact = price >= base["ma10"]
    hypothesis, alternative = ("承接延续", "短期情绪") if intact else ("卖压延续", "短线回落")
    if stage in ("高位分歧", "退潮", "冲高回落"):
        hypothesis, alternative = "卖压延续", "换手后重新走强"
    # Only compare adjacent observations. ETF creations alone give no buyer identity.
    deltas = [rows.get(d, {}).get("units_change") for d in days[-3:]]
    capital = "份额样本不连续"
    unit_dates = [rows.get(d, {}).get("units_day") for d in days[-3:]]
    shrinking = False
    if unit_dates in (days[-3:], days[-4:-1]) and all(x is not None for x in deltas):
        shrinking = all(x < 0 for x in deltas)
        capital = ("近三次份额持续增加" if all(x > 0 for x in deltas) else
                   "近三次份额持续减少" if shrinking else "近三次份额变化不一致")
    if stage in ("高位分歧", "退潮", "冲高回落") and capital == "近三次份额持续增加" and price < closes[-4]:
        capital += "，与价格走弱背离"
    board = f.get("board") or {}
    seats = None
    if board.get("day") == days[-1]:
        # Count distinct names only, never sum overlapping one/three day net values.
        seats = dict(positive=len({r["code"] for r in board["rows"] if r["net_wan"] > 0}),
                     negative=len({r["code"] for r in board["rows"] if r["net_wan"] < 0}))
    # Resolve yesterday's discrete prediction using only today's independent observations.
    expectation = "守住十日线且多数上涨" if hypothesis == "承接延续" else "跌破十日线且多数下跌"
    verdict = "待验证"
    prev = next((p for p in f["previous"] if p["as_of"][:10] == days[-2]), {})
    prior_test = (prev.get("audit") or {}).get("expectation") or recent[-1].get("expectation")
    if prior_test in ("守住十日线且多数上涨", "跌破十日线且多数下跌") and wide is not None:
        positive = intact and wide > .5
        negative = not intact and current["down"] > current["covered"] / 2
        if positive or negative:
            verdict = "支持" if positive == (prior_test == "守住十日线且多数上涨") else "推翻"
    return dict(market=market, capital_note=capital, units_shrinking=shrinking, disclosed_names=seats,
                stage=stage, reason=reason, drawdown_pct=draws, surge=surge,
                retained_pct=retained, turnover_multiple=turnover, member_multiple=members,
                outside_up_pct=round(outside*100, 1) if outside is not None else None,
                pressure_days=pressure, spread=spread, hypothesis=hypothesis, alternative=alternative,
                expectation=expectation, previous_test=prior_test, verdict=verdict)


def entry_block(f, backed, relative):
    state = f["regime"]
    if state["stage"] in ("退潮", "普涨待验", "放量待验", "冲高回落", "高位观察", "高位分歧", "缩量整理"):
        return state["reason"]
    if state["market"]["stage"] == "退潮" and not (
            backed >= 2 and relative is not None and relative > 0 and state["spread"]):
        return "大盘多日转弱，板块尚未连续独立走强。"
    if (state["units_shrinking"] and not state["spread"]
            and state["turnover_multiple"] is not None and state["turnover_multiple"] >= 1.2):
        return "份额连续下降且高换手未带来板块扩散，暂缓新增仓位。"
    if state["market"]["stage"] == "样本不足" or state["turnover_multiple"] is None:
        return "大盘或近期换手样本不足，暂缓新增仓位。"
    if len(f["observations"]) < 3 or f["basket"].get("member_turnover_pct") is None:
        return "成分股换手覆盖不足，等待更多收盘证据。"
    return None
