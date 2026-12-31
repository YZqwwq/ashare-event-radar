"""Compare a trusted, frozen radar checkout to this one, using the same dated inputs."""
from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import sys
from datetime import date
from pathlib import Path
from statistics import mean, median

from . import sector_replay, sectors
from .config import ROOT_DIR


def baseline(root):
    folder = root.resolve()/"radar"
    if folder == Path(__file__).resolve().parent:
        raise ValueError("请指定独立的旧版目录")
    spec = importlib.util.spec_from_file_location("_frozen_radar", folder/"__init__.py")
    package = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = package
    spec.loader.exec_module(package)
    return importlib.import_module("_frozen_radar.cycle_replay")


def signals(frames, root, start, end):
    if date.fromisoformat(start) > date.fromisoformat(end):
        raise ValueError("日期顺序错误")
    frozen = baseline(root)
    watch = [x["code"] for x in json.loads((ROOT_DIR/"config/watchlist.json").read_text())["etfs"]]
    seen, old = [], {}

    def dated():
        for frame in frames:
            if frame["day"] > end:
                break
            sectors.append_close(seen, frame)
            yield frame

    for report in sector_replay.replay(dated(), watch):
        day = report["day"]
        for code in watch:
            rows = sector_replay.series(seen, code)
            new = report["etfs"][code]
            if len(rows) != 22 or new.get("gap"):
                if day < start:
                    old.pop(code, None)
                    continue
                raise ValueError(f"{day} {code} 缺少可对照行情")
            original = frozen.replay_day(code, day, rows, previous=old.get(code))
            old[code] = original
            new["baseline"] = original["current"]
            new["original_state"] = original["cycle"]["state"]
            new["open"] = rows[-1]["open"]
        if day >= start:
            yield report


def outcomes(sealed, horizon=5, independent=False, next_open=False):
    if horizon < 1:
        raise ValueError("评估天数应大于零")
    used = {}
    for i, result in enumerate(sealed):
        future = sealed[i+horizon] if i+horizon < len(sealed) else None
        for code, v in result["etfs"].items():
            level = (v.get("tracking") or {}).get("level")
            for label, active in (("旧买", v["baseline"]["buy"]), ("旧卖", v["baseline"]["sell"]),
                                  ("新买", v["buy"]), ("新卖", v["sell"]),
                                  ("提前观察", level == "提前观察"), ("布局观察", level == "布局观察"),
                                  ("全日", True)):
                if not active or independent and i < used.get((code,label), -horizon) + horizon:
                    continue
                used[code,label] = i
                change = None
                if future:
                    entry = sealed[i+1]["etfs"][code]["open"] if next_open else v["close"]
                    change = 100*(future["etfs"][code]["close"]/entry-1)
                yield dict(day=result["day"], code=code, label=label, change=change,
                           correct=change is not None and (change < 0 if label.endswith("卖") else change > 0))


def summary(samples):
    values = [x["change"] for x in samples if x["change"] is not None]
    return dict(n=len(samples), mature=len(values), correct=sum(x["correct"] for x in samples),
                mean=round(mean(values), 3) if values else None, median=round(median(values), 3) if values else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("start")
    parser.add_argument("end")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rows = json.loads(args.archive.read_text(encoding="utf-8"))
    sealed = list(signals(sector_replay.lagged(rows), args.baseline, args.start, args.end))
    args.output.write_text(json.dumps(sealed, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    data = list(outcomes(sealed))
    for label in ("旧买","新买","旧卖","新卖","提前观察","布局观察","全日"):
        print(label, summary([x for x in data if x["label"] == label]))


if __name__ == "__main__":
    main()
