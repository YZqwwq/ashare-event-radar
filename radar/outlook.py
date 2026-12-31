"""Close-only regime and prospective 7/14 calendar-day observations.

History is owned by one replay. Only elapsed horizons can train a forecast.
"""
from __future__ import annotations

from collections import deque
from datetime import date, timedelta
from statistics import mean, quantiles

from .opportunities import independent, strong

HORIZONS = (7, 14)
TRANSITION = ("主线退潮", "主线空窗")
DEFENSIVE = ("银行", "红利低波", "电力", "沪深300")


def phase(report, prior):
    groups = report["items"]
    m = report.get("panorama", {}).get("market", {})
    previous = prior[-1] if prior else {}
    fading = [n for n in report["fading"] if n not in DEFENSIVE]
    usable = {n: v for n, v in groups.items() if v.get("category") not in ("防御", "宽基")
              and "returns" in v and v["flow"]["valid"]}
    active = [n for n,v in usable.items() if n not in fading and strong(v)
              and v["relative"]["5"] > 0 and v["returns"]["3"] > 0 and not v["withdrawal"]]
    # Allow a related theme to continue the same move; a single-day breakout is a trial.
    leader = max(active, key=lambda n: (usable[n]["relative"]["5"], n), default=None)
    repeated = bool(leader and previous.get("trial") and not independent(leader, previous["trial"]))
    streak = (previous.get("streak", 0)+1 if repeated else 1) if leader else 0
    old = previous.get("main")
    lost = bool(old and (old in fading or old not in usable or usable[old]["withdrawal"]
                         or (usable[old]["relative"]["3"] < 0 and usable[old]["drawdown"] <= -3)))
    main = None
    if m.get("up_ratio") is None or len(usable)<8:
        state, reason = "信息不足", "市场广度或主题覆盖不足"
        leader, streak = None, 0
    elif streak >= 2 and usable[leader]["persistent"]:
        main = leader
        state = "主线强化" if streak >= 3 and usable[leader]["relative"]["3"]>0 else "主线形成"
        reason = f"{leader}所在方向连续活跃 {streak} 日，多只产品有持续申购"
    elif lost or (not old and previous.get("state") not in TRANSITION
                  and set(fading).difference(previous.get("fading",[]))):
        state = "主线退潮"
        reason = "、".join(dict.fromkeys(([old] if lost else [])+fading))+"走弱，新主线尚未确认"
    elif old and old in usable and usable[old]["persistent"] and usable[old]["relative"]["5"]>0:
        main, state, reason = old, "主线形成", old+"仍有申购与相对强度，热度回落"
    elif leader:
        state, reason = "新主线试探", leader+"走强，连续性或资金跟进仍需验证"
    else:
        state, reason = "主线空窗", "未发现持续走强且有申购支持的进攻方向"
    age = previous.get("age",0)+1 if previous.get("state")==state and previous.get("main")==main else 1
    return dict(state=state, day=report["day"], main=main, trial=leader, streak=streak, reason=reason,
                age=age, fading=fading, last_main=old or previous.get("last_main"),
                breadth=m.get("up_ratio"), market=m.get("state"))


def features(v, state):
    return (state["state"] in TRANSITION, v["persistent"], v["withdrawal"],
            v["relative"]["5"]>0, v["location"]>=.75, v["down_net"]>0,
            (state["breadth"] or 0) >= .5)


class History:
    """Rolling analogs for each theme. No database, system clock or forward calendar."""
    def __init__(self):
        self.pending = deque()
        self.samples = {}
        self.verified = {h:deque(maxlen=30) for h in HORIZONS}
        self.last = None

    def close(self, day, changes):
        if self.last and day <= self.last:
            raise ValueError("日期必须递增")
        self.last = day
        # A weekend deadline matures at the next processing date, with the preceding close.
        for entry in self.pending:
            for h in HORIZONS:
                if h not in entry["due"]:
                    continue
                delta = (day-entry["start"]).days
                if delta<h:
                    continue
                for name, flags in entry["flags"].items():
                    value = entry["values"].get(name)
                    if value is None or (delta==h and name not in changes):
                        continue
                    end = day if delta==h else entry["last"]
                    if end<=entry["start"]:
                        continue
                    value *= 1+changes[name]/100 if delta==h else 1
                    buf = self.samples.setdefault((name,h),deque(maxlen=120))
                    actual = 100*(value-1)
                    buf.append((flags,actual,end))
                    top = entry["first"].get(h)
                    if top and top["name"]==name and "median" in top["estimate"]:
                        self.verified[h].append((top["estimate"]["median"],actual))
                entry["due"].remove(h)
            entry["values"] = {n:v*(1+changes[n]/100) for n,v in entry["values"].items() if n in changes}
            entry["last"] = day
        while self.pending and not self.pending[0]["due"]:
            self.pending.popleft()

    def remember(self, day, flags, horizons):
        first = {int(k):v["picks"][0] for k,v in horizons.items() if v["picks"]}
        self.pending.append(dict(start=day,last=day,flags=flags,first=first,
                                 values=dict.fromkeys(flags,1.0),due=set(HORIZONS)))

    def record(self, h):
        settled = self.verified[h]
        if not settled:
            return dict(n=0)
        return dict(n=len(settled),expected=round(mean(x for x,y in settled),2),
                    realized=round(mean(y for x,y in settled),2),
                    error=round(mean(abs(x-y) for x,y in settled),2))

    def estimate(self, name, h, flags):
        rows = self.samples.get((name,h),())
        # Match same-theme regime, direction of funding, strength and broad participation.
        near = sorted((x for x in reversed(rows) if sum(a!=b for a,b in zip(flags,x[0]))<=2),
                      key=lambda x: sum(a!=b for a,b in zip(flags,x[0])))[:30]
        result = dict(n=len(near), through=max((x[2].isoformat() for x in near),default=None))
        if len(near)<12:
            return result
        values = [x[1] for x in near]
        lo, mid, hi = quantiles(values,n=4,method="inclusive")
        result.update(median=round(mid,2),low=round(lo,2),high=round(hi,2),
                      positive=round(100*sum(x>0 for x in values)/len(values),1),
                      one=round(100*sum(x>=1 for x in values)/len(values),1))
        return result


