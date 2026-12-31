"""Closing observations only. Share changes are estimates of ETF creations, not holder trades."""
from __future__ import annotations

import json
from datetime import date
from math import isfinite, prod
from statistics import median

from .config import ROOT_DIR

# Strict subsets. The broader theme can contain funds following different indices.
PEERS = {"588170": ("588170", "588710", "589020"),
         "159050": ("159050", "159530", "159272", "159278", "159559", "159039"),
         "159507": ("159507",)}


def universe():
    groups = json.loads((ROOT_DIR / "config/sectors.json").read_text(encoding="utf-8"))
    seen = set()
    for name, (kind, codes) in groups.items():
        codes = codes.split()
        if not codes or any(len(c) != 6 or not c.isdigit() for c in codes) or len(set(codes)-seen) != len(codes):
            raise ValueError(f"方向或代码重复 {name}")
        seen.update(codes)
        groups[name] = (kind, codes)
    return groups


def positive(v):
    return type(v) in (float, int) and isfinite(v) and v > 0


def append_close(history, frame):
    """Materialize only today's quotes and the preceding session's disclosure."""
    day = date.fromisoformat(frame["day"]).isoformat()
    prev = history[-1] if history else None
    if not positive(frame["benchmark"]) or (prev and day <= prev["day"]):
        raise ValueError("交易日顺序或基准异常")
    if frame.get("through") != (prev["day"] if prev else None):
        raise ValueError("披露日应为上一交易日")
    if prev:
        for code, item in (frame.get("prior") or {}).items():
            row = prev["funds"].get(code)
            if row:
                row.update({k: item[k] for k in ("units", "nav", "financing") if positive(item.get(k))})
    if prev:
        prev["released"] = frame.get("released") or {}
    clean = {}
    for code, bar in frame["funds"].items():
        if not all(positive(bar.get(k)) for k in ("close", "open", "low", "high", "volume")):
            continue
        if not bar["low"] <= min(bar["close"], bar["open"]) <= max(bar["close"], bar["open"]) <= bar["high"]:
            continue
        row = clean[code] = {k: bar[k] for k in ("open", "close", "low", "high", "volume", "amount") if k in bar}
        basket = bar.get("basket") or {}
        if basket.get("as_of") == basket.get("quote_day") == day:
            row["basket"] = basket
        if not prev:
            continue
        last = prev["funds"].get(code, {})
        if not last:
            continue
        change = row["close"]/last["close"]
        # The register and NAV may switch to new units one close BEFORE the ex-date.
        # Require all three series to agree. Unknown jumps invalidate the window.
        if len(history) >= 2:
            old = history[-2]["funds"].get(code, {})
            if all(x.get("units") and x.get("nav") for x in (old, last)):
                ratio = old["nav"]/last["nav"] * last["close"]/old["close"] * last.get("split_ratio", 1)
                if abs(ratio-1) > .28:
                    split = round(ratio * 2)/2
                    if (split > 0 and abs(ratio/split-1) < .035 and .72 < change*split < 1.28
                            and .65 < last["units"]/old["units"]/split < 1.35):
                        last["unit_factor"] = split
                        row.update(split_ratio=split, split_units_day=prev["day"])
                        change *= split
                    else:
                        last["invalid"] = True
        if .72 < change < 1.28:
            row["return"] = change-1
        else:
            row["invalid"] = True
    history.append(dict(day=day, benchmark=frame["benchmark"], funds=clean, close_stats=frame.get("close_stats") or {}))


def flow(history, codes):
    """A fixed panel over 20 changes, never sum units of different products."""
    detail = dict(total=len(codes), covered=0, through=history[-2]["day"], valid=False)
    daily = [0.] * 20
    assets = {n: 0. for n in (1, 3, 5, 10, 20)}
    by_code = {}
    for c in codes:
        rows = [day["funds"].get(c, {}) for day in history[-22:-1]]
        if len(rows) < 21 or any(not r.get("nav") or not r.get("units") or r.get("invalid") for r in rows):
            continue
        deltas = [(b["units"]-a["units"]*b.get("unit_factor", 1))*b["nav"] for a, b in zip(rows, rows[1:])]
        for n in assets:
            base = rows[-1-n]
            assets[n] += base["nav"] * base["units"]
        daily = [a+b for a,b in zip(daily, deltas)]
        by_code[c] = sum(deltas[-5:])
    count = len(by_code)
    detail.update(covered=count, members=list(by_code))
    if count < .7 * len(codes) or not count:
        return detail
    peak = running = 0
    for x in daily:
        running += x
        peak = max(peak, running)
    streak = 0
    for x in reversed(daily):
        if x * daily[-1] <= 0:
            break
        streak += 1 if x > 0 else -1
    amounts = {str(k): round(sum(daily[-k:])) for k in assets}
    return dict(detail, valid=True, net=amounts, assets=round(assets[20]),
                pct={k: round(v*100/assets[int(k)], 3) for k, v in amounts.items()},
                positive=sum(v > 0 for v in by_code.values()), streak=streak,
                inflow_days=sum(x > 0 for x in daily[-5:]), peak=round(peak),
                giveback=round(100*(peak-running)/peak, 1) if peak > 0 else None,
                last5=[round(x) for x in daily[-5:]])


