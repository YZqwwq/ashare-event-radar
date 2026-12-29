"""Offline unit regressions. The dated real-data replay is checked against famila_test separately."""
import json
import tempfile
import unittest
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from radar import ladder, ladder_study, paper
from radar.analyzer import EventAnalyzer
from radar.db import RadarDB
from radar.service import RadarEngine
from radar.strategy import brief_context
from test_intent import A, B, C, WHEN, contexts, prices


def prepared(at=WHEN):
    rows = contexts()
    day = at.date().isoformat()
    for s in rows:
        s.update(price_day=day, turnover_pct=2, price=1.02)
        s["intraday"].update(trade_date=day, open_price=1.01, price_1000=1.02)
        s["basket"].update(quote_day=day, as_of=day)
        s["daily"] = [[(at - timedelta(days=24-i)).date().isoformat(), 0, 0, 1, 0, 1.2, 0, 0]
                      for i in range(25)]
        for row, v in zip(s["daily"][-3:], [1, 1.01, 1.02]):
            row[5:] = [v, 2, -1]
        s["observations"] = [dict(day=x[0], turnover_pct=2) for x in s["daily"][-6:-1]]
    return rows


def choose(book, **kw):
    f = dict(ladder.observe(prepared()[0], WHEN), day=book["day"])
    f.update(kw)
    facts = {A: f, B: dict(f, low_zone=False), C: dict(f, low_zone=False)}
    return ladder.decide(facts, book)


def step(book, px=1.02, **kw):
    _, order = choose(book, **kw)
    d = book["day"]
    day = "2026-12-%02d" % (int(d[-2:])+1)
    return ladder.settle(dict(book, pending=order), day, d, prices(px))


