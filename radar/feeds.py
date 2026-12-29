"""Vendor adapters. A creation basket approximates exposure, not the identity of a buyer."""

from __future__ import annotations

import html
import json
import logging
import re
import statistics
import time
import urllib.request
from datetime import datetime
from functools import lru_cache
from urllib.parse import urlencode

from .market import USER_AGENT

log = logging.getLogger("ashare_radar.feeds")


def optional(fn, *args):
    try:
        return fn(*args)
    except Exception as exc:
        log.warning("%s unavailable (%s)", fn.__name__, type(exc).__name__)
        return None


def read(url, data=None):
    req = urllib.request.Request(
        url,
        data=data,
        headers={"User-Agent": USER_AGENT, "Referer": "https://gu.qq.com/" if "gtimg.cn/" in url else url},
    )
    with urllib.request.urlopen(req, timeout=4) as res:
        return res.read(1500000)


def parse_pcf(code, raw):
    if code == "588170":
        data = json.loads(raw)["data"]
        header = {i["label"]: i["value"] for i in data["baseInfoContent"]}
        if header["基金代码"] != code:
            raise ValueError("unmatched basket")
        day = header["最新公告日期"]
        rows = [(s["stockCode"], s["shareNumber"]) for s in data["stockResponseList"]]
    else:
        text = raw.decode("utf-8")
        if code not in text:
            raise ValueError("unmatched basket")
        day = re.search(r"20\d\d-\d\d-\d\d", text)[0]
        rows = []
        for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>", text, re.S | re.I):
            cells = [
                html.unescape(re.sub("<[^>]+>", "", t)).strip()
                for t in re.findall("<td[^>]*>(.*?)</td>", tr, re.S | re.I)
            ]
            if len(cells) >= 3:
                rows.append((cells[0], cells[2]))
    basket = {}
    for stock, number in rows:
        if re.fullmatch("[036][0-9]{5}", stock):
            qty = int(str(number).replace(",", ""))
            if qty > 0:
                basket[("sh" if stock.startswith("6") else "sz") + stock] = qty
    if len(basket) < 10:
        raise ValueError("incomplete basket")
    return day, basket


@lru_cache(maxsize=16)
def creation_basket(code, hour):
    if code == "588170":
        raw = read(
            "https://accountquery.chinaamc.com/front/front/out/etf/tradeList",
            urlencode(dict(fundCode=code, dataType=1, queryDate="")).encode(),
        )
    else:
        raw = read("https://www.gffunds.com.cn/proxy/pcflist/" + code)
    return parse_pcf(code, raw)


