"""Closed evidence, falsifiable multi-day reviews and account turnover rules."""
from datetime import timedelta
from unittest import TestCase
from unittest.mock import Mock

from radar import flow, intent, swing
from radar.rotation import Account, CASH
from radar.strategy import candidates
from test_intent import A, B, C, WHEN, contexts, plan, prices
from test_swing import series


def snapshot(closes, counts, volume=1, yesterday_volume=1):
    path = series(closes)
    for bar in path:
        bar[4] = 0
    def breadth(n):
        return dict(covered=10, total=10, up=n, down=10-n)
    previous = []
    for bar, n in zip(reversed(path[:-1]), reversed(counts[:-1])):
        previous.append(dict(as_of=bar[0]+"T15:30:00+08:00", phase="持续布局",
                             observed=dict(**breadth(n), volume=yesterday_volume, volume_basis="同期")))
    return dict(swing=swing.describe(path), daily=path, previous=previous, basket=breadth(counts[-1]),
                tape=dict(volume_basis="同期", vol_ratio=volume))


def account_plan(target, exits=()):
    return dict(plan(target), discipline=dict(policy=flow.POLICY, min_sessions=5, exits=list(exits)))


class FlowTests(TestCase):
    def test_pressure_is_a_warning_then_may_fail_even_if_rolling_averages_rise(self):
        path = [.8]*10 + [.82, .83, .89, .92, .94, .86, .85]
        warning = flow.assess(snapshot(path[:-1], [8,8,8,8,0], volume=1.4))
        self.assertEqual(warning["verdict"], "受挑战")
        self.assertFalse(warning["invalidated"])
        data = snapshot(path, [8,8,8,0,2], yesterday_volume=1.4)
        risk = flow.assess(data)
        self.assertEqual((risk["ma5_day"], risk["ma10_day"]), ("上行","上行"))
        self.assertTrue(risk["invalidated"])
        self.assertEqual(risk["verdict"], "推翻")
        data["previous"][0]["observed"]["volume_basis"] = "估算"
        self.assertFalse(flow.assess(data)["invalidated"])
        bounce = flow.assess(snapshot(path[:-1]+[.93], [8,8,8,0,9], yesterday_volume=1.4))
        self.assertFalse(bounce["invalidated"])

    def test_gap_in_history_does_not_link_nonadjacent_pressure(self):
        data = snapshot([.8]*10 + [.82,.83,.89,.92,.94,.86,.85], [8,8,8,0,2], yesterday_volume=1.4)
        data["previous"].pop(0)
        r = flow.assess(data)
        self.assertEqual(r["verdict"], "无相邻判断")
        self.assertFalse(r["invalidated"])

    def test_breakout_requires_follow_through_and_checks_earlier_participation(self):
        path = [1]*11 + [1.01,1.02,1.03,1.04,1.12]
        first = flow.assess(snapshot(path,[8,8,8,8,10]))
        hot = flow.assess(snapshot(path,[3,2,3,2,10]))
        self.assertEqual((first["status"], hot["status"]), ("启动待确认","单日冲高"))
        self.assertFalse(first["entry"] or hot["entry"])
        second = flow.assess(snapshot(path+[1.13],[8,8,8,10,7]))
        self.assertEqual(second["status"], "启动获确认")
        self.assertTrue(second["entry"])
        narrow = flow.assess(snapshot(path+[1.13],[8,8,8,10,2]))
        self.assertFalse(narrow["entry"])
        only = flow.assess(snapshot([1]*14+[1.15],[10]))
        self.assertFalse(only["entry"])

    def test_no_intraday_allocation_even_if_volume_surges(self):
        ctx = contexts()
        ctx[0]["intraday"].update(volume_basis="同期", vol_ratio=10, verdict="走通")
        a = Mock()
        self.assertIsNone(intent.analyze(a, WHEN.replace(hour=14), ctx))
        a._call_openai.assert_not_called()
        self.assertNotIn("考虑买入", candidates(ctx[0])["horizons"]["short"]["allowed"])
        ctx[1]["intraday"]["checkpoint"] = "14:59"
        with self.assertRaises(ValueError):
            intent.infer(a, intent.packet(WHEN, ctx))
        a._call_openai.assert_not_called()

    def test_completed_fifth_close_only_and_no_recursive_or_incomplete_memory(self):
        bars = series([1]*14+[1.02,1.05])
        sample = dict(as_of=bars[-6][0]+"T16:00:00+08:00", price=1, direction="涨", horizon=5, test="检查广度")
        self.assertIsNone(flow.mature([sample],bars[:-1]))
        self.assertEqual(flow.mature([sample],bars)["actual"],5)
        self.assertIsNone(flow.mature([dict(sample,horizon=1)],bars))
        ctx = contexts()
        rows = []
        for n in range(1,7):
            day = WHEN-timedelta(days=n)
            for h in (14,16,21):
                rows.append(dict(sample,as_of=day.replace(hour=h).isoformat(),audit={"counter":"放量不涨"}))
        ctx[0]["intent_history"] = list(reversed(rows))
        f = intent.packet(WHEN, ctx)
        prev = f["funds"][A]["previous"]
        self.assertEqual(len(prev),5)
        self.assertTrue(all("T21:" in p["as_of"] and p["audit"]["counter"] for p in prev))
        self.assertNotIn("previous",prev[0])
        intent.check_cutoff(f)
        f["funds"][A]["flow"]["entry"] = not f["funds"][A]["flow"]["entry"]
        with self.assertRaises(ValueError):
            intent.check_cutoff(f)

    def test_positive_direction_cannot_buy_or_flip_without_evidence(self):
        p = plan(A)
        funds = {c: dict(flow=dict(entry=False,invalidated=False,reason="未获确认",fading=False)) for c in (A,B,C)}
        p["ideas"][B].update(phase="持续撤退", held="退出")
        decision = flow.resolve(p, funds, CASH)
        self.assertEqual(decision["target"],CASH)
        self.assertTrue(all(i["held"]=="持有" for i in decision["ideas"].values()))

    def test_no_elective_sale_or_rotation_before_five_sessions(self):
        a = Account()
        a.step("01",account_plan(A),prices())
        for day,target in [("02",B),("03",CASH),("06",B),("07",CASH)]:
            a.step(day,account_plan(target),prices())
            self.assertEqual(a.code,A)
        self.assertEqual(a.sessions,5)
        a.step("08",account_plan(B),prices())
        self.assertEqual((a.code,a.sessions),(B,1))
        self.assertEqual([f["side"] for f in a.ledger[-1]["fills"]], ["卖","买"])

    def test_evidence_exit_to_cash_only_and_no_next_day_repurchase(self):
        a=Account()
        a.step("01",account_plan(A),prices())
        a.step("02",account_plan(B,[A]),prices())
        self.assertEqual(a.ledger[-1]["end"], CASH)
        self.assertEqual(len(a.ledger[-1]["fills"]),1)
        a.step("03",account_plan(A),prices())
        self.assertFalse(a.ledger[-1]["fills"])
        a.step("04",account_plan(A),prices())
        self.assertEqual(a.code,A)

    def test_round_trip_five_day_audit_through_real_store(self):
        import tempfile
        from pathlib import Path
        from radar.db import RadarDB
        from radar.strategy import decide, signature
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"history.db"
            ctx = contexts()[0]
            sig = signature(ctx["trend"],None)
            db = RadarDB(path)
            try:
                for bar in ctx["daily"][-6:-1]:
                    at = WHEN.fromisoformat(bar[0]+"T20:00:00+08:00")
                    row = decide(ctx,candidates(ctx),{})
                    choice = plan()
                    i = choice["ideas"][A]
                    row["research"]["intent"] = dict(i, target=A, horizon=5, audit=dict(counter=i["counter"]))
                    db.save_etf_judgments(bar[0],"20:00","",[row],mode="deep",snapshots={A:ctx},as_of=at.isoformat())
            finally:
                db.close()
            db = RadarDB(path)
            try:
                priors = db.memory(A,WHEN,sig)["intents"]
            finally:
                db.close()
            self.assertEqual(len(priors),5)
            bundle = contexts()
            bundle[0]["intent_history"] = priors
            f = intent.packet(WHEN,bundle)
            self.assertEqual(f["funds"][A]["previous"][0]["audit"]["counter"],"量能不足")
            self.assertTrue(f["funds"][A]["mature"]["matched"])
            trial = intent.validate(plan(),f)
            result = dict(code=A,research={})
            intent.annotate(result,trial,bundle[0],WHEN)
            self.assertEqual(f["funds"][A]["mature"],result["research"]["intent"]["review"])
