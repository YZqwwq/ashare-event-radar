"""Offline, market-evidence account control. Never used to issue a live AI recommendation."""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

from . import intent, flow, regime
from .config import BJ_TZ
from .rotation import Account, CASH, CODES, Costs


def control(funds):
    """Same candidate for both arms. A veto stays in cash instead of picking a runner-up."""
    candidates = [c for c in CODES if funds[c]["entry"] and funds[c]["relative_5d"] is not None]
    return max(candidates, key=lambda c: (funds[c]["prior_backing"], funds[c]["relative_5d"]), default=CASH)


def evidence_plan(states, candidate):
    cleared = candidate != CASH and states[candidate]["entry"]
    target = candidate if cleared else CASH
    return dict(target=target, ideas={
        c: dict(held="跟随首选" if states[c]["fading"] and cleared else "持有") for c in CODES
    }, discipline=dict(policy=flow.POLICY, min_sessions=flow.MIN_HOLD,
                       exits=sorted(c for c in CODES if states[c]["invalidated"])))


def seal(inputs):
    """Chronological, independent of execution prices. No text, forecasts or future observations."""
    prior = {c: [] for c in CODES}
    sealed = {}
    previous_day = None
    for d in sorted(inputs):
        contexts = []
        for row in inputs[d]:
            code = row["code"]
            if previous_day and row["daily"][-2][0] != previous_day:
                raise ValueError("missing close")
            if any(row.get(k) for k in ("events", "notices", "intent_history", "observations", "overseas")):
                raise ValueError("use only dated price and disclosure evidence")
            contexts.append(dict(row, observations=prior[code][-regime.WINDOW:]))
        facts = intent.packet(datetime.fromisoformat(d+"T23:59:59").replace(tzinfo=BJ_TZ), contexts)
        intent.check_cutoff(facts)
        funds = facts["funds"]
        original = {c: flow.assess({k: v for k, v in f.items() if k != "regime"}) for c,f in funds.items()}
        current = {c: f["flow"] for c,f in funds.items()}
        candidate = control(original)
        sealed[d] = dict(facts=facts, candidate=candidate, original=original,
                         baseline=evidence_plan(original, candidate), revised=evidence_plan(current, candidate))
        for s in contexts:
            code = s["code"]
            prior[code].append(dict(regime.snapshot(s), expectation=funds[code]["regime"]["expectation"]))
        previous_day = d
    return sealed


def simulate(sealed, prices, first, costs=Costs()):
    days = sorted(prices)
    if days[:-1] != sorted(sealed) or first not in days[1:]:
        raise ValueError("expected consecutive observations and one final execution day")
    accounts = {name: Account(costs) for name in ("baseline", "revised", *CODES)}
    for observed, day in zip(days, days[1:]):
        record = sealed[observed]
        for code, f in record["facts"]["funds"].items():
            if f["price"] != prices[observed][code]["close"] or f["daily"][-1][0] != observed:
                raise ValueError("mismatched close")
        if day < first:
            continue
        for name, a in accounts.items():
            plan = (dict(target=name, ideas={c: dict(held="持有") for c in CODES})
                    if name in CODES else record[name])
            a.step(day, plan, prices[day])
    return accounts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    opts = parser.parse_args()
    bundle = json.loads(opts.file.read_text())
    sealed = seal(bundle["inputs"])
    books = simulate(sealed, bundle["prices"], bundle["first"])
    print(json.dumps({k: v.summary() for k, v in books.items()}, ensure_ascii=False, indent=2))
