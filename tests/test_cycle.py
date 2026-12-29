import json
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from radar import cycle_feeds, points, regime, strategy
from radar.config import BJ_TZ
from radar.cycle_replay import _context, replay_day, replay

CODE = "588170"


def sample():
    out = []
    for i in range(22):
        day = (date(2026, 4, 1)+timedelta(days=i)).isoformat()
        price = 1 + (i % 2)*.003
        out.append(dict(day=day, code=CODE, volume=100, low=price-.005, high=price+.005,
                        open=price, close=price, benchmark=100+i, financing=500+i, units=100000+i*100,
                        basket=dict(quote_day=day, as_of=day, total=20, covered=20, up=14, down=6,
                                    outside_up=10, outside_total=15)))
    return out


def result(rows, events=(), previous=None):
    return replay_day(CODE, rows[-1]["day"], rows, events, previous)


def publish(row, direction="偏多", clock="08:00:00"):
    return dict(code=CODE, title="test", known=row["day"]+"T"+clock+"+08:00", direction=direction)


def weaken(row):
    row["basket"].update(up=2, down=18, outside_up=2)


class CycleTests(TestCase):
    def test_heavy_spike_is_only_a_warning_then_needs_follow_through(self):
        rows = sample()
        rows[-1].update(high=1.14, close=1.02, volume=240)
        out = result(rows)
        self.assertFalse(out["current"]["sell"])
        self.assertEqual(out["cycle"]["signal"], "watch")
        self.assertTrue(out["cycle"]["failures"][-1]["heavy"])
        rows[-2].update(high=1.11, close=1.02, volume=240)
        rows[-1].update(high=1.01, close=1.001, volume=90)
        weaken(rows[-1])
        self.assertTrue(result(rows)["current"]["sell"])
        rows[-1]["basket"]["quote_day"] = rows[-2]["day"]
        self.assertFalse(result(rows)["current"]["sell"])

    def test_repeated_failures_with_funding_and_lost_ceiling(self):
        rows = sample()
        for i in (-3, -2):
            rows[i].update(high=1.04, close=1.01)
        weaken(rows[-1])
        r = result(rows)
        self.assertTrue(r["cycle"]["divergence"])
        self.assertTrue(r["current"]["sell"])
        self.assertFalse(r["prior"]["sell"])
        rows[-1].update(high=1.08, close=1.07)
        self.assertFalse(result(rows)["current"]["sell"])
        self.assertFalse(result(rows)["cycle"]["divergence"])

    def test_event_must_be_known_before_session_and_next_return_must_exist(self):
        rows = sample()
        e = publish(rows[-2], clock="09:30:00")
        rows[-1].update(high=1.08)
        response = result(rows, [e, e])["cycle"]["reaction"]
        self.assertEqual(response["count"], 1)
        self.assertEqual(response["samples"][0]["day"], rows[-1]["day"])
        self.assertIsNone(response["samples"][0]["next_day"])
        self.assertEqual(result(rows, [publish(rows[-1], clock="13:00:00")])["cycle"]["reaction"]["count"], 0)
        events = [e, publish(rows[-1], direction="偏空")]
        self.assertEqual(result(rows, events)["cycle"]["reaction"]["samples"][0]["label"], "消息方向分歧")
        with self.assertRaises(ValueError):
            result(rows, [publish(rows[-1], clock="15:00:01")])

    def test_both_reaction_directions_and_late_events(self):
        rows = sample()
        rows[-2].update(high=1.09, close=1.02)
        e = publish(rows[-2])
        r = result(rows, [e])
        self.assertEqual(r["cycle"]["reaction"]["samples"][0]["label"], "利好次日已回吐")
        rows[-2].update(high=1.01, close=.99, low=.98)
        rows[-1].update(low=.97, close=.98)
        e = publish(rows[-2], direction="偏空")
        self.assertEqual(result(rows,[e])["cycle"]["reaction"]["samples"][0]["label"], "利空后连续下跌")
        e["code"] = "159050"
        self.assertEqual(result(rows,[e])["cycle"]["reaction"]["count"], 0)

    def test_same_day_units_and_margin_never_enter_decision(self):
        rows = sample()
        expected = result(rows)
        rows[-1].update(units=1, financing=99999999)
        self.assertEqual(result(rows), expected)
        self.assertEqual(expected["cycle"]["funds"]["through"], rows[-2]["day"])
        rows[-2]["financing"] = None
        self.assertIsNone(result(rows)["cycle"]["funds"]["financing"])
        self.assertFalse(result(rows)["cycle"]["divergence"])

    def test_first_break_has_no_post_break_flows_and_earlier_floor_holds(self):
        rows = sample()
        rows[-1].update(low=.9, close=.93, volume=200)
        weaken(rows[-1])
        r = result(rows)
        self.assertIn("尚无",r["cycle"]["clearance"])
        self.assertTrue(r["current"]["sell"])
        rows[-2].update(low=.92, close=.95, volume=170)
        self.assertEqual(result(rows)["cycle"]["floor"], 1.)
        self.assertEqual(result(rows)["cycle"]["breakdown"], rows[-2]["day"])

    def test_one_bounce_is_insufficient_and_stabilization_needs_multiple_inputs(self):
        rows = sample()
        rows[-3].update(low=.9, close=.92, volume=250)
        rows[-2].update(low=.91, close=.93, volume=150)
        rows[-1].update(low=.92, close=.94, volume=130)
        r = result(rows)
        self.assertEqual(r["cycle"]["state"], "抛压缓和")
        self.assertFalse(r["current"]["buy"])
        rows[-2]["units"] = None
        self.assertEqual(result(rows)["cycle"]["state"], "反弹待确认")
        rows[-2].update(units=104000, close=1.)
        rows[-1]["close"] = 1.003
        self.assertNotIn("breakdown",result(rows)["cycle"])
        rows[-2].update(close=.91, low=.88)
        self.assertFalse(result(rows)["cycle"]["higher_lows"])

    def test_foreign_and_future_prices_rejected(self):
        rows = sample()
        with self.assertRaises(ValueError):
            replay_day(CODE,rows[-2]["day"],rows)
        rows[-3]["code"]="159507"
        with self.assertRaises(ValueError):
            result(rows)

    def test_does_not_open_future_partition_or_connect_to_network(self):
        rows = sample()
        end = rows[-1]["day"]
        with TemporaryDirectory() as temp, patch("urllib.request.urlopen", side_effect=AssertionError):
            (Path(temp)/"2026-04-23.json").write_text("invalid if read")
            (Path(temp)/(end+".json")).write_text(json.dumps([publish(rows[-1])]))
            replayed = list(replay(rows+[dict(rows[-1],day="2026-04-23")], CODE, end, end, temp))
            self.assertEqual(len(replayed), 1)
            self.assertEqual(replayed[0]["cycle"]["reaction"]["count"], 1)
            with self.assertRaises(ValueError):
                list(replay(rows[::-1],CODE,end,end,temp))

    def test_close_memory_does_not_cross_code_and_is_not_recursive(self):
        rows = sample()
        day = rows[-1]["day"]
        at = datetime.fromisoformat(day+"T15:00:00").replace(tzinfo=BJ_TZ)
        s = _context(CODE, rows, at, [])
        s["closing"] = regime.snapshot(s)
        s["observations"][-1].update(cycle_code=CODE, cycle_state="冲高回落预警")
        points.prepare(s, at)
        self.assertIn("冲高回落预警",s["points"]["cycle"]["transition"])
        self.assertEqual(s["closing"]["cycle_code"],CODE)
        self.assertNotIn("transition",s["closing"])
        self.assertNotIn("cycle_funds",s)
        previous = dict(day=rows[-2]["day"],code="159507",cycle=dict(state="高位承压"))
        self.assertNotIn("transition",result(rows,previous=previous)["cycle"])
        choice = strategy.candidates(s)
        out = strategy.decide(s, choice, dict(short=dict(action="继续观察",reason="主力已出清",trigger="观察")))
        self.assertNotIn("主力已出清",out["one_liner"])

    def test_no_intraday_relabel(self):
        rows = sample()
        at = datetime.fromisoformat(rows[-1]["day"]+"T14:50:00").replace(tzinfo=BJ_TZ)
        s = _context(CODE, rows, at, [])
        s["intraday"]["checkpoint"] = "14:45"
        s["daily"].pop()
        points.prepare(s, at)
        self.assertFalse(s["points"]["closed"])
        self.assertNotIn("cycle",s["points"])

    def test_vendor_rows_filtered_by_code_day_units_and_lag(self):
        d="2026-04-21"
        def fetch(url,ref,params):
            if "sse.com.cn" in url:
                return json.dumps({"result":[dict(SEC_CODE=CODE,STAT_DATE="2026-04-22",TOT_VOL="77"),
                    dict(SEC_CODE="000001",STAT_DATE=d,TOT_VOL="9"),dict(SEC_CODE=CODE,STAT_DATE=d,TOT_VOL="1.5")]})
            self.assertIn(d,params["filter"])
            return json.dumps({"result":{"data":[dict(SCODE=CODE,DATE=d,RZYE=5),dict(SCODE="000001",DATE=d,RZYE=9)]}})
        for fn in (cycle_feeds._sh_units, cycle_feeds._margin):
            fn.cache_clear()
            self.addCleanup(fn.cache_clear)
        with patch("radar.cycle_feeds._get",side_effect=fetch):
            self.assertEqual(cycle_feeds.load("sh"+CODE,[d]),[dict(day=d,code=CODE,units=15000,financing=5)])
            self.assertEqual(cycle_feeds.load("sh--bad",[d]),[])


