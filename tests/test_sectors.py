"""Offline fixtures for dated evidence, archive isolation and signal boundaries."""
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from radar import points, sector_book, sector_compare, sector_data, sector_replay, sectors, tracking
from radar.config import BJ_TZ
from test_points import signal, WHEN

CODE = "588170"
GROUPS = {"半导体设备": ("科技", sectors.PEERS[CODE])}


def fixture(n=25):
    result = []
    for i in range(n):
        d = (date(2026, 7, 1) + timedelta(days=i)).isoformat()
        basket = dict(covered=20, total=20, up=12, down=8, outside_total=15, outside_up=9, as_of=d, quote_day=d)
        price = 1 + (i%7)*.001
        funds = {c:dict(open=price, high=price+.01, low=price-.01, close=price, volume=1000,
                        basket=basket, amount=12000) for c in sectors.PEERS[CODE]}
        info = {c:dict(units=100000+i*100, nav=j+1, financing=11000) for j,c in enumerate(funds)}
        result.append(dict(day=d, funds=funds, disclosure=info, benchmark=3000+i))
    return result


def history(data):
    hist = []
    for frame in sector_replay.lagged(data):
        sectors.append_close(hist, frame)
    return hist


def reports(data):
    return list(sector_replay.replay(sector_replay.lagged(data), [CODE], GROUPS))


