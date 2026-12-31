"""Single-writer, atomic close archive. Collection never changes UI focus or calls a model."""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timedelta
from uuid import uuid4

from . import expectations, sector_data, sector_replay, sectors, tracking
from .config import BJ_TZ

log = logging.getLogger("ashare_radar.sectors")


class SectorBook:
    def __init__(self, data_dir, watch, *, news_reader=None):
        self.news_reader = news_reader
        self.calendar_path = data_dir/"expectations.json"
        self.path = data_dir/"sector-closes.json"
        self.watch = tuple(watch)
        self.groups = sectors.universe()
        self.lock = threading.Lock()
        self.state = ([], [], {})
        self.load_failed = False
        if self.path.exists():
            try:
                self.state = self.build(json.loads(self.path.read_text(encoding="utf-8")))
            except (OSError, ValueError, KeyError, TypeError):
                self.load_failed = True
                log.exception("Sector archive unavailable, retaining original file")

    def build(self, data):
        memory = {r["day"]: r["market_log"] for r in data if r.get("market_log")}
        saved = {r["day"]:r["plan_log"] for r in data if r.get("plan_log")}
        outlooks = {r["day"]:r["outlook_log"] for r in data if r.get("outlook_log")}
        events = expectations.read()
        if self.calendar_path.is_file():
            try:
                revisions = expectations.read(self.calendar_path)
                if {(x["id"],x["known"]) for x in events} & {(x["id"],x["known"]) for x in revisions}:
                    raise ValueError("本地日历与原日程同日冲突")
                events.extend(revisions)
            except (KeyError, OSError, TypeError, ValueError):
                log.exception("Skipping invalid calendar overrides")
        if data and self.news_reader:
            day = data[-1]["day"]
            cutoff = datetime.fromisoformat(day+"T15:00:00").replace(tzinfo=BJ_TZ)
            try:
                names = [n for n,(category,_) in self.groups.items() if category!="宽基"]
                events.extend(expectations.hints(day, self.news_reader(cutoff.timestamp()), names))
            except Exception:
                log.exception("Calendar news unavailable, using scheduled events only")
        reports = list(sector_replay.replay(sector_replay.lagged(data), self.watch, self.groups,
                                           memory=memory, events=events, saved_plans=saved, saved_outlooks=outlooks))
        latest = dict(reports[-1], followups=sectors.followups(reports)) if reports else {}
        if latest:
            latest["quality"] = dict(
                funds=len(data[-1]["funds"]), days=len(data),
                directions=sum("returns" in v for v in latest["items"].values()),
                missing=[c for c, v in latest["etfs"].items() if v.get("gap") or v["spread"] is None],
                financing=[c for c in self.watch if not data[-2]["disclosure"].get(c, {}).get("financing")])
        return data, reports, latest

    def overview(self):
        return self.state[2]

    def refresh(self, at, first=None):
        at = at.astimezone(BJ_TZ)
        last = at.date() - timedelta(days=int(at.strftime("%H:%M") < "15:01"))
        with self.lock:
            if self.load_failed:
                raise ValueError("归档无法读取，保留原文件")
            old = [r for r in self.state[0] if r["day"] <= last.isoformat()]
            start = first or min((last-timedelta(days=75)).isoformat(), old[-1]["day"] if old else last.isoformat())
            data = sector_data.collect(start, last.isoformat(), self.watch, old)
            if len(data) < 22 or not data[-1]["funds"]:
                raise ValueError("行情不足，保留上次完整记录")
            data = [dict(d) for d in data]
            if self.state[0] and self.state[0][-1]["day"] > data[-1]["day"]:
                raise ValueError("不能回退归档日期")
            # Seal the last observed view once the next session arrives. Late revisions must not
            # silently replace yesterday's actual forecast. Offline replay ignores the diary.
            previous = {r["day"]:r["panorama"] for r in self.state[1] if "panorama" in r}
            plans = {r["day"]:r for r in self.state[1] if "panorama" in r}
            for r in data[:-1]:
                if r["day"] in plans:
                    r["plan_log"] = plans[r["day"]]["opportunities"]
                    r["outlook_log"] = plans[r["day"]]["outlook"]
                if r["day"] in previous:
                    r["market_log"] = previous[r["day"]]
            updated = self.build(data)
            if not updated[2]["quality"]["directions"]:
                raise ValueError("没有可用方向，保留旧归档")
            views = {r["day"]:r["panorama"] for r in updated[1] if "panorama" in r}
            plans = {r["day"]:r for r in updated[1] if "panorama" in r}
            for r in data[:-1]:
                if r["day"] in plans:
                    r["plan_log"] = plans[r["day"]]["opportunities"]
                    r["outlook_log"] = plans[r["day"]]["outlook"]
                if r["day"] in views:
                    r["market_log"] = views[r["day"]]
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix("."+uuid4().hex+".tmp")
            try:
                temp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf-8")
                os.replace(temp, self.path)
            finally:
                temp.unlink(missing_ok=True)
            self.state = updated
            return updated[2]

    def attach(self, packet, at):
        data, reports, latest = self.state
        day = at.astimezone(BJ_TZ).date().isoformat()
        code = packet["code"]
        path = packet.get("daily", [])
        if not latest or code not in self.watch or not path or not packet.get("current"):
            return
        # On intraday requests only fill past observations. Never borrow a later close.
        days = {r[0] for r in path if r[0] < day}
        previous = {r["day"]:r for r in packet.get("observations", []) if r.get("day") in days}
        archived = {r["day"]:r["etfs"].get(code, {}) for r in reports[-13:] if r["day"] < day}
        for before, row in zip(data[-13:-1], data[-12:]):
            d = row["day"]
            if d not in days:
                continue
            bar = row["funds"].get(code, {})
            basket = bar.get("basket", {})
            if not bar or basket.get("as_of") != d or basket.get("quote_day") != d:
                continue
            obs = dict(basket, day=d)
            units = before["disclosure"].get(code, {}).get("units")
            if units:
                obs["turnover_pct"] = round(bar["volume"]*10000/units, 3)
            if archived.get(d, {}).get("state"):
                obs.update(cycle_state=archived[d]["state"], cycle_code=code)
            previous[d] = {**obs, **{k:v for k,v in previous.get(d, {}).items() if v is not None}}
        packet["observations"] = [previous[d] for d in sorted(previous)[-10:]]
        if (latest["day"] != day or at.hour < 15 or len(path) < 21 or path[-1][0] != day or
                [d[0] for d in path[-21:]] != [r["day"] for r in data[-21:]]):
            return
        history = []
        for frame in sector_replay.lagged(data[-24:]):
            sectors.append_close(history, frame)
        rows = sector_replay.series(history, code)
        if len(rows) != 22 or rows[-1]["close"] != packet.get("price") or any(r.get("invalid") for r in rows):
            return
        # Only dated, matching evidence can repair a missing endpoint in the live packet.
        live = packet.get("basket") or {}
        if (live.get("up") is None or live.get("as_of") != day or live.get("quote_day") != day) and rows[-1].get("basket"):
            packet["basket"] = rows[-1]["basket"]
        funds = {r["day"]: r for r in rows[:-1]}
        for f in packet.get("cycle_funds", []):
            if f["code"] == code and f["day"] in funds:
                funds[f["day"]].update({k:f[k] for k in ("units","financing") if f.get(k)})
        packet["cycle_funds"] = list(funds.values())
        units = rows[-2].get("units")
        if units:
            packet["turnover_pct"] = round(rows[-1]["volume"]*10000/units, 3)
        prior = archived.get(latest["through"], {}).get("tracking")
        packet["sector_context"] = tracking.evidence(code, history, latest, self.groups, prior)

    def run(self, stop):
        completed = None
        while not stop.is_set():
            now = datetime.now(BJ_TZ)
            slot = (now.date(), now.strftime("%H:%M") >= "15:01", now.hour >= 17, now.hour >= 20)
            if completed != slot and (completed is None or now.weekday() < 5):
                try:
                    result = self.refresh(now)
                    completed = slot
                    log.info("Sector closes %s %s", result["day"], result["quality"])
                except Exception:
                    log.exception("Sector collection incomplete")
            stop.wait(60 if completed == slot else 600)
