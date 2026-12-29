"""Point-in-time calculations. Dates are mainland trading dates, never row arrival order."""

from __future__ import annotations

import math
import statistics as stats
from bisect import bisect_left, bisect_right
from datetime import datetime

from .config import BJ_TZ
from .feeds import percent

HORIZONS = {"short": 5, "medium": 20, "long": 120}
WINDOWS = (1, 3, 5, 10, 20, 60, 120)
MIN_SAMPLE = 10


def completed(bars, at):
    day = at.date().isoformat()
    return [b for b in bars if b.date < day or (b.date == day and at.hour >= 15)]


def mean(values):
    return round(stats.mean(values), 3) if values else None


def paired_returns(bars, bench):
    index = {b.date: b.close for b in bench}
    return [
        (percent(b.close, a.close), percent(index[b.date], index[a.date]))
        for a, b in zip(bars, bars[1:])
        if b.date in index and a.date in index
    ]


def strength(pairs, n):
    # Keep both upside and downside capture relative to the same benchmark days.
    rows = pairs[-n:]
    up = [x - y for x, y in rows if y > 0]
    down = [x - y for x, y in rows if y < 0]
    return dict(up_excess=mean(up), down_excess=mean(down), up_n=len(up), down_n=len(down))


def trends(bars, bench):
    if len(bars) < 2:
        return {}
    c = [b.close for b in bars]
    returns = {str(n): percent(c[-1], c[-1 - n]) for n in WINDOWS if len(c) > n}
    ma = {}
    for n in (5, 10, 20, 60, 120):
        if len(c) >= n + 5:
            avg = stats.mean(c[-n:])
            ma[str(n)] = dict(
                value=round(avg, 5), slope_5d=percent(avg, stats.mean(c[-n - 5 : -5])), gap=percent(c[-1], avg)
            )
    pairs = paired_returns(bars, bench)
    recent = list(zip(bars[:-1], bars[1:]))[-20:]
    gains = [percent(b.close, a.close) for a, b in recent]
    above = [b.volume for a, b in recent if b.close > a.close]
    below = [b.volume for a, b in recent if b.close < a.close]
    uvol, dvol = mean(above), mean(below)
    days = 0
    for a, b in reversed(recent):
        if (b.close - a.close) * gains[-1] <= 0:
            break
        days += 1
    high = max(b.high for b in bars[-20:])
    direction = "震荡"
    if "20" in ma and "5" in ma:
        if c[-1] > ma["5"]["value"] > ma["20"]["value"] and ma["20"]["slope_5d"] > 0:
            direction = "持续上行"
        elif c[-1] < ma["5"]["value"] < ma["20"]["value"] and ma["20"]["slope_5d"] < 0:
            direction = "持续下行"
        elif ma["20"]["slope_5d"] < 0 and returns["5"] > 0:
            direction = "下跌后反弹"
        elif ma["20"]["slope_5d"] > 0 and returns["5"] < 0:
            direction = "上涨后回调"
    else:
        direction = "历史不足"
    return dict(
        as_of=bars[-1].date,
        count=len(c),
        phase=direction,
        returns=returns,
        ma=ma,
        streak=days if gains[-1] > 0 else -days,
        volatility=round(stats.pstdev(gains), 3),
        drawdown=percent(c[-1], high),
        up_down_vol=round(uvol / dvol, 2) if dvol and uvol else None,
        relative={str(n): strength(pairs, n) for n in (5, 20, 60)},
        before20=strength(pairs[:-20], 20),
    )


def long_trend(t):
    """The legacy phase incorporates MA5. Recompute the context for longer horizons."""
    if not t:
        return {}
    ma = {k: v for k, v in t.get("ma", {}).items() if k in ("20", "60", "120")}
    m = ma.get("20")
    phase = "历史不足"
    if m:
        phase = "震荡"
        if m["gap"] < 0 and m["slope_5d"] < 0:
            phase = "持续下行"
        elif m["gap"] > 0 and m["slope_5d"] > 0:
            phase = "持续上行"
    return dict(t, ma=ma, phase=phase)


def history_path(bars, bench, n=90):
    idx = {b.date: b.close for b in bench}
    rows = []
    for a, b in list(zip(bars, bars[1:]))[-n:]:
        rows.append(
            [
                b.date,
                percent(b.close, a.close),
                percent(b.close, b.open),
                round(b.volume / a.volume, 2) if a.volume else None,
                percent(idx[b.date], idx[a.date]) if a.date in idx and b.date in idx else None,
                b.close,
                percent(b.high, a.close),
                percent(b.low, a.close),
            ]
        )
    return rows


