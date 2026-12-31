"""Point-in-time market observations. No web, model, news or order interfaces."""

from __future__ import annotations

from statistics import mean, median

from .sectors import positive


def markets(history, report):
    last = history[-1]
    close = last["close_stats"]
    prev = history[-2]["released"]
    b = close.get("breadth")
    amount = close.get("amount")
    recent = [d["close_stats"].get("amount") for d in history[-11:-1]]
    ratio = round(amount / median(recent), 3) if positive(amount) and all(map(positive, recent)) else None
    ref = round(100 * (last["benchmark"] / history[-2]["benchmark"] - 1), 3)
    earlier = history[-5]["released"].get("debt")
    debt = prev.get("debt")
    leverage = round((debt - earlier) / 1e8, 2) if positive(debt) and positive(earlier) else None
    indexes = [v["flow"] for v in report["items"].values() if v["category"] == "宽基" and v["flow"]["valid"]]
    inflow = round(sum(x["net"]["5"] for x in indexes) / 1e8, 2) if len(indexes) == 4 else None
    if not b or not b.get("count") or b["up"] + b["down"] > b["count"]:
        b = None
    share = round(b["up"] / b["count"], 4) if b else None
    divergence = bool(b and ref >= 0 and share < 0.35 and b["median"] < 0)
    if not b:
        state = "广度缺失"
    elif divergence:
        state = "指数与个股背离"
    elif share < 0.25 and b["median"] < -0.8:
        state = "普遍退潮"
    elif share > 0.65 and ratio and ratio >= 1.1:
        state = "放量普涨"
    elif share > 0.65:
        state = "多数上涨"
    elif share < 0.4:
        state = "多数走弱"
    elif ratio and ratio < 0.85:
        state = "缩量分化"
    else:
        state = "涨跌分化"
    distribution = [
        v["flow"] for v in report["items"].values() if v["category"] != "宽基" and v["flow"]["valid"]
    ]
    funding = sum(v["net"]["5"] > 0 for v in distribution)
    breadth3 = [d["close_stats"].get("breadth") for d in history[-3:]]
    participation = (
        round(mean(d["up"] / d["count"] for d in breadth3), 3)
        if all(d and d.get("count") for d in breadth3)
        else None
    )
    return {
        "state": state,
        "participation": participation,
        "funded": funding,
        "total": len(distribution),
        "breadth": b,
        "up_ratio": share,
        "amount": amount,
        "activity": ratio,
        "benchmark": ref,
        "leverage": leverage,
        "broad": inflow,
        "divergence": divergence,
    }


def behavior(m, prev, report):
    rows = []

    def add(label, finding, evidence):
        rows.append({"label": label, "finding": finding, "evidence": evidence})

    amt = m["broad"]
    banks = [report["items"].get(k, {}).get("flow", {}) for k in ("银行", "红利低波")]
    defensive = all(f.get("valid") and f["net"]["5"] > 0 for f in banks)
    support = m["divergence"] and amt is not None and amt > 0
    add(
        "宽基与防御",
        "有权重支撑迹象" if support else "防御方向有申购" if defensive else "稳市证据不足",
        (f"宽基样本五日净申购 {amt:+.1f} 亿" if amt is not None else "宽基申赎不全")
        + ("，银行与红利低波均净申购" if defensive else "")
        + "。无法确认国家队身份。",
    )
    org = prev.get("institutions")
    add(
        "机构专用席位",
        ("买入占优" if org["net"] > 0 else "卖出占优" if org["net"] < 0 else "买卖相当")
        if org
        else "缺少披露",
        (
            f"单日榜 {org['covered']} 只，其中净买入 {org['positive']} 只，合计净额 {org['net'] / 1e8:+.2f} 亿。"
        )
        if org
        else "不推断机构仓位。",
    )
    desks = prev.get("branches") or {}
    active = desks.get("active", {})
    detail = "、".join(
        f"{n} {v['net'] / 1e8:+.2f} 亿"
        for n, v in sorted(active.items(), key=lambda pair: (-pair[1]["amount"], pair[0]))
    )
    add(
        "活跃营业部",
        f"上榜 {desks['count']} 家" if desks.get("count") else "缺少披露",
        detail + "。榜单净额，席位可能共用。" if detail else "不推断游资退出。",
    )
    leverage = m["leverage"]
    add(
        "杠杆资金",
        "融资增加"
        if leverage and leverage > 0
        else "融资减少"
        if leverage
        else "持平"
        if leverage == 0
        else "披露不足",
        f"沪深北融资余额三日变化 {leverage:+.2f} 亿，借款人身份未知。"
        if leverage is not None
        else "缺失不作零处理。",
    )
    b = m["breadth"]
    tail = b and (b["surge"] + b["plunge"]) / b["count"]
    active = bool(m["activity"] and m["activity"] > 1.15 and tail and tail > 0.1)
    add(
        "短线与量化",
        "放量且多股大幅波动" if active else "策略身份未知",
        (f"涨幅至少 5% 的有 {b['surge']} 只，跌幅至少 5% 的有 {b['plunge']} 只。" if b else "缺少个股分布。")
        + "日线无法区分量化、游资和个人。",
    )
    return rows


