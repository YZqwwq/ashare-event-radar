from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from typing import Any

from .analyzer import EventAnalyzer
from .config import BJ_TZ, Settings
from .db import RadarDB, bj_today
from .market import MarketClient
from .news import NewsCollector, current_session_tag, normalize_fingerprint, score_news_item
from .notifier import Notifier
from .verifier import backfill_review_ledger, judge_intraday_signal

log = logging.getLogger("ashare_radar")


class RadarEngine:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.watchlist = settings.load_watchlist()
        self.playbook = settings.load_playbook()
        self.db = RadarDB(settings.db_path)
        self.market = MarketClient()
        self.news = NewsCollector()
        self.analyzer = EventAnalyzer(settings, self.db)
        self.notifier = Notifier(settings.webhook_url)
        self._scan_lock = threading.Lock()

    def close(self) -> None:
        self.db.close()

    def snapshot_market(self, include_intraday: bool = False) -> dict[str, Any]:
        etf_syms = [e["symbol"] for e in self.watchlist["etfs"]]
        overseas_syms = [o["symbol"] for o in self.watchlist["overseas"]]
        quotes = self.market.fetch_quotes(etf_syms + overseas_syms)
        crowded_10d = float(self.watchlist.get("intraday_thresholds", {}).get("pre_event_10d_crowded_pct", 8.0))

        etf_positions = []
        intraday_series: dict[str, Any] = {}
        for etf in self.watchlist["etfs"]:
            q = quotes.get(etf["symbol"])
            pos = self.market.compute_position_metrics(etf, q, crowded_10d_pct=crowded_10d)
            if include_intraday:
                pos["overseas_refs"] = etf.get("overseas_refs", [])
                try:
                    mdata = self.market.fetch_intraday_minutes(etf["symbol"])
                    pts = mdata.get("points") or []
                    if pts:
                        last_pt = pts[-1]
                        vwap = float(last_pt["vwap"] or 0)
                        cur_px = float(pos["price"] or last_pt["price"] or 0)
                        if vwap > 0 and cur_px > 0:
                            pos["live_vwap"] = round(vwap, 4)
                            pos["live_vwap_diff_pct"] = round((cur_px / vwap - 1.0) * 100.0, 2)
                        elapsed = max(1, min(240, len(pts)))
                        avg_vol_5 = float(pos.get("avg_vol_5d") or 0)
                        ref_vol = float(q.volume if q and q.volume > 0 else last_pt.get("cum_vol") or 0)
                        if avg_vol_5 > 0 and ref_vol > 0:
                            pos["live_vol_ratio"] = round(ref_vol / (avg_vol_5 * (elapsed / 240.0)), 2)
                    intraday_series[etf["code"]] = {
                        "trade_date": mdata.get("trade_date", ""),
                        "prev_close": pos["prev_close"],
                        "points": [
                            [
                                f"{p['time'][:2]}:{p['time'][2:4]}" if len(str(p["time"])) >= 4 else str(p["time"]),
                                round(float(p["price"]), 4),
                                round(float(p["vwap"]), 4),
                                round(float(p.get("bar_vol", 0.0)), 1),
                            ]
                            for p in pts
                        ],
                    }
                except Exception as exc:
                    log.debug("Intraday series fetch skipped for %s: %s", etf["code"], exc)
            etf_positions.append(pos)

        # Compute horizontal relative-strength rank across the 3 ETFs
        ranked = sorted(
            [p for p in etf_positions if p.get("chg_pct") is not None],
            key=lambda x: float(x["chg_pct"]),
            reverse=True,
        )
        for idx, p in enumerate(ranked):
            p["day_rank"] = idx + 1
            if len(ranked) >= 2:
                if idx == 0:
                    p["day_rel_label"] = "今日相对最强"
                elif idx == len(ranked) - 1:
                    p["day_rel_label"] = "今日相对最弱"
                else:
                    p["day_rel_label"] = "居中"

        overseas_quotes = []
        for o in self.watchlist["overseas"]:
            q = quotes.get(o["symbol"])
            overseas_quotes.append(
                {
                    "symbol": o["symbol"],
                    "name": o["name"],
                    "group": o["group"],
                    "price": q.price if q else None,
                    "chg_pct": q.chg_pct if q else 0.0,
                    "updated_at": q.updated_at if q else "",
                }
            )
        out: dict[str, Any] = {
            "as_of_bj": datetime.now(BJ_TZ).strftime("%Y-%m-%d %H:%M:%S"),
            "session": current_session_tag(),
            "etf_positions": etf_positions,
            "overseas_quotes": overseas_quotes,
        }
        if include_intraday:
            out["intraday_series"] = intraday_series
        return out

    def run_backtest(self, category: str | None = None, etf_codes: list[str] | None = None) -> dict[str, Any]:
        return self.market.evaluate_playbook_history(
            self.watchlist,
            self.playbook,
            category=category,
            etf_codes=etf_codes,
        )

    def run_news_scan(
        self,
        include_official: bool = True,
        max_ai_items: int = 3,
        min_rule_score: int = 7,
    ) -> dict[str, Any]:
        with self._scan_lock:
            raw_items, source_errors = self.news.collect_all(include_official=include_official)
            session_tag = current_session_tag()
            inserted_total = 0
            queued_new = 0
            category_by_news_id: dict[int, str] = {}

            for item in raw_items:
                score, hits, matched_etfs, category = score_news_item(
                    item["title"], item.get("summary", ""), item["source"], self.watchlist
                )
                status = "queued" if (score >= min_rule_score and (matched_etfs or item["source"].endswith("_official"))) else "ignored"
                fp = normalize_fingerprint(item["title"], item["source"][:6])
                news_id = self.db.insert_news_if_new(
                    {
                        **item,
                        "fingerprint": fp,
                        "fetched_at": time.time(),
                        "rule_score": score,
                        "matched_keywords": hits,
                        "matched_etfs": matched_etfs,
                        "session_tag": session_tag,
                        "status": status,
                    }
                )
                if news_id is not None:
                    inserted_total += 1
                    if status == "queued":
                        queued_new += 1
                        category_by_news_id[news_id] = category

            analyzed: list[dict[str, Any]] = []
            ai_errors: list[str] = []
            queued = self.db.get_queued_news(limit=max_ai_items)
            if queued and self.analyzer.can_call_ai():
                snap = self.snapshot_market()
                etf_by_code = {p["code"]: p for p in snap["etf_positions"]}
                for q_item in queued:
                    if not self.analyzer.can_call_ai():
                        break
                    _, _, _, cat = score_news_item(
                        q_item["title"], q_item.get("summary", ""), q_item["source"], self.watchlist
                    )
                    category = category_by_news_id.get(q_item["id"], cat)
                    hist = self.run_backtest(
                        category=None if category == "general" else category,
                        etf_codes=q_item.get("matched_etfs") or None,
                    )
                    try:
                        res = self.analyzer.analyze_event(
                            q_item,
                            snap["etf_positions"],
                            snap["overseas_quotes"],
                            hist,
                        )
                        analysis_id = self.db.save_analysis(q_item["id"], res)
                        ev_date = bj_today()
                        for imp in res.get("etf_impacts") or []:
                            code = str(imp.get("code") or "").strip()
                            if code in etf_by_code:
                                self.db.upsert_review_entry(
                                    analysis_id=analysis_id,
                                    event_date=ev_date,
                                    etf_code=code,
                                    etf_name=etf_by_code[code]["name"],
                                    direction=str(imp.get("direction") or "观望"),
                                    headline=str(res.get("headline_verdict") or q_item["title"]),
                                    entry_ref_price=etf_by_code[code].get("price"),
                                )
                        if res.get("severity") in ("高", "中"):
                            pushed = self.notifier.send(
                                f"[{res.get('severity')}] {res.get('headline_verdict') or q_item['title']}",
                                res.get("summary_md") or q_item["title"],
                                meta={"analysis_id": analysis_id, "severity": res.get("severity")},
                            )
                            if pushed:
                                self.db.mark_notified(analysis_id)
                        analyzed.append(
                            {
                                "news_id": q_item["id"],
                                "analysis_id": analysis_id,
                                "title": q_item["title"],
                                "severity": res.get("severity"),
                                "authenticity_level": res.get("authenticity_level"),
                                "event_stage": res.get("event_stage"),
                                "action_bias": res.get("action_bias"),
                                "headline_verdict": res.get("headline_verdict"),
                                "summary_md": res.get("summary_md"),
                            }
                        )
                    except Exception as exc:
                        ai_errors.append(f"news#{q_item['id']}: {exc}")
                        log.warning("AI analysis failed for news#%s: %s", q_item["id"], exc)

            if any(a.get("severity") in ("高", "中") for a in analyzed):
                try:
                    self.run_etf_judgments(refresh_intraday=False)
                except Exception as exc:
                    log.warning("Auto-refresh ETF judgments failed: %s", exc)

            return {
                "fetched_raw": len(raw_items),
                "inserted_new": inserted_total,
                "queued_new": queued_new,
                "analyzed_count": len(analyzed),
                "analyzed": analyzed,
                "source_errors": source_errors,
                "ai_errors": ai_errors,
                "ai_calls_today": self.db.get_ai_calls_today(),
            }

    def run_intraday_verify(self, checkpoint: str | None = None) -> list[dict[str, Any]]:
        cp = checkpoint or datetime.now(BJ_TZ).strftime("%H:%M")
        etf_syms = [e["symbol"] for e in self.watchlist["etfs"]]
        quotes = self.market.fetch_quotes(etf_syms)
        thresholds = self.watchlist.get("intraday_thresholds", {})
        results: list[dict[str, Any]] = []

        for etf in self.watchlist["etfs"]:
            q = quotes.get(etf["symbol"])
            if not q:
                continue
            pos = self.market.compute_position_metrics(etf, q)
            minute_data = self.market.fetch_intraday_minutes(etf["symbol"])
            verdict = judge_intraday_signal(
                etf_cfg=etf,
                quote=q,
                minute_data=minute_data,
                avg_vol_5d=float(pos.get("avg_vol_5d") or 0.0),
                thresholds=thresholds,
                checkpoint=cp,
            )
            self.db.save_intraday_check(verdict)
            results.append(verdict)

        actionable = [r for r in results if r["verdict"] in ("走通", "放弃")]
        if actionable:
            summary = "\n".join(f"- {r['etf_code']} {r['etf_name']} [{r['verdict']}]：{r['reason']}" for r in results)
            self.notifier.send(f"盘中剧本验证（{cp}）", summary)
        return results

    def run_etf_judgments(self, checkpoint: str | None = None, refresh_intraday: bool = True) -> dict[str, Any]:
        cp = checkpoint or datetime.now(BJ_TZ).strftime("%H:%M")
        today = bj_today()
        checks = self.run_intraday_verify(checkpoint=cp) if refresh_intraday else self.db.recent_intraday_checks(6)
        snap = self.snapshot_market()
        bt = self.run_backtest()
        recent = self.db.recent_analyses(12)
        res = self.analyzer.synthesize_etf_judgments(
            trade_date=today,
            checkpoint=cp,
            session_tag=snap["session"],
            etf_positions=snap["etf_positions"],
            intraday_checks=checks,
            overseas_quotes=snap["overseas_quotes"],
            recent_analyses=recent,
            history_summary=bt.get("summary_by_etf", {}),
        )
        self.db.save_etf_judgments(
            trade_date=today,
            checkpoint=cp,
            market_tone=res.get("market_tone", ""),
            judgments=res.get("judgments", []),
            model=res.get("model", ""),
        )
        return {
            "trade_date": today,
            "checkpoint": cp,
            "market_tone": res.get("market_tone", ""),
            "judgments": self.db.get_etf_judgments(),
            "checks": checks,
        }

    def run_premarket_brief(self) -> dict[str, Any]:
        today = bj_today()
        snap = self.snapshot_market()
        recent = self.db.recent_analyses(limit=8)
        body = self.analyzer.build_premarket_brief(
            trade_date=today,
            etf_positions=snap["etf_positions"],
            overseas_quotes=snap["overseas_quotes"],
            recent_analyses=recent,
        )
        title = f"{today} 盘前剧本与赔率简报"
        self.db.save_brief(today, "premarket", title, body, meta={"as_of_bj": snap["as_of_bj"]})
        try:
            self.run_etf_judgments(checkpoint="08:45", refresh_intraday=False)
        except Exception:
            pass
        self.notifier.send(title, body)
        return {"trade_date": today, "title": title, "body_md": body}

    def run_review_backfill(self) -> dict[str, Any]:
        updated = backfill_review_ledger(self.db, self.market, self.watchlist)
        return {"updated": updated}


