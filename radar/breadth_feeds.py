"""Date-specific public close data. Never ask for news, adjusted returns or later performance."""

from __future__ import annotations

import json
from datetime import date
from math import isfinite

from . import cycle_feeds


def number(value):
    x = float(value)
    if not isfinite(x):
        raise ValueError("非有限数字")
    return x


def industries(day):
    day = date.fromisoformat(day).isoformat()
    raw = cycle_feeds._get(
        "https://www.swsresearch.com/institute-sw/api/index_analysis/index_analysis_report/",
        "https://www.swsresearch.com/",
        {
            "page": 1,
            "page_size": 50,
            "index_type": "一级行业",
            "start_date": day,
            "end_date": day,
            "type": "DAY",
            "swindexcode": "all",
        },
    )
    data = json.loads(raw)["data"]
    result = {}
    for row in data["results"]:
        if row["bargaindate"][:10] != day:
            raise ValueError("行业日期不符")
        name = row["swindexname"].strip()
        result[name] = {
            "code": row["swindexcode"],
            "close": number(row["closeindex"]),
            "share": number(row["bargainsumrate"]),
            "turnover": number(row["turnoverrate"]),
        }
    if (
        len(result) != 31
        or len(result) != int(data["count"])
        or any(x["close"] <= 0 or not 0 <= x["share"] <= 100 for x in result.values())
    ):
        raise ValueError("行业覆盖异常")
    return result


def disclosed(report, field, columns, day):
    day = date.fromisoformat(day).isoformat()
    params = {
        "reportName": report,
        "columns": field + "," + columns,
        "filter": f"({field}='{day}')",
        "pageNumber": 1,
        "pageSize": 500,
        "source": "WEB",
        "client": "WEB",
    }
    raw = cycle_feeds._get(
        "https://datacenter-web.eastmoney.com/api/data/v1/get", "https://data.eastmoney.com/", params
    )
    data = json.loads(raw)["result"]
    rows = data["data"]
    if not rows or len(rows) != data["count"] or any(r[field][:10] != day for r in rows):
        raise ValueError("披露不全或日期不符")
    return rows


def debt(day):
    rows = disclosed("RPTA_WEB_RZRQ_LSSH", "DIM_DATE", "SCDM,RZYE", day)
    if (
        len(rows) != 3
        or {r["SCDM"] for r in rows} != {"001", "002", "007"}
        or any(number(r["RZYE"]) <= 0 for r in rows)
    ):
        raise ValueError("融资数据覆盖不全")
    return sum(number(r["RZYE"]) for r in rows)


def branches(day):
    rows = disclosed(
        "RPT_OPERATEDEPT_ACTIVE", "ONLIST_DATE", "OPERATEDEPT_NAME,TOTAL_BUYAMT,TOTAL_SELLAMT", day
    )
    values = {}
    for r in rows:
        name = r["OPERATEDEPT_NAME"] or ""
        if name != "机构专用" and "营业部" not in name:
            continue
        if not any(r[k] is not None for k in ("TOTAL_BUYAMT", "TOTAL_SELLAMT")):
            continue
        buy, sell = (number(r[k] or 0) for k in ("TOTAL_BUYAMT", "TOTAL_SELLAMT"))
        values[name] = {"amount": buy + sell, "net": buy - sell}
    special = values.pop("机构专用", None)
    top = sorted(values, key=lambda n: (-values[n]["amount"], n))[:3]
    focused = [n for n in sorted(values) if "紫阳东路" in n or "彩田路" in n]
    return {
        "count": len(values),
        "special": special,
        "active": {k: values[k] for k in dict.fromkeys(top + focused)},
    }


def institutions(day):
    rows = disclosed(
        "RPT_ORGANIZATION_TRADE_DETAILS", "TRADE_DATE", "SECURITY_CODE,NET_BUY_AMT,EXPLANATION", day
    )
    # Multiple reasons for one listing can repeat trades. Count a security only once and exclude rolling intervals.
    unique = {}
    for r in rows:
        reason = r["EXPLANATION"] or ""
        if (
            not reason.startswith(("日", "有价格涨跌幅限制的日"))
            or "连续" in reason
            or r["NET_BUY_AMT"] is None
        ):
            continue
        unique.setdefault(r["SECURITY_CODE"], set()).add(number(r["NET_BUY_AMT"]))
    nets = [next(iter(v)) for v in unique.values() if len(v) == 1]
    return {"covered": len(nets), "positive": sum(x > 0 for x in nets), "net": sum(nets)} if nets else None