def normalize(snapshot):
    if len(snapshot) != 31:
        return {}
    total = sum(x["share"] for x in snapshot.values())
    if not 85 <= total <= 135:
        return {}
    return {k: dict(v, share=round(100 * v["share"] / total, 5)) for k, v in snapshot.items()}


def industries(history, prior):
    # Today's close is excluded even if the vendor already posted its daily bulletin.
    window = history[-17:-1]
    raw = [normalize(d["released"].get("industries", {})) for d in window]
    items = {}
    for name, cur in sorted(raw[-1].items()):
        path = [r.get(name) for r in raw]
        # A missing bulletin is never interpolated. Require dated endpoints and three consecutive shares.
        if any(not path[i] for i in (-1, -2, -3, -4, -6)) or len([x for x in path if x]) < 13:
            continue
        if any(x and x["code"] != cur["code"] for x in path):
            continue

        def excess(n, cur=cur, path=path):
            return round(
                100
                * (
                    cur["close"] / path[-1 - n]["close"]
                    - window[-1]["benchmark"] / window[-1 - n]["benchmark"]
                ),
                3,
            )

        shares = [p["share"] for p in path if p]
        base = median(shares[:-3])
        if base <= 0:
            continue
        power = round(mean(shares[-3:]) / base, 3)
        rising = sum(x > base for x in shares[-3:]) >= 2
        fading = mean(shares[-2:]) < 0.9 * mean(shares[-5:-2]) if all(path[-5:]) else False
        items[name] = {
            "share": cur["share"],
            "close": cur["close"],
            "turnover": cur["turnover"],
            "base": round(base, 4),
            "power": power,
            "rising": rising,
            "cooling": fading,
            "rel1": excess(1),
            "rel3": excess(3),
            "rel5": excess(5),
        }
    if len(items) < 28:
        return {}
    leaders = sorted(items, key=lambda n: (-items[n]["rel5"], n))[:8]
    for k, v in items.items():
        prev = [r.get("panorama", {}).get("industries", {}).get(k, {}) for r in prior[-5:]]
        old_hot = any(x.get("hot") for x in prev)
        hot = k in leaders and v["rel5"] >= 2 and v["power"] >= 1.1
        fade = old_hot and v["rel3"] < 0 and v["cooling"]
        early = (
            not hot
            and not old_hot
            and k not in leaders
            and v["rising"]
            and v["power"] > 1.05
            and -2 <= v["rel3"] < 2
            and v["rel1"] > 0
            and v["share"] >= v["base"]
        )
        state = (
            "热点降温"
            if fade
            else "高位活跃"
            if hot
            else "提前观察"
            if early
            else "成交扩散"
            if v["power"] > 1.1 and v["rel3"] > 0
            else "成交降温"
            if v["cooling"]
            else "观察"
        )
        old = prev[-1].get("state") if prev else None
        v.update(
            state=state,
            change=f"{old} → {state}" if old and old != state else state,
            hot=hot,
            early=early,
            fading=fade,
        )
    return items


