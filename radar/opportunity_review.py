"""Offline only. Evaluate sealed observations, separately from signal generation."""
from __future__ import annotations

import argparse
import csv
import json
from math import prod
from pathlib import Path
from statistics import mean, median

from . import sector_replay, expectations, sectors, opportunities


def names(row):
    return {n for n,v in row["items"].items() if v["category"]!="宽基" and "returns" in v}


def lists(r, baseline):
    if r["day"]!=baseline["day"]:
        raise ValueError("基准日期不一致")
    old = baseline["panorama"]["calls"]["theme"]
    plan = r["opportunities"]
    lead = plan["leader"]
    # Previous two-list research screen, without the new pressure or aging filters.
    raw = []
    for n in sorted(names(r)):
        v = r["items"][n]
        if (lead and opportunities.independent(n,lead) and v["persistent"] and n not in r["fading"]
                and not opportunities.strong(v) and v["relative"]["5"]<0
                and v["location"]<.75 and v["down_net"]>0):
            raw.append(n)
    candidates = [x for x in plan["watch"] if x["label"] in ("提前观察","布局观察") and not x["cooled"]]
    ready = [x for x in candidates if x.get("pressure",{}).get("ready")]
    without_calendar = sorted(candidates,key=lambda x:(x["label"]!="布局观察",-x["positive"]/x["covered"],x["name"]))
    return {"旧版正式提名":[old["target"]] if old["target"] else [],
            "旧版日常关注":old["watch"], "上一轮潜伏初筛":raw,
            "新版潜伏观察":[x["name"] for x in candidates],
            "新版承接改善":[x["name"] for x in ready],
            "有日程且承接改善":[x["name"] for x in ready if x["event"]],
            "新版首位":[x["name"] for x in candidates[:1]],
            "关闭日历排序首位":[x["name"] for x in without_calendar[:1]],
            "当前走强":[x["name"] for x in plan["active"]],
            "走强并有日程":[x["name"] for x in plan["active"] if x["event"]]}


def future(rows,i,n,h):
    if i+h>=len(rows) or not all(n in names(r) for r in rows[i:i+h+1]):
        return None
    # Rebuild the path from daily observations, avoiding reconstituted lookback labels.
    daily = [1+r["items"][n]["returns"]["1"]/100 for r in rows[i+1:i+h+1]]
    path = [100*(prod(daily[:k])-1) for k in range(1,h+1)]
    ret = round(path[-1],4)
    ex = round(ret-100*(rows[i+h]["benchmark"]/rows[i]["benchmark"]-1),4)
    low = round(min([0.,*path]),4)
    return dict(end=rows[i+h]["day"],ret=ret,excess=ex,low=low,win=ret>0 and ex>0,
                stable=ret>0 and ex>0 and low>=-3)


def evaluate(rows,base,h=5):
    if len(rows)!=len(base) or any(a["day"]>=b["day"] for a,b in zip(rows,rows[1:])):
        raise ValueError("缺少基准或交易日顺序错误")
    # Freeze the entire set before evaluating any future outcome.
    days = [lists(r,b) for r,b in zip(rows,base)]
    scores = [{n:future(rows,i,n,h) for n in names(r)} for i,r in enumerate(rows)]
    seen,results={},[]
    for i,(r,groups) in enumerate(zip(rows,days)):
        plan=r["opportunities"]
        for group,picks in groups.items():
            for n in picks:
                if i-seen.get((group,n),-99)<=5:
                    continue
                seen[group,n]=i
                source=plan["leader"]
                if group in ("新版潜伏观察","新版承接改善","有日程且承接改善","新版首位","关闭日历排序首位"):
                    source=next(x["source"] for x in plan["watch"] if x["name"]==n)
                detail=plan["detail"][n]
                event=detail["event"]
                x=dict(day=r["day"],group=group,name=n,source=source,
                       pressure=detail["pressure"]["stage"],event=event["title"] if event else None,
                       prior=r["items"][n]["relative"]["5"], horizon=h)
                results.append(x)
                outcome=scores[i].get(n)
                if not outcome:
                    continue
                x.update(outcome)
                peers=[k for k,v in scores[i].items() if k!=n and v]
                if peers:
                    x["peer"]=mean(scores[i][k]["win"] for k in peers)
                if source and source!=n:
                    j=next((k for k in range(i+1,min(i+6,len(rows))) if source in rows[k]["fading"]),None)
                    if not j:
                        continue
                    x.update(fade=rows[j]["day"],lead=j-i)
                    after=scores[j].get(n)
                    prior=scores[j].get(source)
                    if after and prior:
                        x.update(switch=after["win"] and after["ret"]>prior["ret"],
                                 after=after["ret"],old=prior["ret"],after_end=after["end"])
    return days,results


def stats(rows):
    valid=[x for x in rows if "win" in x]
    switches=[x for x in rows if "switch" in x]
    return dict(calls=len(rows),count=len(valid),wins=sum(x["win"] for x in valid),
                stable=sum(x["stable"] for x in valid),
                median=round(median(x["excess"] for x in valid),3) if valid else None,
                low=round(median(x["low"] for x in valid),3) if valid else None,
                peers=round(mean(x["peer"] for x in valid)*100,2) if valid and all("peer" in x for x in valid) else None,
                events=len({(x["source"],x["fade"]) for x in switches}),
                pairs=len(switches),switched=sum(x["switch"] for x in switches))