def breadth(day):
    from collections import Counter
    from statistics import median

    day = date.fromisoformat(day).isoformat()
    params = {
        "reportName": "RPT_VALUEANALYSIS_DET",
        "columns": "TRADE_DATE,SECUCODE,CLOSE_PRICE,CHANGE_RATE",
        "filter": f"(TRADE_DATE='{day}')",
        "pageSize": 6000,
        "sortColumns": "SECUCODE",
        "sortTypes": 1,
        "source": "WEB",
        "client": "WEB",
    }
    seen, markets, changes = set(), Counter(), []
    for page in range(1, 21):
        raw = cycle_feeds._get(
            "https://datacenter-web.eastmoney.com/api/data/v1/get",
            "https://data.eastmoney.com/",
            dict(params, pageNumber=page),
        )
        data = json.loads(raw)["result"]
        for row in data["data"]:
            code = row["SECUCODE"]
            if row["TRADE_DATE"][:10] != day or code in seen:
                raise ValueError("个股日期不符或重复")
            seen.add(code)
            if not code.startswith(("60", "68", "00", "30", "92", "43", "83", "87", "88")):
                continue
            if not row["CLOSE_PRICE"] or row["CHANGE_RATE"] is None:
                continue
            changes.append(number(row["CHANGE_RATE"]))
            markets[code[-2:]] += 1
        if page >= int(data["pages"]):
            break
    if (
        len(seen) != data["count"]
        or len(changes) < 0.95 * len(seen)
        or (markets["SH"] < 1800 or markets["SZ"] < 2200 or markets["BJ"] < 150)
    ):
        raise ValueError("个股样本不全")
    return {
        "count": len(changes),
        "total": len(seen),
        "markets": dict(markets),
        "median": round(median(changes), 3),
        "up": sum(x > 0 for x in changes),
        "down": sum(x < 0 for x in changes),
        "surge": sum(x >= 5 for x in changes),
        "plunge": sum(x <= -5 for x in changes),
    }


def amounts(first, last):
    from .sector_data import quotes

    sh, sz = (quotes(q, first, last) for q in ("sh000002", "sz399107"))
    return {
        d: number(sh[d][5]) + number(sz[d][5])
        for d in sh.keys() & sz.keys()
        if min(number(sh[d][5]), number(sz[d][5])) > 0
    }


CLOSE = ("breadth", "amount")
DELAYED = ("industries", "debt", "branches", "institutions")


def enrich(rows, first):
    """Backfill older archives once. Never replace observed values with a failure."""
    from concurrent.futures import ThreadPoolExecutor

    from .feeds import optional

    wanted = [row for row in rows if row["day"] >= first]
    if not wanted:
        return
    pending = []
    for row in wanted:
        current = row.setdefault("tape", {"day": row["day"]})
        if current["day"] != row["day"]:
            raise ValueError("市场记录日期不符")
        for key in ("breadth",) + (DELAYED if row is not rows[-1] else ()):
            if current.get(key) is None:
                pending.append((row, key))
    if any("amount" not in r["tape"] for r in wanted):
        sums = optional(amounts, wanted[0]["day"], wanted[-1]["day"]) or {}
        for row in wanted:
            if row["day"] in sums:
                row["tape"].setdefault("amount", sums[row["day"]])
    with ThreadPoolExecutor(max_workers=3) as pool:
        funcs = {
            "breadth": breadth,
            "industries": industries,
            "debt": debt,
            "branches": branches,
            "institutions": institutions,
        }
        for (row, key), value in zip(
            pending, pool.map(lambda x: optional(funcs[x[1]], x[0]["day"]), pending)
        ):
            if value is not None:
                row["tape"][key] = value
