from __future__ import annotations

import json
import statistics
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .config import BJ_TZ

USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


@dataclass
class DailyBar:
    date: str
    open: float
    close: float
    high: float
    low: float
    volume: float


@dataclass
class LiveQuote:
    symbol: str
    code: str
    name: str
    price: float
    prev_close: float
    open: float
    high: float
    low: float
    chg_pct: float
    volume: float
    turnover: float | None  # % of tradable shares, not transaction amount
    updated_at: str
    pe: float | None = None
    units: int | None = None
    iopv: float | None = None
    amount_wan: float | None = None


class MarketClient:
    """Zero-dependency live quote, daily K-line, intraday VWAP & historical playbook client."""

    def __init__(self, timeout: float = 8.0) -> None:
        self.timeout = timeout
        self._daily_cache: dict[str, tuple[float, list[DailyBar]]] = {}
        self._minute_cache: dict[str, tuple[float, dict[str, Any]]] = {}

    def _fetch_bytes(self, url: str, referer: str = "https://gu.qq.com/") -> bytes:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": USER_AGENT, "Referer": referer, "Accept": "*/*"},
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return resp.read()

    def fetch_quotes(self, symbols: list[str]) -> dict[str, LiveQuote]:
        if not symbols:
            return {}
        url = "https://qt.gtimg.cn/q=" + ",".join(symbols)
        raw = self._fetch_bytes(url).decode("gbk", "replace")
        out: dict[str, LiveQuote] = {}
        for line in raw.strip().splitlines():
            if "=" not in line or "~" not in line:
                continue
            prefix, body = line.split("=", 1)
            sym = prefix.strip().removeprefix("v_")
            parts = body.strip().strip('";').split("~")
            if len(parts) < 38:
                continue
            try:
                price = float(parts[3] or 0)
                prev_close = float(parts[4] or 0)
                open_px = float(parts[5] or 0)
                volume = float(parts[6] or 0)
                chg_pct = float(parts[32] or 0)
                high = float(parts[33] or 0)
                low = float(parts[34] or 0)
            except ValueError:
                continue
            def metric(i, parts=parts):
                try:
                    v = float(parts[i])
                    return v if 0 < v < 1e14 else None
                except (IndexError, ValueError):
                    return None
            etf = len(parts) > 61 and parts[61] == "ETF"
            units = int(metric(72) or 0) if etf else None
            turnover = metric(38)
            # ETF volumes are quoted in lots. Quarantine inconsistent denominators.
            if etf and (not units or not turnover or not 0 < volume
                        or abs(volume * 10000 / units - turnover) > .02):
                units = turnover = None
            out[sym] = LiveQuote(
                pe=metric(39), units=units, amount_wan=metric(37),
                iopv=metric(78) if etf and metric(78) and abs(metric(78) - price) < price*.2 else None,
                symbol=sym,
                code=parts[2],
                name=parts[1],
                price=price,
                prev_close=prev_close,
                open=open_px,
                high=high,
                low=low,
                chg_pct=chg_pct,
                volume=volume,
                turnover=turnover,
                updated_at=parts[30] if len(parts) > 30 else "",
            )
        return out

    def fetch_daily_bars(self, symbol: str, start: str = "2023-01-01", ttl_sec: int = 1800) -> list[DailyBar]:
        now = time.time()
        cached = self._daily_cache.get(symbol)
        if (cached and now - cached[0] < ttl_sec and
                datetime.fromtimestamp(cached[0], BJ_TZ).date() == datetime.now(BJ_TZ).date() and
                not (datetime.now(BJ_TZ).hour >= 15 > datetime.fromtimestamp(cached[0], BJ_TZ).hour)):
            return cached[1]
        url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,{start},2030-12-31,1200,qfq"
        data = json.loads(self._fetch_bytes(url).decode("utf-8", "replace"))
        node = (data.get("data") or {}).get(symbol) or {}
        raw_bars = node.get("qfqday") or node.get("day") or []
        bars: list[DailyBar] = []
        for row in raw_bars:
            if not isinstance(row, list) or len(row) < 6:
                continue
            try:
                bars.append(
                    DailyBar(
                        date=str(row[0])[:10],
                        open=float(row[1]),
                        close=float(row[2]),
                        high=float(row[3]),
                        low=float(row[4]),
                        volume=float(row[5]),
                    )
                )
            except (TypeError, ValueError):
                continue
        valid = {b.date:b for b in bars if min(b.open,b.close,b.low,b.high)>0 and b.volume>=0}
        bars = [valid[k] for k in sorted(valid)]
        self._daily_cache[symbol] = (now, bars)
        return bars

    def fetch_intraday_minutes(self, symbol: str, ttl_sec: int = 25) -> dict[str, Any]:
        now = time.time()
        cached = self._minute_cache.get(symbol)
        if cached and now - cached[0] < ttl_sec:
            return cached[1]
        url = f"https://web.ifzq.gtimg.cn/appstock/app/minute/query?code={symbol}"
        data = json.loads(self._fetch_bytes(url).decode("utf-8", "replace"))
        node = (data.get("data") or {}).get(symbol) or {}
        inner = node.get("data") or {}
        trade_date = str(inner.get("date") or "")
        if len(trade_date) == 8:
            trade_date = f"{trade_date[:4]}-{trade_date[4:6]}-{trade_date[6:8]}"
        rows = inner.get("data") or []
        points: list[dict[str, Any]] = []
        prev_cum_vol = 0.0
        for line in rows:
            parts = str(line).split()
            if len(parts) < 4:
                continue
            try:
                hhmm = parts[0]
                if not ("0930" <= hhmm <= "1130" or "1300" <= hhmm <= "1500"):
                    continue
                price = float(parts[1])
                cum_vol = float(parts[2])
                cum_amt = float(parts[3])
                if price<=0 or cum_vol < prev_cum_vol or (points and points[-1]["time"] >= hhmm):
                    continue
                raw_vwap = (cum_amt / cum_vol) if cum_vol > 0 else price
                # Tencent minute volume is typically reported in 100-share lots while amount is in RMB
                if price > 0 and raw_vwap > price * 20:
                    raw_vwap /= 100.0
                vwap = raw_vwap
                bar_vol = max(0.0, cum_vol - prev_cum_vol)
                prev_cum_vol = cum_vol
                points.append(
                    {
                        "time": hhmm,
                        "price": price,
                        "cum_vol": cum_vol,
                        "bar_vol": bar_vol,
                        "cum_amt": cum_amt,
                        "vwap": vwap,
                    }
                )
            except ValueError:
                continue
        result = {"trade_date": trade_date, "points": points}
        self._minute_cache[symbol] = (now, result)
        return result

    def compute_position_metrics(
        self,
        etf_cfg: dict[str, Any],
        quote: LiveQuote | None,
        crowded_10d_pct: float = 8.0,
    ) -> dict[str, Any]:
        now = datetime.now(BJ_TZ)
        day = now.date().isoformat()
        bars = [b for b in self.fetch_daily_bars(etf_cfg["symbol"]) if b.date <= day]
        prior = [b for b in bars if b.date < day]
        live = bool(quote and quote.price > 0 and quote.updated_at[:8] == day.replace("-", "")
                    and now.strftime("%H:%M") >= "09:30")
        if not live:
            quote = None
            bars = prior
        else:
            # A cached intraday daily bar can predate the current high/low.
            bars = prior + [DailyBar(day, quote.open, quote.price, max(quote.high,quote.price),
                                    quote.low if quote.low>0 else quote.price, quote.volume)]
        cur_price = quote.price if quote and quote.price > 0 else (bars[-1].close if bars else 0.0)
        prev_close = quote.prev_close if quote and quote.prev_close > 0 else (bars[-2].close if len(bars) >= 2 else cur_price)

        def ret_n(n: int) -> float | None:
            if len(bars) < n + 1 or cur_price <= 0:
                return None
            base = bars[-(n + 1)].close
            if base <= 0:
                return None
            return round((cur_price / base - 1.0) * 100.0, 2)

        recent_20 = bars[-20:] if len(bars) >= 5 else bars
        recent_120 = bars[-120:] if len(bars) >= 20 else bars
        high_20 = max((b.high for b in recent_20), default=cur_price)
        low_120 = min((b.low for b in recent_120), default=cur_price)
        high_120 = max((b.high for b in recent_120), default=cur_price)
        pct_rank_120 = (
            round((cur_price - low_120) / (high_120 - low_120) * 100.0, 1)
            if high_120 > low_120
            else 50.0
        )
        dist_high_20 = round((cur_price / high_20 - 1.0) * 100.0, 2) if high_20 > 0 else 0.0
        avg_vol_5 = (
            round(sum(b.volume for b in prior[-5:]) / min(5, len(prior)), 1)
            if prior
            else 0.0
        )
        ret_5d = ret_n(5)
        ret_10d = ret_n(10)
        ret_20d = ret_n(20)
        open_gap_pct = (
            round((quote.open / prev_close - 1.0) * 100.0, 2)
            if quote and quote.open > 0 and prev_close > 0
            else None
        )
        crowded = bool(ret_10d is not None and ret_10d >= crowded_10d_pct)
        position_label = (
            "高位拥挤(警惕追高接盘)"
            if crowded or pct_rank_120 >= 80
            else "低位区间(赔率相对友好)"
            if pct_rank_120 <= 30
            else "中位震荡"
        )
        return {
            "code": etf_cfg["code"],
            "symbol": etf_cfg["symbol"],
            "name": etf_cfg["name"],
            "theme": etf_cfg["theme"],
            "price": round(cur_price, 4),
            "prev_close": round(prev_close, 4),
            "chg_pct": quote.chg_pct if quote else None,
            "open_gap_pct": open_gap_pct,
            "ret_5d_pct": ret_5d,
            "ret_10d_pct": ret_10d,
            "ret_20d_pct": ret_20d,
            "dist_20d_high_pct": dist_high_20,
            "percentile_120d": pct_rank_120,
            "avg_vol_5d": avg_vol_5,
            "crowded": crowded,
            "position_label": position_label,
            "bars_count": len(bars),
            "price_day": day if live else (prior[-1].date if prior else None),
            "quote_time": quote.updated_at if live else None,
            "units": quote.units if live else None,
            "turnover_pct": quote.turnover if live else None,
            "amount_wan": quote.amount_wan if live else None,
            "premium_pct": round(100*(cur_price / quote.iopv - 1), 2) if live and quote.iopv else None,
        }

    def evaluate_playbook_history(
        self,
        watchlist: dict[str, Any],
        playbook: list[dict[str, Any]],
        category: str | None = None,
        etf_codes: list[str] | None = None,
    ) -> dict[str, Any]:
        """Compute empirical T+1 / T+3 / T+5 returns & open-fade rates from real 3-year history."""
        etf_map = {e["code"]: e for e in watchlist.get("etfs", [])}
        target_codes = [c for c in (etf_codes or list(etf_map.keys())) if c in etf_map]

        events = [
            ev
            for ev in playbook
            if (not category or ev.get("category") == category)
            and (not target_codes or any(c in ev.get("themes", []) for c in target_codes))
        ]
        now = datetime.now(BJ_TZ)
        cutoff = now.date().isoformat()
        # The hand-written dates have no publication hour. Use the next session only.
        series_cache: dict[str, tuple[str, list[DailyBar]]] = {}

        def get_series_for_event(code: str, ev_date: str) -> tuple[str, list[DailyBar]]:
            cfg = etf_map[code]
            etf_bars = self.fetch_daily_bars(cfg["symbol"])
            if etf_bars and etf_bars[0].date <= ev_date:
                return cfg["name"], etf_bars
            proxy_sym = cfg.get("proxy_symbol")
            if proxy_sym:
                if proxy_sym not in series_cache:
                    series_cache[proxy_sym] = (cfg.get("proxy_name", proxy_sym), self.fetch_daily_bars(proxy_sym))
                return series_cache[proxy_sym]
            return cfg["name"], etf_bars

        cases: list[dict[str, Any]] = []
        agg_by_etf: dict[str, dict[str, list[float]]] = {
            c: {"open_gap": [], "t1": [], "t3": [], "t5": [], "high_open_fade": []}
            for c in target_codes
        }

        for ev in events:
            ev_date = ev["date"]
            ev_metrics: dict[str, Any] = {}
            for code in target_codes:
                if code not in ev.get("themes", []):
                    continue
                src_label, bars = get_series_for_event(code, ev_date)
                if len(bars) < 10:
                    continue
                idx = next((i for i, b in enumerate(bars) if b.date > ev_date), None)
                if idx is None or idx == 0 or idx + 4 >= len(bars):
                    continue
                if bars[idx + 4].date >= cutoff:
                    continue
                prev_c = bars[idx - 1].close
                if prev_c <= 0:
                    continue
                d0 = bars[idx]
                open_gap = round((d0.open / prev_c - 1.0) * 100.0, 2)
                t1 = round((d0.close / prev_c - 1.0) * 100.0, 2)
                t3 = round((bars[idx + 2].close / prev_c - 1.0) * 100.0, 2)
                t5 = round((bars[idx + 4].close / prev_c - 1.0) * 100.0, 2)
                faded = 1.0 if (open_gap >= 1.0 and d0.close < d0.open) else 0.0
                ev_metrics[code] = {
                    "series": src_label,
                    "trade_date": d0.date,
                    "open_gap_pct": open_gap,
                    "t1_pct": t1,
                    "t3_pct": t3,
                    "t5_pct": t5,
                    "high_open_faded": bool(faded),
                }
                agg_by_etf[code]["open_gap"].append(open_gap)
                agg_by_etf[code]["t1"].append(t1)
                agg_by_etf[code]["t3"].append(t3)
                agg_by_etf[code]["t5"].append(t5)
                if open_gap >= 1.0:
                    agg_by_etf[code]["high_open_fade"].append(faded)
            if ev_metrics:
                cases.append(
                    {
                        "id": ev["id"],
                        "date": ev_date,
                        "category": ev["category"],
                        "title": ev["title"],
                        "stage": ev["stage"],
                        "metrics": ev_metrics,
                    }
                )

        summary_by_etf: dict[str, Any] = {}
        for code, bucket in agg_by_etf.items():
            n = len(bucket["t1"])
            if n == 0:
                continue
            fade_n = len(bucket["high_open_fade"])
            summary_by_etf[code] = {
                "name": etf_map[code]["name"],
                "sample_count": n,
                "avg_open_gap_pct": round(statistics.mean(bucket["open_gap"]), 2),
                "avg_t1_pct": round(statistics.mean(bucket["t1"]), 2),
                "avg_t3_pct": round(statistics.mean(bucket["t3"]), 2),
                "avg_t5_pct": round(statistics.mean(bucket["t5"]), 2),
                "t1_win_rate_pct": round(sum(1 for x in bucket["t1"] if x > 0) / n * 100.0, 1) if n >= 10 else None,
                "t5_win_rate_pct": round(sum(1 for x in bucket["t5"] if x > 0) / n * 100.0, 1) if n >= 10 else None,
                "high_open_fade_rate_pct": (
                    round(sum(bucket["high_open_fade"]) / fade_n * 100.0, 1) if fade_n >= 10 else None
                ),
                "high_open_samples": fade_n,
            }

        return {
            "category": category or "all",
            "matched_events": len(cases),
            "summary_by_etf": summary_by_etf,
            "cases": cases[-8:],
        }
