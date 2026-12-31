"""Append-only schedule revisions. Only information known by the close is eligible."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, time
from urllib.parse import urlsplit

from .config import BJ_TZ, ROOT_DIR


def read(path=ROOT_DIR / "config/expectations.json"):
    rows = json.loads(path.read_text(encoding="utf-8"))
    seen = set()
    if not isinstance(rows, list):
        raise ValueError("日历必须是数组")
    for r in rows:
        if not isinstance(r, dict) or not isinstance(r.get("id"),str) or not isinstance(r.get("url"),str):
            raise ValueError("缺少来源或日历编号")
        key = (r["id"], date.fromisoformat(r["known"]))
        if key in seen or not key[0] or key[1].isoformat() != r["known"]:
            raise ValueError("事件编号与知悉日期必须唯一且使用标准日期")
        seen.add(key)
        url = urlsplit(r["url"])
        if url.scheme not in ("http", "https") or not url.hostname:
            raise ValueError("事件需附公开来源")
        if r.get("cancelled") is True:
            continue
        if (not isinstance(r["themes"], list) or not r["themes"]
                or date.fromisoformat(r["date"]).isoformat() != r["date"]
                or not all(isinstance(t, str) and t.strip() for t in
                           [r["title"],r["kind"],r["check"],*r["themes"]])):
            raise ValueError("事件日期、主题或验证内容缺失")
    return rows


def calendar(day, rows):
    """The known field is the first eligible close, not a guessed publication time."""
    asof = date.fromisoformat(day)
    current = {}
    for row in rows:
        if row["known"] > day:
            continue
        old = current.get(row["id"])
        if old and old["known"] == row["known"]:
            raise ValueError("同一事件同日存在多条修订")
        if not old or row["known"] > old["known"]:
            current[row["id"]] = row
    result = []
    for row in current.values():
        if row.get("cancelled"):
            continue
        left = (date.fromisoformat(row["date"]) - asof).days
        if -3 <= left <= 30:
            result.append(dict(row, days=left, status="待核实" if row.get("hint") else
                               "等待结果" if left <= 0 else "待发生"))
    return sorted(result, key=lambda e: (e["date"],e["id"]))


# News hints need both publication and first ingestion timestamps. They cannot promote a signal.
SCHEDULE = re.compile(r"(?:将于|定于|自)(20\d\d)年(\d{1,2})月(\d{1,2})日.{0,22}?(?:发布|召开|开幕|举办|实施|施行|招标|开标|举行|披露)")
ALIASES = {"网安": ("网络安全","数据安全"), "半导体设备": ("半导体材料设备",),
           "信创": ("信息技术应用创新",), "电网设备": ("输配电",)}


def hints(day, records, themes):
    if not records:
        return []
    stop = datetime.combine(date.fromisoformat(day),time(15),BJ_TZ)
    result = {}
    for record in records:
        try:
            stamp = datetime.fromisoformat(str(record["published_at"]))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=BJ_TZ)
            fetched = datetime.fromtimestamp(record["fetched_at"], BJ_TZ)
            if stamp > fetched or fetched > stop:
                continue
            text = re.sub(r"\s+", "", record["title"])[:160]
            if re.search("推迟|暂停|延期|取消|传闻|原定|或将|辟谣|未定",text):
                continue
            match = SCHEDULE.search(text)
            url = urlsplit(record["url"])
            if not match or url.scheme not in ("http","https") or not url.hostname:
                continue
            when = date(*map(int,match.groups()))
            names = sorted(n for n in themes if any(k in text for k in (n,*ALIASES.get(n,()))))
            if names and 0 < (when-stop.date()).days <= 30:
                result.setdefault((when,text), dict(id="news-"+str(record["id"]),themes=names,
                    known=fetched.date().isoformat(), date=when.isoformat(), title=text, kind="快讯",
                    check="核对原始公告和执行进度", url=record["url"],hint=True))
        except (KeyError, ValueError, TypeError, OverflowError, OSError):
            continue
    return list(result.values())
