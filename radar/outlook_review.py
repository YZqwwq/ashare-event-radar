"""Score sealed outlooks separately from the close-only forecaster. No live providers."""
from __future__ import annotations

import argparse
import csv
import json
from bisect import bisect_right
from datetime import date, timedelta
from math import prod
from pathlib import Path
from statistics import mean, median

from . import expectations, sector_replay, sectors
from .outlook import HORIZONS

CAPITAL, FEE, LOT = 10_000, .0005, 100
OLD, NEW = "原版", "新版"


def select(row, h, version):
    if version == OLD:
        return next((x for x in row["opportunities"]["watch"]
                     if x["label"] in ("提前观察","布局观察") and not x["cooled"]), {})
    picks = row["outlook"]["horizons"][str(h)]["picks"]
    return picks[0] if picks else {}


def window(days, i, h):
    """Use the session calendar only. One available close is not a T+1 holding period."""
    due = (date.fromisoformat(days[i])+timedelta(days=h)).isoformat()
    if due > days[-1]:
        return None, "未到期"
    j = bisect_right(days, due)-1
    if j <= i:
        return None, "休市"
    return j, ("仅一日" if j == i+1 else "已到期")


def quote(raw, i, code, field):
    b = raw[i]["funds"].get(code,{})
    if not sectors.positive(b.get(field)) or not sectors.positive(b.get("volume")):
        raise ValueError(f"{raw[i]['day']} {code} 缺少可交易行情")
    return b[field]


def trade(raw, i, j, code, cash):
    buy = quote(raw,i+1,code,"open")
    sell = quote(raw,j,code,"close")
    shares = int(cash/(buy*(1+FEE)*LOT))*LOT
    if not shares:
        raise ValueError("本金不足一手")
    fee = (buy+sell)*shares*FEE
    return dict(entry=raw[i+1]["day"],exit=raw[j]["day"],buy=buy,sell=sell,units=shares,
                fees=fee,pnl=(sell-buy)*shares-fee)


def account(scores, raw, start=0, *, require_estimate=False):
    """One wallet. Trades never overlap, and today's close can signal tomorrow's open."""
    cash = peak = CAPITAL
    dd = fees = exposure = free = 0
    trades, path = [], []
    for i,s in enumerate(scores):
        if i<free:
            continue
        day = s["day"]
        path.append([day, cash])
        if i<start or not s["code"] or s["status"]!="已到期":
            continue
        if require_estimate and s["median"] is None:
            continue
        j = s["end"]
        if j<=i+1:
            raise ValueError("不能当日买卖")
        t = trade(raw,i,j,s["code"],cash)
        # Day-end equity, including uninvested cash and the applicable fees.
        for k in range(i+1,j+1):
            held = (quote(raw,k,s["code"],"close")-t["buy"]*(1+FEE))*t["units"]
            equity = cash+(held if k<j else t["pnl"])
            peak = max(peak,equity)
            dd = min(dd,100*(equity/peak-1))
            if k<j:
                path.append([raw[k]["day"],equity])
        cash += t["pnl"]
        exposure += j-i
        fees += t["fees"]
        free = j
        trades.append(dict(day=day,phase=s["phase"],name=s["name"],code=s["code"],**t,cash=cash))
    result = dict(equity=round(cash,2),net=round(100*(cash/CAPITAL-1),3),
                  trades=len(trades),wins=sum(t["pnl"]>0 for t in trades),
                  exposure=exposure,fees=round(fees,2),drawdown=round(dd,3))
    return result,trades,path


def evaluate(rows, base, raw, h, codes):
    days = [x["day"] for x in rows]
    if (not days or sorted(set(days))!=days or days!=[x["day"] for x in base]
            or days!=[x["day"] for x in raw]):
        raise ValueError("行情与两版封存日期未对齐")
    for i,(r,b) in enumerate(zip(rows,base)):
        j,status = window(days,i,h)
        phase = r["outlook"]["phase"]
        for version,report in ((OLD,b),(NEW,r)):
            pick = select(report,h,version)
            name = pick.get("name")
            code = codes[name] if name else None
            est = pick.get("estimate",{})
            gross = net = None
            if name and j is not None:
                changes = [x["items"][name].get("returns",{}).get("1") for x in rows[i+1:j+1]]
                if None not in changes:
                    gross = round(100*(prod(1+c/100 for c in changes)-1),4)
                if status=="已到期":
                    net = round(100*trade(raw,i,j,code,CAPITAL)["pnl"]/CAPITAL,4)
            yield dict(day=days[i],h=h,version=version,phase=phase["state"],main=phase.get("main"),
                       reason=phase["reason"],defense=r["outlook"]["check"],name=name,code=code,
                       role=pick.get("role",pick.get("label")),n=est.get("n"),median=est.get("median"),
                       low=est.get("low"),high=est.get("high"),positive=est.get("positive"),
                       through=est.get("through"),status=status,end=j,exit=days[j] if j is not None else None,
                       gross=gross,net=net)


def stats(rows):
    vals = [s["net"] for s in rows if s["net"] is not None]
    done = [s for s in rows if s["gross"] is not None and s["median"] is not None]
    return dict(n=len(vals),wins=sum(x>0 for x in vals),avg=round(mean(vals),3) if vals else None,
                estimated=len(done),observed=round(mean(x["gross"] for x in done),3) if done else None,
                expected=round(mean(x["median"] for x in done),3) if done else None,
                mae=round(mean(abs(x["gross"]-x["median"]) for x in done),3) if done else None,
                inside=sum(x["low"]<=x["gross"]<=x["high"] for x in done))


