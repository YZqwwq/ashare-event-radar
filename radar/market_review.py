"""Score closed forecasts only. All price and participation windows start AFTER the call."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import mean

from . import panorama


def levels(history):
    """Industry bulletin through yesterday and ETF creations through yesterday."""
    last = history[-2]
    return {"day": last["day"], "industries": panorama.normalize(last["released"].get("industries", {}))}


def evaluate(window, kind, h):
    """Window 0..h+1. The extra session discloses day h, never use its prices."""
    first, end = window[0], window[h]
    dates = [v["day"] for v in window[: h + 1]]
    lag = [v["panorama"]["public"] for v in window[1 : h + 2]]
    if [v["day"] for v in lag] != dates:
        raise ValueError("披露日期与评分窗口不符")
    benchmark = 100 * (end["benchmark"] / first["benchmark"] - 1)
    result = {}
    if kind == "industry":
        current = first["panorama"]["industries"]
        if not current:
            return {}
        # Use the same-session bulletin solely in the *grade* to disqualify an already leading target.
        panel = [v["industries"] for v in lag]
        for name, x in current.items():
            if not all(name in d and d[name]["code"] == panel[0][name]["code"] for d in panel):
                continue
            values = [d[name] for d in panel]
            ret = 100 * (values[-1]["close"] / values[0]["close"] - 1)
            share = mean(v["share"] for v in values[1:]) - values[0]["share"]
            result[name] = {
                "ret": round(ret, 3),
                "excess": round(ret - benchmark, 3),
                "change": round(share, 4),
                "active": share > 0,
                "lead": values[0]["close"] / x["close"] - 1,
            }
    else:
        for name, x in first["items"].items():
            last = end["items"].get(name, {})
            later = window[h + 1]["items"].get(name, {}).get("flow", {})
            if (
                x["category"] == "宽基"
                or "returns" not in x
                or "returns" not in last
                or not later.get("valid")
                or x["flow"]["members"] != later["members"]
                or x["flow"]["members"] != last["flow"]["members"]
            ):
                continue
            net = later["net"][str(h)] / 1e8
            result[name] = {
                "ret": last["returns"][str(h)],
                "excess": last["relative"][str(h)],
                "change": round(net, 4),
                "active": net > 0,
                "lead": x["relative"]["1"],
            }
    if len(result) < (28 if kind == "industry" else 15):
        return {}
    limit = (len(result) + 3) // 4
    already = sorted(result, key=lambda k: (-result[k]["lead"], k))[:limit]
    for rank, name in enumerate(sorted(result, key=lambda k: (-result[k]["excess"], k)), 1):
        v = result[name]
        v.update(rank=rank, already=name in already, win=rank <= limit and v["excess"] > 0 and v["active"])
        del v["lead"]
    return result


def grade(window, kind, h):
    first = window[0]
    call = first["panorama"]["calls"][kind]
    names = call["sources"]
    target = call["target"]
    if not names:
        return None
    row = {
        "day": first["day"],
        "kind": kind,
        "sources": names,
        "target": target,
        "h": h,
        "due": window[h]["day"] if len(window) > h else None,
        "status": "未到期",
        "reason": call["reason"],
    }
    if len(window) < h + 2:
        return row
    row.update(known=window[h + 1]["day"])
    outcomes = evaluate(window, kind, h)
    if not outcomes:
        return dict(row, status="数据不足")
    candidates = first["panorama"]["industries"] if kind == "industry" else first["items"]
    pool = sorted(k for k in outcomes if k in candidates and k not in call["fading"])
    if not pool:
        return dict(row, status="数据不足")

    # Rank controls using the original universe only, even if their later outcome is missing.
    def strength(k):
        return candidates[k]["rel3"] if kind == "industry" else candidates[k]["relative"]["3"]

    ranked = sorted(
        (
            k
            for k, v in candidates.items()
            if k not in call["fading"]
            and (kind == "industry" or (v["category"] != "宽基" and "relative" in v))
        ),
        key=lambda k: (-strength(k), k),
    )
    chasing = ranked[0] if ranked else None
    old = first["watch"][0] if kind == "theme" and first["watch"] else None
    cold = [outcomes[n]["change"] < 0 for n in names if n in outcomes]
    row.update(
        chase=chasing,
        chase_win=outcomes.get(chasing, {}).get("win"),
        old=old,
        old_win=outcomes.get(old, {}).get("win"),
        base=round(mean(outcomes[k]["win"] for k in pool), 5),
        source_faded=(sum(cold) * 2 > len(cold)) if len(cold) == len(names) else None,
        actual=[k for k in sorted(pool, key=lambda n: outcomes[n]["rank"]) if outcomes[k]["win"]],
    )
    if not target:
        return dict(row, status="未提名")
    if target not in outcomes:
        return dict(row, status="数据不足")
    scored = outcomes[target]
    return dict(row, **scored, status="命中" if scored["win"] else "未命中")


def matured(reports):
    # All calls are immutable. Only matured reviews are attached to the current report.
    for h in (1, 3, 5):
        if len(reports) < h + 2:
            continue
        window = reports[-h - 2 :]
        if not all("panorama" in r for r in window):
            continue
        for key in ("industry", "theme"):
            item = grade(window, key, h)
            if item:
                yield item


def outcomes(reports, h=5):
    for i, r in enumerate(reports):
        if not r.get("panorama"):
            continue
        for key in ("industry", "theme"):
            window = reports[i : i + h + 2]
            if not all("panorama" in x for x in window):
                continue
            row = grade(window, key, h)
            if row:
                yield row


def summary(rows):
    picks = [r for r in rows if r.get("win") is not None]
    clean = []
    for p in picks:
        if not clean or clean[-1]["due"] <= p["day"]:
            clean.append(p)

    def count(values):
        values = [x for x in values if x is not None]
        return [sum(values), len(values)]

    return {
        "events": len(rows),
        "nominations": sum(bool(r["target"]) for r in rows),
        "wins": count(p["win"] for p in picks),
        "independent": count(p["win"] for p in clean),
        "early": count(p["win"] for p in picks if not p["already"]),
        "switched": count(p["win"] and p["source_faded"] for p in picks if p["source_faded"] is not None),
        "active": count(p["active"] for p in picks),
        "relative": count(p["excess"] > 0 for p in picks),
        "chase": count(p["chase_win"] for p in picks),
        "random_pct": round(mean(p["base"] for p in picks) * 100, 2) if picks else None,
        "old": count(p.get("old_win") for p in rows),
        "common": count(p["win"] for p in picks if p["old_win"] is not None),
        "old_common": count(p["old_win"] for p in picks),
    }


def main():
    from . import sector_replay

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("start")
    parser.add_argument("end")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raw = json.loads(args.archive.read_text(encoding="utf-8"))
    frames = sector_replay.lagged(d for d in raw if d["day"] <= args.end)
    calls = [r for r in sector_replay.replay(frames, ()) if r["day"] >= args.start]
    if not calls or not all("panorama" in r for r in calls):
        raise ValueError("缺少市场记录或预热不足")
    args.output.mkdir(exist_ok=True, parents=True)

    def write(name, data):
        (args.output / name).write_text(
            json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf-8"
        )

    write("forecasts.json", calls)
    for h in (1, 3, 5):
        rows = list(outcomes(calls, h))
        write(f"grades-{h}.json", rows)
        for k in ("industry", "theme"):
            print(h, k, summary([r for r in rows if r["kind"] == k]))


if __name__ == "__main__":
    main()
