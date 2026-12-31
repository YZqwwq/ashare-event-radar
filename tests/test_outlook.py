from copy import deepcopy
from datetime import date, timedelta
from unittest import TestCase

from radar import outlook as o, outlook_review as audit


def group(category="科技"):
    return dict(category=category,returns={"1":1,"3":1},relative={"3":1,"5":1},
                flow=dict(net={"5":4e8},positive=2,covered=3,inflow_days=4,valid=True),
                withdrawal=False,persistent=False,location=.5,down_net=0,hot=False,
                drawdown=-1,activity=1)


def example():
    items = {name:group() for name in ("芯片","通信","软件","信创","网安","机器人","创新药","证券")}
    items.update({n:group("防御" if n!="沪深300" else "宽基") for n in o.DEFENSIVE})
    return dict(day="2026-08-03",items=items,fading=[],opportunities={"detail":{}},
                panorama={"market":dict(up_ratio=.7,state="多数上涨")})


class PhaseTest(TestCase):
    def test_trial_confirm_recede_gap_and_false_restart(self):
        r = example()
        v = r["items"]["芯片"]
        v.update(hot=True,persistent=True)
        prior = []
        for state in ("新主线试探","主线形成","主线强化"):
            prior.append(o.phase(r,prior))
            self.assertEqual(prior[-1]["state"],state)
        r["fading"] = ["芯片"]
        v.update(hot=False,persistent=False,withdrawal=True)
        prior.append(o.phase(r,prior))
        self.assertEqual(prior[-1]["state"],"主线退潮")
        prior.append(o.phase(r,prior))
        self.assertEqual(prior[-1]["state"],"主线空窗")
        self.assertIsNone(prior[-1]["main"])
        r["items"]["软件"].update(hot=True)
        prior.append(o.phase(r,prior))
        self.assertIsNone(o.phase(r,prior)["main"])

    def test_evidence_required_for_defense_and_breadth(self):
        r = example()
        r["items"]["沪深300"].update(persistent=True)
        r["items"]["沪深300"]["returns"]["3"] = -1
        self.assertFalse(o.Outlook().step(r)["horizons"]["7"]["picks"])
        r["items"]["银行"]["persistent"] = True
        result = o.Outlook().step(r)
        self.assertIn("银行",result["check"])
        self.assertEqual(result["horizons"]["14"]["picks"][0]["name"],"银行")
        r["panorama"]["market"]["up_ratio"] = None
        x = o.Outlook().step(r)
        self.assertEqual(x["phase"]["state"],"信息不足")
        self.assertFalse(x["horizons"]["14"]["picks"])

    def test_pressure_does_not_change_order_or_estimates(self):
        r = example()
        for name in ("银行","信创","通信"):
            r["items"][name]["persistent"] = True
        views = []
        for stage in ("仍在破低","承接改善","数据不足"):
            r["opportunities"]["detail"]["银行"] = dict(pressure=dict(stage=stage))
            x = o.Outlook().step(r)
            for w in x["horizons"].values():
                self.assertEqual(w["picks"][0].pop("risk"),stage)
            views.append(x)
        self.assertEqual(views[0],views[1])
        self.assertEqual(views[0],views[2])

    def test_duration_event_and_negative_history(self):
        r = example()
        v = r["items"]["通信"]
        v["persistent"] = True
        state = o.phase(r,[])
        self.assertIsNone(o.rank("通信",v,state,14,None,{"median":-.2}))
        for h,inc in [(7,0),(14,1)]:
            base = o.rank("通信",v,state,h,None,{})[0]
            self.assertEqual(o.rank("通信",v,state,h,{"days":9},{})[0],base+inc)

    def test_restored_forecasts_are_immutable_and_validate_date(self):
        original = o.Outlook()
        restart = o.Outlook()
        r = example()
        r["items"]["通信"]["persistent"] = True
        for i in range(40):
            r["day"] = (date(2026,8,1)+timedelta(days=i)).isoformat()
            sealed = original.step(r)
            if i<39:
                saved = deepcopy(sealed)
                restart.step(r,saved)
                self.assertEqual(saved,sealed)
            else:
                self.assertEqual(restart.step(r),sealed)
        self.assertGreater(sealed["horizons"]["14"]["record"]["n"],0)
        with self.assertRaises(ValueError):
            o.Outlook().step(dict(r,day="2026-08-03"),sealed)


