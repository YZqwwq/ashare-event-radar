"""Offline fixtures only. Historical acceptance runs separately against famila_test."""
import json
import tempfile
import unittest
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from radar import intent
from radar.analyzer import EventAnalyzer
from radar.db import RadarDB
from radar.rotation import Account, CASH, CODES, Costs, replay
from radar.strategy import candidates, decide, signature
from test_research import AT, payload

WHEN = AT.replace(hour=21)
DAY = WHEN.date().isoformat()
A, B, C = CODES


def contexts():
    funds = []
    for c in CODES:
        p = payload()
        p.update(code=c, price_day=DAY, name=c, price=1, members=["002338"])
        p["basket"].update(as_of=DAY, quote_day=DAY, total=20)
        p["trend"]["as_of"] = p["benchmark"]["as_of"] = DAY
        p["intraday"].update(trade_date=DAY, checkpoint="15:00")
        p["daily"].append([DAY, 0.1, 0.1, 1, 1, 1, 1, 1])
        for offset, row in enumerate(reversed(p["daily"])):
            row[5] = 1 - 0.001 * offset
        funds.append(p)
    return funds


def plan(code=A, held="跟随首选"):
    return dict(target=code, leader=B, rotation="等待扩散",
                ideas={c: dict(phase="持续布局", driver="板块共振", thesis="普涨", counter="量能不足", test="回落会否扩散",
                               direction="涨", revision="待验证", held=held) for c in CODES})


def prices(px=1):
    return {c: {"open": px, "1000": px, "close": px} for c in CODES}


