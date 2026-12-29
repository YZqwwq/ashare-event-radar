"""Connect one simulated account to the radar's immutable closing snapshots."""
from __future__ import annotations

import logging

from . import absorption, ladder
from .config import BJ_TZ
from .research import long_trend as _long_trend

log = logging.getLogger(__name__)


def prepare(engine, at, contexts, mode):
    at = at.astimezone(BJ_TZ)
    day = at.date().isoformat()
    for s in contexts:
        s.update(rotation_policy=ladder.POLICY, trend=_long_trend(s["trend"]),
                 benchmark=_long_trend(s["benchmark"]), past_intent=None,
                 changes=[x for x in s.get("changes", []) if not x.startswith("趋势由")])
    # A later review can change tomorrow's plan, never fills already booked for today.
    previous = engine.db.paper_before(at.isoformat()) or ladder.initial()
    max_batches = engine.watchlist.get("max_batches", 2)
    book = None
    note = "仅在收盘后的详细分析中更新模拟账户。"
    if mode == "deep" and at.hour >= 15:
        try:
            ideals = engine.watchlist.get("ideal_prices", {})
            facts = {s["code"]: ladder.observe(s, at, ideals.get(s["code"])) for s in contexts}
            priors = {f["prior"] for f in facts.values()}
            if len(priors) != 1 or len(contexts) != len(ladder.CODES):
                raise ValueError("inconsistent sessions")
            quotes = {s["code"]: {"open": s["intraday"].get("open_price"),
                                  "1000": s["intraday"].get("price_1000"), "close": s["price"]}
                      for s in contexts}
            if previous["day"] == day:
                book = dict(previous, pending=None)
            else:
                pending = previous["pending"]
                reduced = pending and pending.get("batch", 0) > max_batches
                if reduced:
                    previous = dict(previous, pending=None)
                book = ladder.settle(previous, day, priors.pop(), quotes)
                if reduced:
                    book["note"] = "已降低建仓批数上限，原加仓预案取消。"
            if engine.watchlist.get("entry_review") == absorption.REVIEW:
                for s in contexts:
                    f = facts[s["code"]]
                    f["review"] = absorption.inspect(s, f, book)
            views, book["pending"] = ladder.decide(facts, book, max_batches=max_batches)
        except (KeyError, TypeError, IndexError, ValueError, ArithmeticError) as exc:
            book = None
            note = "收盘数据不完整或参考价无效，未更新模拟账户。"
            log.warning("Staged plan skipped: %s", exc)
    account = book or previous
    for s in contexts:
        view = views[s["code"]] if book else dict(action="等待确认", reason=note)
        s["ladder_view"] = dict(view, account=account, max_batches=max_batches)
    return book


def finalize(contexts, results, book):
    """The model may decline a proposed buy. It cannot manufacture entries or suppress risk exits."""
    if book:
        order = book["pending"]
        if order and order["side"] == "买":
            accepted = any(row["code"] == order["code"] and row["stance"] == order["reason"]
                           and row.get("engine") != "rule-fallback" and not row.get("partial_fallback")
                           for row in results)
            if not accepted:
                book["pending"] = None
        # All judgments are committed together. Keep a single copy of the authoritative state.
        next(s for s in contexts if s["code"] == ladder.CODES[0])["paper"] = book
    by_code = {s["code"]: s for s in contexts}
    for row in results:
        s = by_code[row["code"]]
        view = s.pop("ladder_view")
        if row["stance"] in ladder.BUY and (not book or not book["pending"]):
            row["stance"] = "继续观察"
            row["stance_tone"] = "wait"
            row["one_liner"] = "详细分析未完整确认，本次不增加仓位。"
            row["next_trigger"] = "等待下一次完整的收盘分析。"
            row["horizons"]["short"].update(action=row["stance"], reason=row["one_liner"],
                                             trigger=row["next_trigger"])
        row["research"]["ladder"] = dict(account=view["account"], max_batches=view["max_batches"],
                                         evidence=view.get("evidence"))
