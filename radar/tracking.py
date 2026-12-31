"""Re-evaluate yesterday's ETF hypothesis using new evidence, never portfolio state."""
from __future__ import annotations

from datetime import datetime

from . import sectors
from .config import BJ_TZ


def evidence(code, history, report, groups, previous=None):
    name = next((k for k, (_, codes) in groups.items() if code in codes), None)
    if not name or report["day"] != history[-1]["day"]:
        return None
    outlook = report.get("outlook", {})
    peers = sectors.PEERS.get(code, (code,))
    return dict(code=code, day=report["day"], through=report["through"], name=name,
                outlook=dict(phase=outlook["phase"], expectation=outlook["estimates"].get(name),
                             defense=outlook["check"]) if outlook else None,
                plan=report.get("opportunities", {}).get("detail", {}).get(name),
                backdrop=report.get("panorama", {}).get("summary"),
                sector=report["items"][name], market=report["market"],
                single=sectors.flow(history, [code]), peers=sectors.flow(history, peers),
                prior=previous if previous and previous["day"] == report["through"]
                and previous["code"] == code else None)


def _events(events, at, first):
    major, normal = [], []
    for e in events:
        try:
            t = datetime.fromisoformat(e["known"])
        except (TypeError, ValueError, KeyError):
            continue
        if not t.tzinfo or t > at or t.astimezone(BJ_TZ).date().isoformat() < first:
            continue
        (major if e.get("severity") == "高" else normal).append(e)
    latest = max(major, key=lambda e: e["known"], default={})
    return dict(major=len(major), other=len(normal), direction=latest.get("direction"),
                known=latest.get("known"), invalidation=(latest.get("invalidation") or "")[:100])


