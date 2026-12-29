"""Replay frozen one-account policies. No model, news or market access in execution."""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from .config import BJ_TZ
from .flow import LEGACY, MIN_HOLD, POLICY
from .intent import CASH, CODES, check_cutoff, validate

LOT = 100
CENT = Decimal(".01")
TICK = Decimal(".001")


def money(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def held_target(plan, code):
    if not code:
        return plan["target"]
    choice = plan["ideas"][code]["held"]
    if choice == "退出":
        return CASH
    if choice == "跟随首选":
        return plan["target"]
    return code


@dataclass(frozen=True)
class Costs:
    rate: Decimal = Decimal(".0005")
    floor: Decimal = Decimal(0)
    ticks: int = 0

    def fee(self, gross):
        return money(max(gross * self.rate, self.floor))


class Account:
    def __init__(self, costs=Costs()):
        if costs.rate < 0 or costs.floor < 0 or costs.ticks < 0:
            raise ValueError("invalid charges")
        self.costs = costs
        self.cash = self.peak = Decimal("10000.00")
        self.units = 0
        self.code = None
        self.last = ""
        self.ledger = []
        self.sessions = 0
        self.last_sold = {}

    def step(self, day, plan, prices):
        if self.last >= day or set(prices) != set(CODES):
            raise ValueError("expected a new trading day and three ETFs")
        quotes = {c: {k: Decimal(str(prices[c][k])) for k in ("open", "1000", "close")} for c in CODES}
        if any(not p.is_finite() or p <= 0 or p % TICK or p <= self.costs.ticks * TICK
               for row in quotes.values() for p in row.values()):
            raise ValueError("invalid historical fill or mark")
        start = self.code
        target = held_target(plan, start)
        if target not in (*CODES, CASH):
            raise ValueError("invalid allocation")
        note = None
        rule = plan.get("discipline")
        if rule:
            if rule.get("policy") not in (POLICY, LEGACY) or rule["min_sessions"] != MIN_HOLD:
                raise ValueError("unknown trading discipline")
            if start and start in rule["exits"]:
                target, note = CASH, "原支撑失效，退回现金"
            elif start and target != start and self.sessions < MIN_HOLD:
                target, note = start, "持仓未满五个交易日，暂不轮动"
            elif target != CASH and len(self.ledger) - self.last_sold.get(target, -3) < 2:
                target, note = start or CASH, "卖出后等待两个收盘再评估"
        fills = []
        available = self.units

        def order(code, side, when):
            nonlocal available
            buy = side == "买"
            px = quotes[code][when] + (1 if buy else -1) * self.costs.ticks * TICK
            if buy:
                qty = int(self.cash / (px * LOT)) * LOT
                while qty and px * qty + self.costs.fee(px * qty) > self.cash:
                    qty -= LOT
            else:
                qty = available
            if not qty:
                return
            if len(fills) >= 2 or self.code not in (None, code) or qty % LOT:
                raise ValueError("invalid order")
            gross = money(qty * px)
            fee = self.costs.fee(gross)
            if not buy:
                available -= qty
            self.units += qty if buy else -qty
            self.cash += (-gross if buy else gross) - fee
            self.code = code if self.units else None
            fills.append(dict(time="0930" if when == "open" else when, side=side,
                              code=code, price=float(px), units=qty, fee=float(fee),
                              cash=float(self.cash), balance=self.units))

        if target != start:
            if start:
                order(start, "卖", "open")
            if target != CASH:
                order(target, "买", "1000")
        value = money(self.cash + (quotes[self.code]["close"] * self.units if self.code else 0))
        if start and start != self.code:
            self.last_sold[start] = len(self.ledger)
        self.sessions = (self.sessions + 1 if self.code == start else 1) if self.code else 0
        self.last = day
        self.peak = max(self.peak, value)
        self.ledger.append(dict(day=day, start=start or CASH, end=self.code or CASH, fills=fills,
                                equity=float(value), cash=float(self.cash), units=self.units,
                                drawdown=round(float(100 * (1 - value / self.peak)), 4)))

        if rule:
            self.ledger[-1].update(sessions=self.sessions, reason=note)

    def summary(self):
        fills = [f for day in self.ledger for f in day["fills"]]
        return dict(equity=self.ledger[-1]["equity"], fills=len(fills),
                    fee=round(sum(f["fee"] for f in fills), 2),
                    drawdown=max(day["drawdown"] for day in self.ledger),
                    cash_days=sum(day["end"] == CASH for day in self.ledger))


def replay(sealed, prices, costs=Costs(), benchmark=None):
    """One signal per next session. Prices include the initial observation close."""
    days = sorted(prices)
    if not sealed or sorted(sealed) != days[:-1] or benchmark not in (None, *CODES, CASH):
        raise ValueError("non-contiguous signal grid")
    account = Account(costs)
    for observed, day in zip(days, days[1:]):
        row = sealed[observed]
        facts = row["facts"]
        check_cutoff(facts)
        at = datetime.fromisoformat(facts["as_of"]).astimezone(BJ_TZ)
        if not at.tzinfo or at.date().isoformat() != observed or at.hour < 15:
            raise ValueError("invalid decision time")
        for c in CODES:
            fund = facts["funds"][c]
            if fund["price"] != prices[observed][c]["close"] or fund["daily"][-1][0] != observed:
                raise ValueError("mismatched last observation")
        if row["result"].get("valid") is False:
            # Keep the existing position; never manufacture an entry from missing output.
            plan = dict(target=CASH, ideas={c: dict(held="持有") for c in CODES})
        else:
            raw = row["result"]["plan"]
            if not any(f.get("swing") for f in facts["funds"].values()):
                # Replay older sealed policies under the same no-roundtrip execution rules.
                raw = dict(raw, ideas={c: dict(i, held="持有") if i["held"] == "先卖后买" else i
                                       for c, i in raw["ideas"].items()})
            if facts.get("policy") in (POLICY, LEGACY) and "discipline" in raw:
                # Recompute all guardrails instead of trusting a serialized override.
                plan = validate({k: v for k, v in raw.items() if k != "discipline"}, facts)
                if plan != raw:
                    raise ValueError("inconsistent sealed decision")
            else:
                plan = validate(raw, facts)
        if benchmark:
            plan = dict(target=benchmark, ideas={c: dict(held="持有") for c in CODES})
        account.step(day, plan, prices[day])
    return account


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("file", type=Path)
    cli.add_argument("--stress", action="store_true", help="最低佣金5元，单边1个价位滑点")
    cli.add_argument("--benchmark", choices=[*CODES, CASH])
    args = cli.parse_args()
    bundle = json.loads(args.file.read_text(encoding="utf-8"))
    costs = Costs(floor=Decimal(5), ticks=1) if args.stress else Costs()
    result = replay(bundle["sealed"], bundle["prices"], costs, args.benchmark)
    print(json.dumps(dict(summary=result.summary(), ledger=result.ledger), ensure_ascii=False, indent=2))
