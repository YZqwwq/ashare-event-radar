from __future__ import annotations

from datetime import datetime
from typing import Any

from .config import BJ_TZ
from .db import RadarDB
from .market import LiveQuote, MarketClient
from .research import completed, intraday_path, known_at, outcomes


def judge_intraday_signal(
    etf_cfg: dict[str, Any],
    quote: LiveQuote,
    minute_data: dict[str, Any],
    avg_vol_5d: float,
    thresholds: dict[str, Any],
    checkpoint: str,
) -> dict[str, Any]:
    """Deterministic intraday playbook verification based on open gap, VWAP hold, and volume ratio."""
    prev_c = quote.prev_close
    open_px = quote.open
    cur_px = quote.price
    points = minute_data.get("points") or []
    trade_date = minute_data.get("trade_date") or datetime.now(BJ_TZ).strftime("%Y-%m-%d")

    open_gap_pct = round((open_px / prev_c - 1.0) * 100.0, 2) if prev_c > 0 and open_px > 0 else 0.0
    cur_chg_pct = round((cur_px / prev_c - 1.0) * 100.0, 2) if prev_c > 0 and cur_px > 0 else quote.chg_pct
    intraday_from_open_pct = round((cur_px / open_px - 1.0) * 100.0, 2) if open_px > 0 and cur_px > 0 else 0.0

    last_pt = points[-1] if points else None
    vwap = last_pt["vwap"] if last_pt else cur_px
    vwap_diff_pct = round((cur_px / vwap - 1.0) * 100.0, 2) if vwap > 0 and cur_px > 0 else 0.0

    # Estimate pace-adjusted volume ratio against 5-day average daily volume (240 trading mins/day)
    elapsed_mins = max(1, min(240, len(points)))
    cum_vol = last_pt["cum_vol"] if last_pt else quote.volume
    # Note: Tencent minute volume is in shares or lots depending on security; normalize via quote.volume if needed
    ref_vol = quote.volume if quote.volume > 0 else cum_vol
    expected_so_far = avg_vol_5d * (elapsed_mins / 240.0) if avg_vol_5d > 0 else 0.0
    same = minute_data.get("same_time")
    if same:
        ref_vol = cum_vol
        expected_so_far = same
    vol_ratio = round(ref_vol / expected_so_far, 2) if expected_so_far > 0 else 0.0

    chase_warn = float(thresholds.get("high_open_chase_warn_pct", 2.5))
    abort_gap = float(thresholds.get("high_open_abort_pct", 4.0))
    low_rev = float(thresholds.get("low_open_reversal_pct", -1.2))
    min_vol = float(thresholds.get("min_confirm_volume_ratio", 1.15))

    above_vwap = vwap_diff_pct >= -0.08
    above_open = cur_px >= open_px * 0.999 if open_px > 0 else True
    strong_vol = vol_ratio >= min_vol and (bool(same) or "same_time" not in minute_data)

    if open_gap_pct >= abort_gap and (not above_open or not above_vwap):
        verdict = "放弃"
        reason = f"大幅高开 {open_gap_pct:+.2f}% 后跌破开盘/均价线（较均价 {vwap_diff_pct:+.2f}%），典型兑现砸盘，放弃追高。"
    elif open_gap_pct >= chase_warn and not above_vwap:
        verdict = "放弃"
        reason = f"高开 {open_gap_pct:+.2f}% 后回落至均价线下方（{vwap_diff_pct:+.2f}%），盘面不认账，不接盘。"
    elif open_gap_pct <= low_rev and above_open and above_vwap and strong_vol:
        verdict = "走通"
        reason = f"低开 {open_gap_pct:+.2f}% 后放量反包（量比 {vol_ratio:.2f}），站稳开盘与均价线上方（{vwap_diff_pct:+.2f}%），出现利空出尽承接信号。"
    elif 0.0 <= open_gap_pct < chase_warn and above_open and above_vwap and strong_vol:
        verdict = "走通"
        reason = f"温和开盘 {open_gap_pct:+.2f}% 后放量稳步走高（量比 {vol_ratio:.2f}，现涨 {cur_chg_pct:+.2f}%），站稳均价线上方，剧本走通。"
    elif cur_chg_pct <= -2.0 and not above_vwap:
        verdict = "放弃"
        reason = f"盘面持续走弱（现跌 {cur_chg_pct:+.2f}%，位于均价线下方 {vwap_diff_pct:+.2f}%），无资金承接，继续观望放弃。"
    else:
        verdict = "观察"
        reason = (
            f"开盘 {open_gap_pct:+.2f}%，现价 {cur_chg_pct:+.2f}%（较开盘 {intraday_from_open_pct:+.2f}%，"
            f"较均价 {vwap_diff_pct:+.2f}%，量比 {vol_ratio:.2f}），多空拉锯，暂不急于出手。"
        )

    return {
        "trade_date": trade_date,
        "checkpoint": checkpoint,
        "etf_code": etf_cfg["code"],
        "etf_name": etf_cfg["name"],
        "open_gap_pct": open_gap_pct,
        "cur_chg_pct": cur_chg_pct,
        "vwap_diff_pct": vwap_diff_pct,
        "vol_ratio": vol_ratio,
        "verdict": verdict,
        "volume_basis": "同期" if same else "线性估算",
        "same_time_days": minute_data.get("days", 0),
        "path": intraday_path(points),
        "reason": reason,
        "raw": {
            "price": cur_px,
            "open": open_px,
            "prev_close": prev_c,
            "vwap": round(vwap, 4),
            "elapsed_mins": elapsed_mins,
        },
    }


def backfill_review_ledger(db: RadarDB, market: MarketClient, watchlist: dict[str, Any]) -> int:
    """After market close, automatically backfill real T+1 / T+3 / T+5 ETF returns for past alerts."""
    etf_map = {e["code"]: e for e in watchlist.get("etfs", [])}
    open_rows = db.get_open_reviews()
    updated = 0
    for row in open_rows:
        cfg = etf_map.get(row["etf_code"])
        if not cfg:
            continue
        now = datetime.now(BJ_TZ)
        bars = completed(market.fetch_daily_bars(cfg["symbol"]), now)
        stamp = known_at(row)
        if not stamp:
            continue
        realized = outcomes(bars, stamp, windows=(1,3,5))
        if not realized:
            if bars and stamp.date().isoformat() >= bars[-1].date and row.get("t1_pct") is not None:
                db.update_review_metrics(int(row["id"]),None,None,None,"待验证")
            continue
        t1,t3,t5 = (realized.get(k) for k in ("1","3","5"))
        direction = row.get("direction", "观望")
        ref_ret = t3 if t3 is not None else t1
        if ref_ret is None:
            outcome = "待验证"
        elif direction == "偏多":
            outcome = "命中" if ref_ret > 0.5 else ("失效" if ref_ret < -1.0 else "震荡平盘")
        elif direction == "偏空":
            outcome = "命中" if ref_ret < -0.5 else ("失效" if ref_ret > 1.0 else "震荡平盘")
        else:
            outcome = "已记录"
        db.update_review_metrics(int(row["id"]), t1, t3, t5, outcome)
        updated += 1
    return updated
