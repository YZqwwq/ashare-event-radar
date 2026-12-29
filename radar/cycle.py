"""Single-ETF closing evidence. Reconstruct the current episode from dated observations."""
from __future__ import annotations

from datetime import datetime
from math import isfinite
from statistics import median

from .config import BJ_TZ
from .feeds import percent
from .research import first_open


def positive(x):
    return type(x) in (float, int) and isfinite(x) and x > 0


def breakdown(rows):
    """Keep the original violated support until two closes recover it."""
    broken = None
    for i in range(8, len(rows)):
        close = rows[i][5]
        if broken:
            if min(close, rows[i-1][5]) >= broken[1]:
                broken = None
            continue
        floor = min(row[5] for row in rows[i-8:i])
        if close < floor and rows[i][1] <= -3:
            broken = (i, floor)
    return broken


def funding_days(rows):
    # Only these dated endpoints are needed, even when a large history is available.
    days = {rows[-2][0], rows[-3][0], rows[-7][0]}
    hit = breakdown(rows)
    if hit and hit[0] < len(rows)-1:
        days.add(rows[hit[0]-1][0])
    return sorted(days)


def _funding(s, rows, anchor):
    last, previous = rows[-2][0], rows[-3][0]
    requested = funding_days(rows)
    data = {x["day"]: x for x in s.get("cycle_funds") or []
            if x.get("code") == s["code"] and x.get("day") in requested}
    result = dict(start=anchor, through=last)
    labels = []
    for key, title in (("units", "份额"), ("financing", "融资余额")):
        end = data.get(last, {}).get(key)
        for field, day in ((key, anchor), (key+"_day", previous)):
            start = data.get(day, {}).get(key)
            valid = positive(start) and positive(end)
            if valid and key == "units" and not .5 < end/start < 2:
                valid = False  # Possible split or bad unit scale.
            result[field] = percent(end, start) if valid else None
        v = result[key]
        labels.append(f"{title}{v:+.1f}%" if v is not None else title+"缺数据")
    result["text"] = f"{anchor[5:]} 至 {last[5:]}，" + "，".join(labels)
    return result


def _reaction(events, rows, at):
    # Use the first full session. Mixed directions on one day have no single sign.
    sessions = {}
    dates = [row[0] for row in rows]
    for event in events:
        direction = event.get("direction")
        try:
            stamp = datetime.fromisoformat(event["known"])
        except (KeyError, TypeError, ValueError):
            continue
        if (not stamp.tzinfo or stamp > at or direction not in ("偏多", "偏空")
                or stamp.astimezone(BJ_TZ).date().isoformat() < rows[0][0]):
            continue
        i = first_open(dates, stamp.astimezone(BJ_TZ))
        if i < len(rows):
            sessions.setdefault(i, set()).add(direction)
    samples = []
    for i in sorted(sessions):
        row = rows[i]
        excess = round(row[1]-row[4], 2) if row[4] is not None else None
        follow = rows[i+1][1] if i+1 < len(rows) else None
        # Compare the next close with the pre-event close, not the intraday peak.
        cumulative = ((1+row[1]/100)*(1+follow/100)-1) if follow is not None else None
        if len(sessions[i]) > 1:
            label = "消息方向分歧"
        elif "偏多" in sessions[i]:
            if cumulative is not None and cumulative <= 0 and row[6] > 0:
                label = "利好次日已回吐"
            elif row[6] >= 2 and row[1] <= row[6]/2:
                label = "利好冲高回吐"
            elif row[1] <= 0 or (excess is not None and excess < 0):
                label = "利好反应偏弱"
            else:
                label = "利好后上涨"
        elif row[1] < 0 and follow is not None and follow < 0:
            label = "利空后连续下跌"
        else:
            label = "利空后下跌" if row[1] < 0 else "利空后未跌"
        samples.append(dict(day=row[0], label=label, change=row[1], excess=excess, next_day=follow))
    text = "近月缺少可核对的完整交易日样本"
    if samples:
        last = samples[-1]
        text = f"{last['day'][5:]} {last['label']}，当日{last['change']:+.2f}%"
        if last["next_day"] is not None:
            text += f"，次日{last['next_day']:+.2f}%"
    return dict(text=text, count=len(samples), samples=samples[-4:])


