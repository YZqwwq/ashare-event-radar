from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from typing import Any

from . import points
from .sector_book import SectorBook
from .analyzer import EventAnalyzer
from .config import BJ_TZ, Settings
from .db import RadarDB, bj_today
from .feeds import finished_points, optional, same_time
from .market import MarketClient
from .news import (
    NewsCollector,
    current_session_tag,
    normalize_fingerprint,
    score_news_item,
)
from .notifier import Notifier
from .pipeline import check_now, evidence, latest_events, stale_reason
from .verifier import backfill_review_ledger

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
        self._judging = threading.Lock()
        self.sector_book = (SectorBook(settings.data_dir, [e["code"] for e in self.watchlist["etfs"]],
                                      news_reader=self.db.schedule_news)
                            if points.enabled(self.watchlist) else None)

    def close(self) -> None:
        self.db.close()

    def focus_code(self, code=None):
        if not points.enabled(self.watchlist):
            if code is not None:
                raise ValueError("当前模式不支持指定单只基金")
            return None
        codes = [e["code"] for e in self.watchlist["etfs"]]
        if code is None:
            latest = max(self.judgments(), key=lambda j: j.get("as_of", ""), default={})
            code = latest.get("etf_code") or (codes[0] if codes else None)
        if code not in codes:
            raise ValueError("请选择自选列表中的基金")
        return code

    def _symbols(self, code):
        etfs = [e for e in self.watchlist["etfs"] if code is None or e["code"] == code]
        refs = [o for o in self.watchlist["overseas"] if code is None or o["symbol"] in etfs[0]["overseas_refs"]]
        return etfs, refs

    def snapshot_market(self, include_intraday: bool = False, quotes=None, *, code=None) -> dict[str, Any]:
        etfs, refs = self._symbols(code)
        etf_syms = [e["symbol"] for e in etfs]
        overseas_syms = [o["symbol"] for o in refs]
        if quotes is None:
            quotes = self.market.fetch_quotes(etf_syms + overseas_syms)
        crowded_10d = float(self.watchlist.get("intraday_thresholds", {}).get("pre_event_10d_crowded_pct", 8.0))

        etf_positions = []
        intraday_series: dict[str, Any] = {}
        for etf in etfs:
            q = quotes.get(etf["symbol"])
            pos = self.market.compute_position_metrics(etf, q, crowded_10d_pct=crowded_10d)
            pos["overseas_refs"] = etf.get("overseas_refs", [])
            if include_intraday:
                try:
                    mdata = self.market.fetch_intraday_minutes(etf["symbol"])
                    pts = mdata.get("points") or []
                    if pts:
                        done = finished_points(pts,datetime.now(BJ_TZ).strftime("%H:%M"))
                        last_pt = done[-1] if done else pts[-1]
                        vwap = float(last_pt["vwap"] or 0)
                        cur_px = float(pos["price"] or last_pt["price"] or 0)
                        if vwap > 0 and cur_px > 0:
                            pos["live_vwap"] = round(vwap, 4)
                            pos["live_vwap_diff_pct"] = round((cur_px / vwap - 1.0) * 100.0, 2)
                        elapsed = max(1, min(240, len(done)))
                        avg_vol_5 = float(pos.get("avg_vol_5d") or 0)
                        ref_vol = float(last_pt.get("cum_vol") or 0)
                        if done and mdata.get("trade_date") == bj_today() and pos.get('quote_time'):
                            expected, _ = same_time(etf["symbol"],bj_today(),last_pt["time"])
                            pos["volume_basis"] = "同期" if expected else "线性估算"
                            if (expected or avg_vol_5 > 0) and ref_vol > 0:
                                pos["live_vol_ratio"] = round(ref_vol / (expected or avg_vol_5 * elapsed / 240), 2)
                        else:
                            pos.pop('live_vwap_diff_pct',None)
                            pos.pop('live_vwap',None)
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

        # Keep cross-fund ranking out of the single-instrument view.
        ranked = [] if points.enabled(self.watchlist) else sorted(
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
        for o in refs:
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
                        category=category,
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
                    self.run_etf_judgments()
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

    def _inputs(self, code=None):
        etfs, refs = self._symbols(code)
        quotes = self.market.fetch_quotes([e["symbol"] for e in etfs + refs])
        snap = self.snapshot_market(quotes=quotes, code=code)
        if not any(p.get("price") for p in snap["etf_positions"]):
            raise RuntimeError("行情不可用")
        at = datetime.now(BJ_TZ)
        notes, checks = {}, {}
        for cfg, p in zip(etfs, snap["etf_positions"]):
            code = p["code"]
            result = optional(
                check_now,
                self.market,
                cfg,
                quotes.get(cfg["symbol"]),
                p,
                at,
                self.watchlist.get("intraday_thresholds", {}),
            )
            chk, note = result or (None, "有效分时数据不足")
            notes[code] = note
            if chk:
                self.db.save_intraday_check(chk)
                checks[code] = chk
        return snap, at, checks, notes

    def run_intraday_verify(self, checkpoint=None):
        return list(self._inputs(self.focus_code())[2].values())

    def judgments(self):
        now = datetime.now(BJ_TZ)
        rows = self.db.get_etf_judgments()
        if points.enabled(self.watchlist):
            codes = {e["code"] for e in self.watchlist["etfs"]}
            rows = [j for j in rows if j["etf_code"] in codes and (j.get("research") or {}).get("points")]
        return [dict(j, stale=stale_reason(j, now)) for j in rows]

    def run_etf_judgments(self, checkpoint=None, refresh_intraday=True, mode="quick", *, code=None):
        if mode not in ("quick", "deep"):
            raise ValueError("未知研判模式")
        if not self._judging.acquire(blocking=False):
            raise BlockingIOError("研判正在进行")
        try:
            single = points.enabled(self.watchlist)
            if single:
                code = self.focus_code(code)
            elif code is not None:
                raise ValueError("需要单只研判模式")
            snap, at, checks, notes = self._inputs(code) if single else self._inputs()
            contexts = evidence(self, mode, snap, at, checks, notes)
            from . import intent, ladder, paper
            staged = not single and self.watchlist.get("rotation_policy") == ladder.POLICY
            if single:
                if len(contexts) != 1 or contexts[0]["code"] != code:
                    raise ValueError("研判对象不一致")
                if book := getattr(self, "sector_book", None):
                    book.attach(contexts[0], at)
                points.prepare(contexts[0], at)
            if mode == "deep" and (single or staged or self.analyzer.can_call_ai()):
                optional(intent.enrich, at, contexts)
            if staged:
                book = paper.prepare(self, at, contexts, mode)
            res = self.analyzer.synthesize_etf_judgments(at, contexts, mode)
            if staged:
                paper.finalize(contexts, res["judgments"], book)
            day, cp = at.date().isoformat(), at.strftime("%H:%M")
            self.db.save_etf_judgments(
                day,
                cp,
                res["market_tone"],
                res["judgments"],
                res["model"],
                mode=mode,
                snapshots={s["code"]: s for s in contexts},
                as_of=at.isoformat(),
            )
            return dict(
                trade_date=day,
                checkpoint=cp,
                market_tone=res["market_tone"],
                judgments=[j for j in self.judgments() if not single or j["etf_code"] == code],
                checks=list(checks.values()),
            )
        finally:
            self._judging.release()

    def records(self):
        now = datetime.now(BJ_TZ)
        return {e['code']: self.db.memory(e['code'],now,limit=20,include_milestones=True, single=points.enabled(self.watchlist))['recent']
                for e in self.watchlist['etfs']}

    def run_premarket_brief(self) -> dict[str, Any]:
        today = bj_today()
        code = self.focus_code()
        snap = self.snapshot_market(code=code)
        recent = latest_events(self.db, datetime.now(BJ_TZ))
        if code:
            recent = [a for a in recent if code in (a.get("matched_etfs") or [])]
        recent = recent[:8]
        body = self.analyzer.build_premarket_brief(
            trade_date=today,
            etf_positions=snap["etf_positions"],
            overseas_quotes=snap["overseas_quotes"],
            recent_analyses=recent,
        )
        title = f"{today} {code} 盘前观察" if code else f"{today} 盘前剧本与赔率简报"
        self.db.save_brief(today, f"premarket-{code}" if code else "premarket", title, body,
                           meta={"as_of_bj": snap["as_of_bj"]})
        try:
            self.run_etf_judgments(checkpoint="08:45", refresh_intraday=False, code=code)
        except Exception:
            pass
        self.notifier.send(title, body)
        return {"trade_date": today, "title": title, "body_md": body}

    def run_review_backfill(self) -> dict[str, Any]:
        updated = backfill_review_ledger(self.db, self.market, self.watchlist)
        return {"updated": updated}


def _scheduled_rows(engine):
    rows = engine.judgments()
    if points.enabled(engine.watchlist):
        return sorted(rows, key=lambda j: j.get("as_of", ""), reverse=True)[:1]
    return rows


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

                    # Keep the 30-minute active-session expiry aligned with refreshes.
                    for cp, end_cp in (("09:35", "09:42"), ("10:00", "10:07"), ("10:30", "10:37"),
                                       ("11:00","11:07"), ("11:30","11:37"), ("13:01","13:08"),
                                       ("13:30","13:37"), ("14:00","14:07"), ("14:30","14:37"), ("14:40", "14:47")):
                        slot = f"{day}:verify:{cp}"
                        if cp <= hhmm <= end_cp and slot not in done_slots:
                            already_fresh = any(j.get('as_of') and not j['stale'] and
                                     (now_bj - datetime.fromisoformat(j['as_of'])).total_seconds()<300
                                     for j in _scheduled_rows(engine))
                            if not already_fresh:
                                engine.run_etf_judgments(checkpoint=cp, refresh_intraday=True)
                            done_slots.add(slot)
                            log.info("Intraday verify + ETF judgments completed for %s %s", day, cp)

                    if '15:05' <= hhmm <= '15:45' and f"{day}:deep" not in done_slots:
                        if not any(j.get('trade_date')==day and j.get('mode')=='deep' and j['checkpoint']>='15:00'
                                   for j in _scheduled_rows(engine)):
                            engine.run_etf_judgments(mode='deep')
                        done_slots.add(f"{day}:deep")
                    # A second close review can incorporate the evening seat disclosures.
                    if "23:50" <= hhmm <= "23:59" and f"{day}:intent" not in done_slots:
                        if (points.enabled(engine.watchlist) or engine.watchlist.get("rotation_policy") == "staged-v1"
                                or engine.analyzer.can_call_ai()) and not any(
                            j.get("trade_date") == day and j.get("mode") == "deep"
                            and j["checkpoint"] >= "23:50" for j in _scheduled_rows(engine)
                        ):
                            engine.run_etf_judgments(mode="deep")
                        done_slots.add(f"{day}:intent")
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

    if book := getattr(engine, "sector_book", None):
        threading.Thread(target=book.run, args=(stop_event,), name="sector-closes", daemon=True).start()
    t = threading.Thread(target=_loop, name="radar-scheduler", daemon=True)
    t.start()
    return t
