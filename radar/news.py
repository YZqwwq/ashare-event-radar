from __future__ import annotations

import hashlib
import html
import json
import re
import time
import urllib.request
from datetime import datetime
from typing import Any

from .config import BJ_TZ
from .market import USER_AGENT


def current_session_tag(now: datetime | None = None) -> str:
    dt = now or datetime.now(BJ_TZ)
    if dt.weekday() >= 5:
        return "周末发酵"
    hhmm = dt.hour * 100 + dt.minute
    if 930 <= hhmm <= 1130 or 1300 <= hhmm <= 1500:
        return "盘中突发(禁追高)"
    if 600 <= hhmm < 930:
        return "早盘盘前"
    return "隔夜/盘后"


def normalize_fingerprint(title: str, source_group: str = "") -> str:
    cleaned = re.sub(r"[\s【】\[\]（）()《》“”\"'：:,，。！？!?.、·\-—]+", "", title or "").lower()
    # Cross-source dedup on normalized title core so Eastmoney & Sina duplicates collapse cleanly
    core = cleaned[:36] if cleaned else title.lower()
    return hashlib.sha256(core.encode("utf-8")).hexdigest()[:24]


def score_news_item(
    title: str,
    summary: str,
    source: str,
    watchlist: dict[str, Any],
) -> tuple[int, list[str], list[str], str]:
    """Rule-based pre-filter: drops ~95% irrelevant noise before calling OpenAI."""
    text = f"{title}\n{summary}"
    rules = watchlist.get("trigger_rules", {})
    for pat in rules.get("noise_exclude_patterns", []):
        if pat and pat in text:
            return 0, [], [], "general"

    high_hits = [kw for kw in rules.get("high_priority_keywords", []) if kw.lower() in text.lower()]
    sec_hits = [kw for kw in rules.get("secondary_keywords", []) if kw.lower() in text.lower()]

    matched_etfs: list[str] = []
    for etf in watchlist.get("etfs", []):
        if any(kw.lower() in text.lower() for kw in etf.get("keywords", [])):
            matched_etfs.append(etf["code"])

    score = 0
    if source in ("us_bis_official", "mofcom_official"):
        score += 4
    score += min(6, len(high_hits) * 3)
    score += min(4, len(sec_hits))
    if matched_etfs:
        score += 2

    # Determine coarse playbook category for history lookup
    lower = text.lower()
    if any(k in lower for k in ("稀土", "镓", "锗", "锑", "反制", "两用物项")):
        category = "countermeasure_metal"
    elif any(k in lower for k in ("bis", "实体清单", "出口管制", "光刻机", "阿斯麦", "asml")):
        category = "us_chip_control"
    elif any(k in lower for k in ("对等关税", "加征关税", "关税")):
        category = "tariff_shock"
    elif any(k in lower for k in ("机器人", "optimus", "具身智能", "宇树", "擎天柱")):
        category = "robotics_catalyst"
    elif any(k in lower for k in ("英伟达", "nvda", "光模块", "cpo", "资本开支", "capex", "博通")):
        category = "ai_capex_beat"
    elif any(k in lower for k in ("大基金", "国产替代")):
        category = "domestic_semicon_support"
    else:
        category = "general"

    all_hits = list(dict.fromkeys(high_hits + sec_hits))[:10]
    return score, all_hits, matched_etfs, category


