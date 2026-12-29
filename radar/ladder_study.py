"""Replay the staged ETF policy on a frozen archive, without AI or news."""
from __future__ import annotations

import argparse
import json
from copy import deepcopy
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from . import absorption, regime
from .config import BJ_TZ
from .ladder import CODES, Costs, decide, initial, observe, settle


def summary(ledger):
    high, dd = 10000., 0.
    for row in ledger:
        high = max(high, row["equity"])
        dd = max(dd, 1 - row["equity"] / high)
    fills = [row["fill"] for row in ledger if row["fill"]]
    return dict(final=ledger[-1]["equity"], return_pct=round(ledger[-1]["equity"]/100-100, 4),
                max_dd_pct=round(dd*100, 4), orders=len(fills), cash_days=sum(not r["code"] for r in ledger),
                fees=round(sum(f["fee"] for f in fills), 2),
                adds=sum("加仓" in f["reason"] for f in fills))


def split_before_open(book, ratios):
    """Rebase existing per-share quantities only on the ex-date. Cash/total spend are invariant."""
    if not ratios:
        return book
    b = deepcopy(book)
    for code, ratio in ratios.items():
        if code not in CODES or type(ratio) is not int or ratio < 2:
            raise ValueError("expected a whole-number forward split")
        if code in b["sold"]:
            b["sold"][code]["peak"] /= ratio
        def rebase(anchor):
            return {k: v / ratio for k, v in anchor.items()}
        if b["code"] == code:
            b["units"] *= ratio
            b["anchor"] = rebase(b["anchor"])
        order = b["pending"]
        if order and order["code"] == code and order["side"] == "买":
            order["anchor"] = rebase(order["anchor"])
            order["lower"] /= ratio
            order["limit"] /= ratio
    return b


def simulate(bundle, costs=Costs(), ideals=None, *, seats=True, early=True, seat_veto=False,
             max_batches=2, protect_first=True, review="confirm"):
    prices, first, inputs = bundle["prices"], bundle["first"], bundle["inputs"]
    days = sorted(prices)
    if days[:-1] != sorted(inputs) or first not in days[1:]:
        raise ValueError("expected a dated archive plus the last execution day")
    if review not in ("confirm", "both", "probe", "add", "off"):
        raise ValueError("invalid entry review")
    # Legacy archives require all three funds. Any exceptions must be explicitly dated.
    starts = bundle.get("eligible_from", {})
    splits = bundle.get("splits", {})
    missing = bundle.get("no_quotes", {})
    if not set(starts) <= set(CODES) or not set(splits) <= set(days):
        raise ValueError("invalid eligibility calendar or split dates")

    def universe(day):
        return tuple(c for c in CODES if starts.get(c, "") <= day)

    if any(d not in prices or not set(cs) < set(universe(d)) or set(cs) & set(prices[d])
           or d in splits for d, cs in missing.items()):
        raise ValueError("invalid no-quote exception")
    prior = {c: [] for c in CODES}
    last_close = {}
    ledger = []
    book = None
    for i, d in enumerate(days[:-1]):
        at = datetime.fromisoformat(d+"T23:59:59").replace(tzinfo=BJ_TZ)
        facts, contexts = {}, {}
        for row in inputs[d]:
            c = row["code"]
            if (c not in prior or c in facts or (prior[c] and row["daily"][-2][0] != prior[c][-1]["day"])):
                raise ValueError("duplicate ETF or missing session")
            if any(row.get(k) for k in ("events", "notices", "observations", "intent_history", "overseas")):
                raise ValueError("use only dated prices, basket and seat disclosures")
            if (row.get("board") or {}).get("day", d) > d or (row.get("units_day") or "") > d:
                raise ValueError("future disclosure")
            if row["price"] != prices[d][c]["close"]:
                raise ValueError("mismatched closing prices")
            s = dict(row, observations=prior[c][-10:])
            if not seats:
                s.pop("board", None)
            facts[c] = observe(s, at, (ideals or {}).get(c), early=early, seat_veto=seat_veto)
            contexts[c] = s
            prior[c].append(regime.snapshot(s))
            last_close[c] = row["price"]
        active = set(universe(d)) - set(missing.get(d, ()))
        if set(facts) != active or set(prices[d]) != active:
            raise ValueError("incomplete set of funds")
        day = days[i+1]
        if day < first:
            continue
        if book is None:
            book = dict(initial(), day=d, equity=10000.)
        for c, f in facts.items():
            if review in ("confirm", "both") or (review == "probe" and not book["code"]) or (
                    review == "add" and c == book["code"] and book["batches"] == 1):
                f["review"] = absorption.inspect(contexts[c], f, book, strict=review != "confirm")
        if book["code"] in missing.get(d, ()):
            views = {c: dict(action="继续观察", reason="持有的基金缺少收盘报价。", evidence=f)
                     for c, f in facts.items()}
            order = None
        else:
            views, order = decide(facts, book, protect_first=protect_first, max_batches=max_batches,
                                  universe=active)
        opening = split_before_open(dict(book, pending=order), splits.get(day))
        # Explicitly missing quotes may mark equity, never create a signal or execution.
        stale = missing.get(day, ())
        quotes = dict(prices[day])
        for c in stale:
            if c not in last_close:
                raise ValueError("missing previous quote")
            quotes[c] = dict(close=last_close[c])
        book = settle(opening, day, d, quotes, costs, universe=universe(day))
        if book["code"] in stale:
            book["age"] = opening["age"]
            book["note"] = "持仓缺少报价，按上次收盘估值，不计当日持有期，不成交。"
        for c in stale:
            if c in opening["sold"]:
                book["sold"][c] = opening["sold"][c]
        ledger.append(dict(book, observed=d, views=views, plan=order))
    return ledger


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--ledger", type=Path)
    parser.add_argument("--review", choices=("confirm", "both", "probe", "add", "off"), default="confirm")
    parser.add_argument("--ideals", type=json.loads, default={})
    parser.add_argument("--max-batches", type=int, choices=(1, 2, 3), default=2)
    args = parser.parse_args()
    bundle = json.loads(args.file.read_text())
    ledger = simulate(bundle, ideals=args.ideals, max_batches=args.max_batches, review=args.review)
    if args.ledger:
        args.ledger.write_text(json.dumps(ledger, ensure_ascii=False, indent=2))
    stress = Costs(floor=Decimal(5), ticks=1)
    def compare(**options):
        options.setdefault("review", args.review)
        return summary(simulate(bundle, ideals=args.ideals, **options))

    print(json.dumps(dict(selected=summary(ledger),
                          prior=compare(review="off", max_batches=args.max_batches),
                          add_only=compare(review="add", max_batches=args.max_batches),
                          strict_review=compare(review="both", max_batches=args.max_batches),
                          probe_only=compare(review="probe", max_batches=args.max_batches),
                          stress=compare(costs=stress, max_batches=args.max_batches),
                          floating=compare(protect_first=False, max_batches=args.max_batches),
                          three=compare(max_batches=3), two=compare(max_batches=2), first_only=compare(max_batches=1),
                          strict=compare(early=False, seat_veto=True), exact=compare(early=False),
                          without_seats=compare(seats=False, max_batches=args.max_batches)), indent=2))