def start_scheduler(engine: RadarEngine, stop_event: threading.Event) -> threading.Thread:
    def _loop() -> None:
        last_fast = 0.0
        last_official = 0.0
        done_slots: set[str] = set()
        log.info("Scheduler started (fast=%ss, official=%ss)", engine.settings.scan_interval_sec, engine.settings.official_interval_sec)

        while not stop_event.is_set():
            now_ts = time.time()
            now_bj = datetime.now(BJ_TZ)
            day = now_bj.strftime("%Y-%m-%d")
            hhmm = now_bj.strftime("%H:%M")
            is_weekday = now_bj.weekday() < 5

            try:
                if now_ts - last_fast >= engine.settings.scan_interval_sec:
                    include_off = (now_ts - last_official) >= engine.settings.official_interval_sec
                    res = engine.run_news_scan(include_official=include_off, max_ai_items=2)
                    last_fast = now_ts
                    if include_off:
                        last_official = now_ts
                    log.info(
                        "News scan done: raw=%d new=%d queued=%d analyzed=%d",
                        res["fetched_raw"],
                        res["inserted_new"],
                        res["queued_new"],
                        res["analyzed_count"],
                    )

                if is_weekday:
                    # 08:45 pre-market briefing
                    if hhmm >= "08:45" and hhmm <= "09:15" and f"{day}:premarket" not in done_slots:
                        engine.run_premarket_brief()
                        done_slots.add(f"{day}:premarket")
                        log.info("Premarket brief generated for %s", day)

                    # Intraday verification + unified judgment checkpoints: 09:35, 10:00, 14:40
                    for cp, end_cp in (("09:35", "09:42"), ("10:00", "10:07"), ("14:40", "14:47")):
                        slot = f"{day}:verify:{cp}"
                        if cp <= hhmm <= end_cp and slot not in done_slots:
                            engine.run_etf_judgments(checkpoint=cp, refresh_intraday=True)
                            done_slots.add(slot)
                            log.info("Intraday verify + ETF judgments completed for %s %s", day, cp)

                    # 15:15 post-market review ledger backfill
                    if "15:15" <= hhmm <= "15:40" and f"{day}:review" not in done_slots:
                        engine.run_review_backfill()
                        done_slots.add(f"{day}:review")
                        log.info("Post-market review backfill completed for %s", day)

                # Trim old day slot keys
                if len(done_slots) > 40:
                    done_slots = {s for s in done_slots if s.startswith(day)}
            except Exception as exc:
                log.exception("Scheduler iteration error: %s", exc)

            stop_event.wait(15.0)

    t = threading.Thread(target=_loop, name="radar-scheduler", daemon=True)
    t.start()
    return t