class NewsCollector:
    """Multi-source 7x24 collector: Eastmoney 7x24, Sina 7x24, US BIS Federal Register, MOFCOM."""

    def __init__(self, timeout: float = 8.0) -> None:
        self.timeout = timeout

    def _get(self, url: str) -> bytes:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return resp.read()

    def fetch_eastmoney_724(self, size: int = 30) -> list[dict[str, Any]]:
        url = (
            "https://np-listapi.eastmoney.com/comm/web/getFastNewsList"
            f"?client=web&biz=web_724&fastColumn=102&sortEnd=&pageSize={size}&req_trace={int(time.time())}"
        )
        data = json.loads(self._get(url).decode("utf-8", "replace"))
        items = (data.get("data") or {}).get("fastNewsList") or []
        out: list[dict[str, Any]] = []
        for it in items:
            raw_sum = str(it.get("summary") or "").strip()
            raw_title = str(it.get("title") or "").strip()
            if not raw_title and raw_sum.startswith("【") and "】" in raw_sum:
                raw_title = raw_sum[1 : raw_sum.index("】")].strip()
            title = raw_title or raw_sum[:60]
            if not title:
                continue
            code = str(it.get("code") or "")
            out.append(
                {
                    "source": "eastmoney_724",
                    "source_id": code,
                    "title": title[:160],
                    "summary": raw_sum[:800],
                    "url": f"https://finance.eastmoney.com/a/{code}.html" if code else "",
                    "published_at": str(it.get("showTime") or ""),
                }
            )
        return out

    def fetch_sina_724(self, size: int = 30) -> list[dict[str, Any]]:
        url = (
            "https://zhibo.sina.com.cn/api/zhibo/feed"
            f"?page=1&page_size={size}&zhibo_id=152&tag_id=0&dire=f&dpc=1&pagesize={size}"
        )
        data = json.loads(self._get(url).decode("utf-8", "replace"))
        feed = (((data.get("result") or {}).get("data") or {}).get("feed") or {}).get("list") or []
        out: list[dict[str, Any]] = []
        for it in feed:
            text = re.sub(r"<[^>]+>", "", str(it.get("rich_text") or "")).strip()
            if not text:
                continue
            title = text[1 : text.index("】")].strip() if text.startswith("【") and "】" in text else text[:60]
            out.append(
                {
                    "source": "sina_724",
                    "source_id": str(it.get("id") or ""),
                    "title": title[:160],
                    "summary": text[:800],
                    "url": str(it.get("docurl") or ""),
                    "published_at": str(it.get("create_time") or ""),
                }
            )
        return out

    def fetch_us_bis_official(self, limit: int = 8) -> list[dict[str, Any]]:
        url = (
            "https://www.federalregister.gov/api/v1/documents.json"
            f"?conditions%5Bagencies%5D%5B%5D=industry-and-security-bureau&per_page={limit}"
        )
        data = json.loads(self._get(url).decode("utf-8", "replace"))
        out: list[dict[str, Any]] = []
        for doc in data.get("results") or []:
            title = str(doc.get("title") or "").strip()
            abstract = str(doc.get("abstract") or "").strip()
            if not title:
                continue
            out.append(
                {
                    "source": "us_bis_official",
                    "source_id": str(doc.get("document_number") or ""),
                    "title": f"[美国BIS官方] {title}"[:160],
                    "summary": abstract[:800],
                    "url": str(doc.get("html_url") or ""),
                    "published_at": str(doc.get("publication_date") or ""),
                }
            )
        return out

    def fetch_mofcom_official(self, limit: int = 12) -> list[dict[str, Any]]:
        url = "https://www.mofcom.gov.cn/zwgk/zcfb/index.html"
        text = self._get(url).decode("utf-8", "replace")
        # Extract policy links with titles
        matches = re.findall(r'<a[^>]+href="([^"]+)"[^>]*title="([^"]{6,120})"', text)
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for href, raw_title in matches:
            title = html.unescape(raw_title).strip()
            if not title or title in seen:
                continue
            seen.add(title)
            full_url = href if href.startswith("http") else f"https://www.mofcom.gov.cn{href}"
            out.append(
                {
                    "source": "mofcom_official",
                    "source_id": hashlib.md5(full_url.encode()).hexdigest()[:12],
                    "title": f"[商务部政策] {title}"[:160],
                    "summary": title,
                    "url": full_url,
                    "published_at": datetime.now(BJ_TZ).strftime("%Y-%m-%d"),
                }
            )
            if len(out) >= limit:
                break
        return out

    def collect_all(self, include_official: bool = True) -> tuple[list[dict[str, Any]], dict[str, str]]:
        collected: list[dict[str, Any]] = []
        errors: dict[str, str] = {}
        tasks = [
            ("eastmoney_724", lambda: self.fetch_eastmoney_724(30)),
            ("sina_724", lambda: self.fetch_sina_724(30)),
        ]
        if include_official:
            tasks.extend(
                [
                    ("us_bis_official", lambda: self.fetch_us_bis_official(8)),
                    ("mofcom_official", lambda: self.fetch_mofcom_official(12)),
                ]
            )
        for name, fn in tasks:
            try:
                collected.extend(fn())
            except Exception as exc:
                errors[name] = str(exc)[:180]
        return collected, errors