def intraday_path(points):
    moves = {}
    for n in (15, 30, 60):
        if len(points) > n:
            moves[str(n)] = percent(points[-1]["price"], points[-n - 1]["price"])
    if not points:
        return {}
    prices = [p["price"] for p in points]
    turns = [a - b for a, b in zip(prices[1:], prices) if a != b]
    flips = sum(a * b < 0 for a, b in zip(turns, turns[1:]))
    return dict(
        returns=moves,
        from_low=percent(prices[-1], min(prices)),
        from_high=percent(prices[-1], max(prices)),
        reversal_fraction=round(flips / (len(turns) - 1), 2) if len(turns) > 15 else None,
        latest=points[-1]["time"],
    )


def style(t, check, basket, unit_change):
    result = []
    if check:
        path = check.get("path") or {}
        if (path.get("reversal_fraction") or 0) > 0.65:
            result.append("日内反复频繁")
        if check.get("volume_basis") == "同期" and (check.get("vol_ratio") or 0) >= 1.15:
            result.append("放量走弱" if check["vwap_diff_pct"] < -0.08 else "放量守住均价")
        elif (
            check.get("volume_basis") == "同期"
            and check.get("vol_ratio") is not None
            and check["vol_ratio"] < 0.8
        ):
            result.append("成交低于同期")
    v = t.get("up_down_vol")
    if v and v > 1.25:
        result.append("近20日上涨日成交更活跃")
    elif v and v < 0.8:
        result.append("近20日下跌日成交更活跃")
    if basket and basket.get("up") is not None:
        fraction = basket["up"] / basket["covered"]
        if fraction >= 0.7:
            result.append("成分股普涨")
        elif fraction < 0.4 and basket["basket_pct"] > 0:
            result.append("少数成分股拉动")
        elif basket["down"] / basket["covered"] >= 0.7:
            result.append("成分股普跌")
    if unit_change is not None and abs(unit_change) >= 0.5:
        result.append("份额增加" if unit_change > 0 else "份额减少")
    # Compare both legs to the prior window. Count only observed moves.
    for side, tag in (("down", "抗跌性"), ("up", "上涨跟随能力")):
        cur = t.get("relative", {}).get("20", {})
        prev = t.get("before20", {})
        if min(cur.get(side + "_n", 0), prev.get(side + "_n", 0)) >= 5:
            delta = cur[side + "_excess"] - prev[side + "_excess"]
            if abs(delta) >= 0.2:
                result.append(tag + ("增强" if delta > 0 else "减弱"))
    return result or ["未见明确量价特征"]


def known_at(event):
    # An undated official release is never considered known before first observation.
    raw = str(event.get("published_at") or "").strip()
    observed = event.get("fetched_at") or event.get("created_at")
    try:
        published = datetime.fromisoformat(raw)
        if not published.tzinfo:
            published = published.replace(tzinfo=BJ_TZ)
        if len(raw) == 10 and not observed:
            published = published.replace(hour=23, minute=59, second=59)
        return datetime.fromtimestamp(max(published.timestamp(), observed or 0), BJ_TZ)
    except (TypeError, ValueError, OverflowError):
        return datetime.fromtimestamp(observed, BJ_TZ) if observed else None


def related(events, code, at, age):
    ranked = []
    seen = set()
    for e in events:
        dt = known_at(e)
        if (
            not dt
            or dt > at
            or (e.get("created_at") or 0) > at.timestamp()
            or (at - dt).total_seconds() > age * 3600
        ):
            continue
        match = next(
            (x for x in e.get("etf_impacts_json") or [] if isinstance(x, dict) and str(x.get("code")) == code),
            None,
        )
        if not match or e.get("severity") not in ("中", "高"):
            continue
        if (
            e.get("matched_etfs")
            and code not in e["matched_etfs"]
            and match.get("direction") not in ("偏多", "偏空")
        ):
            continue
        name = e.get("news_title", "")[:80]
        if name in seen:
            continue
        seen.add(name)
        hours = (at - dt).total_seconds() / 3600
        weight = (2 if e["severity"] == "高" else 1) * 2 ** (-hours / 36)
        ranked.append(
            dict(
                known=dt.isoformat(timespec="seconds"),
                title=name,
                direction=match.get("direction"),
                logic=str(match.get("logic", ""))[:110],
                stage=e.get("event_stage"),
                category=e.get("category"),
                source=e.get("source"),
                severity=e["severity"],
                reliability=e.get("authenticity_level"),
                invalidation=str(e.get("invalidation_rule", ""))[:100],
                weight=round(weight, 5),
            )
        )
    return sorted(ranked, key=lambda e: e["weight"], reverse=True)