def before_cooling(rows, days):
    """Use the same new cooling dates and observation windows for all daily lists.
    Count each candidate once per date. Do not cluster seven simultaneous fades as seven wins.
    """
    for i,r in enumerate(rows):
        sources = r["panorama"]["calls"]["theme"]["sources"]
        if not sources or i<5 or i+5>=len(rows):
            continue
        returns = [future(rows,i,n,5) for n in sources]
        if not all(returns):
            continue
        old = median(q["ret"] for q in returns)
        for group in ("旧版日常关注","上一轮潜伏初筛","新版潜伏观察","新版首位","新版承接改善"):
            found = {}
            for j in range(i-5,i):
                for name in days[j][group]:
                    v = rows[j]["items"][name]
                    if (all(opportunities.independent(n,name) for n in sources)
                            and v["relative"]["5"]<0 and v["location"]<.75 and not opportunities.strong(v)):
                        found.setdefault(name,j)
            common = dict(day=r["day"],sources="、".join(sources),group=group,old=old)
            if not found:
                yield common
            for name,j in found.items():
                after = future(rows,i,name,5)
                hold = future(rows,j,name,i+5-j)
                if not after or not hold:
                    yield dict(common,name=name)
                    continue
                reached = after["win"] and after["ret"]>old
                yield dict(common,name=name,first=rows[j]["day"],lead=i-j,after=after["ret"],
                           end=after["end"],ret=hold["ret"],low=hold["low"],excess=hold["excess"],
                           reached=reached,stable=reached and hold["stable"])


def export(rows,base,folder):
    folder.mkdir(parents=True,exist_ok=True)
    def save(file,headers,data):
        with (folder/file).open("w",encoding="utf-8-sig",newline="") as f:
            writer=csv.writer(f)
            writer.writerow(headers.values())
            for entry in data:
                writer.writerow([entry.get(key) for key in headers])
    totals,detail=[],[]
    for h in (5,10):
        days,scores=evaluate(rows,base,h)
        detail.extend(scores)
        for month in ["全部",*sorted({r["day"][:7] for r in rows})]:
            for group in days[0]:
                sample=[x for x in scores if x["group"]==group and (month=="全部" or x["day"].startswith(month))]
                totals.append(dict(month=month,group=group,horizon=h,**stats(sample)))
    daily=[]
    for r,choices in zip(rows,days):
        plan=r["opportunities"]
        daily.append(dict(day=r["day"],through=r["through"],source=plan["leader"],
                          calendar="、".join(e["date"]+" "+e["title"] for e in plan["calendar"] if e["days"]>0),
                          pressure="、".join(x["name"]+" "+x["pressure"]["stage"] for x in plan["watch"]),
                          **{g:"、".join(v) for g,v in choices.items()}))
    save("daily.csv",dict(day="收盘日",through="申赎截至",source="参照热点",calendar="当时已知的未来日程",
                          pressure="潜伏方向卖压",**{k:k for k in days[0]}),daily)
    save("signals.csv",dict(day="判断日",group="筛选",name="方向",source="参照热点",pressure="卖压",event="当时预期",
         prior="此前5日相对沪深300百分点",horizon="交易日数",end="评价日",ret="后续涨跌%",excess="超额百分点",
         low="相对判断日收盘最低涨跌%",win="上涨且跑赢沪深300",stable="同时未跌超3%",peer="同期其他主题达标比例",
         fade="后5日内首次退潮",lead="领先交易日",switch="退潮后上涨且跑赢基准及原热点",after="退潮后涨跌%",
         old="原热点退潮后涨跌%",after_end="退潮后评价日"),detail)
    save("summary.csv",dict(month="月份",group="筛选",horizon="交易日数",calls="去重条数",count="可评价",wins="上涨且跑赢",
         stable="同时未跌超3%",median="超额中位数百分点",low="期间最低涨跌中位数%",peers="同期其他主题达标率%",
         events="退潮事件数",pairs="有退潮且可评价",switched="退潮后上涨且跑赢基准及原热点"),totals)
    save("cooling.csv",dict(day="退潮日",sources="当日新退潮",group="筛选",name="提前发现",first="首次入选",lead="提前交易日",
         after="退潮后5日涨跌%",old="原热点同期涨跌中位数%",end="评价日",ret="首次观察至评价日涨跌%",low="相对观察日最低涨跌%",
         excess="全程超额百分点",reached="退潮后上涨且跑赢基准与原热点",stable="同时全程上涨跑赢且未跌超3%"),before_cooling(rows,days))
    return totals


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--start",required=True)
    parser.add_argument("--end",required=True)
    parser.add_argument("--calendar",type=Path)
    parser.add_argument("--baseline",type=Path,help="可选的同日期旧版封存判断 JSON 数组")
    args=parser.parse_args()
    raw=json.loads(args.archive.read_text())
    events=expectations.read(args.calendar) if args.calendar else ()
    results=[r for r in sector_replay.replay(sector_replay.lagged(x for x in raw if x["day"]<=args.end),(),
                                            sectors.universe(),events=events) if r["day"]>=args.start]
    if not results:
        parser.error("无可用交易日")
    # The unchanged original scanner and the new observer run side by side.
    base=json.loads(args.baseline.read_text()) if args.baseline else results
    export(results,base,args.output)