class SectorTests(TestCase):
    def test_money_not_sum_of_units(self):
        item = reports(fixture())[-1]["items"]["半导体设备"]["flow"]
        self.assertEqual(item["net"]["5"], 5*100*(1+2+3))
        self.assertEqual((item["streak"],item["positive"]), (20,3))
        self.assertEqual(item["giveback"], 0)
        self.assertEqual(item["pct"]["5"], round(100*500/101800, 3))
        self.assertEqual(item["through"], "2026-07-24")

    def test_lag_and_suffix_invariance(self):
        data = fixture()
        snapshot = reports(data)
        data[-1]["disclosure"][CODE]["units"] = 10**12
        data[-1]["funds"][CODE].update(units=10**12, nav=1, news="lookahead")
        self.assertEqual(snapshot, reports(data))
        self.assertEqual(snapshot[:-1], reports(data[:-1]))
        self.assertNotIn("lookahead", json.dumps(snapshot))

    def test_wrong_lag_and_duplicate_are_rejected(self):
        frame = next(sector_replay.lagged(fixture()))
        h = []
        sectors.append_close(h, frame)
        with self.assertRaises(ValueError):
            sectors.append_close(h, frame)
        with self.assertRaises(ValueError):
            sectors.append_close(h, dict(frame, day="2026-07-02", through="2026-07-02"))

    def test_missing_member_does_not_imply_redemptions(self):
        data = fixture()
        del data[13]["disclosure"][CODE]["nav"]
        r = reports(data)[-1]
        self.assertFalse(r["items"]["半导体设备"]["flow"]["valid"])
        self.assertEqual(r["watch"], [])
        self.assertEqual(r["etfs"][CODE]["tracking"]["level"], "数据不足")

    def test_ex_date_one_close_after_unit_registration(self):
        data = fixture()
        for i, r in enumerate(data):
            if i >= 12:
                row = r["disclosure"][CODE]
                row["units"] *= 3
                row["nav"] /= 3
            if i >= 13:
                bar = r["funds"][CODE]
                for k in ("close","open","high","low"):
                    bar[k] /= 3
                bar["volume"] *= 3
        h = history(data)
        self.assertEqual(h[12]["funds"][CODE]["unit_factor"], 3)
        self.assertEqual(h[13]["funds"][CODE]["split_ratio"], 3)
        self.assertEqual(sectors.flow(h,[CODE])["net"]["20"], 2000)
        self.assertTrue(reports(data)[-1]["etfs"][CODE]["tracking"]["own"]["valid"])

    def test_split_without_confirmation_is_unknown(self):
        data = fixture()
        data[15]["disclosure"][CODE]["nav"] /= 3
        self.assertFalse(sectors.flow(history(data), [CODE])["valid"])

    def test_direction_history_only_mature_non_overlapping_events(self):
        data = [dict(fading=["A"] if i in (1,3,9) else [], watch=["B"],
                     items={"B":{"relative":{"5":.5}}}) for i in range(13)]
        self.assertEqual(sectors.followups(data[:6]), [])
        result = sectors.followups(data)
        self.assertEqual(result[0]["n"],1)
        self.assertTrue(result[0]["sparse"])

    def test_news_timestamp_and_magnitude(self):
        valid = dict(direction="偏空", severity="高", known=WHEN.isoformat())
        future = dict(valid,known=(WHEN+timedelta(seconds=1)).isoformat())
        result = tracking._events([valid, future, dict(valid,severity="中")], WHEN, "2026-01-01")
        self.assertEqual((result["major"],result["other"]), (1,1))

    @patch.object(sectors, "universe", return_value=GROUPS)
    def test_archive_backfill_and_incomplete_refresh(self, _universe):
        with TemporaryDirectory() as folder:
            book = sector_book.SectorBook(Path(folder), [CODE])
            at = datetime(2026, 7, 26, 11, 0, tzinfo=BJ_TZ)
            with patch.object(sector_data,"collect",return_value=fixture()) as get:
                first = book.refresh(at)
                self.assertEqual(get.call_args.args[1],"2026-07-25")
                self.assertEqual(first,book.refresh(at))
            reloaded = sector_book.SectorBook(Path(folder), [CODE])
            self.assertEqual(first,reloaded.overview())
            with patch.object(sector_data,"collect",return_value=[]), self.assertRaises(ValueError):
                book.refresh(at)
            self.assertEqual(book.overview(),first)
            # The same three funds cannot represent 70% of the full eight-fund sector.
            book.groups = {"半导体设备": ("科技", tuple(str(i) for i in range(5))+sectors.PEERS[CODE])}
            with patch.object(sector_data, "collect", return_value=fixture()), self.assertRaises(ValueError):
                book.refresh(at)
            self.assertEqual(book.overview(), first)
            self.assertEqual(json.loads(book.path.read_text()), fixture())

    def test_no_sector_gate_intraday_or_for_another_code(self):
        s = signal()
        s["sector_context"] = {"day":WHEN.date().isoformat(),"code":"000000","through":"2026-01-01"}
        points.prepare(s,WHEN)
        self.assertNotIn("tracking",s["points"])
        s = signal()
        s["sector_context"] = {}
        points.prepare(s,WHEN.replace(hour=12))
        self.assertNotIn("考虑买入",s["points"]["allowed"])
        self.assertNotIn("tracking",s["points"])

    def test_weak_redemptions_at_low_do_not_trigger_new_sell(self):
        data = fixture()
        for i, day in enumerate(data):
            for v in day["disclosure"].values():
                v["units"] = 100000-i*100
        latest = data[-1]["funds"][CODE]
        latest.update(close=.997,low=.99)
        latest["basket"].update(up=2,down=18,outside_up=1)
        row = reports(data)[-1]["etfs"][CODE]
        self.assertTrue(row["tracking"]["redemption_alert"])
        self.assertFalse(row["sell"] or row["buy"])

    def test_turnover_and_breadth_without_selecting_etf(self):
        data = fixture()
        with TemporaryDirectory() as folder:
            book = sector_book.SectorBook(Path(folder), [CODE])
            book.state = book.build(data)
            packet = dict(code=CODE,current=True,observations=[],daily=[[d["day"]] for d in data[:-1]])
            book.attach(packet, datetime(2026, 7, 25, 12, tzinfo=BJ_TZ))
            prev = packet["observations"][-1]
            self.assertEqual(prev["day"],data[-2]["day"])
            self.assertEqual(prev["up"],12)
            self.assertEqual(prev["turnover_pct"],round(1000*10000/102200,3))
            self.assertNotIn("sector_context",packet)

    def test_sector_support_cannot_replace_two_days_of_breadth(self):
        data = fixture()
        # First rebound after a pullback, regular turnover, no large one-day jump.
        for i, day in enumerate(data):
            day["benchmark"] = 3000
            for bar in day["funds"].values():
                px = ([1.01, 1.009, 1.008, 1.007, 1.006, 1.005, 1.004, 1.003,
                       1.002, 1.001, 1, 1.001, 1.002, 1.003, 1.004, 1.005, 1.004,
                       1.003, 1.002, 1.001, 1, 1, 1.001, 1.002, 1.003])[i]
                bar.update(close=px, open=px, high=px+.002, low=px-.002)
        result = reports(data)[-1]["etfs"][CODE]
        self.assertTrue(result["buy"])
        self.assertFalse(result["sell"])
        del data[-2]["funds"][CODE]["basket"]
        result = reports(data)[-1]["etfs"][CODE]
        self.assertFalse(result["buy"])
        self.assertIsNone(result["continued"])

    def test_no_label_for_unfinished_horizon(self):
        rows = [dict(day=str(i),etfs={CODE:dict(close=i+10,open=i+10,buy=True,sell=False,
                         baseline=dict(buy=False,sell=False))}) for i in range(6)]
        events = [x for x in sector_compare.outcomes(rows) if x["label"]=="新买"]
        self.assertEqual(sector_compare.summary(events)["mature"],1)
        self.assertEqual(events[0]["change"],50)
        self.assertIsNone(events[-1]["change"])
