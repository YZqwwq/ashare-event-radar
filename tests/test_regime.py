"""Dated, synthetic offline controls. The remote verification is separate."""
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from radar import feeds, flow, intent, regime, study
from radar.db import RadarDB
from radar.market import LiveQuote, MarketClient
from radar.strategy import candidates, decide, signature
from test_intent import A, B, DAY, WHEN, contexts, plan


def episode(prices, turnover=3, breadth=17):
    s = contexts()[0]
    path = s["daily"]
    values = [1.] * (len(path) - len(prices)) + prices
    for i, (bar, close) in enumerate(zip(path, values)):
        bar[5], bar[4] = close, .1
        bar[1] = bar[2] = feeds.percent(close, values[i-1]) if i else 0
    s.update(price=prices[-1], turnover_pct=turnover, units_day=DAY, units_change=1)
    s["basket"].update(outside_up=max(0, breadth-5), outside_total=15, up=breadth, down=20-breadth,
                       member_turnover_pct=2.5, turnover_covered=18)
    s["observations"] = [dict(day=r[0], turnover_pct=3, covered=20, total=20, up=16, down=4,
                              member_turnover_pct=2, turnover_covered=20, units_change=1, units_day=r[0])
                         for r in path[-11:-1]]
    return s


class RegimeTests(TestCase):
    def test_amount_is_not_turnover_and_units_are_cross_checked(self):
        fields = [""] * 79
        for i, x in {1:"abc", 2:A, 3:"1", 4:"1", 6:"7500", 37:"75", 38:"1.5", 61:"ETF", 72:"50000000"}.items():
            fields[i] = x
        def quote():
            m = MarketClient()
            m._fetch_bytes = Mock(return_value=('v_sh588170="'+"~".join(fields)+'";').encode())
            return m.fetch_quotes(["sh588170"])["sh588170"]
        self.assertEqual((quote().turnover, quote().amount_wan, quote().units), (1.5, 75, 50000000))
        fields[72] = "5000000"
        self.assertIsNone(quote().units)
        self.assertIsNone(quote().turnover)
        fields[38] = ""
        self.assertIsNone(quote().turnover)

    def test_constituent_median_and_nonleader_breadth_need_coverage(self):
        def calc(n):
            quotes = [LiveQuote(str(i), str(i), str(i), 1,1,1,1,1, 2 if i < 5 else -1,
                                1, i+1 if i < n else None, DAY) for i in range(10)]
            return feeds.summarize_basket(DAY, DAY, 10, [(q,10-i) for i,q in enumerate(quotes)])
        self.assertIsNone(calc(7)["member_turnover_pct"])
        self.assertEqual(calc(8)["member_turnover_pct"], 4.5)
        self.assertEqual(calc(9)["outside_up"], 0)

    def test_surge_is_not_an_entry_and_follow_through_uses_original_date(self):
        s = episode([1.01,1.02,1.03,1.04,1.15,1.16])
        f = intent._closing(s, [])
        self.assertTrue(flow.assess({k:v for k,v in f.items() if k!='regime'})["entry"])
        self.assertFalse(f["flow"]["entry"])
        self.assertEqual(f["regime"]["surge"]["age"], 1)
        s = episode([1.,1.12,1.20,1.19,1.18])
        g = intent._closing(s, [])["regime"]["surge"]
        self.assertEqual((g["start_day"], g["streak"]), (s["daily"][-4][0], 2))

    def test_same_prices_different_turnover_and_lagging_members(self):
        prices = [1.,1.12,1.14,1.14,1.13]
        self.assertEqual(intent._closing(episode(prices, 6), [])["regime"]["stage"], "高位分歧")
        self.assertEqual(intent._closing(episode(prices, 1), [])["regime"]["stage"], "缩量整理")
        s = episode(prices[:-1]+[1.15])
        self.assertEqual(intent._closing(s, [])["regime"]["stage"], "再度扩散")
        s["basket"]["outside_up"] = 7
        self.assertFalse(intent._closing(s, [])["regime"]["spread"])

    def test_no_mixing_of_split_or_gap_and_no_inferred_seat_identity(self):
        previous = SimpleNamespace(date="2026-11-30", close=1)
        self.assertEqual(regime.units_change((previous.date, 100), previous, dict(units=105,prev_close=1)), 5)
        self.assertIsNone(regime.units_change(("2026-11-27",100),previous,dict(units=105,prev_close=1)))
        self.assertIsNone(regime.units_change((previous.date,100),previous,dict(units=300,prev_close=1)))
        s = episode([1.01,1.02])
        s['board'] = dict(day=DAY, rows=[dict(code="1",net_wan=1),dict(code="1",net_wan=2)])
        self.assertEqual(intent._closing(s, [])["regime"]["disclosed_names"],dict(positive=1,negative=0))
        s['board']['day'] = s["daily"][-2][0]
        self.assertIsNone(intent._closing(s, [])["regime"]["disclosed_names"])

    def test_memory_gap_is_not_a_vote_and_missing_turnover_blocks_new_entry(self):
        s = episode([1.,1.01,1.02,1.03,1.04,1.05])
        s["observations"][-1]["expectation"] = "跌破十日线且多数下跌"
        f = intent._closing(s, [])
        self.assertEqual(f["regime"]["verdict"], "推翻")
        self.assertTrue(f["flow"]["entry"])
        del s["observations"][-1]
        s["turnover_pct"] = None
        f = intent._closing(s, [])
        self.assertEqual(f["regime"]["verdict"], "待验证")
        self.assertEqual(f["regime"]["capital_note"], "份额样本不连续")
        self.assertFalse(f["flow"]["entry"])
        self.assertFalse(f["flow"]["invalidated"])

    def test_future_observations_and_tampered_state_rejected_before_replay(self):
        for key in ("date","units","verdict","order"):
            ctx = contexts()
            ctx[0] = episode([1.10,1.15])
            p = intent.packet(WHEN,ctx)
            f = p["funds"][A]
            if key=="date": f["observations"][-1]["day"]=DAY
            if key=="units": f["capital"]["units_day"]="2099-01-01"
            if key=="verdict": f["regime"]["stage"]="伪造"
            if key=="order": f["daily"][0][0]=DAY
            with self.assertRaises(ValueError):
                intent.check_cutoff(p)
        ctx=contexts()
        ctx[0]["events"]=[dict(title="later")]
        with self.assertRaises(ValueError):
            study.seal({DAY:ctx})

    def test_original_policy_replay_without_new_fields(self):
        data = intent.packet(WHEN, contexts())
        data["policy"] = flow.LEGACY
        for f in data["funds"].values():
            for key in ("observations","regime","capital"):
                del f[key]
            f["daily"]=f["daily"][-10:]
            f["flow"]=flow.assess(f)
        intent.check_cutoff(data)
        self.assertEqual(intent.validate(plan(B),data)["discipline"]["policy"],flow.LEGACY)

    def test_real_store_retains_one_close_per_day_without_ai_for_offline_unit(self):
        s = episode([1.01,1.02])
        sig = signature(s["trend"], None)
        with tempfile.TemporaryDirectory() as folder:
            db = RadarDB(Path(folder)/"r.db")
            try:
                for bar in s["daily"][-14:-1]:
                    for h in (14,16,21):
                        at = WHEN.fromisoformat(bar[0]+f"T{h}:00:00+08:00")
                        ctx = dict(s, price_day=bar[0], units=1000, turnover_pct=h)
                        ctx["closing"] = regime.snapshot(ctx)
                        row = decide(ctx,candidates(ctx),{})
                        db.save_etf_judgments(bar[0],"", "", [row], mode="quick", snapshots={A:ctx}, as_of=at.isoformat())
                r = db.memory(A, WHEN, sig)
                self.assertFalse(r["intents"])
                self.assertEqual(len(r["observations"]), 10)
                self.assertTrue(all(o["turnover_pct"] == 21 and "observations" not in o for o in r["observations"]))
                self.assertEqual(r["unit_ref"],(s["daily"][-2][0],1000))
            finally:
                db.close()

    def test_late_disclosures_do_not_reappear_in_annotated_history(self):
        s = contexts()
        s[0]["board"] = dict(day=DAY, rows=[dict(code="x", net_wan=200, reason="later")])
        at = WHEN.replace(hour=16)
        choices = intent.validate(plan(), intent.packet(at,s))
        result = dict(code=A, research={})
        intent.annotate(result,choices,s[0],at)
        i = result["research"]["intent"]
        self.assertIsNone(i["board"])
        self.assertFalse(i["observed"]["seats"])
        self.assertIsNone(i["regime"]["disclosed_names"])

    def test_budget_exhaustion_keeps_evidence_but_cannot_generate_a_buy(self):
        data = contexts()
        for item in data:
            item["closing"] = regime.snapshot(item)
        model = Mock()
        model.can_call_ai.return_value = False
        with self.assertLogs("radar.intent",level="WARNING"):
            self.assertIsNone(intent.analyze(model, WHEN, data))
        model._call_openai.assert_not_called()
        self.assertEqual(data[0]["closing"]["expectation"],data[0]["regime"]["expectation"])
        self.assertNotIn("考虑买入",candidates(data[0])["horizons"]["short"]["allowed"])

    def test_sealing_independent_of_future_prices_and_late_news(self):
        sample = contexts()
        prices = {c["code"]:dict(open=1, close=1, **{"1000":1}) for c in sample}
        record = study.seal({DAY:sample})
        before = json.dumps(record, sort_keys=True)
        tomorrow = "2026-12-30"
        books = study.simulate(record, {DAY:prices, tomorrow:prices}, tomorrow)
        self.assertEqual(books["revised"].summary()["fills"],0)
        study.simulate(record,{DAY:prices, tomorrow:{k:dict(v,close=1.2) for k,v in prices.items()}},tomorrow)
        self.assertEqual(before,json.dumps(record,sort_keys=True))
        with self.assertRaises(ValueError):
            study.seal({DAY:sample, tomorrow:sample})
