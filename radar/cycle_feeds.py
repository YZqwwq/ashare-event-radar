"""Dated share count and margin debt. A missing endpoint stays unknown."""
from __future__ import annotations

import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from functools import lru_cache
from io import BytesIO
from urllib.parse import urlencode
from xml.etree import ElementTree
from zipfile import ZipFile

from . import feeds


def _get(url, ref, params):
    req = urllib.request.Request(url+"?"+urlencode(params),
                                     headers={"User-Agent": feeds.USER_AGENT, "Referer": ref})
    with urllib.request.urlopen(req, timeout=5) as response:
        return response.read(2_000_000)


@lru_cache(maxsize=128)
def _sh_units(code, day):
    params = dict(sqlId="COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L", isPagination="true",
                  STAT_DATE=day, SEC_CODE=code, **{"pageHelp.pageSize": 10000, "pageHelp.pageNo": 1})
    raw = _get("https://query.sse.com.cn/commonQuery.do", "https://www.sse.com.cn/", params)
    row = next(x for x in json.loads(raw)["result"] if x["SEC_CODE"] == code and x["STAT_DATE"] == day)
    return round(float(row["TOT_VOL"])*10000)


@lru_cache(maxsize=64)
def _sz_units(code, days):
    # The JSON endpoint pages all funds even with a code filter. Read one official workbook.
    raw = _get("https://www.szse.cn/api/report/ShowReport", "https://www.szse.cn/market/fund/volume/etf/index.html",
               dict(SHOWTYPE="xlsx", CATALOGID="scsj_fund_jjgm", TABKEY="tab1",
                    txtStart=days[0], txtEnd=days[-1], jjlb="ETF"))
    with ZipFile(BytesIO(raw)) as book:
        def read(name):
            if book.getinfo(name).file_size > 12_000_000:
                raise ValueError("oversize share report")
            return ElementTree.fromstring(book.read(name))
        strings = ["".join(node.itertext()) for node in read("xl/sharedStrings.xml")] if (
            "xl/sharedStrings.xml" in book.namelist()) else []
        result = {}
        for row in read("xl/worksheets/sheet1.xml").iterfind(".//{*}row"):
            cells = []
            for cell in row:
                value = "".join(cell.itertext())
                cells.append(strings[int(value)] if cell.get("t") == "s" else value)
            if len(cells) == 4 and cells[0] in days and cells[1] == code:
                result[cells[0]] = round(float(cells[3].replace(",", "")))
    if days[-1] not in result:
        raise ValueError("latest shares missing")
    return result


@lru_cache(maxsize=64)
def _margin(code, last):
    params = dict(reportName="RPTA_WEB_RZRQ_GGMX", columns="SCODE,DATE,RZYE",
                  filter=f"""(SCODE="{code}")(DATE<='{last}')""", sortColumns="DATE",
                  sortTypes=-1, pageSize=24, pageNumber=1, source="WEB", client="WEB")
    raw = _get("https://datacenter-web.eastmoney.com/api/data/v1/get", "https://data.eastmoney.com/", params)
    data = {x["DATE"][:10]: float(x["RZYE"]) for x in json.loads(raw)["result"]["data"]
            if x.get("SCODE") == code and x["DATE"][:10] <= last and x.get("RZYE") is not None}
    if last not in data:
        raise ValueError("latest debt missing")
    return data


def load(symbol, days):
    code = symbol[2:]
    if (not days or len(code) != 6 or not code.isascii() or not code.isdigit()
            or symbol[:2] not in ("sh", "sz")):
        return []
    days = tuple(sorted({date.fromisoformat(d).isoformat() for d in days}))
    with ThreadPoolExecutor(max_workers=5) as pool:
        job = pool.submit(feeds.optional, _margin, code, days[-1])
        if symbol.startswith("sh"):
            jobs = {d: pool.submit(feeds.optional, _sh_units, code, d) for d in days}
            shares = {d: j.result() for d, j in jobs.items()}
        else:
            shares = feeds.optional(_sz_units, code, days) or {}
        margin = job.result() or {}
    return [dict(day=d, code=code, units=shares.get(d), financing=margin.get(d)) for d in days]