def first_open(dates, stamp):
    day = stamp.date().isoformat()
    return (bisect_left if stamp.strftime("%H:%M") < "09:30" else bisect_right)(dates, day)


def outcomes(bars, stamp, base=None, windows=WINDOWS):
    # Use the first full trading session whose open follows the as-of timestamp.
    dates = [b.date for b in bars]
    i = first_open(dates, stamp)
    if i < 1 or i >= len(dates):
        return {}
    start = base or bars[i - 1].close
    if start <= 0:
        return {}
    out = dict(first=dates[i], gap=percent(bars[i].open, start), from_open=percent(bars[i].close, bars[i].open))
    for n in windows:
        if i + n <= len(dates):
            out[str(n)] = percent(bars[i + n - 1].close, start)
    span = bars[i : i + max(windows)]
    out.update(
        worst=percent(min(b.low for b in span), start),
        best=percent(max(b.high for b in span), start),
        through=span[-1].date,
    )
    return out


def reaction_profile(events, bars, bench):
    sessions = {}
    index = {b.date: b.close for b in bench}
    dates = [b.date for b in bars]
    for e in events:
        stamp = datetime.fromisoformat(e["known"])
        hit = outcomes(bars, stamp, windows=(1, 3, 5, 10))
        if not hit or e["direction"] not in ("偏多", "偏空"):
            continue
        # Different headlines can share a single market reaction.
        first = hit["first"]
        if first in sessions:
            case = sessions[first]
            if case["direction"] not in ("混合", e["direction"]):
                case["direction"] = "混合"
                case["title"] += " / " + e["title"]
            continue
        i = dates.index(hit["first"])
        if i >= 6:
            hit["pre5"] = percent(bars[i - 1].close, bars[i - 6].close)
        if dates[i - 1] in index and dates[i] in index:
            hit["excess"] = round(hit["1"] - percent(index[dates[i]], index[dates[i - 1]]), 2)
        sessions[first] = dict(direction=e["direction"], title=e["title"], known=e["known"], **hit)
    cases = sorted(sessions.values(), key=lambda x: x["first"], reverse=True)
    summary = {}
    for bias in ("偏多", "偏空", "混合"):
        rows = [c for c in cases if c["direction"] == bias]
        good = [c for c in rows if c["1"] > 0]
        rel = [c["excess"] for c in rows if "excess" in c]
        summary[bias] = dict(
            n=len(rows),
            avg=mean([c["1"] for c in rows]),
            excess=mean(rel),
            up_pct=round(len(good) * 100 / len(rows), 1) if len(rows) >= MIN_SAMPLE else None,
            fading=sum(c["gap"] > 0 and c["from_open"] < 0 for c in rows),
            resilient=sum(x > 0 for x in rel),
            relative_n=len(rel),
        )
    return dict(summary=summary, cases=cases[:6])


def analogs(bars, bench):
    """Past windows only. Require non-overlap of measured 5-session outcomes."""
    if len(bars) < 65:
        return {}
    index = {b.date: b.close for b in bench}

    def vector(i):
        c = bars[i].close
        prev = bars[i - 20 : i]
        vol = mean([b.volume for b in prev])
        r5 = percent(c, bars[i - 5].close)
        key = [
            r5 / 4,
            percent(c, bars[i - 20].close) / 8,
            percent(c, max(b.high for b in bars[i - 19 : i + 1])) / 6,
            (bars[i].volume / vol if vol else 1) - 1,
        ]
        if bars[i].date in index and bars[i - 5].date in index:
            key.append(percent(index[bars[i].date], index[bars[i - 5].date]) / 3)
        return key

    target = vector(len(bars) - 1)
    candidates = []
    for i in range(20, len(bars) - 6):
        v = vector(i)
        if len(v) == len(target):
            candidates.append((math.dist(v, target), i))
    hits = []
    for distance, i in sorted(candidates):
        if distance > 1.4 or len(hits) >= 20:
            break
        if any(abs(i - j) < 5 for j in hits):
            continue
        hits.append(i)
    returns = [percent(bars[i + 5].close, bars[i].close) for i in hits]
    return dict(
        n=len(hits),
        median_5d=round(stats.median(returns), 2) if returns else None,
        positive_pct=round(100 * sum(x > 0 for x in returns) / len(hits), 1)
        if len(hits) >= MIN_SAMPLE
        else None,
        examples=[dict(date=bars[i].date, after5=r) for i, r in list(zip(hits, returns))[:4]],
    )
