"""Offline fixtures for the second tranche. No live or remote dependencies."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from radar import absorption, ladder, ladder_study, paper
from test_ladder import A, B, C, WHEN, prepared, prices, step


def example():
    s = prepared()[0]
    s["basket"].update(total=20, covered=20, up=12, down=7, outside_total=15, outside_up=9)
    for o in s["observations"]:
        o.update(total=20, covered=20, up=8, down=11)
    s["observations"][-1]["turnover_pct"] = 1.8
    b = step(dict(ladder.initial(), day="2026-12-01"))
    b.update(day=s["price_day"], age=3)
    return s, b


def review(s, b, **options):
    return absorption.inspect(s, ladder.observe(s, WHEN), b, **options)


class ConfirmationTests(TestCase):
    def test_purchase_day_and_first_test_are_not_confirmation(self):
        s, b = example()
        for age in (1, 2):
            self.assertFalse(review(s, dict(b, age=age))["add_ok"])
        result = review(s, b)
        self.assertTrue(result["contracted"] and result["add_ok"])
        self.assertEqual(result["test_day"], s["daily"][-2][0])
        s["daily"][-1][7] = -3
        self.assertEqual(review(s, b)["label"], "回踩失守")

    def test_recent_test_expires_and_high_close_cannot_chase(self):
        s, b = example()
        b["age"] = 9
        for row in s["daily"][-4:-1]:
            row[5] = 1.05
            row[7] = 5
        s["daily"][-1][7] = -5
        self.assertEqual(review(s, b)["label"], "等待回踩")

    def test_one_day_rebound_or_leader_only_move_is_not_broad(self):
        s, b = example()
        s["observations"][-1]["up"] = 7
        self.assertEqual(review(s, b)["label"], "单日反弹")
        s["observations"][-1]["up"] = 8
        for outside in (7, None, 17):
            s["basket"]["outside_up"] = outside
            self.assertFalse(review(s, b)["add_ok"])
        s["basket"]["outside_up"] = 9
        s["basket"]["outside_total"] = 1
        self.assertFalse(review(s, b)["add_ok"])
        s["observations"].pop()
        self.assertEqual(review(s, b)["label"], "缺少连续观察")

    def test_relative_strength_requires_valid_turnover(self):
        s, b = example()
        s["observations"][-1]["turnover_pct"] = 2
        self.assertFalse(review(s, b)["add_ok"])
        s["daily"][-1][4] = -1.2
        self.assertTrue(review(s, b)["add_ok"])
        for v in (0, -1, None, float("inf")):
            s["observations"][-1]["turnover_pct"] = v
            self.assertFalse(review(s, b)["add_ok"])

    def test_new_low_after_selling_warns_without_reranking_first_trade(self):
        s, b = example()
        s["daily"][-3][5] = 1.04
        s["daily"][-2][7] = -4
        s["daily"][-1][7] = -2
        s["observations"][-1].update(turnover_pct=3, down=12)
        self.assertEqual(review(s, b)["label"], "仍在下探")
        self.assertTrue(review(s, b)["probe_ok"])
        self.assertFalse(review(s, b)["add_ok"])
        self.assertFalse(review(s, b, strict=True)["probe_ok"])

    def test_failed_support_needs_a_broad_reclaim_above_prior_high(self):
        s, b = example()
        s["daily"][-2][5:] = [.99, 1, -2]
        s["daily"][-1][6:] = [4, -1]
        self.assertEqual(review(s, b)["label"], "跌破后收复")
        self.assertFalse(review(s, b, strict=True)["add_ok"])
        s["daily"][-2][6] = 2
        self.assertFalse(review(s, b)["add_ok"])
        s["daily"][-2][6] = 1
        s["basket"]["outside_up"] = 8
        self.assertFalse(review(s, b)["add_ok"])
        s["basket"]["outside_up"] = 9
        s["observations"][-1]["turnover_pct"] = 2
        self.assertFalse(review(s, b)["add_ok"])
        s["observations"][-1].update(turnover_pct=1, covered=12)
        self.assertFalse(review(s, b)["add_ok"])

    def test_paper_recheck_risk_priority_and_order_guard(self):
        s, b = example()
        engine = SimpleNamespace(db=Mock(), watchlist=dict(entry_review=absorption.REVIEW))
        engine.db.paper_before.return_value = b
        contexts = [s] + prepared()[1:]
        plan = paper.prepare(engine, WHEN, contexts, "deep")
        self.assertEqual(plan["pending"]["batch"], 2)
        self.assertEqual(plan["pending"]["limit"], b["anchor"]["retest"])
        self.assertIsNone(ladder.settle(plan, "2026-12-30", b["day"], prices(1.031))["fill"])
        s["observations"][-1].update(up=1)
        self.assertIsNone(paper.prepare(engine, WHEN, contexts, "deep")["pending"])
        engine.watchlist = {}
        self.assertEqual(paper.prepare(engine, WHEN, contexts, "deep")["pending"]["batch"], 2)
        b["anchor"]["first_cost"] = 1.2
        engine.watchlist = dict(entry_review=absorption.REVIEW)
        self.assertEqual(paper.prepare(engine, WHEN, contexts, "deep")["pending"]["side"], "卖")


class DatedReplayTests(TestCase):
    def test_split_rebases_position_and_pending_once_without_changing_cash(self):
        _, b = example()
        b["pending"] = dict(code=A, side="买", lower=1., limit=1.03, anchor=b["anchor"])
        b["sold"][B] = dict(wait=1, peak=3.)
        c = ladder_study.split_before_open(b, {A: 3, B: 3})
        self.assertEqual((b["units"], c["units"]), (2900, 8700))
        self.assertEqual((c["cash"], c["spent"]), (b["cash"], b["spent"]))
        self.assertEqual(c["pending"]["anchor"], c["anchor"])
        self.assertAlmostEqual(c["pending"]["limit"] * 3, 1.03)
        self.assertAlmostEqual(c["anchor"]["first_cost"] * 3, b["anchor"]["first_cost"])
        self.assertEqual((b["sold"][B]["peak"], c["sold"][B]["peak"]), (3., 1.))
        with self.assertRaises(ValueError):
            ladder_study.split_before_open(b, {A: 0})

    def test_exceptions_require_explicit_date_and_do_not_make_trades(self):
        day, next_day = WHEN.date().isoformat(), "2026-12-30"
        rows = prepared()[:2]
        for s in rows:
            del s["observations"]
        bundle = dict(first=next_day, inputs={day: rows},
                      prices={day: {c: prices(1.02)[c] for c in (A, B)}, next_day: prices(1.02)})
        with self.assertRaises(ValueError):
            ladder_study.simulate(bundle)
        bundle["eligible_from"] = {C: next_day}
        self.assertNotIn(C, ladder_study.simulate(bundle)[0]["views"])
        bundle["no_quotes"] = {next_day: [B]}
        with self.assertRaises(ValueError):
            ladder_study.simulate(bundle)
        del bundle["prices"][next_day][B]
        self.assertIsNone(ladder_study.simulate(bundle)[0]["fill"])
        rows[0]["units_day"] = next_day
        with self.assertRaises(ValueError):
            ladder_study.simulate(bundle)
