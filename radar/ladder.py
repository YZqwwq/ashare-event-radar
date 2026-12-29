"""Single simulated account. Decide at a completed close, execute only at the next session."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from decimal import Decimal, ROUND_DOWN
from math import isfinite
from statistics import median

from .config import BJ_TZ
from .intent import CODES
from .rotation import Costs, LOT, TICK, money

POLICY = "staged-v1"
SIZES = (30, 30, 40)
MIN_HOLD = 5
BUY = ("低位试仓", "回踩加仓", "确认加仓")


def initial():
    return dict(policy=POLICY, day=None, cash=10000., code=None, units=0, spent=0., batches=0,
                age=0, anchor=None, budget=None, sold={}, pending=None)


def _price(x):
    return float(Decimal(str(x)).quantize(TICK, rounding=ROUND_DOWN))


def _seats(board, day, hour):
    # Only same-session disclosures available at this cutoff. No sums over overlapping intervals.
    if not board or board.get("day") != day or hour < 20:
        return None
    sides = {}
    for r in board.get("rows") or ():
        reason = r.get("reason") or ""
        if ("连续" in reason or "累计" in reason or "交易日内" in reason
                or not (reason.startswith("日") or "日收盘" in reason)):
            continue
        net = r.get("net_wan")
        if r.get("code") and isinstance(net, (int, float)) and isfinite(net) and net:
            sides.setdefault(r["code"], set()).add(1 if net > 0 else -1)
    buys = sum(v == {1} for v in sides.values())
    sells = sum(v == {-1} for v in sides.values())
    return dict(buy=buys, sell=sells) if buys or sells else None


def observe(s, at, ideal=None, *, early=True, seat_veto=False):
    """No moving averages, later releases, textual forecasts or trade prices in the signal."""
    if not at.tzinfo:
        raise ValueError("missing time zone")
    at = at.astimezone(BJ_TZ)
    day = at.date().isoformat()
    b, check, path = s["basket"], s.get("intraday") or {}, s["daily"]
    dates = [r[0] for r in path]
    if (at.hour < 15 or not s.get("current") or not s.get("usable") or len(path) < 20
            or check.get("checkpoint") != "15:00" or check.get("trade_date") != day
            or dates != sorted(set(dates)) or dates[-1] != day or s["price_day"] != day
            or b.get("as_of") != day or b.get("quote_day") != day or path[-1][5] != s["price"]
            or not b.get("total") or not .8*b["total"] <= b["covered"] <= b["total"]
            or not 0 <= b["up"] <= b["covered"] - b["down"] <= b["covered"]):
        raise ValueError("incomplete or misdated close")
    closes = [x[5] for x in path[-20:]]
    if any(not isfinite(c) or c <= 0 for c in closes):
        raise ValueError("invalid price")
    low, high = min(closes), max(closes)
    close, prev = closes[-1], closes[-2]
    target = low if ideal is None else float(ideal)
    if not isfinite(target) or target <= 0:
        raise ValueError("invalid target")
    lo = Decimal(str(low))
    span = Decimal(str(high)) - lo
    cap = _price(lo + Decimal(".3") * span)
    retest = _price(Decimal(str(target)) * (Decimal("1.03") if early else 1))
    if ideal is not None:
        cap = min(cap, retest)
    history, seen = {}, set()
    for o in s.get("observations", ()):
        if o["day"] >= day or o["day"] in seen:
            raise ValueError("duplicate or future turnover")
        seen.add(o["day"])
        if o["day"] in dates[-11:-1] and o.get("turnover_pct") and 0 < o["turnover_pct"] < 1000:
            history[o["day"]] = o["turnover_pct"]
    turnover = s.get("turnover_pct")
    ratio = None
    if turnover and 0 < turnover < 1000 and len(history) >= 3:
        ratio = round(turnover / median(history.values()), 3)
    seats = _seats(s.get("board"), day, at.hour)
    selling = bool(seats and seats["sell"] > seats["buy"])
    high_turn = ratio is not None and ratio >= 1.3
    upper = high > low and Decimal(str(close)) >= lo + Decimal(".7") * span
    breadth = b["up"] / b["covered"]
    floor = round(prev * (1+path[-1][7]/100), 3)
    peak = round(prev * (1+path[-1][6]/100), 3)
    if not 0 < floor <= close <= peak or not isfinite(peak):
        raise ValueError("invalid daily range")
    stall = close <= prev or close <= peak * .98
    return dict(day=day, prior=dates[-2], price=close, prev=prev, low=low, high=high, floor=floor,
                target=target, retest=retest, cap=cap, low_zone=high > low and close <= cap,
                upper=upper, up_pct=round(100*breadth, 2), turnover=turnover, multiple=ratio,
                seats=seats, selling=selling, high_turn=high_turn, stall=stall,
                weak=b["down"] >= .6*b["covered"],
                support=close >= prev and breadth >= .4 and not (seat_veto and selling))


def _entry(f, sold):
    if sold and (sold["wait"] < 2 or f["price"] > sold["peak"] * .97):
        return "等待回踩", "卖出后先等两个收盘，并等待从高点回落至少 3%。"
    if not f["low_zone"]:
        return "等待回踩", "价格还在低位区上方，暂不追买。"
    if f["multiple"] is None:
        return "继续观察", "换手样本不足，先保留现金。"
    if not f.get("review", {}).get("probe_ok", True):
        return "继续观察", f["review"]["why"]
    if not f["support"] or f["high_turn"] and f["stall"]:
        return "继续观察", "低位承接尚未确认，先等价格和板块企稳。"
    if f.get("review", {}).get("label") == "仍在下探":
        return BUY[0], "仅触及试仓条件，低点仍在下移，不能据此加仓。"
    return BUY[0], "进入低位区且下跌暂缓，可以先试一笔。"


def _held(f, book, protect_first, max_batches):
    anchor = book["anchor"]
    price = f["price"]
    # Do not let a rolling low redefine the original support, or averaging down erase it.
    basis = book["spent"] / book["units"]
    if protect_first:
        basis = max(basis, anchor["first_cost"])
    if price <= .92 * basis:
        return "风险退出", "收盘触及 8% 风险线，停止加仓。"
    if max(price, f["prev"]) < anchor["low"] and f["weak"]:
        return "风险退出", "连续两次收盘失守建仓时的低点，板块普跌。"
    if f["upper"] and f["stall"] and (f["high_turn"] or f["selling"]):
        if book["age"] < MIN_HOLD:
            return "持有观察", "高位出现卖压，未满五个收盘，停止加仓。"
        why = "换手放大" if f["high_turn"] else "披露的机构净卖出股票更多"
        if f["high_turn"] and f["selling"]:
            why += "且有机构净卖出佐证"
        return "卖出等回踩", f"高位上涨乏力，{why}。"
    if f["upper"]:
        return "继续持有", "已在区间高位，尚未同时出现滞涨和卖压，停止加仓。"
    if book["batches"] >= max_batches:
        return "继续持有", "已达到本轮仓位上限，观察高位换手与机构席位。"
    if (not f["support"] or f["multiple"] is None or f["high_turn"] and f["stall"]
            or not f["low_zone"] or not anchor["low"] <= price <= anchor["cap"]):
        return "暂停加仓", "未同时守住原支撑和低位区，或买盘不足。"
    if book["batches"] == 1:
        if review := f.get("review"):
            if review["add_ok"]:
                return BUY[1], review["why"]
            return "等待确认", review["why"]
        if f["floor"] <= anchor["retest"] and price >= anchor["target"]:
            return BUY[1], "回踩到参考价附近后守住，板块买盘恢复。"
        return "等待回踩", "已有试仓，等待回到参考价附近并企稳。"
    if price > f["prev"] and f["up_pct"] >= 60:
        return BUY[2], "仍在低位区，价格抬升且至少六成成分股上涨。"
    return "继续持有", "等低位买盘进一步扩散，保留最后一笔现金。"


def decide(facts, book, *, protect_first=True, max_batches=3, universe=CODES):
    if type(max_batches) is not int or not 1 <= max_batches <= len(SIZES):
        raise ValueError("expected one to three batches")
    if (not universe or not set(universe) <= set(CODES) or set(facts) != set(universe)
            or (book["code"] and book["code"] not in facts)
            or any(f["day"] != book["day"] for f in facts.values())):
        raise ValueError("expected one close per eligible fund")
    held = book["code"]
    views = {}
    for c, f in facts.items():
        if c == held:
            action, why = _held(f, book, protect_first, max_batches)
        elif held:
            action, why = "继续观察", "账户已有持仓，不同时买入其他基金。"
        else:
            action, why = _entry(f, book["sold"].get(c))
        views[c] = dict(action=action, reason=why, evidence=f)
    eligible = [c for c in CODES if c in views and views[c]["action"] in BUY]
    chosen = max(eligible, key=lambda c: facts[c]["up_pct"], default=None)
    for c in eligible:
        if c != chosen:
            views[c].update(action="继续观察", reason="只选一只试仓，另一板块上涨范围更广。")
    order = None
    if chosen:
        f = facts[chosen]
        anchor = book["anchor"] or {k: f[k] for k in ("low", "target", "cap", "retest")}
        limit = min(anchor["cap"], f["cap"])
        if book["batches"] == 1:
            limit = min(limit, anchor["retest"])
        batch = book["batches"] + 1
        lower = anchor["low"] if batch == 1 else max(anchor["low"], anchor["target"])
        order = dict(day=book["day"], code=chosen, side="买", batch=batch, percent=SIZES[batch-1],
                     anchor=anchor, lower=lower, limit=limit, reason=views[chosen]["action"])
    elif held and views[held]["action"] in ("风险退出", "卖出等回踩"):
        order = dict(day=book["day"], code=held, side="卖", reason=views[held]["action"])
    return views, order


def _trade(book, order, quotes, costs):
    """Cost and lot rounding are applied separately to every fill, including adds."""
    c = order["code"]
    buy = order["side"] == "买"
    when = "1000" if buy else "open"
    raw = quotes[c].get(when)
    if raw is None:
        return None, "缺少执行时点价格，跳过模拟成交。"
    px = Decimal(str(raw)) + (1 if buy else -1) * costs.ticks * TICK
    if not px.is_finite() or px <= 0 or px % TICK:
        raise ValueError("invalid execution price")
    cash = Decimal(str(book["cash"]))
    if buy:
        if (book["code"] not in (None, c) or order["batch"] != book["batches"]+1
                or not 1 <= order["batch"] <= 3):
            raise ValueError("invalid buy sequence")
        if not order["lower"] <= float(px) <= order["limit"]:
            return None, "执行价离开原低位区，取消本次买入。"
        budget = book["budget"] or book["cash"]
        cap = min(cash, money(Decimal(str(budget)) * SIZES[book["batches"]] / 100))
        qty = int(cap / (px*LOT)) * LOT
        while qty and money(qty*px) + costs.fee(qty*px) > cap:
            qty -= LOT
        if not qty:
            return None, "本批金额不足一手。"
    else:
        if book["code"] != c or not book["units"] or order["side"] != "卖":
            raise ValueError("invalid exit")
        qty = book["units"]
    gross = money(px * qty)
    fee = costs.fee(gross)
    if buy:
        anchor = book["anchor"] or dict(order["anchor"], first_cost=float((gross+fee)/qty))
        book.update(code=c, units=book["units"]+qty, cash=float(cash-gross-fee),
                    spent=float(Decimal(str(book["spent"]))+gross+fee), budget=budget,
                    batches=order["batch"], anchor=anchor)
        book["sold"].pop(c, None)
    else:
        cash += gross-fee
        book.update(code=None, units=0, cash=float(cash), spent=0., batches=0, anchor=None, budget=None, age=0)
        book["sold"][c] = dict(wait=0, peak=float(px))
    return dict(code=c, side=order["side"], units=qty, price=float(px), fee=float(fee),
                time="1000" if buy else "0930", reason=order["reason"]), None


def settle(previous, day, prior_day, quotes, costs=Costs(), *, universe=CODES):
    """Use only the order sealed at the preceding close. No replays on repeated close refreshes."""
    if (previous["policy"] != POLICY or (previous["day"] or "") >= day or prior_day >= day
            or not universe or not set(universe) <= set(CODES) or set(quotes) != set(universe)
            or costs.rate < 0 or costs.floor < 0 or costs.ticks < 0):
        raise ValueError("invalid account or trading day")
    book = deepcopy(previous)
    order = book.pop("pending")
    fill = note = None
    if order:
        if order["day"] != previous["day"]:
            raise ValueError("order does not match observation")
        if prior_day == order["day"]:
            fill, note = _trade(book, order, quotes, costs)
        else:
            note = "错过下一交易日，旧计划已失效。"
    for c, q in quotes.items():
        if not isfinite(q["close"]) or q["close"] <= 0:
            raise ValueError("invalid close")
        if c in book["sold"]:
            state = book["sold"][c]
            state.update(wait=state["wait"]+1, peak=max(state["peak"], q["close"]))
    holding = book["code"]
    value = Decimal(str(book["cash"]))
    if holding:
        book["age"] += 1
        value += book["units"] * Decimal(str(quotes[holding]["close"]))
    book.update(day=day, pending=None, equity=float(money(value)), fill=fill, note=note)
    return book
