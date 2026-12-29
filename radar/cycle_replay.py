"""Offline daily replay of single-ETF rules. No service, model or HTTP client."""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime
from pathlib import Path
from statistics import mean

from . import points, research, strategy
from .config import BJ_TZ
from .market import DailyBar


def _align_splits(rows):
    """Rebase earlier bars only when the first post-split trading session has arrived.

    split_ratio is new units per old unit on the first ex-date. When the exchange
    published the preceding close's units on the new basis, supply split_units_day.
    Raw archive rows, the current close and all currency amounts remain unchanged.
    """
    out = []
    for i, row in enumerate(rows):
        if "split_ratio" in row:
            ratio = row["split_ratio"]
            if not points._positive(ratio):
                raise ValueError("份额折算比例无效")
            units_day = row.get("split_units_day", row["day"])
            if units_day != row["day"] and i and units_day != rows[i-1]["day"]:
                raise ValueError("份额折算日须与除权日或前一交易日对应")
            for old in out:
                for key in ("open", "high", "low", "close"):
                    old[key] /= ratio
                old["volume"] *= ratio
                if old["day"] < units_day and old.get("units") is not None:
                    old["units"] *= ratio
        out.append(dict(row))
    return out


def _context(code, rows, at, events):
    day = at.date().isoformat()
    if (len(rows) != 22 or rows[-1]["day"] != day
            or [r["day"] for r in rows] != sorted({r["day"] for r in rows})
            or any(r["code"] != code for r in rows)):
        raise ValueError("需要同一标的截至当天的连续 22 行行情，包含涨跌幅基准")
    rows = _align_splits(rows)
    bars, index, observations = [], [], []
    for i, r in enumerate(rows):
        d = r["day"]
        date.fromisoformat(d)
        if not all(points._positive(r[k]) for k in ("open", "close", "low", "high", "volume", "benchmark")):
            raise ValueError("行情缺失")
        if not r["low"] <= min(r["open"], r["close"]) <= max(r["open"], r["close"]) <= r["high"]:
            raise ValueError("高低价异常")
        bars.append(DailyBar(d, r["open"], r["close"], r["high"], r["low"], r["volume"]))
        index.append(DailyBar(d, *([r["benchmark"]]*4), 0))
        # Daily volume in lots, disclosed units in shares. Never use today's denominator.
        units = rows[i-1].get("units") if i else None
        turnover = round(r["volume"]*10000/units, 3) if points._positive(units) else None
        b = r.get("basket") or {}
        if not (b.get("as_of") == b.get("quote_day") == d):
            b = {}
        if d < day:
            observations.append(dict(b, day=d, turnover_pct=turnover))
    news = []
    for e in events:
        if e["code"] != code:
            continue
        known = datetime.fromisoformat(e["known"])
        if known.tzinfo is None or known > at:
            raise ValueError("事件缺少时区或晚于回放截点")
        news.append(dict(e, known=known.astimezone(BJ_TZ).isoformat()))
    ratio = round(bars[-1].volume/mean(x.volume for x in bars[-5:-1]), 2)
    tick = dict(trade_date=day, checkpoint="15:00", etf_code=code,
                volume_basis="同期", vol_ratio=ratio, reason=f"同期成交量 {ratio} 倍")
    return dict(code=code, price_day=day, price=bars[-1].close, usable=True, current=True,
                daily=research.history_path(bars, index), intraday=tick, turnover_pct=turnover,
                trend=research.trends(bars, index), benchmark=research.trends(index, []), basket=b,
                observations=observations[-10:], cycle_volumes={x.date:x.volume for x in bars},
                cycle_funds=rows[:-1], cycle_events=news, recent=[],
                events=sorted(news, key=lambda e: e["known"], reverse=True)[:6],
                flows={}, overseas=[], reaction={}, analogs={}, similar=[], units_change=None,
                premium_pct=None, data_note="")


def replay_day(code, day, rows, events=(), previous=None):
    at = datetime.fromisoformat(day+"T15:00:00").replace(tzinfo=BJ_TZ)
    packet = _context(code, rows, at, events)
    if previous and previous["day"] == rows[-2]["day"] and previous["code"] == code:
        packet["observations"][-1].update(cycle_code=code, cycle_state=previous["cycle"]["state"])
    old = points.assess(packet, at)
    without = dict(packet, events=[], cycle_events=[])
    points.prepare(without, at)
    points.prepare(packet, at)
    p = packet["points"]
    if not p.get("cycle"):
        raise ValueError("当日数据无法形成有效收盘判断")
    decision = strategy.decide(packet, strategy.candidates(packet), {})

    def view(x):
        return dict(action=x["action"], sell="考虑卖出" in x["allowed"], buy="考虑买入" in x["allowed"])

    return dict(day=day, code=code, close=packet["price"], change=packet["daily"][-1][1],
                market=packet["daily"][-1][4], turnover=packet["turnover_pct"],
                up=packet["basket"].get("up"), down=packet["basket"].get("down"),
                covered=packet["basket"].get("covered"),
                latest_event=max((e["known"] for e in packet["events"]), default=None),
                prior=view(old), without_news=view(without["points"]), current=view(p),
                reason=decision["one_liner"], trigger=decision["next_trigger"], cycle=p["cycle"])


def replay(market, code, start, end, events_dir=None):
    """Read only event partitions released for the current session, never list the directory."""
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if first > last:
        raise ValueError("起止日顺序不正确")
    series = [r for r in market if r["code"] == code and r["day"] <= end]
    if [r["day"] for r in series] != sorted({r["day"] for r in series}):
        raise ValueError("行情按交易日期升序且不重复")
    news, previous = [], None
    for i, row in enumerate(series):
        day = row["day"]
        date.fromisoformat(day)
        if events_dir:
            part = Path(events_dir)/(day+".json")
            if part.is_file():
                events = json.loads(part.read_text(encoding="utf-8"))
                for e in events:
                    t = datetime.fromisoformat(e["known"])
                    if not t.tzinfo or t > datetime.fromisoformat(day+"T15:00:00").replace(tzinfo=BJ_TZ):
                        raise ValueError("消息归档时间不符")
                news.extend(events)
        if day >= start:
            if i >= 19:
                news = [e for e in news if datetime.fromisoformat(e["known"]).astimezone(BJ_TZ).date().isoformat()
                        >= series[i-19]["day"]]
            result = replay_day(code, day, series[max(0,i-21):i+1], news, previous)
            previous = dict(code=code, day=day, cycle={"state": result["cycle"]["state"]})
            yield result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("market", "code", "start", "end"):
        parser.add_argument(arg)
    parser.add_argument("--events-dir")
    args = parser.parse_args()
    market = json.loads(Path(args.market).read_text(encoding="utf-8"))
    for row in replay(market, args.code, args.start, args.end, args.events_dir):
        print(json.dumps(row, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