class IntentTests(unittest.TestCase):
    def test_time_gates_before_model_and_replay(self):
        ctx = contexts()
        past = (WHEN - timedelta(days=1)).isoformat()
        future = (WHEN + timedelta(minutes=1)).isoformat()
        ctx[0].update(events=[dict(known=t, title=t) for t in (past, future)],
                      notices=[dict(known=future, title="泄漏")],
                      intent_history=[intent.previous(dict(plan()["ideas"][A], target=A), t, 1) for t in (past, future, WHEN.isoformat())],
                      overseas=[dict(updated_at=future, history={"through": DAY})])
        data = intent.packet(WHEN, ctx)
        f = data["funds"][A]
        self.assertEqual([x["known"] for x in f["events"]], [past])
        self.assertEqual(len(f["previous"]), 1)
        self.assertNotIn("泄漏", json.dumps(data, ensure_ascii=False))
        self.assertFalse(f["foreign"])
        f["notices"].append({"known": future})
        model = Mock()
        with self.assertRaises(ValueError):
            intent.infer(model, data)
        model._call_openai.assert_not_called()
        with self.assertRaises(ValueError):
            replay({DAY: {"facts": data}}, {DAY: prices(), "2026-12-30": prices()})

    def test_disclosure_day_and_original_timestamp(self):
        r = dict(codes=["002338"], day=DAY, id=1, title="公告", display=DAY+" 21:05:00:100")
        self.assertEqual(intent.notices([r], r["codes"], WHEN), [])
        r["display"] = DAY+" 19:00:00:100"
        self.assertEqual(len(intent.notices([r, r], r["codes"], WHEN)), 1)
        self.assertFalse(intent.notices([dict(r, day="2026-12-30")], r["codes"], WHEN))

    def test_seats_projected_per_stock_and_interval(self):
        r = dict(SECURITY_CODE="002338", SECURITY_NAME_ABBR="测试", NET_BUY_AMT=11500,
                 EXPLANATION="单日", TRADE_DATE=DAY)
        rows = [r, r, dict(r, TRADE_DATE="2026-12-30"), dict(r, EXPLANATION="三日"),
                dict(r, SECURITY_CODE="002339")]
        result = intent.seats(rows, ["002338"], DAY)
        self.assertEqual(len(result["rows"]), 2)
        self.assertEqual(result["rows"][0]["net_wan"], 1.15)
        ctx = contexts()
        ctx[0]["board"] = result
        self.assertIsNone(intent.packet(WHEN.replace(hour=16), ctx)["funds"][A]["board"])
        p = plan()
        p["ideas"][B]["driver"] = p["ideas"][A]["driver"] = intent.DRIVERS[0]
        p = intent.validate(p, intent.packet(WHEN, ctx))
        self.assertEqual(p["ideas"][A]["driver"], intent.DRIVERS[0])
        self.assertEqual(p["ideas"][B]["driver"], "证据不足")

    def test_missing_and_future_market_data_fail_closed(self):
        ctx = contexts()
        ctx[0]["current"] = False
        with self.assertRaises(ValueError):
            intent.packet(WHEN, ctx)
        ctx = contexts()
        ctx[0]["daily"][-1][0] = "2026-12-30"
        with self.assertRaises(ValueError):
            intent.packet(WHEN, ctx)
        with self.assertRaises(ValueError):
            intent.packet(WHEN, contexts()[1:])
        with self.assertRaises(ValueError):
            intent.validate(plan("XXXX"), intent.packet(WHEN, contexts()))

    def test_ai_first_and_shared_budget(self):
        db = Mock()
        db.get_ai_calls_today.side_effect = [0, 1]
        model = EventAnalyzer(SimpleNamespace(openai_api_key="x", openai_model="m", daily_ai_limit=1), db)
        model._call_openai = Mock(return_value=(json.dumps(plan(B)), dict(prompt_tokens=40, completion_tokens=10)))
        inputs = contexts()
        # Supply a complete, dated turnover baseline for the requested ETF.
        inputs[1]["turnover_pct"] = 3
        inputs[1]["basket"].update(member_turnover_pct=2, turnover_covered=20,
                                   outside_up=13, outside_total=15)
        inputs[1]["observations"] = [
            dict(day=r[0], covered=20, total=20, up=16, down=4, turnover_pct=3)
            for r in inputs[1]["daily"][-6:-1]
        ]
        for bar in inputs[1]["daily"][-5:]:
            bar[1], bar[4] = .1, -.1
        result = model.synthesize_etf_judgments(WHEN, inputs, "deep")
        self.assertEqual(len(result["judgments"]), 3)
        for row in result["judgments"]:
            self.assertEqual(row["research"]["intent"]["target"], B)
        db.record_ai_usage.assert_called_once_with(40, 10)
        model._call_openai.assert_called_once()
        self.assertNotIn("rules", model._call_openai.call_args.args[1])

    def test_different_days_only_and_price_review_after_restart(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"test.db"
            db = RadarDB(path)
            ctx = contexts()[0]
            sig = signature(ctx["trend"], None)
            for delta in (3, 2, 1, 0):
                at = WHEN - timedelta(days=delta)
                row = decide(ctx, candidates(ctx), {})
                intent.annotate(row, plan(), ctx, at)
                for h in (15, 21):
                    db.save_etf_judgments(str(at.date()), f"{h}:00", "", [row], mode="deep",
                                          snapshots={A: ctx}, as_of=at.replace(hour=h).isoformat())
            db.close()
            db = RadarDB(path)
            try:
                history = db.memory(A, WHEN.replace(hour=14), sig)["intents"]
                self.assertEqual(len(history), 3)
                later = db.memory(A, WHEN.replace(hour=23), sig)["intents"]
                self.assertEqual(later, history)
                self.assertTrue(all(p["as_of"][:10] < DAY for p in later))
                self.assertTrue(all(p["as_of"][11:13] == "21" for p in history))
                ctx["intent_history"] = history
                intent.annotate(row, plan(), ctx, WHEN)
                self.assertEqual(row["research"]["intent"]["review"]["session"], DAY)
                self.assertNotIn("previous", history[0])
            finally:
                db.close()


class RotationTests(unittest.TestCase):
    def test_rotation_t1_lots_cost_and_cash(self):
        a = Account()
        a.step("2026-12-01", plan(), prices())
        self.assertEqual((a.units, a.cash), (9900, Decimal("95.05")))
        a.step("2026-12-02", plan(B), prices())
        self.assertEqual([(x["code"], x["side"]) for x in a.ledger[-1]["fills"]], [(A,"卖"), (B,"买")])
        self.assertEqual(a.units, 9900)
        a.step("2026-12-03", plan(CASH), prices())
        self.assertEqual(a.summary()["fee"], 19.8)
        self.assertEqual((a.units, a.cash), (0, Decimal("9980.20")))
        with self.assertRaises(ValueError):
            a.step("2026-12-03", plan(A), prices())

    def test_old_roundtrip_signal_cannot_sell_or_rebuy(self):
        a = Account(Costs(floor=Decimal(5), ticks=1))
        a.step("2026-12-01", plan(A), prices())
        size = a.units
        a.step("2026-12-02", plan(C, "先卖后买"), prices(1.08))
        self.assertFalse(a.ledger[1]["fills"])
        self.assertEqual((a.units, a.code, a.cash), (size, A, Decimal("85.10")))
        self.assertEqual(a.summary()["fee"], 5)
        self.assertNotIn("先卖后买", intent.HELD)
        with self.assertRaises(ValueError):
            intent.validate(plan(A, "先卖后买"), intent.packet(WHEN, contexts()))

    def test_hold_overrides_cash_entry_and_marks_last_day(self):
        a = Account()
        a.step("2026-12-01", plan(), prices())
        a.step("2026-12-02", plan(B, "持有"), prices(1.1))
        self.assertEqual((a.code, a.summary()["fills"], a.summary()["equity"]), (A, 1, 10985.05))
        with self.assertRaises(ValueError):
            a.step("2026-12-03", plan(B), prices(0))
