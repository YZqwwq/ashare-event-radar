"""Offline regression for one fund. Remote PostgreSQL round trips are checked separately."""
import json
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from radar import points, regime, strategy
from radar.analyzer import EventAnalyzer
from radar.db import RadarDB
from radar.service import RadarEngine
from test_ladder import A, B, C, prepared, WHEN


def signal():
    s = prepared()[0]
    s["basket"].update(total=20, covered=20, up=15, down=5, outside_total=15, outside_up=10)
    for row in s["observations"]:
        row.update(total=20, covered=20, up=11, down=6)
    s["turnover_pct"] = 3
    s["intraday"].update(etf_code=A, volume_basis="同期", vol_ratio=1.3)
    return s


def model():
    return EventAnalyzer(SimpleNamespace(openai_api_key="test", daily_ai_limit=10, openai_model="fixture"), Mock())


def reply(s, short):
    rules = strategy.candidates(s)["horizons"]
    out = {k: dict(action=v["action"], reason="板块跟随", trigger="关注前低") for k, v in rules.items()}
    out["short"]["action"] = short
    out["review"] = "先看反证"
    return out


class PointTests(TestCase):
    def test_low_recovery_and_temporary_bounce(self):
        s = signal()
        self.assertIn("考虑买入", points.assess(s, WHEN)["allowed"])
        s["observations"][-1]["up"] = 1
        self.assertNotIn("考虑买入", points.assess(s, WHEN)["allowed"])
        s["basket"].update(up=10, outside_up=5)
        self.assertFalse(points.assess(s, WHEN)["spread"])

    def test_sell_does_not_require_an_account_and_new_low_does_not_move_level(self):
        s = signal()
        s["price"] = s["daily"][-1][5] = .96
        s["basket"].update(up=5, down=15, outside_up=4)
        v = points.assess(s, WHEN)
        self.assertEqual(v["low"], 1.)
        self.assertIn("考虑卖出", v["allowed"])
        self.assertNotIn("考虑买入", v["allowed"])
        s["price"] = s["daily"][-1][5] = 1.16
        s["daily"][-2][5] = 1.19
        self.assertIn("考虑卖出", points.assess(s, WHEN)["allowed"])
        s["basket"]["quote_day"] = "2026-12-12"
        self.assertNotIn("考虑卖出", points.assess(s, WHEN)["allowed"])

    def test_no_future_incomplete_or_intraday_confirmation(self):
        s = signal()
        s["daily"].pop()
        self.assertEqual(points.assess(s, WHEN)["allowed"], ["等待确认"])
        s["intraday"]["checkpoint"] = "10:00"
        self.assertNotIn("考虑买入", points.assess(s, WHEN.replace(hour=10))["allowed"])
        s["daily"][-1][0] = "2026-12-30"
        self.assertEqual(points.assess(s, WHEN)["allowed"], ["等待确认"])

    def test_estimated_volume_cannot_confirm_alone(self):
        s = signal()
        s["intraday"].update(volume_basis="线性估算", vol_ratio=10)
        s["turnover_pct"] = None
        self.assertNotIn("考虑买入", points.assess(s, WHEN)["allowed"])

    def test_no_portfolio_or_peer_in_prompt_and_only_valid_complete_model_can_confirm(self):
        s = signal()
        s.update(paper={"code":B}, ladder_view={}, day_rank=2, past_intent={"target":B})
        points.prepare(s, WHEN)
        a = model()
        a.db.get_ai_calls_today.return_value = 0
        def ask(prompt, data, *, token_limit, schema):
            packet = json.loads(data)
            self.assertEqual([r["code"] for r in packet["etfs"]], [A])
            self.assertEqual(set(schema["properties"]), {A})
            for k in ("swing_plan", "day_rank", "ladder_view", B, C, "past_intent", "paper"):
                self.assertNotIn(k, data)
            self.assertFalse(set(packet["etfs"][0]["trend"]["ma"]) & {"5", "10"})
            return json.dumps({A: vote}), {"prompt_tokens":1,"completion_tokens":1}
        a._call_openai = ask
        with patch("radar.intent.analyze", side_effect=AssertionError):
            def run():
                return a.synthesize_etf_judgments(WHEN, [s], "deep")["judgments"][0]
            vote = reply(s, "考虑买入")
            self.assertEqual(run()["stance"], "考虑买入")
            vote["short"]["reason"] = "先买入第一笔"
            self.assertNotEqual(run()["stance"], "考虑买入")
            vote = reply(s, "考虑卖出")
            self.assertEqual(run()["engine"], "rule-fallback")
            vote = reply(s, "考虑买入")
            del vote["medium"]
            self.assertNotEqual(run()["stance"], "考虑买入")
            with self.assertRaises(ValueError):
                a.synthesize_etf_judgments(WHEN, [s, prepared()[1]], "deep")

    def test_one_requested_code_one_saved_result_even_if_legacy_policy_is_configured(self):
        e = RadarEngine.__new__(RadarEngine)
        e._judging = Lock()
        e.watchlist = dict(analysis_mode="single", rotation_policy="staged-v1", etfs=[dict(code=c) for c in (A,B,C)])
        e.db = Mock()
        e.db.get_etf_judgments.return_value = []
        e.analyzer = model()
        e.analyzer.can_call_ai = lambda: False
        e._inputs = Mock(return_value=({}, WHEN, {}, {}))
        with patch("radar.service.evidence", return_value=[prepared()[1]]), patch("radar.intent.enrich"), \
                patch("radar.paper.prepare", side_effect=AssertionError), patch("radar.intent.analyze", side_effect=AssertionError):
            e.run_etf_judgments(mode="deep", code=B)
            e._inputs.assert_called_once_with(B)
            self.assertEqual(list(e.db.save_etf_judgments.call_args.kwargs["snapshots"]), [B])
            out = e.db.save_etf_judgments.call_args.args[3]
            self.assertEqual([r["code"] for r in out], [B])
            self.assertNotIn("ladder", out[0]["research"])
            with self.assertRaises(ValueError):
                e.run_etf_judgments(code="000000")
            e.db.paper_before.assert_not_called()
        e.db.get_etf_judgments.return_value = [dict(etf_code=B, research=out[0]["research"]),
                                               dict(etf_code=C, research={"ladder":{"account":{}}})]
        self.assertEqual(e.focus_code(), B)

    def test_legacy_judgments_do_not_enter_single_recall_but_closing_facts_remain(self):
        s = signal()
        s["closing"] = regime.snapshot(s)
        with TemporaryDirectory() as tmp:
            db = RadarDB(Path(tmp)/"offline-unit.db")
            self.addCleanup(db.close)
            def save(at):
                row = strategy.decide(s, strategy.candidates(s), {})
                db.save_etf_judgments(at.date().isoformat(), "21:00", "", [row], mode="deep",
                                      snapshots={A:s}, as_of=at.isoformat())
            save(WHEN)
            at = WHEN + timedelta(days=1)
            memory = db.memory(A, at, [1], single=True)
            self.assertFalse(memory["recent"])
            self.assertIsNone(memory["deep"])
            self.assertEqual(memory["observations"],[s["closing"]])
            points.prepare(s, WHEN)
            save(WHEN + timedelta(minutes=1))
            self.assertEqual(len(db.memory(A, at, [1], single=True)["recent"]),1)
            self.assertEqual(len(db.memory(A, at, [1])["recent"]),2)

    def test_only_its_quotes_and_evidence_are_loaded(self):
        from radar.market import LiveQuote, MarketClient
        from test_research import bars
        e = RadarEngine.__new__(RadarEngine)
        e.watchlist = json.loads((Path(__file__).resolve().parents[1]/"config"/"watchlist.json").read_text())
        e._judging = Lock()
        e.db, e.market = Mock(), Mock()
        e.db.recent_analyses.return_value = []
        e.db.memory.return_value = dict(deep=None, recent=[], unit_ref=None, similar=[], observations=[])
        e.db.get_etf_judgments.return_value = []
        e.run_backtest = Mock(return_value={})
        e.analyzer = model()
        e.analyzer.can_call_ai = lambda: False
        seq = bars(end=WHEN + timedelta(days=1))
        bar = seq[-1]
        e.market = MarketClient()
        e.market.fetch_quotes = Mock(return_value={"sz159050": LiveQuote(
            "sz159050", C, "机器人", bar.close, seq[-2].close, bar.open, bar.high, bar.low,
            0.08, bar.volume, 1.2, WHEN.strftime("%Y%m%d150000"))})
        e.market.fetch_daily_bars = Mock(return_value=seq)
        tick = signal()["intraday"]
        tick.update(etf_code=C,vwap_diff_pct=.3)
        with patch("radar.service.datetime") as clock, patch("radar.market.datetime", clock), \
                patch("radar.service.check_now", return_value=(tick, "")), \
                patch("radar.feeds.transmission",return_value=None), patch("radar.intent.enrich"), \
                patch("radar.cycle_feeds.load", return_value=[]) as funding, \
                patch("radar.feeds.breadth",return_value=signal()["basket"]):
            clock.now.return_value = WHEN
            e.run_etf_judgments(code=C, mode="deep")
        self.assertEqual(set(e.market.fetch_quotes.call_args.args[0]), {"sz159050","usTSLA","usNVDA"})
        self.assertEqual([x.args[0] for x in e.market.fetch_daily_bars.call_args_list], ["sz159050", "sh000300", "sz159050"])
        e.run_backtest.assert_called_once_with(None,[C])
        self.assertEqual(funding.call_args.args[0], "sz"+C)
        self.assertLess(max(funding.call_args.args[1]), WHEN.date().isoformat())
        self.assertTrue(e.db.memory.call_args.kwargs["single"])
        self.assertEqual(e.db.memory.call_args.args[0], C)
        self.assertTrue(e.db.save_etf_judgments.call_args.args[3][0]["research"]["points"]["closed"])