class LadderTests(unittest.TestCase):
    def setUp(self):
        self.start = dict(ladder.initial(), day="2026-12-01")

    def test_zone_and_early_cap_do_not_use_ma_or_current_history(self):
        s = prepared()[0]
        f = ladder.observe(s, WHEN, 1.)
        self.assertEqual((f["target"], f["cap"], f["low_zone"]), (1., 1.03, True))
        self.assertFalse(ladder.observe(s, WHEN, .98)["low_zone"])
        s.update(trend={"ma": {"5": -300, "10": 123}}, benchmark={}, crowded=True)
        self.assertEqual(f, ladder.observe(s, WHEN, 1.))
        with self.assertRaises(ValueError):
            ladder.observe(s, WHEN.replace(hour=14))
        s["observations"].append(dict(day=f["day"], turnover_pct=200))
        with self.assertRaises(ValueError):
            ladder.observe(s, WHEN)

    def test_three_slices_fees_price_bound_and_no_borrowing(self):
        a = step(self.start)
        self.assertEqual((a["units"], a["spent"], a["cash"]), (2900, 2959.48, 7040.52))
        self.assertEqual(a["fill"]["fee"], 1.48)
        self.assertIsNone(choose(a, floor=1.036)[1])
        self.assertIsNone(choose(a, support=False)[1])
        b = step(a, floor=1.01)
        self.assertIsNone(choose(b, up_pct=55)[1])
        c = step(b, px=1.03, up_pct=64)
        self.assertEqual([k["batches"] for k in (a, b, c)], [1, 2, 3])
        self.assertEqual(c["units"], 9600)
        self.assertGreaterEqual(c["cash"], 0)
        self.assertAlmostEqual(c["spent"] + c["cash"], 10000.)
        self.assertIsNone(choose(c)[1])
        self.assertEqual(a["batches"], 1)
        self.assertEqual(self.start, dict(ladder.initial(), day="2026-12-01"))

    def test_two_batch_cap_does_not_disable_exit(self):
        b = step(step(self.start), floor=1.01)
        views, order = choose(b, up_pct=80)
        self.assertEqual(order["batch"], 3)
        facts = {k: v["evidence"] for k, v in views.items()}
        self.assertIsNone(ladder.decide(facts, b, max_batches=2)[1])
        facts[A]["price"] = .90
        self.assertEqual(ladder.decide(facts, b, max_batches=2)[1]["side"], "卖")
        with self.assertRaises(ValueError):
            ladder.decide(facts, b, max_batches=4)

    def test_no_stale_or_missing_or_outside_execution(self):
        _, order = choose(self.start)
        prior = dict(self.start, pending=order)
        for day, px in [("2026-12-01", 1.1), ("2026-12-01", .99), ("2026-12-02", 1.02)]:
            book = ladder.settle(prior, "2026-12-03", day, prices(px))
            self.assertIsNone(book["fill"])
            self.assertTrue(book["note"])
        q = prices()
        del q[A]["1000"]
        self.assertIsNone(ladder.settle(prior, "2026-12-02", prior["day"], q)["fill"])
        with self.assertRaises(ValueError):
            ladder.settle(prior, prior["day"], "2026-11-30", prices())

    def test_sell_needs_a_stall_and_pressure_or_risk_then_wait(self):
        b = step(self.start)
        self.assertEqual(choose(b, upper=True, stall=True, high_turn=True)[1], None)
        self.assertEqual(choose(b, price=.92)[1]["reason"], "风险退出")
        self.assertEqual(choose(b, price=.99, prev=.98, weak=True)[1]["reason"], "风险退出")
        b.update(age=5)
        self.assertIsNone(choose(b, upper=True, stall=False, high_turn=True)[1])
        self.assertIsNone(choose(b, upper=True, stall=True)[1])
        self.assertEqual(choose(b, upper=True, stall=True, selling=True)[1]["side"], "卖")
        cash = step(b, px=1.2, upper=True, stall=True, high_turn=True)
        self.assertEqual(cash["fill"]["time"], "0930")
        self.assertEqual(cash["units"], 0)
        self.assertIsNone(choose(cash)[1])
        following = step(cash)
        self.assertIsNone(choose(following, price=1.19)[1])
        self.assertEqual(choose(following)[1]["batch"], 1)

    def test_averaging_down_cannot_lower_first_risk_boundary(self):
        b = step(self.start, px=1.06)
        added = step(b, px=1.00, floor=1.00)
        self.assertLess(added["spent"]/added["units"], b["anchor"]["first_cost"])
        self.assertEqual(choose(added, price=.965, weak=False)[1]["reason"], "风险退出")

    def test_institution_cutoff_conflicts_and_cumulative_reports(self):
        s = prepared()[0]
        row = dict(code="x", reason="日涨幅偏离值", net_wan=-20)
        s["board"] = dict(day=s["price_day"], rows=[
            row, row, dict(row, code="y", reason="连续三个交易日内累计"),
            dict(row, code="z"), dict(row, code="z", net_wan=120)])
        self.assertIsNone(ladder.observe(s, WHEN.replace(hour=19))["seats"])
        self.assertEqual(ladder.observe(s, WHEN)["seats"], dict(buy=0, sell=1))
        s["board"]["day"] = "2026-12-30"
        self.assertIsNone(ladder.observe(s, WHEN)["seats"])

    def test_first_fill_only_uses_next_session_and_ignores_future_news(self):
        day, later = "2026-12-29", "2026-12-30"
        rows = prepared()
        bundle = dict(inputs={day: rows}, prices={day: prices(1.02), later: prices(1.01)}, first=later)
        for s in rows:
            del s["observations"]
        # No turnover baseline, even a favorable price cannot produce a fill.
        self.assertIsNone(ladder_study.simulate(bundle)[0]["fill"])
        rows[0]["events"] = [{"known": later}]
        with self.assertRaises(ValueError):
            ladder_study.simulate(bundle)

    def test_future_prices_change_execution_only(self):
        days = [WHEN - timedelta(days=i) for i in range(4, -1, -1)]
        archive = {}
        for t in days[:-1]:
            rows = prepared(t)
            for s in rows:
                del s["observations"]
            archive[t.date().isoformat()] = rows
        last = days[-1].date().isoformat()
        bundle = dict(inputs=archive, prices={t.date().isoformat():prices(1.02) for t in days}, first=last)
        normal = ladder_study.simulate(bundle)[0]
        bundle["prices"][last] = prices(1.15)
        jumped = ladder_study.simulate(bundle)[0]
        self.assertEqual(normal["views"], jumped["views"])
        self.assertEqual(normal["plan"], jumped["plan"])
        self.assertIsNotNone(normal["fill"])
        self.assertIsNone(jumped["fill"])

    def test_reducing_the_batch_limit_cancels_a_pending_add(self):
        s = prepared()
        b = step(self.start)
        b["day"] = s[0]["daily"][-2][0]
        b["pending"] = choose(b, floor=1.01)[1]
        engine = SimpleNamespace(db=Mock(), watchlist={"max_batches": 1})
        engine.db.paper_before.return_value = b
        latest = paper.prepare(engine, WHEN, s, "deep")
        self.assertEqual(latest["units"], b["units"])
        self.assertIsNone(latest["pending"])
        self.assertIn("取消", latest["note"])

    def test_account_persistence_refresh_and_legacy_isolation_offline(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "offline-unit.db"
            db = RadarDB(path)
            engine = SimpleNamespace(db=db, watchlist={"rotation_policy": ladder.POLICY})
            model = EventAnalyzer(SimpleNamespace(openai_api_key="test", daily_ai_limit=10,
                                                  openai_model="fixture"), db)
            at = WHEN - timedelta(days=1)
            s = prepared(at)
            book = paper.prepare(engine, at, s, "deep")
            self.assertEqual(book["pending"]["code"], A)
            self.assertNotIn("5", brief_context(s[0], True)["trend"]["ma"])
            self.assertNotIn("10", brief_context(s[0], True)["benchmark"]["ma"])
            votes = {c: dict(short=dict(action="低位试仓" if c == A else "继续观察"),
                             medium=dict(action="继续观察"), long=dict(action="持续跟踪"), review="核对")
                     for c in ladder.CODES}
            for item in votes.values():
                for k in ("short", "medium", "long"):
                    item[k].update(reason="复核价格", trigger="等待收盘")
            model._call_openai = Mock(return_value=(json.dumps(votes), dict(prompt_tokens=1, completion_tokens=1)))
            with patch("radar.intent.analyze", side_effect=AssertionError):
                rows = model.synthesize_etf_judgments(at, s, "deep")["judgments"]
            paper.finalize(s, rows, book)
            self.assertIsNotNone(book["pending"])
            def save(at, s, rows):
                db.save_etf_judgments(at.date().isoformat(), "21:00", "", rows, mode="deep",
                                      snapshots={x["code"]: x for x in s}, as_of=at.isoformat())
            save(at, s, rows)
            db.close()
            db = engine.db = RadarDB(path)
            self.addCleanup(db.close)
            s = prepared()
            book = paper.prepare(engine, WHEN, s, "deep")
            self.assertEqual(book["units"], 2900)
            model.can_call_ai = lambda: False
            rows = model.synthesize_etf_judgments(WHEN, s, "deep")["judgments"]
            paper.finalize(s, rows, book)
            self.assertIsNone(book["pending"])
            self.assertNotIn(rows[0]["stance"], ladder.BUY)
            save(WHEN, s, rows)
            self.assertEqual(db.get_etf_judgments()[0]["research"]["ladder"]["account"], book)
            again = prepared()
            again[0]["intraday"]["price_1000"] = .81
            updated = paper.prepare(engine, WHEN + timedelta(hours=1), again, "deep")
            self.assertEqual(updated["units"], 2900)
            self.assertEqual(updated["age"], 1)
            self.assertEqual(updated["fill"], book["fill"])
            self.assertIsNone(paper.prepare(engine, WHEN, prepared(), "quick"))

    def test_engine_incomplete_ai_and_missing_close_never_invent_a_buy(self):
        from threading import Lock
        db = Mock()
        db.paper_before.return_value = None
        db.get_ai_calls_today.return_value = 0
        model = EventAnalyzer(SimpleNamespace(openai_api_key="test", daily_ai_limit=10, openai_model="fixture"), db)
        model._call_openai = Mock(return_value=(json.dumps({A: dict(short=dict(action="低位试仓"))}),
                                                dict(prompt_tokens=2, completion_tokens=1)))
        engine = SimpleNamespace(db=db, analyzer=model, watchlist={"rotation_policy": ladder.POLICY},
                                 _judging=Lock(), _inputs=lambda: ({}, WHEN, {}, {}), judgments=lambda: [])
        with patch("radar.service.evidence", return_value=prepared()), patch("radar.intent.enrich"):
            RadarEngine.run_etf_judgments(engine, mode="deep")
        rows = db.save_etf_judgments.call_args.args[3]
        self.assertIsNone(rows[0]["research"]["ladder"]["account"]["pending"])
        self.assertEqual(rows[0]["stance"], "继续观察")
        self.assertNotIn("模拟第", rows[0]["next_trigger"])
        bad = deepcopy(prepared())
        bad[2]["basket"]["quote_day"] = "2026-12-30"
        with self.assertLogs("radar.paper", level="WARNING"):
            self.assertIsNone(paper.prepare(engine, WHEN, bad, "deep"))
