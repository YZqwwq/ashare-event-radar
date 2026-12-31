"""Two independent questions at the close: strength now and possible absorption before rotation."""
from __future__ import annotations

from math import ceil
from statistics import median

from . import expectations, sectors

FAMILIES = ({"网安", "信创", "软件"}, {"芯片", "半导体设备"}, {"新能源", "电池"}, {"银行", "红利低波"})


def independent(a, b):
    return a != b and not any({a, b} <= group for group in FAMILIES)


def strong(v):
    return v["hot"] or (v["relative"]["5"] > 0 and v["location"] >= .75 and (v["activity"] or 0) >= 1.5)


def pressure(history, codes):
    """Compare the last three sessions with the prior seven on a constant panel.
    Down-day traded value is a proxy for selling, not observed order flow.
    """
    panel = []
    for code in sorted(codes):
        rows = [d["funds"].get(code, {}) for d in history[-10:]]
        if len(rows) != 10 or any(r.get("invalid") or "return" not in r or
                                  not sectors.positive(r.get("amount")) for r in rows):
            continue
        scale = median(r["amount"] for r in rows[:7])
        panel.append([(r["return"], r["amount"]/scale) for r in rows])
    if not panel or len(panel) < ceil(.7*len(codes)):
        return dict(stage="数据不足", ready=False, reason="缺少连续成交额，不推断卖压变化。")
    path = [1.]
    traded = []
    for day in zip(*panel):
        path.append(path[-1]*(1+median(r for r, _ in day)))
        traded.append(median(v for _, v in day))
    changes = [b/a-1 for a,b in zip(path,path[1:])]
    down = [v if r < 0 else 0 for r,v in zip(changes,traded)]
    old, new = sum(down[:7])/7, sum(down[7:])/3
    ratio = round(new/old, 3) if old and sum(v>0 for v in down[:7])>=2 else None
    floor = min(path[:8])
    distance = round(100*(path[-1]/floor-1), 3)
    broken = path[-1] < min(path[:-1])
    held = min(path[-3:]) >= floor and path[-1] > floor
    recovery = path[-1] > path[-2] and sum(x[-1][0]>0 for x in panel)*2 > len(panel)
    lighter = ratio is not None and ratio < 1
    if broken:
        stage, reason = "仍在破低", "收盘再创新低，申购暂未托住价格。"
    elif ratio is None:
        stage, reason = "缺少对照", "此前下跌日不足，无法确认卖压减弱。"
    elif not lighter:
        stage, reason = "卖压未减", "近期下跌日的日均成交压力没有下降。"
    elif not held:
        stage, reason = "等待止跌", "下跌成交有所减轻，近三天仍曾跌破前低。"
    elif not any(down[-3:]):
        stage, reason = "反弹待回踩", "三天都没有下跌，尚无回踩可验证。"
    elif recovery:
        stage, reason = "承接改善", "回调成交减轻，守住前低后多数产品回升。"
    else:
        stage, reason = "卖压减轻", "价格守住前低，等待多数产品同步回升。"
    return dict(stage=stage, reason=reason, ready=stage=="承接改善", ratio=ratio,
                distance=distance, held=held, broken=broken, covered=len(panel))


def _condition(market):
    if market.get("state") in (None,"广度缺失","普遍退潮"):
        return "只观察", "等待全市场参与面恢复。"
    return "提前观察", "核实申购能否持续及后续事件是否兑现。"


def scan(history, report, previous, events):
    day = report["day"]
    agenda = expectations.calendar(day, events)
    valid = {n:v for n,v in report["items"].items()
             if v["category"]!="宽基" and "returns" in v and v["flow"]["valid"]}
    strong_now = [n for n,v in valid.items() if strong(v) and v["relative"]["5"]>0 and n not in report["fading"]]
    leader = max(strong_now, key=lambda n:(valid[n]["relative"]["5"],n), default=None)
    market = report.get("panorama",{}).get("market",{})
    last = previous[-1].get("opportunities",{}) if previous and previous[-1]["day"]==report["through"] else {}
    recent = {x["name"]:x for x in last.get("watch",[])}
    active, watch, ended, detail = [], [], [], {}
    for name,v in sorted(valid.items()):
        f = v["flow"]
        calendar = [e for e in agenda if name in e["themes"] and e["days"]>0 and not e.get("hint")]
        event = calendar[0] if calendar else None
        p = pressure(history, f["members"])
        note = dict(pressure=p, event=event, expectation=event["check"] if event else "尚无已核实的近期日程")
        detail[name] = note
        steady = v["persistent"] and name not in report["fading"]
        current = steady and min(v["relative"]["3"], v["relative"]["5"], v["returns"]["3"])>0
        funding = steady and v["down_net"]>0
        candidate = (leader and independent(leader,name) and funding and not strong(v)
                     and v["relative"]["5"]<0 and v["location"]<.75)
        risk = v["location"]>=.8 or v["hot"]
        row = dict(name=name, net=round(f["net"]["5"]/1e8,2), positive=f["positive"],
                   covered=f["covered"], crowded=risk, event=event, pressure=p, rel=v["relative"]["5"])
        if current:
            active.append(dict(row, label="高位拥挤" if risk else "跟踪兑现" if event else "待核实预期"))
        old = recent.get(name)
        if old:
            stop = ("申购未持续" if not funding else
                    "已转强" if current or risk else "观察满五日" if old["age"]>=5 else None)
            if stop:
                if stop != "观察满五日" or not candidate:
                    ended.append(dict(name=name,since=old["since"],reason=stop))
                    continue
                old = None
        if not old and not candidate:
            continue
        source = old["source"] if old else leader
        label, check = _condition(market)
        age = old["age"]+1 if old else 1
        faded = source in report["fading"] or bool(old and old["cooled"])
        branch = "防御" if v["category"]=="防御" else "成长" if v["category"]=="科技" else "行业轮动"
        watch.append(dict(row,source=source,cooled=faded,age=age,since=old["since"] if old else day,
                          branch=branch,label=label,check=check,down=round(v["down_net"]/1e8,2)))
        note.update(label=label,source=source,check=check)
    for name in sorted(set(recent)-set(valid)):
        ended.append(dict(name=name,since=recent[name]["since"],reason="披露不全，暂停观察"))
    active.sort(key=lambda x:(x["crowded"],not x["event"],-x["rel"],x["name"]))
    stages = ("提前观察","只观察")
    watch.sort(key=lambda x:(stages.index(x["label"]),not x["event"],-x["positive"]/x["covered"],x["name"]))
    return dict(day=day,through=report["through"],leader=leader,active=active,watch=watch,
                ended=ended,detail=detail,calendar=agenda)
