from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from radar.analyzer import extract_json_object
from radar.config import ROOT_DIR
from radar.db import RadarDB
from radar.market import LiveQuote
from radar.news import normalize_fingerprint, score_news_item
from radar.verifier import judge_intraday_signal


class RadarUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.watchlist = json.loads((ROOT_DIR / "config" / "watchlist.json").read_text(encoding="utf-8"))

    def test_rule_filter_scores_export_control_high_and_drops_noise(self) -> None:
        score, hits, etfs, cat = score_news_item(
            "美国商务部BIS宣布新增半导体设备出口管制并扩大实体清单",
            "涉及光刻机与先进封装设备",
            "us_bis_official",
            self.watchlist,
        )
        self.assertGreaterEqual(score, 10)
        self.assertIn("588170", etfs)
        self.assertEqual(cat, "us_chip_control")
        self.assertTrue(any("实体清单" in h or "出口管制" in h for h in hits))

        noise_score, _, _, _ = score_news_item(
            "某公司发布关于股票交易异常波动的公告",
            "与半导体无关的常规提示",
            "eastmoney_724",
            self.watchlist,
        )
        self.assertEqual(noise_score, 0)

        bis_paperwork, _, _, _ = score_news_item(
            "[美国BIS官方] Agency Information Collection Activities; Submission to the Office of Management and Budget",
            "routine OMB review",
            "us_bis_official",
            self.watchlist,
        )
        self.assertEqual(bis_paperwork, 0)

    def test_fingerprint_dedup(self) -> None:
        fp1 = normalize_fingerprint("【突发】美国升级芯片出口管制！", "eastmo")
        fp2 = normalize_fingerprint("突发 美国升级芯片出口管制", "eastmo")
        self.assertEqual(fp1, fp2)

    def test_intraday_high_open_fade_aborts_and_low_open_reversal_confirms(self) -> None:
        etf_cfg = self.watchlist["etfs"][0]
        thresholds = self.watchlist["intraday_thresholds"]

        # Case 1: +4.5% high open then drops below VWAP -> 放弃
        q_fade = LiveQuote("sh588170", "588170", "科创半导体ETF华夏", 1.02, 1.0, 1.045, 1.05, 1.015, 2.0, 500000, 510000, "")
        mins_fade = {"trade_date": "2026-12-25", "points": [{"time": "0935", "price": 1.02, "cum_vol": 500000, "cum_amt": 518000, "vwap": 1.036}]}
        res_fade = judge_intraday_signal(etf_cfg, q_fade, mins_fade, avg_vol_5d=4000000, thresholds=thresholds, checkpoint="09:35")
        self.assertEqual(res_fade["verdict"], "放弃")

        # Case 2: -1.8% low open then reverses above open & VWAP with strong volume -> 走通
        q_rev = LiveQuote("sh588170", "588170", "科创半导体ETF华夏", 1.005, 1.0, 0.982, 1.008, 0.98, 0.5, 1200000, 1194000, "")
        mins_rev = {"trade_date": "2026-12-25", "points": [{"time": f"09{m:02d}", "price": 1.005, "cum_vol": 1200000, "cum_amt": 1194000, "vwap": 0.995} for m in range(30, 60)]}
        res_rev = judge_intraday_signal(etf_cfg, q_rev, mins_rev, avg_vol_5d=4000000, thresholds=thresholds, checkpoint="10:00")
        self.assertEqual(res_rev["verdict"], "走通")

    def test_db_persistence_and_usage_cap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = RadarDB(Path(tmp) / "test.db")
            try:
                nid = db.insert_news_if_new(
                    {
                        "fingerprint": "fp-1",
                        "source": "eastmoney_724",
                        "title": "测试半导体快讯",
                        "summary": "摘要",
                        "rule_score": 8,
                        "matched_etfs": ["588170"],
                        "status": "queued",
                    }
                )
                self.assertIsNotNone(nid)
                dup = db.insert_news_if_new({"fingerprint": "fp-1", "source": "eastmoney_724", "title": "测试半导体快讯"})
                self.assertIsNone(dup)
                db.record_ai_usage(100, 50)
                self.assertEqual(db.get_ai_calls_today(), 1)
            finally:
                db.close()

    def test_extract_json_object_handles_fenced_blocks(self) -> None:
        parsed = extract_json_object('```json\n{"severity": "高", "action_bias": "观望"}\n```')
        self.assertEqual(parsed["severity"], "高")

    def test_etf_judgments_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = RadarDB(Path(tmp) / "j.db")
            try:
                db.save_etf_judgments(
                    trade_date="2026-12-25",
                    checkpoint="13:05",
                    market_tone="海外偏弱，低位看承接，高位不追。",
                    judgments=[
                        {
                            "code": "588170",
                            "stance": "暂不接飞刀",
                            "stance_tone": "stop",
                            "one_liner": "低位但暂无资金承接，先等止跌。",
                            "reason_news": "BIS 新规落地偏利好国产设备。",
                            "reason_odds": "近10日回调深，赔率友好。",
                            "reason_tape": "全天压在均价下方未放量。",
                            "next_trigger": "等放量站稳均价线上方再看。",
                        }
                    ],
                    model="gpt-5.4-mini",
                )
                rows = db.get_etf_judgments()
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["stance"], "暂不接飞刀")
                self.assertEqual(rows[0]["etf_code"], "588170")
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