def _rallies(rows, volumes):
    failures = []
    for i in range(5, len(rows)):
        day, change, _, _, _, close, peak, _ = rows[i]
        if peak < 2 or change > peak/2:
            continue
        # Only count attempts to retest the upper area, not bounces off a new low.
        recent = max(r[5] for r in rows[max(0, i-8):i])
        if rows[i-1][5]*(1+peak/100) < .98*recent:
            continue
        base = [volumes.get(r[0]) for r in rows[i-5:i]]
        multiple = (round(volumes[day]/median(base), 2)
                    if positive(volumes.get(day)) and all(map(positive, base)) else None)
        failures.append(dict(day=day, peak=peak, close=close, change=change, volume=multiple,
                             heavy=peak >= 5 and change <= peak/3 and (multiple or 0) >= 1.5))
    return failures


def _pressure(rows, failures, funds, breadth, previous_candidate):
    """Separate a retained breakout from a failed retest while funding increased."""
    # Match the funding dates exactly. Both endpoints predate the decision by design.
    start, last, today = rows[-7], rows[-2], rows[-1]
    old_top = max(r[5] for r in rows[-14:-6])
    ceiling = max(r[5] for r in rows[-9:-1])
    price = today[5]
    growth = (funds["units"] or 0) > 0 and (funds["financing"] or 0) > 0
    retained = min(last[5], price) > old_top
    stalled = growth and not retained and price < ceiling
    # A new closing high consumes earlier failed attempts. It can itself be a new rejection.
    reset = max((i for i in range(len(rows)-8, len(rows))
                 if rows[i][5] > max(r[5] for r in rows[i-8:i])), default=len(rows)-8)
    active = [f for f in failures if f["day"] >= rows[reset][0]]
    latest = active[-1] if active else None
    weak = bool(breadth and breadth["down"] >= .6*breadth["covered"])
    fresh = bool(latest and (latest["day"] == today[0] or
                             (latest["day"] == last[0] and not previous_candidate)))
    failed = False
    if fresh:
        # Even a large upper wick can leave real gains. Confirm only after those gains are lost.
        before = last if latest["day"] == today[0] else rows[-3]
        failed = today[1] < 0 and price <= min(latest["close"], before[5])
    immediate = fresh and latest["heavy"]
    repeat = stalled and len(active) >= 2
    # A close back above a rejected price followed by a fresh loss of that level
    # is new information even when the original wick is older than one session.
    lost_rebound = bool(repeat and latest["day"] < last[0]
                        and last[5] > latest["close"] > price
                        and today[4] is not None and today[1] < today[4])
    confirmed = weak and (lost_rebound or (failed and (immediate or repeat)))
    response = dict(price_change=percent(last[5], start[5]), reference=old_top,
                    retained=retained, divergence=stalled, ceiling=ceiling,
                    unresolved=len(active), fresh=fresh, lost_rebound=lost_rebound, confirmed=confirmed)
    return response, active


def _set(p, action, reason, trigger, candidate=False):
    p.update(action=action, reason=reason, trigger=trigger, allowed=list(dict.fromkeys([action, "继续观察"])))
    if candidate:
        p["allowed"].append("考虑卖出")