def breadth(market, code, day, quote_day=None):
    date, members = creation_basket(code, day + str(int(time.time() // 3600)))
    if date > day or (datetime.fromisoformat(day) - datetime.fromisoformat(date)).days > 5:
        raise ValueError("stale basket")
    quote_day = quote_day or day
    if not 0 <= (datetime.fromisoformat(day) - datetime.fromisoformat(quote_day)).days <= 6:
        raise ValueError("bad price date")
    quotes = market.fetch_quotes(list(members))
    rows = [
        (q, members[s] * q.prev_close)
        for s, q in quotes.items()
        if s in members and q.price > 0 and q.prev_close > 0 and q.updated_at[:8] == quote_day.replace("-", "")
    ]
    return summarize_basket(date, quote_day, len(members), rows)


def summarize_basket(date, quote_day, size, rows):
    """Use identical weights for archived creation lists and live quotes."""
    rows = sorted(rows, key=lambda r: -r[1])
    summary = dict(as_of=date, quote_day=quote_day, total=size, covered=len(rows))
    if not size or len(rows) < 0.8 * size:
        return summary
    total = sum(v for _, v in rows)
    pe = [(q.pe, v) for q, v in rows if q.pe and q.pe > 0]
    turnover = [q.turnover for q, _ in rows if q.turnover and 0 < q.turnover < 1000]
    summary.update(
        turnover_covered=len(turnover),
        member_turnover_pct=round(statistics.median(turnover), 3) if len(turnover) >= .8 * size else None,
        outside_up=sum(q.chg_pct > 0 for q, _ in rows[5:]),
        outside_total=len(rows[5:]),
        _codes=tuple(sorted(q.code for q, _ in rows)),
        up=sum(q.chg_pct > 0 for q, _ in rows),
        down=sum(q.chg_pct < 0 for q, _ in rows),
        median_pct=round(statistics.median(q.chg_pct for q, _ in rows), 2),
        basket_pct=round(sum(q.chg_pct * v for q, v in rows) / total, 2),
        top5_weight=round(100 * sum(v for _, v in rows[:5]) / total, 1),
        top5_contribution=round(sum(q.chg_pct * v for q, v in rows[:5]) / total, 2),
        leaders=[
            dict(name=q.name, code=q.code, weight=round(100 * v / total, 2), change=q.chg_pct)
            for q, v in rows[:5]
        ],
        positive_pe_count=len(pe),
        median_positive_pe=round(statistics.median(x for x, _ in pe), 1)
        if len(pe) >= max(5, len(rows) * 0.4)
        else None,
    )
    return summary


@lru_cache(maxsize=32)
def us_closes(symbol, hour):
    key = symbol + (".N" if symbol == "usTSM" else ".OQ")
    raw = read(f"https://web.ifzq.gtimg.cn/appstock/app/usfqkline/get?param={key},day,,,240,qfq")
    data = json.loads(raw)["data"][key]
    return {r[0]: float(r[2]) for r in data.get("qfqday") or data["day"] if float(r[2]) > 0}


def percent(a, b):
    return round(100 * (a / b - 1), 3) if b else None


def transmission(symbol, bars, day):
    # Pair a US close with the FIRST subsequent Chinese session, once only.
    closes = us_closes(symbol, int(time.time() // 3600))
    dates = sorted(k for k in closes if k < day)
    if len(dates) < 21:
        return None
    us = {b: percent(closes[b], closes[a]) for a, b in zip(dates, dates[1:])}
    sample = []
    for a, b in zip(bars, bars[1:]):
        prior = [d for d in us if a.date <= d < b.date]
        if len(prior) == 1 and a.close > 0:
            sample.append((us[prior[0]], percent(b.close, a.close)))
    sample = sample[-60:]
    corr = None
    if len(sample) >= 30:
        x, y = zip(*sample)
        if len(set(x)) > 1 and len(set(y)) > 1:
            corr = round(statistics.correlation(x, y), 3)
    return dict(
        symbol=symbol,
        through=dates[-1],
        n=len(sample),
        next_session_corr=corr,
        us_5d=percent(closes[dates[-1]], closes[dates[-6]]),
        us_20d=percent(closes[dates[-1]], closes[dates[-21]]),
    )


@lru_cache(maxsize=24)
def past_minutes(symbol, day):
    docs = json.loads(read("https://web.ifzq.gtimg.cn/appstock/app/day/query?code=" + symbol))
    days = {}
    for item in docs["data"][symbol]["data"]:
        if item["date"] >= day.replace("-", ""):
            continue
        days[item["date"]] = {t[0]: float(t[2]) for t in (row.split() for row in item["data"]) if len(t) >= 3}
    return days


def finished_points(points, minute):
    # The current partial minute can carry the NEXT minute's closing timestamp.
    cutoff = minute.replace(":", "")
    return [p for p in points if p["time"] <= cutoff]


def same_time(symbol, day, minute):
    days = optional(past_minutes, symbol, day) or {}
    sample = [v[minute] for v in days.values() if v.get(minute, 0) > 0]
    return (statistics.mean(sample) if len(sample) >= 3 else None), len(sample)


@lru_cache(maxsize=16)
def earnings(codes, day):
    """Aggregate the latest commonly available report. No same-day un-timed reports."""

    if not codes or any(not re.fullmatch("[036][0-9]{5}", code) for code in codes):
        return None
    params = dict(
        reportName="RPT_LICO_FN_CPD",
        columns="SECURITY_CODE,REPORTDATE,NOTICE_DATE,YSTZ,SJLTZ",
        filter="(SECURITY_CODE in (" + ",".join('"' + c + '"' for c in codes) + "))",
        sortColumns="REPORTDATE",
        sortTypes=-1,
        pageSize=len(codes) * 4,
        source="WEB",
        client="WEB",
    )
    url = "https://datacenter-web.eastmoney.com/api/data/v1/get?" + urlencode(params)
    rows = json.loads(read(url))["result"]["data"]
    periods = {}
    for r in rows:
        stamp = (r.get("NOTICE_DATE") or "")[:10]
        period = r["REPORTDATE"][:10]
        if (
            stamp
            and period <= stamp < day
            and r["SECURITY_CODE"] in codes
            and all(isinstance(r.get(k), (int, float)) for k in ("YSTZ", "SJLTZ"))
        ):
            periods.setdefault(period, {})[r["SECURITY_CODE"]] = r
    for d in sorted(periods, reverse=True):
        group = list(periods[d].values())
        if (
            len(group) >= len(codes) * 0.7
            and (datetime.fromisoformat(day) - datetime.fromisoformat(d)).days <= 195
        ):
            return dict(
                period=d,
                published_through=max(r["NOTICE_DATE"][:10] for r in group),
                count=len(group),
                total=len(codes),
                revenue_yoy=round(statistics.median(r["YSTZ"] for r in group), 2),
                profit_yoy=round(statistics.median(r["SJLTZ"] for r in group), 2),
            )
    return None
