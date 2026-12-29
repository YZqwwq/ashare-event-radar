"""Build bounded, isolated evidence packets for the existing radar."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from . import cycle, cycle_feeds, feeds, points, regime
from .research import (
    analogs,
    completed,
    history_path,
    known_at,
    long_trend,
    reaction_profile,
    related,
    style,
    trends,
)
from .strategy import signature
from .verifier import judge_intraday_signal

log = logging.getLogger("ashare_radar.pipeline")


def allowed_lag(at):
    hm = at.strftime("%H:%M")
    if "11:30" <= hm < "13:00":
        return "11:30"
    if hm >= "15:00":
        return "15:00"
    return hm


def check_now(market, cfg, quote, position, at, thresholds):
    day = at.date().isoformat()
    if at.weekday() >= 5 or at.strftime("%H:%M") < "09:30":
        return None, "盘前或休市，沿用最近收盘趋势"
    if not quote or position.get("price_day") != day or not position.get("quote_time"):
        return None, "尚无当日有效报价"
    minute = market.fetch_intraday_minutes(cfg["symbol"])
    points = feeds.finished_points(minute.get("points") or [], allowed_lag(at))
    if minute.get("trade_date") != day or not points:
        return None, "当日分时未就绪"
    end = datetime.fromisoformat(day + "T" + allowed_lag(at))
    price_time = datetime.strptime(quote.updated_at[:14], "%Y%m%d%H%M%S")
    last = datetime.strptime(day + points[-1]["time"], "%Y-%m-%d%H%M")
    if (
        (end - price_time).total_seconds() < -60
        or (end - last).total_seconds() < -60
        or max((end - x).total_seconds() for x in (last, price_time)) > 300
    ):
        return None, "报价或分时已过期"
    if not quote.open or not quote.prev_close or not points[-1].get("cum_vol") or not points[-1].get("vwap"):
        return None, "缺少有效开盘价、昨收或量价数据"
    expected, n = feeds.same_time(cfg["symbol"], day, points[-1]["time"])
    verdict = judge_intraday_signal(
        cfg,
        quote,
        dict(minute, points=points, same_time=expected, days=n),
        position["avg_vol_5d"],
        thresholds,
        last.strftime("%H:%M"),
    )
    verdict["open_price"] = quote.open
    verdict["price_1000"] = next((p.get("price") for p in points if p["time"] == "1000"), None)
    # Same 15-minute shape used in the historical replay. The quote volume is in lots.
    prev_vol = 0
    buckets = []
    scale = (quote.volume * 100 / points[-1]["cum_vol"]) if getattr(quote, "volume", 0) else 0
    for point in points:
        minute = point["time"]
        if minute in ("0930", "1300") or int(minute[2:]) % 15:
            continue
        volume = point.get("cum_vol")
        if volume is not None and scale and point.get("price"):
            buckets.append([minute, point["price"], round((volume - prev_vol) * scale / 10000)])
            prev_vol = volume
    if buckets:
        verdict["path"]["15min_close_vol_wan"] = buckets
    return verdict, "" if expected else "历史同刻样本不足，估算量比不用于确认买点"


def latest_events(db, now, hours=24):
    rows = db.recent_analyses(500)
    return [a for a in rows if (d := known_at(a)) and now - timedelta(hours=hours) <= d <= now]


def changes_since(recent, check, basket, trend, events):
    """Only report observed changes, not speculative causes of the model decision."""
    if not recent:
        return []
    old = recent[0]
    facts = old.get("facts") or {}
    changes = []
    if check and facts.get("vwap") is not None and old["as_of"][:10] == check["trade_date"]:
        if (facts["vwap"] >= 0) != (check["vwap_diff_pct"] >= 0):
            changes.append("重新站上分时均价" if check["vwap_diff_pct"] >= 0 else "跌回分时均价下方")
        if check["volume_basis"] == "同期" and facts.get("volume") is not None:
            if abs(facts["volume"] - check["vol_ratio"]) >= 0.15:
                changes.append(f"同期量比由 {facts['volume']}× 变为 {check['vol_ratio']}×")
    if facts.get("trend") and trend.get("phase") and facts["trend"] != trend["phase"]:
        changes.append(f"趋势由{facts['trend']}转为{trend['phase']}")
    if facts.get("period") and (basket.get("earnings") or {}).get("period", facts["period"]) > facts["period"]:
        changes.append("有新一期财报")
    new_count = sum(e["known"] > old["as_of"] for e in events)
    if new_count:
        changes.append(f"新增 {new_count} 条相关消息")
    return changes


def unchanged_horizons(last, trend, benchmark, basket, events):
    if not last or not trend or last.get("model") == "rule-fallback":
        return []
    old = last["research"]
    if old.get("trend") != trend:
        return []
    same = []
    prior = old.get("basket") or {}
    pe = prior.get("median_positive_pe")
    if (
        pe
        and basket.get("median_positive_pe")
        and abs(basket["median_positive_pe"] / pe - 1) < 0.05
        and basket.get("earnings")
        and basket["earnings"] == prior.get("earnings")
    ):
        same.append("long")
    if (
        benchmark.get("phase") == old.get("benchmark", {}).get("phase")
        and not any(e["severity"] == "高" and e["known"] > last["as_of"] for e in events)
        and basket.get("covered")
        and prior.get("covered")
        and basket.get("up") is not None
        and prior.get("up") is not None
        and abs(basket["up"] / basket["covered"] - prior["up"] / prior["covered"]) < 0.15
    ):
        same.append("medium")
    return same


def evidence(engine, mode, snap, at, checks, notes):
    db, market = engine.db, engine.market
    day = at.date().isoformat()
    deep = mode == "deep"
    events = latest_events(db, at, 90 * 24)
    if points.enabled(engine.watchlist):
        # Direction is available only after analysis, possibly much later than publication.
        events = [dict(e, fetched_at=max(e.get("fetched_at") or 0, e.get("created_at") or 0))
                  for e in events if (e.get("created_at") or 0) <= at.timestamp()]
    index = completed(feeds.optional(market.fetch_daily_bars, "sh000300") or [], at)
    bm = trends(index, [])
    if index and (at.date() - datetime.fromisoformat(index[-1].date).date()).days > 6:
        bm = {}
    single = points.enabled(engine.watchlist)
    if single:
        bm = long_trend(bm)
    codes = [p["code"] for p in snap["etf_positions"]]
    hist = (feeds.optional(engine.run_backtest, None, codes) or {}) if deep else {}
    rows = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        bundles = {}
        for p in snap["etf_positions"]:
            code = p["code"]
            bundle = completed(market.fetch_daily_bars(p["symbol"]), at)
            bundles[code] = (
                bundle,
                pool.submit(feeds.optional, feeds.breadth, market, code, day, p.get("price_day")),
                [
                    pool.submit(feeds.optional, feeds.transmission, symbol, bundle, day)
                    for symbol in p["overseas_refs"]
                ],
            )
        financials, members = {}, {}
        for code, (_, f, _) in bundles.items():
            b = f.result() or {}
            if b.get("leaders"):
                members[code] = tuple(b.pop("_codes"))
                financials[code] = pool.submit(feeds.optional, feeds.earnings, members[code], day)
        for p in snap["etf_positions"]:
            code = p["code"]
            bars, f, refs = bundles[code]
            b = f.result() or {}
            if code in financials:
                b["earnings"] = financials[code].result()
            overseas = []
            for sym, job in zip(p["overseas_refs"], refs):
                q = next((q for q in snap["overseas_quotes"] if q["symbol"] == sym), {})
                source_day = str(q.get("updated_at", ""))[:10]
                if source_day[:8].isdigit():
                    source_day = f"{source_day[:4]}-{source_day[4:6]}-{source_day[6:8]}"
                if not q.get("price") or not ((at - timedelta(days=5)).date().isoformat() <= source_day <= day):
                    q = {"symbol": sym, "status": "无近期报价"}
                overseas.append(dict(q, history=job.result()))
            t = trends(bars, index)
            if single:
                t = long_trend(t)
            chk = checks.get(code)
            db.settle(code, bars, at)
            sig = signature(t, chk)
            recall = db.memory(code, at, sig, limit=3, single=single)
            last = recall["deep"]
            if last and (at - datetime.fromisoformat(last["as_of"])).total_seconds() > 7 * 86400:
                last = None
            recent = related(events, code, at, 72)
            long_events = related(events, code, at, 90 * 24)
            units = recall["unit_ref"]
            prior = next((bar for bar in reversed(bars) if bar.date < day), None)
            delta = regime.units_change(units, prior, p)
            usable = bool(
                bars and p.get("price") and (at.date() - datetime.fromisoformat(bars[-1].date).date()).days <= 6
            )
            link = {
                k: v
                for k, v in (hist.get("summary_by_etf", {}).get(code) or {}).items()
                if "rate" not in k
                or (
                    v is not None
                    and hist["summary_by_etf"][code]["high_open_samples" if "fade" in k else "sample_count"]
                    >= 10
                )
            }
            if deep:
                matched = analogs(bars, index)
            elif last and last["research"].get("trend", {}).get("as_of") == t.get("as_of"):
                matched = last["research"].get("analogs", {})
            else:
                matched = {}
            current = bool(chk and usable)
            packet = dict(
                p,
                mode=mode,
                changes=changes_since(recall["recent"], chk, b, t, recent),
                benchmark=bm,
                trend=t,
                basket=b,
                units_change=delta, units_day=day if p.get("units") else None,
                flows=style(t, chk, b, delta),
                overseas=overseas,
                events=recent[:6],
                intraday=chk,
                current=current,
                usable=usable,
                data_note=notes.get(code, "") if usable else "日线历史缺失或已过期",
                history=link,
                reaction=reaction_profile(long_events, bars, index),
                signature=sig,
                analogs=matched,
                similar=recall["similar"],
                recent=recall["recent"],
                past_intent=last["research"].get("intent") if last else None,
                last_research=(
                    dict(
                        unchanged=unchanged_horizons(last, t, bm, b, recent),
                        as_of=last["as_of"],
                        horizons=last["horizons"],
                        review=last["research"].get("review", ""),
                    )
                    if last
                    else None
                ),
            )
            if at.hour >= 15 and chk and chk.get("checkpoint") == "15:00" and bars and bars[-1].date == day:
                if (p.get("price_day") == chk.get("trade_date") == b.get("quote_day") == b.get("as_of") == day
                        and p.get("price") == bars[-1].close and b.get("up") is not None):
                    packet["closing"] = regime.snapshot(packet)
            if deep or single:
                packet.update(observations=recall.get("observations", []), daily=history_path(bars, index))
            if single:
                packet["cycle_events"] = long_events
                packet["cycle_volumes"] = {bar.date: bar.volume for bar in bars[-20:]}
                if (current and at.hour >= 15 and chk.get("checkpoint") == "15:00"
                        and len(packet["daily"]) >= 21 and bars[-1].date == day):
                    days = cycle.funding_days(packet["daily"][-20:])
                    packet["cycle_funds"] = feeds.optional(cycle_feeds.load, p["symbol"], days) or []
                    # Live units may already contain the new close. Use the same lag as replay.
                    units = {x["day"]: x.get("units") for x in packet["cycle_funds"] if x.get("code") == code}
                    previous_day, last_day = days[-2:]
                    change = (feeds.percent(units[last_day], units[previous_day])
                              if units.get(last_day) and units.get(previous_day)
                              and .5 < units[last_day]/units[previous_day] < 2 else None)
                    packet.update(units_day=last_day, units_change=change, flows=style(t, chk, b, change))
                    if packet.get("closing"):
                        packet["closing"].update(units_day=last_day, units_change=change)
            if deep:
                packet.update(event_history=long_events[:15], members=members.get(code, ()),
                              intent_history=recall.get("intents", []))
            rows.append(packet)
    return rows


def stale_reason(j, now):
    if not j.get("as_of"):
        return "旧版判断，请更新"
    dt = datetime.fromisoformat(j["as_of"])
    if dt.date() != now.date():
        return "上次判断"
    now_hm, then = now.strftime("%H:%M"), dt.strftime("%H:%M")
    if dt > now:
        return "判断时间异常"
    if then < "09:30" <= now_hm:
        return "盘前判断，待盘中确认"
    if then < "15:00" <= now_hm:
        return "盘中判断，待收盘复核"
    active = "09:30" <= now_hm <= "11:30" or "13:00" <= now_hm < "15:00"
    if (now - dt).total_seconds() > (1800 if active else 21600):
        return "判断已过期"
    return ""