def direction(v):
    if v["persistent"]:
        return "持续申购"
    if v["withdrawal"]:
        return "持续赎回"
    return "申赎分化"


def rank(name, v, state, h, event, estimate):
    """Eligibility requires observed participation. Selling pressure is deliberately absent."""
    defensive = name in DEFENSIVE
    gap = state["state"] in TRANSITION
    if v["withdrawal"] or not v["persistent"] or state["state"]=="信息不足":
        return None
    f = v["flow"]
    trend = v["relative"]["3"]>0 and v["returns"]["3"]>0
    early = v["location"]<.75 and v["down_net"]>0 and v["relative"]["5"]<0
    if not (trend or early or (gap and defensive)):
        return None
    if name=="沪深300" and v["returns"]["3"]<=0:
        return None
    if "median" in estimate and estimate["median"]<=0:
        return None
    # The forecast is a historical range, not a synthetic return from the ranking score.
    points = (f["positive"]/f["covered"] + f["inflow_days"]/5 + int(trend)
              + (1 if h==7 else 2)*int(early) + int(bool(event and event["days"]<=h))
              + (2 if h==7 else 1)*int(gap and defensive)
              - int(v["hot"] or v["location"]>=.9))
    if "median" in estimate:
        points += min(1,estimate["median"]/3)
    role = ("防御承接" if v["returns"]["3"]>0 else "防御申购待验证") if defensive else (
        "提前布局观察" if early else "强势延续")
    return points,role


class Outlook:
    def __init__(self):
        self.history = History()
        self.phases = deque(maxlen=5)

    def step(self, report, sealed=None):
        day = date.fromisoformat(report["day"])
        usable = {n:v for n,v in report["items"].items()
                  if "returns" in v and v["flow"]["valid"] and (v["category"]!="宽基" or n=="沪深300")}
        state = sealed["phase"] if sealed else phase(report,self.phases)
        if state["day"]!=report["day"]:
            raise ValueError("阶段记录日期不符")
        self.phases.append(state)
        self.history.close(day, {n:v["returns"]["1"] for n,v in usable.items()})
        flags = {n:features(v,state) for n,v in usable.items()}
        if sealed:
            self.history.remember(day,flags,sealed["horizons"])
            return sealed
        plan = report["opportunities"]
        defense = [dict(name=n,condition=direction(usable[n]),net=round(usable[n]["flow"]["net"]["5"]/1e8,2),
                        change=usable[n]["returns"]["3"]) for n in DEFENSIVE if n in usable]
        supported = [d["name"] for d in defense if d["condition"]=="持续申购" and d["change"]>0]
        check = ("、".join(supported)+"申购与价格同步改善" if supported else "权重和防御方向尚无申购与价格共同支持")
        if len(defense)<len(DEFENSIVE):
            check = check+"（覆盖不全）" if supported else "防御数据不足，无法确认承接"
        horizons, estimates = {}, {n:{} for n in usable}
        for h in HORIZONS:
            ranked = []
            for n,v in usable.items():
                est = self.history.estimate(n,h,flags[n])
                estimates[n][str(h)] = est
                if n in report["fading"]:
                    continue
                note = plan["detail"].get(n,{})
                event = note.get("event")
                result = rank(n,v,state,h,event,est)
                if result:
                    points, role = result
                    ranked.append((points,dict(name=n,role=role,estimate=est,net=round(v["flow"]["net"]["5"]/1e8,2),
                        risk=note.get("pressure",{}).get("stage"),event=event["title"] if event and event["days"]<=h else None)))
            ranked.sort(key=lambda item:(-item[0],item[1]["name"]))
            horizons[str(h)] = dict(due=(day+timedelta(days=h)).isoformat(),
                                    picks=[x[1] for x in ranked[:3]], record=self.history.record(h))
        self.history.remember(day,flags,horizons)
        return dict(phase=state,defense=defense,check=check,estimates=estimates,horizons=horizons)