def _after_break(p, rows, hit, evidence, breadth, volumes):
    i, floor = hit
    funds = evidence["funds"]
    price = rows[-1][5]
    # Compare actual intraday lows reconstructed from the unadjusted session path.
    lows = [rows[k-1][5]*(1+rows[k][7]/100) for k in range(i, len(rows))]
    higher = len(lows) >= 3 and min(lows[-2:]) > min(lows[:-2]) * 1.0001
    flows = [funds[k] for k in ("units_day", "financing_day")]
    known = all(x is not None for x in flows)
    easing = known and min(flows) >= 0
    broad = p["spread"] and p["continued"]
    base, now = volumes.get(rows[i][0]), volumes.get(rows[-1][0])
    cooler = positive(base) and positive(now) and now < base
    recovered = higher and broad and easing and (cooler or price >= floor)
    state = "破位当日" if len(lows) == 1 else "仍在下探"
    if recovered:
        state = "抛压缓和"
    elif len(lows) > 1 and rows[-1][1] > 0:
        state = "反弹待确认"
    elif len(lows) > 1 and higher:
        state = "止跌待确认"
    flow = "资金数据不足"
    if known:
        flow = ("份额和融资仍在下降" if max(flows) < 0 else
                "份额和融资暂时止降" if easing else "份额与融资变化不一致")
    if len(lows) == 1:
        flow = "尚无破位后的份额与融资披露"
    note = f"{state}，{flow}，无法判断主力剩余仓位"
    evidence.update(state=state, breakdown=rows[i][0], floor=floor, clearance=note,
                    higher_lows=higher, broad_recovery=bool(broad), volume_eased=cooler)
    trigger = f"看能否连续两天收复 {floor:.3f}，同时更多成分股回升。"
    p["buy"] = "等低点不再下移、上涨范围扩大，再看份额与融资是否止降。"
    p["sell"] = f"{rows[i][0][5:]} 跌破此前区间下沿 {floor:.3f}，尚未连续收复。"
    weak = breadth and breadth["down"] >= .6*breadth["covered"]
    if not recovered:
        reason = f"{state}，{flow}。尚未连续收复 {floor:.3f}。"
        falling = rows[-1][1] < 0 and price < floor
        _set(p, "警惕破位" if falling else "等待企稳", reason, trigger,
             falling and weak and p["active"])
    else:
        _set(p, "留意买点", f"{state}，尚需收复原区间。", trigger)