def theme_pick(report):
    eligible = {}
    for name, v in report["items"].items():
        f = v["flow"]
        if (
            v["category"] == "宽基"
            or not f["valid"]
            or "returns" not in v
            or v["hot"]
            or name in report["fading"]
        ):
            continue
        # No chase. A single large subscription is insufficient.
        if (
            f["net"]["3"] > 0
            and sum(x > 0 for x in f["last5"][-3:]) >= 2
            and f["positive"] * 2 >= f["covered"]
            and -3 < v["relative"]["3"] < 2
            and v["location"] < 0.8
        ):
            eligible[name] = (
                f["inflow_days"],
                f["positive"] / f["covered"],
                min(f["pct"]["3"], 5),
                v["relative"]["1"],
            )
    return sorted(eligible, key=lambda n: (*[-v for v in eligible[n]], n))


def scenarios(m, report, calls):
    """Separate cross-market alternatives from sector-level observations."""
    groups = report["items"]
    defensive = [name for name in ("银行", "红利低波", "电力") if groups.get(name, {}).get("persistent")]
    expansion = [
        name
        for name, v in groups.items()
        if v.get("persistent") and v["category"] not in ("防御", "宽基") and not v.get("hot")
    ]
    if m["up_ratio"] is None or m["total"] < 15:
        return "覆盖不足，暂缓推断", "等待个股广度与行业申赎披露恢复"
    if m["state"] == "普遍退潮":
        return "风险偏好下降，承接未确认", "若上涨家数恢复过半、主题申购扩大，再评估轮动"
    if m["divergence"] and m["broad"] and m["broad"] > 0:
        return "权重表现强于多数股票", "继续观察走强范围能否扩散到中小市值股票"
    if len(defensive) >= 2 and m["funded"] * 2 < m["total"]:
        return "申购偏向防御方向", "、".join(defensive) + "持续申购，若更多行业获得净申购则重新评估"
    if m["funded"] * 2 >= m["total"] and m["up_ratio"] > 0.6 and m["activity"] and m["activity"] > 1:
        return "参与范围扩大", "若成交和上涨家数同时下降，重新评估扩散"
    if expansion and any(v["fading"] for v in calls.values()):
        return "可能出现局部轮动", "、".join(sorted(expansion)[:3]) + "持续申购，若申购转负则减弱"
    return "尚无清晰切换", "观察资金能否连续进入新方向"


