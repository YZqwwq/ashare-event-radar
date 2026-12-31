"""Date-bounded quote, creation file and share feeds. No news endpoints."""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from types import SimpleNamespace
from urllib.parse import urlencode

from . import breadth_feeds, cycle_feeds, feeds, sectors


def quotes(symbol, first, last):
    secid = ("1." if symbol.startswith(("sh", "5")) else "0.") + symbol[-6:]
    raw = cycle_feeds._get("https://push2his.eastmoney.com/api/qt/stock/kline/get",
                           "https://quote.eastmoney.com/",
                           dict(secid=secid, klt=101, fqt=0, beg=first.replace("-", ""), end=last.replace("-", ""),
                                fields1="f1,f2,f3,f4,f5,f6", fields2="f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61"))
    data = json.loads(raw)["data"]
    if data["code"] != symbol[-6:]:
        raise ValueError("行情代码不符")
    rows = (line.split(",") for line in data["klines"])
    return {r[0]: [float(x) for x in r[1:]] for r in rows if first <= r[0] <= last}


def nav(code, first, last):
    result = {}
    for page in range(1, (date.fromisoformat(last)-date.fromisoformat(first)).days//20 + 3):
        raw = cycle_feeds._get("https://api.fund.eastmoney.com/f10/lsjz", "https://fundf10.eastmoney.com/",
                               dict(fundCode=code, startDate=first, endDate=last, pageIndex=page, pageSize=20))
        rows = json.loads(raw)["Data"]["LSJZList"]
        for r in rows:
            if first <= r["FSRQ"] <= last and r.get("DWJZ"):
                result[r["FSRQ"]] = float(r["DWJZ"])
        if len(rows) < 20:
            break
    return result


def shanghai(day, codes):
    params = dict(sqlId="COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L", isPagination="true",
                  STAT_DATE=day, **{"pageHelp.pageSize": 10000, "pageHelp.pageNo": 1})
    raw = cycle_feeds._get("https://query.sse.com.cn/commonQuery.do", "https://www.sse.com.cn/", params)
    return {v["SEC_CODE"]: round(float(v["TOT_VOL"])*10000) for v in json.loads(raw)["result"]
            if v["STAT_DATE"] == day and v["SEC_CODE"] in codes}


def creation(code, day):
    if code == "588170":
        raw = feeds.read("https://accountquery.chinaamc.com/front/front/out/etf/tradeList",
                         urlencode(dict(fundCode=code, dataType=1, queryDate=day)).encode())
    else:
        raw = feeds.read("https://www.gffunds.com.cn/proxy/pcflist/" + code + "?" +
                         urlencode(dict(queryDate=day, tradeDate=day, date=day.replace("-", ""))))
    stamp, members = feeds.parse_pcf(code, raw)
    if stamp != day:
        raise ValueError("申赎清单日期不符")
    return members


def summarize(day, members, stocks):
    rows = []
    for symbol, qty in members.items():
        values = stocks.get(symbol, {}).get(day)
        if not values or values[4] <= 0:
            continue
        prev = values[1]-values[8]
        if prev > 0:
            q = SimpleNamespace(code=symbol[2:], name=symbol, chg_pct=values[7], turnover=values[9], pe=None)
            rows.append((q, prev*qty))
    result = feeds.summarize_basket(day, day, len(members), rows)
    for key in ("leaders", "_codes", "positive_pe_count", "median_positive_pe"):
        result.pop(key, None)
    return result


def pack(days, prices, units, navs, debts, baskets):
    for day in days:
        funds, disclosure = {}, {}
        for c, data in prices.items():
            if c == "sh000300" or day not in data:
                continue
            bar = funds[c] = dict(zip(("open","close","high","low","volume","amount"), data[day]))
            if (day, c) in baskets:
                bar["basket"] = baskets[day, c]
            values = dict(units=units.get(day, {}).get(c), nav=navs.get(c, {}).get(day),
                          financing=debts.get(c, {}).get(day))
            disclosure[c] = {k: v for k,v in values.items() if sectors.positive(v)}
        yield dict(day=day, benchmark=prices["sh000300"][day][1], funds=funds, disclosure=disclosure)


def collect(first, last, watch, cached=None):
    """Fetch only missing historical sessions and revisit an incomplete recent tail."""
    if date.fromisoformat(first) >= date.fromisoformat(last):
        raise ValueError("日期范围错误")
    codes = {c for _, group in sectors.universe().values() for c in group} | set(watch)
    if any(len(c) != 6 or not c.isdigit() for c in codes):
        raise ValueError("ETF代码无效")
    prices = {"sh000300": quotes("sh000300", first, last)}
    calendar = sorted(prices["sh000300"])
    if len(calendar) < 2 or any((date.fromisoformat(b)-date.fromisoformat(a)).days > 16
                                for a,b in zip(calendar,calendar[1:])):
        raise ValueError("交易日不足")
    saved = {r["day"]:{**r, **({"tape":dict(r["tape"])} if r.get("tape") else {})} for r in cached or []}
    days = [d for d in calendar if d not in saved or d >= calendar[-2]
            or len(saved[d]["funds"]) < len(codes)
            or any("up" not in saved[d]["funds"].get(c, {}).get("basket", {}) for c in watch)
            or any(not {"nav","units"} <= saved[d]["disclosure"].get(c, {}).keys() for c in codes)]
    start, end = days[0], calendar[-1]
    last_public = calendar[-2]
    units, navs, debts, baskets = {}, {}, {}, {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        def batch(keys, fn):
            return dict(zip(keys, pool.map(lambda k: feeds.optional(fn, k) or {}, keys)))
        prices.update(batch(sorted(codes), lambda c: quotes(c, start, end)))
        navs.update(batch(sorted(codes), lambda c: nav(c, start, last_public)))
        debts.update(batch(watch, lambda c: cycle_feeds._margin(c, last_public, len(calendar))))
        public = days[:-1]
        units.update(batch(public, lambda d: shanghai(d, codes)))
        for i in range(0, len(public), 8):
            group = public[i:i+8]
            for c, dated in (feeds.optional(cycle_feeds._sz_report, group, codes) or {}).items():
                for d, amount in dated.items():
                    units[d][c] = amount
        missing = [(d,c) for d in days for c in watch
                   if "up" not in saved.get(d, {}).get("funds", {}).get(c, {}).get("basket", {})]
        pcf = batch(missing, lambda pair: creation(pair[1], pair[0]))
        stocks = batch(sorted(set().union(*pcf.values())), lambda s: quotes(s, start, end))
        for pair, members in pcf.items():
            if members:
                baskets[pair] = summarize(pair[0], members, stocks)
    for row in pack(days, prices, units, navs, debts, baskets):
        d = row["day"]
        old = saved.get(d)
        if old:
            if old.get("market_log"):
                row["market_log"] = old["market_log"]
            if old.get("tape"):
                row["tape"] = dict(old["tape"])
            for c, bar in old["funds"].items():
                current = row["funds"].setdefault(c, bar)
                if "basket" in bar and "up" not in current.get("basket", {}):
                    current["basket"] = bar["basket"]
            for c, info in old["disclosure"].items():
                row["disclosure"][c] = {**info, **row["disclosure"].get(c, {})}
        saved[d] = row
    rows = [saved[d] for d in sorted(saved)]
    breadth_feeds.enrich(rows, first)
    return rows