class SupplyTests(TestCase):
    def test_price_retains_breakout_with_growing_funds(self):
        rows = sample()
        for row in rows[-5:]:
            row.update(open=1.08, low=1.05, high=1.09, close=1.08)
        rows[-3].update(high=1.13, close=1.09)
        rows[-2].update(high=1.14, close=1.09)
        rows[-1].update(close=1.07)
        weaken(rows[-1])
        r = result(rows)
        c = r["cycle"]
        self.assertTrue(c["price_response"]["retained"])
        self.assertEqual(c["price_response"]["reference"], 1.003)
        self.assertEqual(c["state"], "突破后换手观察")
        self.assertEqual(r["current"]["action"], "留意卖点")
        self.assertIn("18/20", r["reason"])
        self.assertFalse(r["current"]["sell"])
        self.assertFalse(c["divergence"])
        self.assertEqual(c["funds"]["through"], rows[-2]["day"])
        # Independent high-volume sector weakness still qualifies.
        rows[-1]["volume"] = 250
        self.assertTrue(result(rows)["current"]["sell"])

    def test_full_recovery_consumes_earlier_rejections(self):
        rows = sample()
        for r in rows[-5:-3]:
            r.update(high=1.08, close=1.01)
        rows[-2].update(high=1.07, close=1.065)
        weaken(rows[-1])
        c = result(rows)["cycle"]
        self.assertGreaterEqual(len(c["failures"]), 2)
        self.assertEqual(c["price_response"]["unresolved"], 0)

    def test_spike_still_above_launch_price_cannot_confirm(self):
        rows = sample()
        rows[-2].update(high=1.12, close=1.035, volume=230)
        rows[-1].update(close=1.02, high=1.025)
        weaken(rows[-1])
        self.assertFalse(result(rows)["current"]["sell"])

    def test_old_failure_needs_new_evidence(self):
        rows = sample()
        rows[-3].update(high=1.15, close=1.03, volume=230)
        rows[-2].update(high=1.01, close=1.002)
        rows[-1].update(close=1.001)
        weaken(rows[-1])
        r = result(rows)
        self.assertFalse(r["cycle"]["price_response"]["fresh"])
        self.assertFalse(r["current"]["sell"])

    def test_rebound_must_be_lost_again_and_weaker_than_benchmark(self):
        rows = sample()
        rows[-6].update(high=1.06, close=1.04)
        rows[-4].update(high=1.07, close=1.015)
        rows[-3].update(high=1.07, close=1.013)
        rows[-2].update(high=1.025, close=1.02)
        weaken(rows[-1])
        r = result(rows)
        self.assertTrue(r["cycle"]["price_response"]["lost_rebound"])
        self.assertTrue(r["current"]["sell"])
        rows[-1]["benchmark"] = 100
        self.assertFalse(result(rows)["current"]["sell"])
        rows[-1]["benchmark"] = 125
        rows[-1]["basket"]["quote_day"] = rows[-2]["day"]
        self.assertFalse(result(rows)["current"]["sell"])

    def test_do_not_repeat_same_candidate_and_do_not_borrow_foreign_history(self):
        rows = sample()
        rows[-2].update(high=1.12, close=1.035, volume=230)
        rows[-1].update(close=1.001, high=1.02)
        weaken(rows[-1])
        previous = dict(code=CODE, day=rows[-2]["day"], cycle={"state":"卖点候选"})
        self.assertFalse(result(rows, previous=previous)["current"]["sell"])
        previous["code"] = "159507"
        self.assertTrue(result(rows, previous=previous)["current"]["sell"])

    def test_split_adjusts_prices_lots_and_units_at_separate_cutoffs(self):
        from copy import deepcopy
        from radar.cycle_replay import _align_splits
        rows = sample()
        rows[-2]["units"] *= 3
        rows[-1].update(open=.334, high=.335, low=.332, close=.334,
                        split_ratio=3, split_units_day=rows[-2]["day"], volume=300)
        orig = deepcopy(rows)
        adjusted = _align_splits(rows)
        self.assertEqual(rows, orig)
        self.assertEqual(_align_splits(rows[:-1]), rows[:-1])
        self.assertEqual(adjusted[-3]["units"], 3*rows[-3]["units"])
        self.assertEqual(adjusted[-2]["units"], rows[-2]["units"])
        self.assertEqual(adjusted[-2]["volume"], 300)
        self.assertEqual(adjusted[-2]["financing"], rows[-2]["financing"])
        r = result(rows)
        self.assertLess(abs(r["change"]), 1)
        self.assertNotIn("breakdown",r["cycle"])
        self.assertLess(abs(r["cycle"]["funds"]["units"]), 1)
        rows[-1]["split_ratio"] = 0
        with self.assertRaises(ValueError):
            result(rows)
