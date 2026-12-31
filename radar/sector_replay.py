"""Stream one closed session at a time. This module performs no network or news reads."""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

from . import outlook, expectations, opportunities, market_review, breadth_feeds, panorama, cycle_replay, points, sectors, tracking
from .config import BJ_TZ, ROOT_DIR


def lagged(raw):
    last = None
    for row in raw:
        now = row.get("tape", {})
        if now and now.get("day") != row["day"]:
            raise ValueError("市场记录日期不符")
        past = last.get("tape", {}) if last else {}
        yield dict(close_stats={k:now[k] for k in breadth_feeds.CLOSE if k in now},
                   released={k:past[k] for k in breadth_feeds.DELAYED if k in past},
                   day=row["day"], funds=row["funds"], benchmark=row["benchmark"],
                   prior=last["disclosure"] if last else {}, through=last["day"] if last else None)
        last = row


def series(history, code):
    return [dict(d["funds"][code], code=code, day=d["day"], benchmark=d["benchmark"])
            for d in history[-22:] if code in d["funds"]]


def evaluate(history, report, groups, code, previous):
    day = report["day"]
    rows = series(history, code)
    if len(rows) < 22 or any(r.get("invalid") for r in rows):
        return dict(day=day, code=code, gap=True)
    at = datetime.fromisoformat(day + "T15:00:00").replace(tzinfo=BJ_TZ)
    packet = cycle_replay._context(code, rows, at, ())
    if previous and previous["day"] == report["through"] and previous.get("state"):
        packet["observations"][-1].update(cycle_code=code, cycle_state=previous["state"])
    packet["sector_context"] = tracking.evidence(code, history, report, groups, (previous or {}).get("tracking"))
    points.prepare(packet, at)
    p = packet["points"]
    if "cycle" not in p:
        return dict(day=day, code=code, gap=True)
    return dict(code=code, day=day, close=packet["price"], action=p["action"], reason=p["reason"],
                buy="考虑买入" in p["allowed"], sell="考虑卖出" in p["allowed"],
                state=p["cycle"]["state"], tracking=p.get("tracking"), trigger=p["trigger"],
                covered=packet["basket"].get("covered"), spread=p["spread"], continued=p["continued"])


def replay(frames, watch, groups=None, *, memory=None, events=(), saved_plans=None, saved_outlooks=None):
    groups = groups or sectors.universe()
    history, reports, last = [], [], {}
    forecast = outlook.Outlook()
    for frame in frames:
        sectors.append_close(history, frame)
        if len(history) < 22:
            continue
        report = sectors.scan(history, groups, reports)
        archived = (memory or {}).get(report["day"])
        if archived:
            if (archived["summary"]["day"],archived["summary"]["through"])!=(report["day"],report["through"]):
                raise ValueError("历史市场判断日期不符")
            report["panorama"] = archived
        elif frame.get("close_stats") or frame.get("released"):
            report["panorama"] = panorama.scan(history, report, reports)
            panel = report["panorama"]
            panel["public"] = market_review.levels(history)
            panel["verified"] = list(market_review.matured(reports+[report]))
            panel["updates"] = panorama.revisit(panel, reports)
            panorama.feedback(panel, reports)
        plan = (saved_plans or {}).get(report["day"])
        if plan is not None:
            if (plan["day"], plan["through"]) != (report["day"], report["through"]):
                raise ValueError("观察名单日期不符")
            report["opportunities"] = plan
        else:
            report["opportunities"] = opportunities.scan(history, report, reports, events)
        report['outlook'] = forecast.step(report, (saved_outlooks or {}).get(report['day']))
        last = {code: evaluate(history, report, groups, code, last.get(code)) for code in watch}
        report["etfs"] = last
        reports.append(report)
        yield report
        history = history[-22:]
        reports = reports[-22:]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--calendar", type=Path, help="可选的已封存预期日历，默认不读取任何消息")
    args = parser.parse_args()
    events = expectations.read(args.calendar) if args.calendar else ()
    watch = [x["code"] for x in json.loads((ROOT_DIR/"config/watchlist.json").read_text())["etfs"]]
    rows = json.loads(args.archive.read_text())
    for result in replay(lagged(d for d in rows if d["day"] <= args.end), watch, events=events):
        if result["day"] >= args.start:
            print(json.dumps(result, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