def analyze(history, codes, category):
    data = flow(history, codes)
    result = dict(category=category, flow=data, stage="数据不足", discovery=None)
    changes, activity = [], []
    for c in data["members"]:
        bars = [x["funds"].get(c, {}) for x in history[-21:]]
        if all("return" in b and not b.get("invalid") for b in bars):
            changes.append([b["return"] for b in bars])
            volumes = [b.get("amount") for b in bars]
            if all(positive(v) for v in volumes):
                activity.append(median(volumes[-3:])/median(volumes[:-3]))
    if not data["valid"] or len(changes) < .7*len(codes):
        return result
    # Median daily fund return avoids counting every wrapper as a constituent.
    path = [1.]
    for x in list(zip(*changes))[1:]:
        path.append(path[-1]*(1+median(x)))
    ret = {str(k): round(100*(path[-1]/path[-1-k]-1), 3) for k in (1,3,5,10,20)}
    relative = {str(k): round(ret[str(k)] - 100*(history[-1]["benchmark"]/history[-1-k]["benchmark"]-1), 3)
                for k in (1,3,5,10,20)}
    position = (path[-1]-min(path))/(max(path)-min(path)) if max(path) > min(path) else .5
    down_net = sum(x for x, i in zip(data["last5"], range(-6,-1)) if path[i] < path[i-1])
    up_net = sum(x for x, i in zip(data["last5"], range(-6,-1)) if path[i] > path[i-1])
    breadth = sum(prod(1+r for r in a[-3:]) > 1 for a in changes)/len(changes)
    result.update(returns=ret, relative=relative, location=round(position, 3),
                  drawdown=round(100*(path[-1]/max(path)-1), 2), up_net=up_net, down_net=down_net,
                  activity=round(median(activity), 2) if activity else None, fund_breadth=round(breadth, 2))
    net = data["net"]
    shared = data["positive"]*2 >= data["covered"]
    steady = net["5"] > 0 and net["3"] > 0 and data["inflow_days"] >= 3 and shared
    exit_flow = net["5"] < 0 and net["3"] < 0 and data["inflow_days"] <= 2 and not shared
    rising = ret["3"] > 0 and relative["3"] > 0 and breadth >= .5
    hot = ret["10"] >= 6 and relative["10"] >= 3 and position >= .78
    if exit_flow:
        stage = "高位流出" if position >= .65 else "持续赎回"
    elif hot:
        stage = "高位活跃"
    elif steady and rising:
        stage = "回流确认" if position < .75 else "扩散走强"
    elif steady and position <= .45 and down_net > 0:
        stage = "低位有申购"
    elif steady:
        stage = "持续申购"
    elif net["10"] < 0 and net["3"] >= 0:
        stage = "赎回缓和"
    elif (not shared and net["5"] > 0) or (shared and net["5"] < 0):
        stage = "产品分化"
    else:
        stage = "等待验证"
    result.update(stage=stage, hot=hot, persistent=steady, withdrawal=exit_flow)
    if category != "宽基" and not exit_flow and not hot and position < .75:
        if steady and rising:
            result["discovery"] = "回流确认"
        elif steady and down_net > 0 and relative["3"] >= 0 and ret["3"] > -2:
            result["discovery"] = "提前观察"
    return result


def scan(history, groups, previous):
    """All group results for one close. No future returns are stored in a signal."""
    if len(history) < 22:
        raise ValueError("需要至少22个收盘")
    items = {name: analyze(history, codes, kind) for name, (kind, codes) in groups.items()}
    prior = previous[-1]["items"] if previous and previous[-1]["day"] == history[-2]["day"] else {}
    fading, watch = [], []
    for name, v in items.items():
        if "returns" not in v:
            continue
        was_hot = any(day["items"].get(name, {}).get("hot") for day in previous[-5:])
        if (v["category"] != "宽基" and was_hot and v["drawdown"] <= -3 and v["relative"]["3"] < 0
                and (v["flow"]["net"]["3"] < 0 or v["activity"] and v["activity"] < 1)):
            fading.append(name)
            v["discovery"] = None
        elif v["discovery"]:
            watch.append(name)
        old = prior.get(name, {}).get("stage")
        v["transition"] = f"{old} → {v['stage']}" if old and old != v["stage"] else v["stage"]
    broad = [v for v in items.values() if v["category"] == "宽基" and "returns" in v]
    market = ("样本不足" if len(broad) < 3 else
              "宽基普跌" if sum(v["returns"]["3"] < 0 for v in broad) >= .75*len(broad) else
              "宽基普涨" if sum(v["returns"]["3"] > 0 for v in broad) >= .75*len(broad) else "宽基分化")
    if market == "宽基普跌":
        for name in watch:
            items[name]["discovery"] = "提前观察"
    watch.sort(key=lambda k: (items[k]["discovery"] != "回流确认", -items[k]["relative"]["3"]))
    return dict(day=history[-1]["day"], through=history[-2]["day"], items=items, market=market,
                fading=fading, watch=watch, benchmark=history[-1]["benchmark"])


def followups(reports):
    """Only completed, non-overlapping 5-session windows after a newly fading theme."""
    samples, used = {}, {}
    for i in range(1, len(reports)-5):
        r, later = reports[i], reports[i+5]
        for name in set(r["fading"])-set(reports[i-1]["fading"]):
            if i < used.get(name, -5)+5:
                continue
            used[name] = i
            for dest in r["watch"]:
                if dest == name:
                    continue
                ret = later["items"].get(dest, {}).get("relative", {}).get("5")
                if ret is not None:
                    samples.setdefault((name, dest), []).append(ret)
    return [dict(source=a, target=b, n=len(v), wins=sum(x>0 for x in v),
                 median_excess=round(median(v), 2), sparse=len(v)<10) for (a,b), v in sorted(samples.items())]