def scan(history, report, previous):
    prev = history[-2]["released"]
    m = markets(history, report)
    actors = behavior(m, prev, report)
    sw = industries(history, previous)
    candidates = sorted(
        (k for k, v in sw.items() if v["early"]), key=lambda n: (-sw[n]["power"], -sw[n]["rel1"], n)
    )
    themes = theme_pick(report)
    # No positive forecast under severe broad weakness or unavailable breadth.
    pause = m["state"] in ("广度缺失", "普遍退潮")
    predictions = {}
    for key, fading, ranked in (
        ("industry", [k for k, v in sw.items() if v["fading"]], candidates),
        ("theme", report["fading"], themes),
    ):
        recent = [r.get("panorama", {}).get("calls", {}).get(key, {}) for r in previous[-5:]]
        seen = {n for call in recent for n in call.get("fading", [])}
        sources = sorted(set(fading) - seen)
        target = ranked[0] if sources and ranked and not pause else None
        reason = (
            "未出现新的退潮"
            if not sources
            else "全市场承接不足"
            if pause
            else "尚无明确承接方向"
            if not target
            else f"近三日成交份额为此前的 {sw[target]['power']:.2f} 倍，尚未进入五日强度前八"
            if key == "industry"
            else f"近三日净申购 {report['items'][target]['flow']['net']['3'] / 1e8:.2f} 亿，多个交易日有申购"
        )
        predictions[key] = {
            "fading": sorted(fading),
            "sources": sources,
            "target": target,
            "watch": ranked[:3] if not pause else [],
            "reason": reason,
        }
    old = previous[-1].get("panorama", {}) if previous else {}
    for key, call in predictions.items():
        call["invalid"] = (
            (
                "若后续成交份额回落或跑输沪深 300，撤销承接假设"
                if key == "industry"
                else "若后续净赎回或跑输沪深 300，撤销承接假设"
            )
            if call["target"]
            else None
        )
    yesterday = old.get("summary", {}).get("state")
    transition = f"{yesterday} → {m['state']}" if yesterday and yesterday != m["state"] else m["state"]
    summary = {
        "day": report["day"],
        "through": report["through"],
        "state": m["state"],
        "transition": transition,
        "up_ratio": m["up_ratio"],
        "activity": m["activity"],
        "finance_change_yi": m["leverage"],
        "observations": [x["finding"] for x in actors],
        "industry": predictions["industry"],
        "theme": predictions["theme"],
    }
    summary["scenario"], summary["check"] = scenarios(m, report, predictions)
    m["top_share"] = (
        round(sum(sorted([v["share"] for v in sw.values()], reverse=True)[:3]), 2) if sw else None
    )
    m["leaders"] = sorted(sw, key=lambda n: (-sw[n]["share"], n))[:3]
    follow = []
    for fragment in ("紫阳东路", "彩田路"):
        visits = [
            (d["day"], v["net"])
            for d in history[-11:-1]
            for k, v in d["released"].get("branches", {}).get("active", {}).items()
            if fragment in k
        ]
        if visits:
            follow.append(
                {
                    "name": fragment,
                    "days": len({t for t, _ in visits}),
                    "last": visits[-1][0],
                    "net": round(sum(x for _, x in visits) / 1e8, 2),
                }
            )
    summary["evidence"] = {
        "funded": m["funded"],
        "themes": m["total"],
        "top": m["leaders"],
        "broad_yi": m["broad"],
        "seats": prev.get("institutions"),
    }
    if not sw:
        predictions["industry"]["reason"] = "行业数据不全，暂不判断"
    return {
        "summary": summary,
        "market": m,
        "behavior": actors,
        "industries": sw,
        "calls": predictions,
        "branches": follow,
    }


def revisit(panel, previous):
    updates = []
    for key in ("industry", "theme"):
        for age, prior in enumerate(reversed(previous[-5:]), 1):
            call = prior.get("panorama", {}).get("calls", {}).get(key, {})
            name = call.get("target")
            if not name:
                continue
            current = panel["calls"][key]
            if name in current["fading"]:
                status = "承接假设转弱"
            elif name in current["watch"]:
                status = "仍有承接迹象"
            else:
                status = "已移出早期观察，等待复核"
            updates.append({"day": prior["day"], "kind": key, "target": name, "age": age, "status": status})
            break
    return updates


def feedback(panel, previous):
    """Keep only results known by this close. Never turn small-sample luck into an order."""
    resolved = [r for d in previous[-20:] for r in d.get("panorama", {}).get("verified", [])] + panel[
        "verified"
    ]
    grades = [r for r in resolved if r["h"] == 5 and "win" in r]
    result = {}
    for kind in ("industry", "theme"):
        rows = [r for r in grades if r["kind"] == kind]
        result[kind] = {"wins": sum(r["win"] for r in rows), "count": len(rows)}
    panel["summary"]["recent_grades"] = result
    panel["recent"] = grades[-6:]
    return result