def apply(s, p, at):
    ctx = s.pop("sector_context", None)
    if not ctx or not p.get("cycle"):
        return
    rows = s["daily"]
    code, day = s["code"], rows[-1][0]
    if (ctx["code"], ctx["day"], ctx["through"]) != (code, day, rows[-2][0]):
        return
    group, own, peers = ctx["sector"], ctx["single"], ctx["peers"]
    flow = group["flow"]
    old = ctx.get("prior")
    valid = (code in flow["members"] and code in peers["members"] and "returns" in group and flow["valid"] and own["valid"]
             and flow["through"] == own["through"] == peers["through"] == ctx["through"])
    is_peer = peers["valid"] and peers["covered"] >= 2
    t = p["tracking"] = dict(day=day, code=code, name=ctx["name"], through=ctx["through"],
                             market=ctx["market"], stage=group["stage"], own=own, peers=peers,
                             industry=flow, news=_events(s.get("cycle_events", []), at, rows[-20][0]),
                             level="数据不足", change="缺少连续披露", text="资金证据不足，保留原有价格和广度判断。")
    if ctx.get("outlook"):
        t["outlook"] = ctx["outlook"]
    if ctx.get("plan"):
        t["plan"] = ctx["plan"]
    if ctx.get("backdrop"):
        t["backdrop"] = ctx["backdrop"]
    if not valid:
        return
    cur, prev = rows[-1], rows[-2]
    price, low, high = cur[5], p["low"], p["high"]
    state = p["cycle"]
    own_net, group_net = own["net"]["5"], flow["net"]["5"]
    peer_net = peers["net"]["5"] if is_peer else None
    group_out = group["withdrawal"]
    support = group["persistent"] and (peers["total"] == 1 or is_peer and peer_net > 0) and own_net > 0
    cumulative = flow["pct"]["20"]
    giveback = flow["giveback"]
    weakening = group_out and (cumulative < 0 or (giveback is not None and giveback >= 50))
    if group_out:
        thesis = "行业申购明显回吐" if weakening else "近期赎回，近月仍有净申购"
    elif own_net > 0 and group_net <= 0:
        thesis = "单只申购，行业未跟随"
    elif own_net < 0 and group_net > 0:
        thesis = "本只赎回，行业仍有申购"
    elif support:
        thesis = "行业持续申购，本只近五日净申购"
    else:
        thesis = "申赎方向尚不稳定"
    peer_text = f"同指数{peer_net/1e8:+.2f}亿" if is_peer else "同指数缺少可比产品"
    text = (f"截至{ctx['through'][5:]}，近5日估算净申购，本只{own_net/1e8:+.2f}亿，"
            f"{peer_text}，{ctx['name']}{group_net/1e8:+.2f}亿，{flow['positive']}/{flow['covered']}只净申购。")
    t.update(thesis=thesis, text=text, down_net=group["down_net"], up_net=group["up_net"],
             relative=group["relative"], stage_change=group["transition"], support=support)
    # Date-specific support remains fixed while an earlier idea is being tested.
    old_active = old and old.get("level") in ("提前观察","布局观察","买点候选")
    anchor = old["anchor"] if old_active else low
    failed = price < anchor or weakening
    improving = cur[1] > 0 and cur[4] is not None and cur[1] >= cur[4]
    broad = p["spread"] is True and p["continued"] is True
    recent_low = min(r[5] for r in rows[-6:-1])
    base = recent_low <= low+.30*(high-low) and price <= low+.50*(high-low)
    stable = min(prev[5], price) > recent_low and min(r[5] for r in rows[-3:]) >= low
    b = s.get("basket") or {}
    weak = p["spread"] is not None and b["down"] >= .6*b["covered"]
    # Keep the warning on the old floor, but track a new base forming below it.
    broken = state["signal"] == "broken"
    risk = state["signal"] == "candidate" or p["action"] in ("警惕破位","留意卖点")
    repair = (not broken or (state.get("higher_lows") and cur[5] > prev[5] > rows[-3][5]
                             and state["funds"].get("units_day") is not None
                             and state["funds"]["units_day"] >= 0))
    exit_signal = (weakening and own_net < 0 and weak and price < prev[5]
                   and (price < low or (max(prev[5], price) >= high-.3*(high-low)
                                        and (p["active"] or state.get("divergence")))))
    # Redemptions are reported with a lag. At a fresh low they may be the tail
    # of selling. Retain the original volume/breadth gate for a formal exit.
    t["redemption_alert"] = bool(exit_signal and "考虑卖出" not in p["allowed"])
    if t["redemption_alert"] and price < low:
        p["sell"] = "行业与本只近期净赎回，收盘创新低。单凭滞后申赎暂不新增卖点。"
    elif t["redemption_alert"]:
        reason = "本只净赎回，行业持续赎回，多数成分股下跌，价格转弱。"
        p.update(action="留意卖点", sell=reason, reason=reason, trigger="看价格和成分股能否同步恢复。")
        p["allowed"] = ["留意卖点","继续观察","考虑卖出"]
        state.update(signal="candidate", state="卖点候选")
    if failed or group_out or risk or exit_signal:
        if "考虑买入" in p["allowed"]:
            p["allowed"].remove("考虑买入")
            p["buy"] = p["trigger"] = "等赎回缓和、前低守住后再评估。"
        level = "卖点候选" if "考虑卖出" in p["allowed"] else "风险观察"
    elif "考虑买入" in p["allowed"]:
        level = "买点候选"
    elif base and support and not group["hot"]:
        level = "布局观察" if stable and p["spread"] else "提前观察"
        liquid = p["active"] or (cur[3] is not None and cur[3] >= 1 and group["down_net"] > 0)
        if (repair and stable and broad and improving and liquid and ctx["market"] != "宽基普跌"
                and cur[1] <= 4 and group["relative"]["3"] >= 0):
            level = "买点候选"
            reason = "低位回升，成分股连续转强，本只与行业申购相互印证。"
            if broken:
                reason = "原支撑尚未连续收复，新低后低点抬高，成分股和申购同步改善。"
            p.update(action="留意买点", allowed=["留意买点","继续观察","考虑买入"], reason=reason, buy=reason,
                     trigger=f"若收盘跌破 {anchor:.3f} 或行业持续赎回，重新评估。")
        else:
            p["trigger"] = p["buy"] = (f"先守住 {anchor:.3f}，再看成分股连续回升和成交配合。"
                                       if p["continued"] is not None else "前日成分股证据不足，等待连续收盘。")
    elif broken:
        level = "风险观察"
    else:
        level = "继续观察"
    change = "首次观察"
    if old:
        if old["level"] == "数据不足":
            change = "披露恢复，重新评估"
        elif old_active and failed:
            change = "此前低位判断失效"
        elif old_active and not support:
            change = "承接证据减弱" if old.get("support") else "等待行业印证"
        elif support and not old.get("support"):
            change = "申购证据增强"
        elif old["level"] != level:
            change = old["level"]+" → "+level
        else:
            change = "维持"+level
    t.update(level=level, change=change, anchor=anchor, since=old["since"] if old_active and
             not failed and level in ("提前观察","布局观察","买点候选") else day, next=p["trigger"],
             invalidation=f"收盘跌破 {anchor:.3f} 或行业持续赎回且近月净申购转负或明显回吐")