class SettlementTest(TestCase):
    def test_holiday_and_future_outcomes(self):
        hist = o.History()
        d = date(2026,9,28)
        flags = (True,)*7
        hist.close(d,{"A":-5})
        hist.remember(d,{"A":flags},{"7":{"picks":[dict(name="A",estimate={"median":4})]}})
        hist.close(d+timedelta(days=2),{"A":1})
        self.assertFalse(hist.estimate("A",7,flags)["n"])
        hist.close(d+timedelta(days=10),{"A":20})
        self.assertEqual(hist.estimate("A",7,flags),{"n":1,"through":"2026-09-30"})
        self.assertEqual(hist.record(7)["realized"],1)
        self.assertEqual(hist.record(7)["error"],3)
        self.assertEqual(hist.record(14),{"n":0})
        hist.close(d+timedelta(days=14),{"A":-10})
        self.assertAlmostEqual(hist.samples["A",14][0][1],9.08)
        with self.assertRaises(ValueError):
            hist.close(d,{})

    def test_missing_day_not_zero_and_min_samples(self):
        history = o.History()
        flags = (True,)*7
        for i in range(19):
            day = date(2026,8,1)+timedelta(days=i)
            history.close(day,{"A":1})
            history.remember(day,{"A":flags,"B":flags}, {})
            if i==17:
                self.assertNotIn("median",history.estimate("A",7,flags))
        self.assertEqual(history.estimate("A",7,flags)["positive"],100)
        self.assertEqual(history.estimate("A",7,(False,)*7)["n"],0)
        self.assertEqual(history.estimate("B",7,flags)["n"],0)
        self.assertNotIn("median",history.estimate("A",14,flags))


class ReviewTest(TestCase):
    def test_no_day_trade_no_truncated_window(self):
        days=["2026-09-29","2026-09-30","2026-10-08","2026-10-09"]
        self.assertEqual(audit.window(days,0,7),(1,"仅一日"))
        self.assertEqual(audit.window(days,1,7),(None,"休市"))
        self.assertEqual(audit.window(days,2,7),(None,"未到期"))

    def test_round_lot_fees_and_no_overlapping_positions(self):
        raw = [dict(day=str(i),funds={"A":dict(open=10,close=10,volume=1)}) for i in range(6)]
        raw[0]["funds"]["A"]["close"]=5
        raw[1]["funds"]["A"]["close"]=9
        series = [dict(day=str(i),phase="测试",name="银行",code="A",end=i+2,
                       status="已到期" if i<4 else "未到期",median=None) for i in range(6)]
        result,trades,path = audit.account(series,raw)
        self.assertEqual(result["equity"],9982)
        self.assertEqual(result["fees"],18)
        self.assertEqual([t["entry"] for t in trades],["1","3"])
        self.assertEqual([t["units"] for t in trades],[900,900])
        self.assertEqual([i for i,_ in path],[str(i) for i in range(6)])
        self.assertLess(result["drawdown"],-9)
        self.assertEqual(audit.account(series,raw,require_estimate=True)[0]["equity"],10000)

    def test_mismatch_and_previous_version_ranking(self):
        with self.assertRaises(ValueError):
            list(audit.evaluate([dict(day="2026-08-04")],[],[],7,{}))
        watch = [dict(name="A",label="只观察",cooled=False),dict(name="B",label="提前观察",cooled=True),
                 dict(name="C",label="布局观察",cooled=False)]
        self.assertEqual(audit.select(dict(opportunities=dict(watch=watch)),7,audit.OLD)["name"],"C")
