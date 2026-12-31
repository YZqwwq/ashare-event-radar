from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from radar import expectations as agenda, opportunities as opp, opportunity_review as review
from radar import sector_replay, sector_book, sectors
from radar.config import BJ_TZ
from radar.db import RadarDB
from test_panorama import sample, CODE, GROUPS


def bars():
    path=[-.02,.005,-.01,-.02,.02,.005,.01,-.01,.003,.01]
    return [dict(funds={"f": {"return":r,"amount":amt}}) for r,amt in zip(path,[180,100,180,180,100,100,100,70,95,140])]


def group(hot):
    return dict(returns={"3":6 if hot else -2,"1":1},relative={"5":5 if hot else -3,"3":3 if hot else -1},
                withdrawal=False, down_net=50,activity=1.4,location=.94 if hot else .4,
                hot=hot,category="科技",persistent=True,
                flow=dict(valid=True,members=["f"],net={"5":50000000},covered=1,positive=1))


def market():
    return dict(day="2026-08-03",through="2026-07-31",fading=[],
                items={"网安":group(True),"信创":group(False),"机器人":group(False)},
                panorama={"market":{"state":"涨跌分化"}})


class CalendarTests(TestCase):
    def test_revision_cancel_and_no_lookahead(self):
        first=agenda.read()[0]
        edit=dict(first,known="2026-08-10",date="2026-08-26")
        stop=dict(edit,known="2026-08-12",cancelled=True)
        sequence=[stop,first,edit]
        self.assertEqual(agenda.calendar("2026-07-30",sequence),[])
        self.assertEqual(agenda.calendar("2026-08-09",sequence)[0]["date"],"2026-08-19")
        self.assertEqual(agenda.calendar("2026-08-10",sequence)[0]["days"],16)
        self.assertEqual(agenda.calendar("2026-08-12",sequence),[])
        self.assertEqual(agenda.calendar("2026-08-19",[first])[0]["status"],"等待结果")
        self.assertEqual(agenda.calendar("2026-08-23",[first]),[])

    def test_import_invalid(self):
        row=agenda.read()[0]
        with TemporaryDirectory() as d:
            path=Path(d)/"test.json"
            for rows in ([row,row],[dict(row,url="javascript:alert(1)")],[dict(row,date="错误")]):
                path.write_text(json.dumps(rows))
                with self.assertRaises(ValueError):
                    agenda.read(path)

    def test_live_headline_cutoffs_and_safe_hint(self):
        at=datetime(2026,8,3,15,tzinfo=BJ_TZ).timestamp()
        record=dict(id=123,title="机器人大会将于2026年8月17日召开",url="https://example.test/a",
                    fetched_at=at,published_at="2026-08-03T06:59:00Z")
        variants=[dict(record,**x) for x in [{"title":"传闻"+record["title"]},{"published_at":"2026-08-03 15:00:01"},
             {"fetched_at":at+1},{"title":"机器人将于明天举办"},{"url":"data:a"},{"title":"机器人将于2026年2月31日发布"}]]
        self.assertFalse(agenda.hints("2026-08-03",variants,["机器人"]))
        hints=agenda.hints("2026-08-03",[record,record],["机器人"])
        self.assertEqual(len(hints),1)
        result=opp.scan(bars(),market(),[],hints)
        self.assertEqual(result["calendar"][0]["status"],"待核实")
        self.assertIsNone(result["detail"]["机器人"]["event"])

    def test_news_query_offline_only(self):
        with TemporaryDirectory() as d:
            db=RadarDB(Path(d)/"offline.db")
            try:
                for i in range(2):
                    db.insert_news_if_new(dict(fingerprint=str(i),title="机器人将于2026年8月19日发布",
                                              source="fixture",published_at="2026-08-03",fetched_at=100+i))
                self.assertEqual(len(db.schedule_news(100)),1)
            finally:
                db.close()