def apply(s, p, at, breadth):
    """Augment a validated close. No model call, network access or path outside the window."""
    if not p.get("closed"):
        return
    rows = s["daily"][-20:]
    if not all(all(type(x) in (int, float) and isfinite(x) for x in (r[1], r[6], r[7])) for r in rows):
        return
    volumes = s.get("cycle_volumes") or {}
    hit = breakdown(rows)
    # On the first break all published funding observations still precede the selloff.
    after = hit and hit[0] < len(rows)-1
    funds = _funding(s, rows, rows[hit[0]-1 if after else -7][0])
    reaction = _reaction(s.get("cycle_events") or [], rows, at)
    failures = _rallies(rows, volumes)
    recent = [f for f in failures if f["day"] >= rows[-8][0]]
    evidence = p["cycle"] = dict(start=rows[0][0], as_of=rows[-1][0], funds=funds,
                                 reaction=reaction, failures=recent, state="观察中",
                                 clearance="", signal="none")
    if hit:
        _after_break(p, rows, hit, evidence, breadth, volumes)
        evidence["signal"] = "candidate" if "考虑卖出" in p["allowed"] else "broken"
        return
    if p["action"] == "警惕破位":
        evidence.update(state="跌破近月低点", signal="candidate" if "考虑卖出" in p["allowed"] else "broken")
        return
    previous_candidate = any(o.get("day") == rows[-2][0] and o.get("cycle_code") == s["code"]
                             and o.get("cycle_state") == "卖点候选" for o in s.get("observations", []))
    response, active = _pressure(rows, recent, funds, breadth, previous_candidate)
    pressure, ceiling = response["divergence"], response["ceiling"]
    evidence.update(divergence=pressure, ceiling=ceiling, price_response=response)
    funds["text"] += f"，同期价格{response['price_change']:+.1f}%"
    independent = "考虑卖出" in p["allowed"]
    if p["action"] == "留意卖点":
        evidence.update(state="卖点候选" if independent else "高位回落",
                        signal="candidate" if independent else "watch")
    heavy = any(f["heavy"] for f in active)
    today = bool(active and active[-1]["day"] == rows[-1][0])
    bad_response = any(x["day"] >= rows[-3][0] and x["label"] in
                       ("利好次日已回吐", "利好冲高回吐", "利空后连续下跌")
                       for x in reaction["samples"])
    confirmed = response["confirmed"]
    # Holding an earlier breakout rules out one sell thesis, not today's warning.
    # Keep high-price pullbacks and repeated rejection alerts visible.
    growth = (funds["units"] or 0) > 0 and (funds["financing"] or 0) > 0
    warn = p["action"] == "留意卖点" or (len(active) >= 2 and (growth or bad_response))
    if (response["retained"] and not independent and not confirmed and not heavy
            and active and rows[-1][5] < ceiling and (rows[-1][1] < 0 or warn)):
        level = response["reference"]
        loss = (f"{breadth['down']}/{breadth['covered']} 只成分股下跌" if breadth
                else "缺少成分股数据")
        reason = f"冲高回落，{loss}。收盘仍在此前高点 {level:.3f} 上方。"
        evidence.update(state="突破后换手观察", signal="watch")
        p["sell"] = f"仍可能是突破后的换手，留意 {level:.3f} 能否守住。"
        p["buy"] = "等回落结束、更多成分股重新上涨。"
        _set(p, "留意卖点" if warn else "继续观察", reason,
             f"若收盘跌回 {level:.3f} 下方并且板块普跌，再评估卖压。")
        return
    elevated = rows[-1][5] < ceiling and (heavy or len(active) >= 2) and (pressure or bad_response)
    if not (confirmed or (heavy and today) or elevated):
        return
    candidate = confirmed or independent
    label = "卖点候选" if candidate else "冲高回落预警" if today else "高位承压"
    evidence.update(state=label, signal="candidate" if candidate else "watch")
    notes = []
    if len(active) >= 2:
        notes.append(f"近八日有{len(active)}次冲高回落")
    if pressure:
        notes.append("份额和融资增加，价格未能守住突破" if rows[-2][5] > response["reference"]
                     else "份额和融资增加，收盘仍受阻")
    if response["lost_rebound"]:
        notes.append(f"反弹后再度跌破 {active[-1]['close']:.3f}，弱于大盘")
    elif heavy:
        notes.append("放量冲高的涨幅已回吐" if confirmed and active[-1]["heavy"] else "曾放量冲高回落")
    if bad_response:
        notes.append("消息后走势偏弱")
    if confirmed:
        notes.append(f"今天{breadth['down']}只成分股下跌")
    elif not response["fresh"] and not response["lost_rebound"]:
        notes.append("尚未出现新的冲高失败")
    if independent and not confirmed:
        notes.append("当日成交放大且板块走弱")
    p["sell"] = "，".join(notes)+"。"
    target = max(rows[-1][5], ceiling)
    trigger = f"若收盘突破 {target:.3f} 且成分股普涨，重新评估卖压。"
    _set(p, "留意卖点", p["sell"], trigger, candidate)
    p["buy"] = "等冲高后的涨幅能保住，再看上涨能否扩散。"


def link_close(s, current):
    """Carry a single observed state, never recursively embed past predictions."""
    previous_day = s["daily"][-2][0]
    previous = next((o for o in s.get("observations", []) if o.get("day") == previous_day
                     and o.get("cycle_code") == s["code"] and o.get("cycle_state")), None)
    if previous:
        old = previous["cycle_state"]
        current["transition"] = ("维持"+old if old == current["state"]
                                 else old+" → "+current["state"])
    closing = s.get("closing")
    if closing and closing.get("day") == current["as_of"]:
        closing.update(cycle_state=current["state"], cycle_code=s["code"])
