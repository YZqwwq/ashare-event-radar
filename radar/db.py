from __future__ import annotations

import json
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import BJ_TZ


def bj_today() -> str:
    return datetime.now(BJ_TZ).strftime("%Y-%m-%d")


class RadarDB:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA busy_timeout=5000")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS news_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fingerprint TEXT NOT NULL UNIQUE,
                source TEXT NOT NULL,
                source_id TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL,
                summary TEXT NOT NULL DEFAULT '',
                url TEXT NOT NULL DEFAULT '',
                published_at TEXT NOT NULL DEFAULT '',
                fetched_at REAL NOT NULL,
                rule_score INTEGER NOT NULL DEFAULT 0,
                matched_keywords TEXT NOT NULL DEFAULT '[]',
                matched_etfs TEXT NOT NULL DEFAULT '[]',
                session_tag TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'queued'
            );
            CREATE INDEX IF NOT EXISTS idx_news_fetched ON news_events(fetched_at DESC);
            CREATE INDEX IF NOT EXISTS idx_news_status ON news_events(status, fetched_at DESC);

            CREATE TABLE IF NOT EXISTS event_analyses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                news_id INTEGER NOT NULL UNIQUE REFERENCES news_events(id) ON DELETE CASCADE,
                authenticity_level TEXT NOT NULL DEFAULT '',
                event_stage TEXT NOT NULL DEFAULT '',
                severity TEXT NOT NULL DEFAULT '低',
                category TEXT NOT NULL DEFAULT 'general',
                action_bias TEXT NOT NULL DEFAULT '观望',
                headline_verdict TEXT NOT NULL DEFAULT '',
                domino_json TEXT NOT NULL DEFAULT '{}',
                etf_impacts_json TEXT NOT NULL DEFAULT '[]',
                odds_warning TEXT NOT NULL DEFAULT '',
                invalidation_rule TEXT NOT NULL DEFAULT '',
                history_stats_json TEXT NOT NULL DEFAULT '{}',
                summary_md TEXT NOT NULL DEFAULT '',
                model TEXT NOT NULL DEFAULT '',
                notified INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_analyses_created ON event_analyses(created_at DESC);

            CREATE TABLE IF NOT EXISTS intraday_checks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trade_date TEXT NOT NULL,
                checkpoint TEXT NOT NULL,
                etf_code TEXT NOT NULL,
                etf_name TEXT NOT NULL DEFAULT '',
                open_gap_pct REAL,
                cur_chg_pct REAL,
                vwap_diff_pct REAL,
                vol_ratio REAL,
                verdict TEXT NOT NULL,
                reason TEXT NOT NULL DEFAULT '',
                raw_json TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL,
                UNIQUE(trade_date, checkpoint, etf_code)
            );
            CREATE INDEX IF NOT EXISTS idx_intraday_date ON intraday_checks(trade_date DESC, created_at DESC);

            CREATE TABLE IF NOT EXISTS review_ledger (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                analysis_id INTEGER NOT NULL REFERENCES event_analyses(id) ON DELETE CASCADE,
                event_date TEXT NOT NULL,
                etf_code TEXT NOT NULL,
                etf_name TEXT NOT NULL DEFAULT '',
                direction TEXT NOT NULL DEFAULT '观望',
                headline TEXT NOT NULL DEFAULT '',
                entry_ref_price REAL,
                t1_pct REAL,
                t3_pct REAL,
                t5_pct REAL,
                outcome TEXT NOT NULL DEFAULT '待验证',
                updated_at REAL NOT NULL,
                UNIQUE(analysis_id, etf_code)
            );
            CREATE INDEX IF NOT EXISTS idx_review_date ON review_ledger(event_date DESC);

            CREATE TABLE IF NOT EXISTS daily_briefs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trade_date TEXT NOT NULL,
                kind TEXT NOT NULL,
                title TEXT NOT NULL,
                body_md TEXT NOT NULL,
                meta_json TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL,
                UNIQUE(trade_date, kind)
            );

            CREATE TABLE IF NOT EXISTS ai_usage (
                day_key TEXT PRIMARY KEY,
                call_count INTEGER NOT NULL DEFAULT 0,
                prompt_tokens INTEGER NOT NULL DEFAULT 0,
                completion_tokens INTEGER NOT NULL DEFAULT 0,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS etf_judgments (
                etf_code TEXT PRIMARY KEY,
                trade_date TEXT NOT NULL,
                checkpoint TEXT NOT NULL DEFAULT '',
                stance TEXT NOT NULL DEFAULT '观望',
                stance_tone TEXT NOT NULL DEFAULT 'wait',
                one_liner TEXT NOT NULL DEFAULT '',
                reason_news TEXT NOT NULL DEFAULT '',
                reason_odds TEXT NOT NULL DEFAULT '',
                reason_tape TEXT NOT NULL DEFAULT '',
                next_trigger TEXT NOT NULL DEFAULT '',
                market_tone TEXT NOT NULL DEFAULT '',
                model TEXT NOT NULL DEFAULT '',
                updated_at REAL NOT NULL
            );
            """
        )
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def insert_news_if_new(self, item: dict[str, Any]) -> int | None:
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT OR IGNORE INTO news_events (
                    fingerprint, source, source_id, title, summary, url, published_at,
                    fetched_at, rule_score, matched_keywords, matched_etfs, session_tag, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item["fingerprint"],
                    item["source"],
                    item.get("source_id", ""),
                    item["title"],
                    item.get("summary", ""),
                    item.get("url", ""),
                    item.get("published_at", ""),
                    float(item.get("fetched_at", time.time())),
                    int(item.get("rule_score", 0)),
                    json.dumps(item.get("matched_keywords", []), ensure_ascii=False),
                    json.dumps(item.get("matched_etfs", []), ensure_ascii=False),
                    item.get("session_tag", ""),
                    item.get("status", "queued"),
                ),
            )
            self._conn.commit()
            if cur.rowcount == 0:
                return None
            return int(cur.lastrowid)

    def update_news_status(self, news_id: int, status: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE news_events SET status=? WHERE id=?", (status, news_id))
            self._conn.commit()

    def get_queued_news(self, limit: int = 8) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM news_events
                WHERE status='queued'
                ORDER BY rule_score DESC, fetched_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["matched_keywords"] = json.loads(d.get("matched_keywords") or "[]")
            d["matched_etfs"] = json.loads(d.get("matched_etfs") or "[]")
            out.append(d)
        return out

    def save_analysis(self, news_id: int, analysis: dict[str, Any]) -> int:
        now = time.time()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO event_analyses (
                    news_id, authenticity_level, event_stage, severity, category, action_bias,
                    headline_verdict, domino_json, etf_impacts_json, odds_warning,
                    invalidation_rule, history_stats_json, summary_md, model, notified, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(news_id) DO UPDATE SET
                    authenticity_level=excluded.authenticity_level,
                    event_stage=excluded.event_stage,
                    severity=excluded.severity,
                    category=excluded.category,
                    action_bias=excluded.action_bias,
                    headline_verdict=excluded.headline_verdict,
                    domino_json=excluded.domino_json,
                    etf_impacts_json=excluded.etf_impacts_json,
                    odds_warning=excluded.odds_warning,
                    invalidation_rule=excluded.invalidation_rule,
                    history_stats_json=excluded.history_stats_json,
                    summary_md=excluded.summary_md,
                    model=excluded.model,
                    created_at=excluded.created_at
                """,
                (
                    news_id,
                    analysis.get("authenticity_level", ""),
                    analysis.get("event_stage", ""),
                    analysis.get("severity", "中"),
                    analysis.get("category", "general"),
                    analysis.get("action_bias", "观望"),
                    analysis.get("headline_verdict", ""),
                    json.dumps(analysis.get("domino", {}), ensure_ascii=False),
                    json.dumps(analysis.get("etf_impacts", []), ensure_ascii=False),
                    analysis.get("odds_warning", ""),
                    analysis.get("invalidation_rule", ""),
                    json.dumps(analysis.get("history_stats", {}), ensure_ascii=False),
                    analysis.get("summary_md", ""),
                    analysis.get("model", ""),
                    int(analysis.get("notified", 0)),
                    now,
                ),
            )
            self._conn.execute("UPDATE news_events SET status='analyzed' WHERE id=?", (news_id,))
            self._conn.commit()
            row = self._conn.execute("SELECT id FROM event_analyses WHERE news_id=?", (news_id,)).fetchone()
            return int(row["id"]) if row else int(cur.lastrowid)

    def mark_notified(self, analysis_id: int) -> None:
        with self._lock:
            self._conn.execute("UPDATE event_analyses SET notified=1 WHERE id=?", (analysis_id,))
            self._conn.commit()

    def upsert_review_entry(
        self,
        analysis_id: int,
        event_date: str,
        etf_code: str,
        etf_name: str,
        direction: str,
        headline: str,
        entry_ref_price: float | None,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO review_ledger (
                    analysis_id, event_date, etf_code, etf_name, direction, headline, entry_ref_price, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(analysis_id, etf_code) DO NOTHING
                """,
                (analysis_id, event_date, etf_code, etf_name, direction, headline[:120], entry_ref_price, time.time()),
            )
            self._conn.commit()

    def get_open_reviews(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM review_ledger WHERE t5_pct IS NULL ORDER BY event_date DESC LIMIT 100"
            ).fetchall()
        return [dict(r) for r in rows]

    def update_review_metrics(
        self,
        review_id: int,
        t1_pct: float | None,
        t3_pct: float | None,
        t5_pct: float | None,
        outcome: str,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                UPDATE review_ledger
                SET t1_pct=?, t3_pct=?, t5_pct=?, outcome=?, updated_at=?
                WHERE id=?
                """,
                (t1_pct, t3_pct, t5_pct, outcome, time.time(), review_id),
            )
            self._conn.commit()

    def save_intraday_check(self, rec: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO intraday_checks (
                    trade_date, checkpoint, etf_code, etf_name, open_gap_pct, cur_chg_pct,
                    vwap_diff_pct, vol_ratio, verdict, reason, raw_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trade_date, checkpoint, etf_code) DO UPDATE SET
                    open_gap_pct=excluded.open_gap_pct,
                    cur_chg_pct=excluded.cur_chg_pct,
                    vwap_diff_pct=excluded.vwap_diff_pct,
                    vol_ratio=excluded.vol_ratio,
                    verdict=excluded.verdict,
                    reason=excluded.reason,
                    raw_json=excluded.raw_json,
                    created_at=excluded.created_at
                """,
                (
                    rec["trade_date"],
                    rec["checkpoint"],
                    rec["etf_code"],
                    rec.get("etf_name", ""),
                    rec.get("open_gap_pct"),
                    rec.get("cur_chg_pct"),
                    rec.get("vwap_diff_pct"),
                    rec.get("vol_ratio"),
                    rec["verdict"],
                    rec.get("reason", ""),
                    json.dumps(rec.get("raw", {}), ensure_ascii=False),
                    time.time(),
                ),
            )
            self._conn.commit()

    def save_brief(self, trade_date: str, kind: str, title: str, body_md: str, meta: dict[str, Any] | None = None) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO daily_briefs (trade_date, kind, title, body_md, meta_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(trade_date, kind) DO UPDATE SET
                    title=excluded.title,
                    body_md=excluded.body_md,
                    meta_json=excluded.meta_json,
                    created_at=excluded.created_at
                """,
                (trade_date, kind, title, body_md, json.dumps(meta or {}, ensure_ascii=False), time.time()),
            )
            self._conn.commit()

    def get_ai_calls_today(self) -> int:
        day = bj_today()
        with self._lock:
            row = self._conn.execute("SELECT call_count FROM ai_usage WHERE day_key=?", (day,)).fetchone()
        return int(row["call_count"]) if row else 0

    def record_ai_usage(self, prompt_tokens: int = 0, completion_tokens: int = 0) -> None:
        day = bj_today()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO ai_usage (day_key, call_count, prompt_tokens, completion_tokens, updated_at)
                VALUES (?, 1, ?, ?, ?)
                ON CONFLICT(day_key) DO UPDATE SET
                    call_count=call_count+1,
                    prompt_tokens=prompt_tokens+excluded.prompt_tokens,
                    completion_tokens=completion_tokens+excluded.completion_tokens,
                    updated_at=excluded.updated_at
                """,
                (day, int(prompt_tokens), int(completion_tokens), time.time()),
            )
            self._conn.commit()

    def recent_analyses(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT a.*, n.source, n.title AS news_title, n.summary AS news_summary,
                       n.url AS news_url, n.published_at, n.session_tag, n.matched_etfs, n.rule_score
                FROM event_analyses a
                JOIN news_events n ON n.id = a.news_id
                ORDER BY a.created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            for k in ("domino_json", "etf_impacts_json", "history_stats_json", "matched_etfs"):
                try:
                    d[k] = json.loads(d[k] or "{}")
                except Exception:
                    pass
            out.append(d)
        return out

    def recent_intraday_checks(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM intraday_checks ORDER BY trade_date DESC, created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def recent_reviews(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM review_ledger ORDER BY event_date DESC, id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def recent_briefs(self, limit: int = 10) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM daily_briefs ORDER BY trade_date DESC, created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def save_etf_judgments(
        self,
        trade_date: str,
        checkpoint: str,
        market_tone: str,
        judgments: list[dict[str, Any]],
        model: str = "",
    ) -> None:
        now = time.time()
        with self._lock:
            for j in judgments:
                code = str(j.get("code") or "").strip()
                if not code:
                    continue
                self._conn.execute(
                    """
                    INSERT INTO etf_judgments (
                        etf_code, trade_date, checkpoint, stance, stance_tone, one_liner,
                        reason_news, reason_odds, reason_tape, next_trigger, market_tone, model, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(etf_code) DO UPDATE SET
                        trade_date=excluded.trade_date,
                        checkpoint=excluded.checkpoint,
                        stance=excluded.stance,
                        stance_tone=excluded.stance_tone,
                        one_liner=excluded.one_liner,
                        reason_news=excluded.reason_news,
                        reason_odds=excluded.reason_odds,
                        reason_tape=excluded.reason_tape,
                        next_trigger=excluded.next_trigger,
                        market_tone=excluded.market_tone,
                        model=excluded.model,
                        updated_at=excluded.updated_at
                    """,
                    (
                        code,
                        trade_date,
                        checkpoint,
                        str(j.get("stance") or "观望")[:16],
                        str(j.get("stance_tone") or "wait")[:12],
                        str(j.get("one_liner") or "")[:120],
                        str(j.get("reason_news") or "")[:120],
                        str(j.get("reason_odds") or "")[:120],
                        str(j.get("reason_tape") or "")[:120],
                        str(j.get("next_trigger") or "")[:140],
                        str(market_tone or "")[:140],
                        model,
                        now,
                    ),
                )
            self._conn.commit()

    def get_etf_judgments(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM etf_judgments ORDER BY etf_code ASC").fetchall()
        return [dict(r) for r in rows]

    def stats_summary(self) -> dict[str, Any]:
        with self._lock:
            total_news = self._conn.execute("SELECT COUNT(*) FROM news_events").fetchone()[0]
            total_analyses = self._conn.execute("SELECT COUNT(*) FROM event_analyses").fetchone()[0]
            total_checks = self._conn.execute("SELECT COUNT(*) FROM intraday_checks").fetchone()[0]
            total_reviews = self._conn.execute("SELECT COUNT(*) FROM review_ledger").fetchone()[0]
            ai_today = self.get_ai_calls_today()
        return {
            "total_news": int(total_news),
            "total_analyses": int(total_analyses),
            "total_intraday_checks": int(total_checks),
            "total_reviews": int(total_reviews),
            "ai_calls_today": ai_today,
        }