class PressureTests(TestCase):
    def test_retest_and_missing(self):
        self.assertTrue(opp.pressure(bars(),["f"])["ready"])
        self.assertEqual(opp.pressure(bars(),["f","missing"])["stage"],"数据不足")
        h=bars()
        h[-1]["funds"]["f"]["return"]=-.08
        self.assertEqual(opp.pressure(h,["f"])["stage"],"仍在破低")
        h=bars()
        h[-3]["funds"]["f"]["amount"]=500
        self.assertEqual(opp.pressure(h,["f"])["stage"],"卖压未减")
        h[-3]["funds"]["f"]["return"]=.01
        self.assertEqual(opp.pressure(h,["f"])["stage"],"反弹待回踩")

    def test_unrelated_hot_entry_and_invalidation(self):
        r=market()
        r["opportunities"]=plan=opp.scan(bars(),r,[],agenda.read())
        self.assertEqual([x["name"] for x in plan["watch"]],["机器人"])
        self.assertEqual(plan["watch"][0]["label"],"提前观察")
        self.assertEqual(plan["watch"][0]["event"]["id"],"wrc26")
        nxt=dict(r,day="2026-08-04",through=r["day"],fading=["网安"])
        still=opp.scan(bars(),nxt,[r],[])
        self.assertTrue(still["watch"][0]["cooled"])
        self.assertEqual(still["watch"][0]["since"],r["day"])
        h=bars()
        h[-1]["funds"]["f"]["return"]=-.2
        risk=opp.scan(h,nxt,[r],[])
        self.assertEqual(risk["watch"][0]["pressure"]["stage"],"仍在破低")
        self.assertEqual(risk["watch"][0]["label"],still["watch"][0]["label"])
        nxt["items"]["机器人"]["persistent"]=False
        stop=opp.scan(h,nxt,[r],[])
        self.assertFalse(stop["watch"])
        self.assertEqual(stop["ended"][0]["reason"],"申购未持续")

    def test_market_pause_and_no_funding(self):
        r=market()
        r["panorama"]["market"]["state"]="普遍退潮"
        self.assertEqual(opp.scan(bars(),r,[],[])["watch"][0]["label"],"只观察")
        r["items"]["机器人"]["persistent"]=False
        self.assertFalse(opp.scan(bars(),r,[],agenda.read())["watch"])

    def test_no_leader_no_successor(self):
        r=market()
        del r["items"]["网安"]
        self.assertFalse(opp.scan(bars(),r,[],[])["watch"])

    def test_calendar_only_breaks_ties_within_stage(self):
        r=market()
        r["items"]["军工"]=group(False)
        self.assertEqual(opp.scan(bars(),r,[],[])["watch"][0]["name"],"军工")
        self.assertEqual(opp.scan(bars(),r,[],agenda.read())["watch"][0]["name"],"机器人")

    def test_point_in_time_and_restart(self):
        raw=sample()
        a=list(sector_replay.replay(sector_replay.lagged(raw),[CODE],GROUPS,events=agenda.read()))
        changed=deepcopy(raw)
        changed[-1]["funds"][CODE]["amount"]*=200
        changed[-2]["disclosure"]={}
        late=dict(agenda.read()[0],known=raw[-1]["day"],themes=["半导体设备"],id="late")
        b=list(sector_replay.replay(sector_replay.lagged(changed),[CODE],GROUPS,events=agenda.read()+[late]))
        self.assertEqual(a[:-1],b[:-1])
        self.assertIn("plan",a[-1]["etfs"][CODE]["tracking"])
        with TemporaryDirectory() as d,patch.object(sectors,"universe",return_value=GROUPS):
            book=sector_book.SectorBook(Path(d),[CODE])
            at=datetime(2026,9,1,18,tzinfo=BJ_TZ)
            with patch.object(sector_book.sector_data,"collect",return_value=raw):
                book.refresh(at)
            old=book.state[1][-2]["opportunities"]
            (Path(d)/"expectations.json").write_text(json.dumps([dict(late,known="2026-08-01")]))
            newer=sector_book.SectorBook(Path(d),[CODE])
            self.assertEqual(newer.state[1][-2]["opportunities"],old)
            self.assertNotEqual(newer.overview()["opportunities"],book.overview()["opportunities"])

    def test_window_and_maturity(self):
        r=market()
        r["benchmark"]=100
        r["items"]["机器人"]["returns"]["1"]=80
        path=[r]+[deepcopy(r) for _ in range(5)]
        for i,v in enumerate([1,-6,4,2,1],1):
            path[i]["items"]["机器人"]["returns"]["1"]=v
        self.assertIsNone(review.future(path,1,"机器人",5))
        value=review.future(path,0,"机器人",5)
        self.assertTrue(value["win"])
        self.assertFalse(value["stable"])
        self.assertAlmostEqual(value["low"],-5.06)
