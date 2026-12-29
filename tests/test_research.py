"""Offline checks for historical cutoffs, same-time volume and constrained advice."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from radar import feeds
from radar.analyzer import EventAnalyzer
from radar.config import BJ_TZ
from radar.db import RadarDB
from radar.market import DailyBar, LiveQuote, MarketClient
from radar.pipeline import check_now, stale_reason, unchanged_horizons
from radar.research import (
    analogs,
    completed,
    first_open,
    history_path,
    known_at,
    outcomes,
    reaction_profile,
    related,
    strength,
    style,
    trends,
)
from radar.strategy import candidates, decide, response_schema, signature

AT = datetime(2026, 12, 29, 10, 0, tzinfo=BJ_TZ)
CODE = "588170"
CFG = dict(code=CODE, name="测试", symbol="sh588170", theme="半导体")


def bars(n=200, end=AT):
    d = end
    items = []
    while len(items) < n:
        d -= timedelta(days=1)
        if d.weekday() >= 5:
            continue
        c = 100 + (n - len(items)) * 0.1
        items.append(DailyBar(d.date().isoformat(), c - 0.08, c, c + 0.3, c - 0.1, 1000))
    return items[::-1]


def payload():
    series = bars()
    t = trends(series, series)
    return dict(
        code=CODE,
        current=True,
        usable=True,
        crowded=False,
        trend=t,
        benchmark=t,
        events=[],
        basket=dict(
            up=18, down=2, covered=20, median_positive_pe=23, earnings=dict(profit_yoy=10, revenue_yoy=9)
        ),
        intraday=dict(verdict="走通", volume_basis="同期", reason="价量改善"),
        recent=[],
        flows=[],
        overseas=[],
        similar=[],
        reaction={},
        analogs={},
        price_day=series[-1].date,
        units_change=None,
        data_note="",
        premium_pct=None,
        daily=history_path(series, series),
        event_history=[],
        history={},
        mode="deep",
    )


class ResearchTests(unittest.TestCase):
    def test_complete_days_only_and_missing_hours(self):
        b = bars()
        today = DailyBar("2026-12-29", 4, 5, 6, 3, 1)
        self.assertEqual(completed(b + [today], AT), b)
        self.assertEqual(completed(b + [today], AT.replace(hour=15))[-1], today)
        self.assertEqual(known_at({"published_at": "2026-12-29", "fetched_at": AT.timestamp()}), AT)
        self.assertEqual(known_at({"published_at": "2026-12-29"}).hour, 23)
        dates = ["2026-12-25", "2026-12-28", "2026-12-29", "2026-12-30"]
        self.assertEqual(first_open(dates, AT.replace(hour=9, minute=29)), 2)
        self.assertEqual(first_open(dates, AT.replace(hour=9, minute=30)), 3)
        self.assertEqual(first_open(dates, AT.replace(day=26)), 1)
        self.assertFalse(outcomes(b, AT))

    def test_filter_by_etf_first_seen_time_and_publication(self):
        e = dict(
            fetched_at=AT.timestamp(),
            news_title="a",
            severity="中",
            etf_impacts_json=[dict(code=CODE, direction="偏多")],
        )
        self.assertEqual(len(related([e, e], CODE, AT, 72)), 1)
        for ev in [
            dict(e, published_at="2026-12-30"),
            dict(e, created_at=AT.timestamp() + 1),
            dict(e, severity="低"),
            dict(e, fetched_at=AT.timestamp() - 73 * 3600),
            dict(e, etf_impacts_json=[{}]),
        ]:
            self.assertFalse(related([ev], CODE, AT, 72))

    def test_relative_strength_and_reaction_dedup(self):
        b = bars()
        result = strength([(3, 2), (-1, -3), (5, 0)], 3)
        self.assertEqual((result["up_excess"], result["down_excess"]), (1, 2))
        e = dict(known=b[-11].date + "T15:01:00+08:00", direction="偏多", title="event")
        r = reaction_profile([e, e], b, b)
        self.assertEqual(r["summary"]["偏多"]["n"], 1)
        self.assertIsNone(r["summary"]["偏多"]["up_pct"])
        self.assertEqual(r["cases"][0]["first"], b[-10].date)
        self.assertEqual(r["cases"][0]["excess"], 0)
        self.assertIn("10", r["cases"][0])
        self.assertNotIn("10", outcomes(b, AT.replace(day=25)))
        self.assertEqual(len(history_path(b, b)), 90)
        self.assertEqual(trends(b, b)["phase"], "持续上行")

    def test_mixed_news_has_one_session_and_no_directional_vote(self):
        b = bars()
        good = dict(known=b[-10].date + "T16:00:00+08:00", direction="偏多", title="利好")
        bad = dict(known=b[-9].date + "T08:00:00+08:00", direction="偏空", title="利空")
        for group in ([good, bad, bad], [bad, good, good]):
            result = reaction_profile(group, b, b)
            self.assertEqual(len(result["cases"]), 1)
            self.assertEqual(result["summary"]["混合"]["n"], 1)
            for key in ("偏多", "偏空"):
                self.assertEqual(result["summary"][key]["n"], 0)
            self.assertIn("利空", result["cases"][0]["title"])
            self.assertIn("利好", result["cases"][0]["title"])

    def test_analogs_are_past_and_exclude_unripe_returns(self):
        b = bars()
        self.assertFalse(analogs(b[:60], b))
        a = analogs(b, b)
        self.assertGreaterEqual(a["n"], 10)
        self.assertTrue(all(x["date"] < b[-6].date for x in a["examples"]))
        self.assertEqual(a["positive_pct"], 100)

    def test_playbook_does_not_mix_categories_or_publish_tiny_win_rate(self):
        m = MarketClient()
        series = bars(200, AT.replace(year=2023))
        m.fetch_daily_bars = Mock(return_value=series)
        item = dict(id="a", category="a", date=series[10].date, title="b", stage="c", themes=[CODE])
        watch = dict(etfs=[CFG])
        self.assertFalse(m.evaluate_playbook_history(watch, [item], "b")["cases"])
        x = m.evaluate_playbook_history(watch, [item], "a")
        self.assertEqual(x["cases"][0]["metrics"][CODE]["trade_date"], series[11].date)
        self.assertIsNone(x["summary_by_etf"][CODE]["t1_win_rate_pct"])

    def test_quote_and_minute_freshness_and_no_estimated_confirmation(self):
        market = Mock()
        q = LiveQuote(CFG["symbol"], CODE, "测试", 102, 100, 101, 102, 101, 2, 15000, 1, "20261229100000")
        p = dict(price_day="2026-12-29", quote_time=q.updated_at, avg_vol_5d=1000)
        market.fetch_intraday_minutes.return_value = dict(
            trade_date=p["price_day"], points=[dict(price=102, vwap=101, cum_vol=1200, time="1000")]
        )
        with patch("radar.feeds.same_time", return_value=(1000, 4)):
            chk, _ = check_now(market, CFG, q, p, AT, {})
            self.assertEqual((chk["vol_ratio"], chk["verdict"]), (1.2, "走通"))
        with patch("radar.feeds.same_time", return_value=(None, 1)):
            chk, _ = check_now(market, CFG, q, p, AT, {})
            self.assertNotEqual(chk["verdict"], "走通")
        for when in [AT.replace(hour=8), AT.replace(minute=6), AT.replace(day=30)]:
            self.assertIsNone(check_now(market, CFG, q, p, when, {})[0])
        self.assertTrue(stale_reason(dict(as_of=AT.isoformat()), AT.replace(minute=31)))
        self.assertFalse(stale_reason(dict(as_of=AT.isoformat()), AT))

    def test_basket_filter_and_old_report_cutoff(self):
        members = [dict(stockCode=str(600000 + i), shareNumber=i) for i in range(11)]
        day = "2026-12-29"
        data = dict(
            baseInfoContent=[dict(label="基金代码", value=CODE), dict(label="最新公告日期", value=day)],
            stockResponseList=members,
        )
        d, stocks = feeds.parse_pcf(CODE, json.dumps(dict(data=data)).encode())
        self.assertEqual((d, len(stocks)), (day, 10))
        market = Mock()
        market.fetch_quotes.return_value = {}
        with patch("radar.feeds.creation_basket", return_value=(d, stocks)):
            self.assertNotIn("up", feeds.breadth(market, CODE, day))
        rows = [
            dict(NOTICE_DATE=day, SECURITY_CODE=s[2:], REPORTDATE="2026-09-30", YSTZ=1, SJLTZ=2) for s in stocks
        ]
        with patch("radar.feeds.read", return_value=json.dumps(dict(result=dict(data=rows))).encode()):
            self.assertIsNone(feeds.earnings.__wrapped__(tuple(s[2:] for s in stocks), day))

    def test_overnight_match_excludes_us_future(self):
        b = bars()
        closes = {x.date: x.close for x in b}
        closes["2026-12-29"] = 5000
        with patch("radar.feeds.us_closes", return_value=closes):
            r = feeds.transmission("usTSM", b, "2026-12-29")
        self.assertEqual(r["through"], b[-1].date)
        self.assertEqual(r["n"], 60)
        self.assertLess(r["us_5d"], 1)

    def test_strategy_independent_gates_and_current_facts(self):
        ctx = payload()
        self.assertNotIn("考虑买入", candidates(ctx)["horizons"]["short"]["allowed"])
        ctx.update(current=False, data_note="没有当日数据", basket={})
        rules = candidates(ctx)
        unsafe = dict(action="考虑买入", reason="国家队", trigger="满仓")
        res = decide(ctx, rules, {"short": unsafe, "long": unsafe, "review": "机构进场"})
        self.assertEqual(res["stance"], "等待确认")
        self.assertFalse(res["research"]["review"])
        self.assertEqual(res["horizons"]["long"]["action"], "证据不足")
        self.assertEqual(
            response_schema({CODE: rules})["properties"][CODE]["properties"]["long"]["properties"]["action"][
                "enum"
            ],
            ["证据不足"],
        )
        self.assertIn("少数成分股拉动", style({}, None, dict(up=1, down=8, covered=10, basket_pct=1), None))

    def test_quick_inherits_valid_deep_until_evidence_changes(self):
        ctx = payload()
        r = decide(
            ctx, candidates(ctx), {"long": dict(action="考虑配置", reason="盈利改善", trigger="盈利下行")}
        )
        prev = dict(as_of=AT.isoformat(), research=r["research"], horizons=r["horizons"])

        def same():
            return unchanged_horizons(prev, ctx["trend"], ctx["benchmark"], ctx["basket"], ctx["events"])

        self.assertEqual(set(same()), {"long", "medium"})
        ctx.update(last_research=dict(prev, unchanged=same()), mode="quick")
        after = decide(ctx, candidates(ctx), {"long": dict(action="持续跟踪")})
        self.assertEqual(after["horizons"]["long"]["action"], "考虑配置")
        newer = dict(ctx["basket"], earnings=dict(profit_yoy=-3, revenue_yoy=9))
        ctx.update(basket=newer)
        self.assertNotIn("long", same())
        self.assertNotIn("考虑配置", candidates(ctx)["horizons"]["long"]["allowed"])

    def test_ai_invalid_single_horizon_and_budget_fallback(self):
        db = Mock()
        db.get_ai_calls_today.return_value = 0
        a = EventAnalyzer(SimpleNamespace(openai_api_key="x", openai_model="model", daily_ai_limit=1), db)
        a._call_openai = Mock(
            return_value=(
                json.dumps(
                    {CODE: dict(short=dict(action="继续观察", reason="观察"), long=dict(action="满仓"))}
                ),
                dict(prompt_tokens=30, completion_tokens=10),
            )
        )
        x = a.synthesize_etf_judgments(AT, [payload()], "quick")["judgments"][0]
        self.assertEqual(x["stance"], "继续观察")
        self.assertTrue(x["partial_fallback"])
        self.assertNotIn("daily", json.loads(a._call_openai.call_args.args[1])["etfs"][0])
        db.get_ai_calls_today.return_value = 1
        x = a.synthesize_etf_judgments(AT, [payload()], "deep")["judgments"][0]
        self.assertEqual(x["engine"], "rule-fallback")
        a._call_openai.assert_called_once()

    def test_completed_minute_excludes_partial_bar(self):
        pts = [dict(time="1000"), dict(time="1001")]
        self.assertEqual(feeds.finished_points(pts, "10:00"), pts[:1])

    def test_ledger_restart_stale_write_and_maturity(self):
        ctx = payload()
        sig = signature(ctx["trend"], None)
        snapshot = {CODE: dict(price=100, signature=sig, price_day="2026-12-29", units=10)}
        r = decide(ctx, candidates(ctx), {})
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "test.db"
            db = RadarDB(path)
            db.save_etf_judgments(
                "2026-12-29", "10:00", "", [r], mode="deep", snapshots=snapshot, as_of=AT.isoformat()
            )
            db.save_etf_judgments(
                "2026-12-29", "09:00", "", [r], snapshots=snapshot, as_of=AT.replace(hour=9).isoformat()
            )
            db.close()
            db = RadarDB(path)
            try:
                self.assertEqual(db.get_etf_judgments()[0]["checkpoint"], "10:00")
                self.assertFalse(db.memory(CODE, AT, sig)["recent"])
                self.assertFalse(db.memory("159050", AT + timedelta(days=1), sig)["recent"])
                later = AT + timedelta(days=20)
                daily = bars(200, later)
                db.settle(CODE, daily, AT + timedelta(days=1))
                self.assertFalse(db.memory(CODE, later, sig)["similar"])
                db.settle(CODE, daily, later)
                x = db.memory(CODE, later, sig)
                self.assertEqual(len(x["recent"]), 1)
                self.assertEqual(x["deep"]["horizons"], r["horizons"])
                self.assertEqual(len(x["similar"]), 1)
                self.assertNotIn("20", x["similar"][0]["realized"])
                self.assertFalse(db.memory(CODE, AT + timedelta(days=1), sig)["recent"][0]["realized"])
                for i in range(70):
                    now = later + timedelta(minutes=i)
                    db.save_etf_judgments(
                        now.date().isoformat(),
                        now.strftime("%H:%M"),
                        "",
                        [r],
                        snapshots=snapshot,
                        as_of=now.isoformat(),
                    )
                then = later + timedelta(hours=2)
                self.assertEqual(
                    db.memory(CODE, then, limit=2, include_milestones=True)["recent"][-1]["as_of"],
                    AT.isoformat(),
                )
                self.assertEqual(db.memory(CODE, then, sig)["similar"][0]["as_of"], AT.isoformat())
            finally:
                db.close()