def unique_signals(series):
    # Keep the previous observation convention for the close-to-close comparison.
    last = {}
    kept = []
    for i,x in enumerate(series):
        n = x["name"]
        if not n or i-last.get(n,-99)<=5:
            continue
        last[n] = i
        if x["gross"] is not None:
            kept.append(x["gross"])
    return dict(n=len(kept),wins=sum(v>0 for v in kept),
                median=round(median(kept),3) if kept else None)


def defenses(rows,prices,h,codes):
    """Same dates and costs for alternative destinations, regardless of their subsequent return."""
    days = [x["day"] for x in rows]
    for i,r in enumerate(rows):
        j,status = window(days,i,h)
        if status!="已到期":
            continue
        phase = r["outlook"]["phase"]
        for x in r["outlook"]["defense"]:
            code = codes[x["name"]]
            pnl = trade(prices,i,j,code,CAPITAL)["pnl"]
            yield dict(day=days[i],h=h,phase=phase["state"],name=x["name"],code=code,
                       condition=x["condition"],net5=x["net"],change=x["change"],
                       supported=x["condition"]=="持续申购" and x["change"]>0,
                       exit=days[j],net=round(100*pnl/CAPITAL,4))


def write(path, fields, records):
    with path.open("w",encoding="utf-8-sig",newline="") as f:
        w = csv.writer(f)
        w.writerow(fields.values())
        for record in records:
            w.writerow([round(v,4) if isinstance(v,float) else v for v in (record[k] for k in fields)])


def export(rows,base,raw,folder):
    folder.mkdir(parents=True,exist_ok=True)
    prices = [x for x in raw if rows[0]["day"]<=x["day"]<=rows[-1]["day"]]
    codes = {name:ids[0] for name,(_,ids) in sectors.universe().items()}
    daily,summary,all_trades,paths = [],[],[],[]
    defense = []
    for h in HORIZONS:
        defense.extend(defenses(rows,prices,h,codes))
        pairs = list(evaluate(rows,base,prices,h,codes))
        daily.extend(pairs)
        common = {x["day"] for x in pairs[::2] if x["net"] is not None} & {
            x["day"] for x in pairs[1::2] if x["net"] is not None}
        for version in (OLD,NEW):
            series = [x for x in pairs if x["version"]==version]
            result,trades,path = account(series,prices)
            key = dict(h=h,version=version)
            all_trades.extend(dict(**key,**t) for t in trades)
            paths.extend(dict(**key,day=d,equity=v) for d,v in path)
            detail = dict(**key,**result,signals=stats(series),dedup=unique_signals(series),
                          matched=stats([x for x in series if x["day"] in common]),
                          phases={p:stats([s for s in series if s["phase"]==p])
                                  for p in sorted({s["phase"] for s in series})},
                          starts=[account(series,prices,i)[0]["net"] for i in range(min(5,len(series)))])
            if version==NEW:
                detail["with_estimate"] = account(series,prices,require_estimate=True)[0]
            summary.append(detail)
    header = dict(day="判断日",h="自然日",version="版本",phase="当日市场阶段（统一用新版分组）")
    write(folder/"defense.csv",dict(day="判断日",h="自然日",phase="市场阶段",name="方向",code="代表ETF",
          condition="申赎",net5="五日净申购亿",change="三日涨跌%",supported="申购与价格同步改善",
          exit="到期收盘日",net="单次次开到期净收益%"),defense)
    write(folder/"daily.csv",dict(**header,main="确认主线",reason="阶段依据",defense="权重与防御",
          name="首选方向",code="代表ETF",role="性质",n="类比天数",through="样本最晚结算日",
          median="涨跌中位数%",low="下四分位%",high="上四分位%",positive="历史上涨占比%",
          status="窗口",exit="到期收盘日",gross="方向收盘涨跌%",net="单次次开到期净收益%"),daily)
    write(folder/"trades.csv",dict(**header,name="方向",code="代码",entry="买入日",exit="卖出日",
          buy="开盘买价",sell="收盘卖价",units="份额",fees="费用元",pnl="净盈亏元",cash="余额元"),all_trades)
    write(folder/"equity.csv",dict(day="收盘日",h="自然日",version="版本",equity="账户权益元"),paths)
    write(folder/"summary.csv",dict(h="自然日",version="版本",equity="期末权益元",net="净收益%",
          trades="交易数",wins="盈利笔数",fees="费用元",exposure="持有交易日",drawdown="最大回撤%"),summary)
    (folder/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    return daily


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("archive","baseline","output"):
        parser.add_argument(arg,type=Path)
    parser.add_argument("--calendar",type=Path)
    args = parser.parse_args()
    raw = json.loads(args.archive.read_text(encoding="utf-8"))
    base = json.loads(args.baseline.read_text(encoding="utf-8"))
    events = expectations.read(args.calendar) if args.calendar else []
    history = (x for x in raw if x["day"]<=base[-1]["day"])
    rows = [r for r in sector_replay.replay(sector_replay.lagged(history),(),events=events)
            if base[0]["day"]<=r["day"]<=base[-1]["day"]]
    export(rows,base,raw,args.output)


if __name__=="__main__":
    main()
