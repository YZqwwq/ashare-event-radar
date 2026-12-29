"""Tests for inter-session evidence, position hysteresis and old replay compatibility."""
import unittest
from datetime import timedelta
from statistics import mean

from radar import intent, swing
from radar.rotation import CASH, CODES, held_target, replay
from test_intent import A, B, DAY, WHEN, contexts, plan, prices


def series(closes):
    out = []
    for n, price in enumerate(closes):
        day = (WHEN.date() - timedelta(days=len(closes)-n-1)).isoformat()
        change = (price / closes[n-1] - 1) * 100 if n else 0
        out.append([day, change, None, None, None, price])
    return out


def decide(prices, target=A, phase="持续布局", held="跟随首选"):
    proposal = plan(target, held)
    proposal["ideas"][A]["phase"] = phase
    funds = {c: dict(swing=swing.describe(series(prices)), board=None) for c in CODES}
    return intent.validate(proposal, {"funds": funds})


class SwingEvidenceTests(unittest.TestCase):
    def test_each_average_has_its_own_asof(self):
        closes = list(range(1, 18))
        s = swing.describe(series(closes))
        self.assertEqual(len(s["closes"]), 6)
        for n, row in enumerate(s["closes"], len(closes)-5):
            self.assertEqual(row["ma5"], mean(closes[n-5:n]))
            self.assertEqual(row["ma10"], mean(closes[n-10:n]))
        self.assertEqual(s["slope_pct"]["ma5"]["3"], 25.0)
        with self.assertRaises(ValueError):
            swing.describe(series(closes[:14]))
        with self.assertRaises(ValueError):
            swing.describe(series(closes)[::-1])

    def test_unfinished_bar_and_same_date_model_output_not_counted_twice(self):
        t = WHEN.replace(hour=11)
        ctx = contexts()
        for c in ctx:
            c["daily"].pop()
            c["trend"]["as_of"] = c["benchmark"]["as_of"] = c["daily"][-1][0]
            c["intraday"]["checkpoint"] = "10:59"
            c["intent_history"] = [dict(as_of=t.replace(hour=10).isoformat(), thesis="待收盘")]
        one = intent.packet(t, ctx)["funds"][A]
        ctx[0]["price"] *= 1.08
        two = intent.packet(t, ctx)["funds"][A]
        self.assertEqual(one["swing"], two["swing"])
        self.assertFalse(one["previous"])
        self.assertLess(one["swing"]["closes"][-1]["day"], DAY)

    def test_history_contains_breadth_and_no_recursive_outcomes(self):
        ctx = contexts()
        output = {"code": A, "research": {}}
        intent.annotate(output, plan(), ctx[0], WHEN)
        idea = output["research"]["intent"]
        memory = intent.previous(idea, (WHEN-timedelta(days=1)).isoformat(), 1)
        self.assertEqual(memory["observed"]["up"], 18)
        self.assertNotIn("review", memory)
        self.assertNotIn("swing", memory)
        ctx[0]["intent_history"] = [memory, memory]
        facts = intent.packet(WHEN,ctx)
        self.assertEqual(len(facts["funds"][A]["previous"]), 1)
        facts["funds"][A]["swing"]["closes"][-1]["day"] = "2099-01-01"
        with self.assertRaises(ValueError):
            intent.check_cutoff(facts)

    def test_spike_and_first_bounce_do_not_trigger_purchase_or_forced_sale(self):
        for prices_ in ([1]*14+[1.08], [1]*13+[.94,1.01]):
            action = decide(prices_)
            self.assertEqual(action["target"], CASH)
            self.assertEqual(held_target(action, B), B)

    def test_trend_support_still_requires_independent_flow_thesis(self):
        prices_ = [1 + i*.01 for i in range(15)]
        self.assertEqual(decide(prices_)["target"], A)
        self.assertEqual(decide(prices_, phase="短期情绪")["target"], CASH)
        self.assertEqual(decide(prices_, target=CASH)["target"], CASH)
        self.assertEqual(held_target(decide(prices_, target=B), A), A)

    def test_retracement_hold_versus_confirmed_exit(self):
        rise = [1 + i*.01 for i in range(14)]
        self.assertEqual(held_target(decide(rise+[1.09], CASH, "趋势回踩", "退出"), A), A)
        self.assertEqual(held_target(decide(rise+[1.09], CASH, "持续撤退", "退出"), A), CASH)
        self.assertEqual(held_target(decide(rise+[.97,.95], CASH, held="持有"), A), CASH)

    def test_legacy_file_is_safe_without_afternoon_prices(self):
        d2 = (WHEN.date()+timedelta(days=1)).isoformat()
        d3 = (WHEN.date()+timedelta(days=2)).isoformat()
        sealed = {}
        for d in (DAY, d2):
            facts = intent.packet(WHEN, contexts())
            facts.pop("policy")
            facts["as_of"] = d+facts["as_of"][10:]
            policy = plan(A, "先卖后买")
            for c in CODES:
                for k in ("swing", "flow", "mature"):
                    facts["funds"][c].pop(k)
                facts["funds"][c]["daily"][-1][0] = d
                policy["ideas"][c].pop("phase")
            sealed[d] = dict(facts=facts, result=dict(plan=policy))
        quotes = {d: prices() for d in (DAY,d2,d3)}
        ledger = replay(sealed, quotes).ledger
        self.assertEqual([len(x["fills"]) for x in ledger], [1,0])
        self.assertEqual(ledger[1]["end"], A)
