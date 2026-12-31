"""Offline fixtures for the public close, lagged disclosures and post-call reviews."""

import json
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from radar import breadth_feeds, market_review, panorama, sector_book, sector_replay
from radar.config import BJ_TZ
from test_sectors import CODE, GROUPS, fixture


def sample():
    rows = fixture(35)
    for i, r in enumerate(rows):
        r["tape"] = {
            "day": r["day"],
            "amount": 1e12,
            "debt": 1e11 + i * 1e8,
            "breadth": {"count": 5000, "up": 1000, "down": 3850, "median": -1.4, "surge": 17, "plunge": 350},
            "industries": {
                str(k): {"share": 4, "turnover": 1, "code": k, "close": 100 + i} for k in range(31)
            },
        }
    return rows


def run(rows):
    return list(sector_replay.replay(sector_replay.lagged(rows), [CODE], GROUPS))


class PanoramaTests(TestCase):
    def test_lag_and_prefix_invariance(self):
        rows = sample()
        base = run(rows)
        for n in (22, 27, 30, 35):
            data = deepcopy(rows[:n])
            data[-1]["tape"].update(debt=1, industries={}, institutions="future", branches="future")
            data[-1]["market_log"] = {"day": "spoiler"}
            self.assertEqual(run(data), base[: n - 21])
        self.assertEqual(base[-1]["panorama"]["market"]["leverage"], 3)
        self.assertEqual(base[-1]["etfs"][CODE]["tracking"]["backdrop"], base[-1]["panorama"]["summary"])

    def test_invalid_day(self):
        data = sample()
        data[2]["tape"]["day"] = data[4]["day"]
        with self.assertRaises(ValueError):
            run(data)

    def test_divergence_and_pause(self):
        data = sample()
        self.assertEqual(run(data)[-1]["panorama"]["market"]["state"], "指数与个股背离")
        data[-1]["benchmark"] -= 100
        report = run(data)[-1]["panorama"]
        self.assertEqual(report["market"]["state"], "普遍退潮")
        self.assertFalse(report["calls"]["theme"]["watch"])
        del data[-1]["tape"]["breadth"]
        self.assertEqual(run(data)[-1]["panorama"]["market"]["state"], "广度缺失")

    def test_missing_bulletin_is_not_copied(self):
        data = sample()
        del data[-2]["tape"]["industries"]
        p = run(data)[-1]["panorama"]
        self.assertEqual(p["industries"], {})
        self.assertNotIn("机构买入", str(p["behavior"]))

    def test_share_normalization(self):
        x = panorama.normalize(sample()[-1]["tape"]["industries"])
        self.assertAlmostEqual(sum(v["share"] for v in x.values()), 100, places=3)
        self.assertFalse(panorama.normalize({"x": {"share": 100}}))

    def test_branches_not_persons(self):
        data = sample()
        data[-2]["tape"]["branches"] = {"count": 2, "active": {"紫阳东路营业部": {"net": 1e8, "amount": 2e8}}}
        p = run(data)[-1]["panorama"]
        self.assertEqual(p["branches"][0]["net"], 1)
        self.assertNotIn("消闲派", str(p))

    def test_no_multi_day_double_count(self):
        r = {"SECURITY_CODE": "1", "NET_BUY_AMT": 30, "EXPLANATION": "日振幅"}
        with patch.object(
            breadth_feeds, "disclosed", return_value=[r, r, dict(r, NET_BUY_AMT=100, EXPLANATION="连续三日")]
        ):
            self.assertEqual(breadth_feeds.institutions("2026-08-03")["net"], 30)

    def test_projection_and_bad_date(self):
        with patch.object(
            breadth_feeds.cycle_feeds,
            "_get",
            return_value=json.dumps({"result": {"count": 1, "data": [{"TRADE_DATE": "2026-08-04"}]}}),
        ) as get:
            with self.assertRaises(ValueError):
                breadth_feeds.institutions("2026-08-03")
            p = get.call_args.args[2]
            self.assertNotIn("D5", p["columns"])
            self.assertNotIn("ALL", p["columns"])
            self.assertEqual(p["filter"], "(TRADE_DATE='2026-08-03')")

    def test_ignore_incomplete_equity_snapshot(self):
        raw = {
            "result": {
                "data": [
                    {"SECUCODE": "600000.SH", "TRADE_DATE": "2026-08-03", "CLOSE_PRICE": 1, "CHANGE_RATE": 1}
                ],
                "count": 1,
                "pages": 1,
            }
        }
        with (
            patch.object(breadth_feeds.cycle_feeds, "_get", return_value=json.dumps(raw)),
            self.assertRaises(ValueError),
        ):
            breadth_feeds.breadth("2026-08-03")

    def test_maturity_and_no_extra_return(self):
        window = run(sample())[-7:]
        c = window[0]["panorama"]["calls"]["industry"]
        c.update(sources=["1"], target="2", fading=["1"])
        self.assertEqual(market_review.grade(window[:-1], "industry", 5)["status"], "未到期")
        for r in window[2:]:
            panel = r["panorama"]["public"]["industries"]
            panel["2"].update(close=500, share=8)
            panel["1"].update(share=2)
        grade = market_review.grade(window, "industry", 5)
        self.assertTrue(grade["win"] and grade["source_faded"])
        self.assertEqual(grade["known"], window[-1]["day"])
        window[-1]["benchmark"] = 1e12
        self.assertEqual(market_review.grade(window, "industry", 5), grade)
        window[-1]["panorama"]["public"]["day"] = "2026-10-01"
        with self.assertRaises(ValueError):
            market_review.grade(window, "industry", 5)

    def test_funds_after_call_and_control(self):
        w = run(sample())[-7:]
        w[0]["panorama"]["calls"]["theme"].update(sources=["1"], fading=["1"], target="2")
        for r in w:
            r["items"] = {str(k): deepcopy(r["items"]["半导体设备"]) for k in range(18)}
            r["watch"] = ["3"]
        w[5]["items"]["2"]["relative"]["5"] = 4
        w[5]["items"]["2"]["flow"]["net"]["5"] = 5
        w[6]["items"]["2"]["flow"]["net"]["5"] = -2e8
        x = market_review.grade(w, "theme", 5)
        self.assertFalse(x["win"])
        self.assertEqual(x["change"], -2)
        w[6]["items"]["2"]["flow"]["net"]["5"] = 5e8
        self.assertTrue(market_review.grade(w, "theme", 5)["win"])

    def test_no_leader_chasing(self):
        item = run(sample())[-1]
        key = "半导体设备"
        item["items"][key].update(hot=True)
        self.assertNotIn(key, panorama.theme_pick(item))

    def test_restart_does_not_rewrite_a_call(self):
        rows = sample()
        with TemporaryDirectory() as tmp, patch.object(sector_book.sectors, "universe", return_value=GROUPS):
            book = sector_book.SectorBook(Path(tmp), [CODE])
            at = datetime(2026, 9, 1, 18, tzinfo=BJ_TZ)
            with patch.object(sector_book.sector_data, "collect", return_value=rows[:-1]):
                before = book.refresh(at)["panorama"]
            rows[-2]["tape"]["breadth"]["up"] = 0
            with patch.object(sector_book.sector_data, "collect", return_value=rows):
                book.refresh(at)
            new = sector_book.SectorBook(Path(tmp), [CODE])
            self.assertFalse(new.load_failed)
            self.assertEqual(before, new.state[1][-2]["panorama"])
