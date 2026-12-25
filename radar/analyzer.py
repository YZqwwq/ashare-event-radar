from __future__ import annotations

import json
import urllib.request
from typing import Any

from .config import Settings
from .db import RadarDB


SYSTEM_PROMPT = """你是一名专注 A 股科技 ETF（588170 科创半导体材料设备、159507 通信ETF/光模块算力、159050 机器人ETF）事件驱动投研的系统分析员。
用户是理性散户，只做隔夜/周末突发催化后的 3~5 天波段轮动，绝不参与盘中追高秒抢。

你必须严格基于输入的【原始快讯】【海外实时映射】【3只ETF当前真实位置与10日涨幅】【历史同类事件真实统计】做冷静、克制、结构化推演，禁止编造任何未提供的涨跌幅数字。

输出必须是合法 JSON 对象，字段如下：
{
  "authenticity_level": "正式落地公告 | 官方明确表态 | 主流媒体放风/传闻 | 市场小作文/噪音",
  "event_stage": "首次预期发酵 | 持续发酵升级 | 正式落地兑现 | 无关噪音",
  "severity": "高 | 中 | 低",
  "category": "us_chip_control | countermeasure_metal | tariff_shock | tariff_relief | ai_capex_beat | domestic_semicon_support | robotics_catalyst | general",
  "action_bias": "关注低吸/承接 | 轻仓观察等盘中验证 | 警惕高开兑现/放弃追高 | 观望/忽略",
  "headline_verdict": "一句话核心定性（不超过40字，直接点明预期差和是否值得看）",
  "domino": {
    "layer1_direct": "第一层直接冲击与内部结构分化（比如海外依赖承压 vs 国产设备替代）",
    "layer2_chain": "第二层连锁反应/反制/上下游传导",
    "layer3_overseas": "第三层结合当下海外标的表现，预判A股次日开盘情绪冲击"
  },
  "etf_impacts": [
    {
      "code": "588170 | 159507 | 159050",
      "direction": "偏多 | 偏空 | 分化/中性",
      "logic": "一句话说明直接逻辑",
      "odds_note": "结合该ETF当前近10日涨幅与120日分位，判断当下赔率划不划算"
    }
  ],
  "odds_warning": "结合历史同类事件 T+1/T+3/T+5 统计和当下涨幅，明确提示高开接盘或买预期卖事实风险",
  "invalidation_rule": "明确的盘中证伪条件（例如：次日高开超3%且15分钟跌破开盘价则直接放弃）",
  "summary_md": "面向手机阅读的精炼中文简报（200-350字，分条写清：级别与阶段、多米诺推演、历史赔率提醒、盘中验证标准）"
}
只返回 JSON，不要输出任何 markdown 代码块或额外解释。"""


def extract_json_object(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[-1]
        if raw.endswith("```"):
            raw = raw[:-3]
        raw = raw.strip()
    start = raw.find("{")
    end = raw.rfind("}")
    if start >= 0 and end > start:
        return json.loads(raw[start : end + 1])
    return json.loads(raw)


class EventAnalyzer:
    def __init__(self, settings: Settings, db: RadarDB) -> None:
        self.settings = settings
        self.db = db

    def can_call_ai(self) -> bool:
        return bool(self.settings.openai_api_key) and self.db.get_ai_calls_today() < self.settings.daily_ai_limit

    def _call_openai(self, system_prompt: str, user_payload: str) -> tuple[str, dict[str, int]]:
        url = f"{self.settings.openai_base_url}/chat/completions"
        body = {
            "model": self.settings.openai_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_payload},
            ],
            "response_format": {"type": "json_object"},
        }
        # Newer gpt-5.x models prefer max_completion_tokens
        if self.settings.openai_model.startswith("gpt-5"):
            body["max_completion_tokens"] = 1400
        else:
            body["max_tokens"] = 1400
            body["temperature"] = 0.2

        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.settings.openai_api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=45) as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace"))
        content = payload["choices"][0]["message"]["content"]
        usage = payload.get("usage") or {}
        return content, {
            "prompt_tokens": int(usage.get("prompt_tokens") or 0),
            "completion_tokens": int(usage.get("completion_tokens") or 0),
        }

    def analyze_event(
        self,
        news_item: dict[str, Any],
        etf_positions: list[dict[str, Any]],
        overseas_quotes: list[dict[str, Any]],
        history_stats: dict[str, Any],
    ) -> dict[str, Any]:
        if not self.can_call_ai():
            raise RuntimeError("OpenAI API key 未配置或今日 AI 调用次数已达预算上限")

        context = {
            "news": {
                "source": news_item.get("source"),
                "published_at": news_item.get("published_at"),
                "session_tag": news_item.get("session_tag"),
                "title": news_item.get("title"),
                "summary": news_item.get("summary"),
                "matched_keywords": news_item.get("matched_keywords", []),
                "matched_etfs": news_item.get("matched_etfs", []),
            },
            "etf_positions_now": etf_positions,
            "overseas_quotes_now": overseas_quotes,
            "empirical_history_playbook": {
                "category": history_stats.get("category"),
                "matched_events": history_stats.get("matched_events"),
                "summary_by_etf": history_stats.get("summary_by_etf"),
                "recent_cases": history_stats.get("cases", [])[-4:],
            },
        }
        raw_text, usage = self._call_openai(SYSTEM_PROMPT, json.dumps(context, ensure_ascii=False))
        self.db.record_ai_usage(usage["prompt_tokens"], usage["completion_tokens"])
        parsed = extract_json_object(raw_text)
        parsed["history_stats"] = history_stats.get("summary_by_etf", {})
        parsed["model"] = self.settings.openai_model
        return parsed

    def build_premarket_brief(
        self,
        trade_date: str,
        etf_positions: list[dict[str, Any]],
        overseas_quotes: list[dict[str, Any]],
        recent_analyses: list[dict[str, Any]],
    ) -> str:
        """Build a concise 08:45 pre-market briefing (uses AI if available, clean deterministic fallback otherwise)."""
        if self.can_call_ai():
            prompt = (
                "请基于以下【隔夜海外映射】【3只目标ETF当下位置与近10日涨幅】【过去24小时已研判事件】，"
                "输出一份不超过 350 字的《A股开盘前剧本简报》JSON：{\"title\":\"...\",\"body_md\":\"...\"}。"
                "要求：1) 点出隔夜海外情绪对 588170/159507/159050 的开盘映射；2) 明确哪只ETF当前位置拥挤不宜追高；"
                "3) 给出今日开盘 09:35 / 10:00 重点盯的验证信号；没有大消息就明确写“今日无重磅事件驱动，按常规震荡处理”。"
            )
            payload = {
                "trade_date": trade_date,
                "etf_positions": etf_positions,
                "overseas_quotes": overseas_quotes,
                "recent_events": [
                    {
                        "title": a.get("news_title"),
                        "severity": a.get("severity"),
                        "stage": a.get("event_stage"),
                        "verdict": a.get("headline_verdict"),
                        "action_bias": a.get("action_bias"),
                    }
                    for a in recent_analyses[:6]
                ],
            }
            try:
                raw_text, usage = self._call_openai(prompt, json.dumps(payload, ensure_ascii=False))
                self.db.record_ai_usage(usage["prompt_tokens"], usage["completion_tokens"])
                parsed = extract_json_object(raw_text)
                if isinstance(parsed.get("body_md"), str) and parsed["body_md"].strip():
                    return parsed["body_md"].strip()
            except Exception:
                pass

        # Deterministic fallback
        lines = [f"### {trade_date} 盘前观察总览", "", "**一、隔夜海外映射**"]
        for q in overseas_quotes:
            lines.append(f"- {q['name']}（{q['symbol']}）：{q['chg_pct']:+.2f}%")
        lines.append("")
        lines.append("**二、3只核心 ETF 当下位置与赔率**")
        for p in etf_positions:
            r10 = f"{p['ret_10d_pct']:+.2f}%" if p["ret_10d_pct"] is not None else "—"
            lines.append(f"- {p['code']} {p['name']}：现价 {p['price']}，近10日 {r10}，120日分位 {p['percentile_120d']}%（{p['position_label']}）")
        lines.append("")
        lines.append("**三、近24小时重点事件**")
        if not recent_analyses:
            lines.append("- 暂无触发高级别预警的突发事件，今日按常规节奏观察。")
        else:
            for a in recent_analyses[:5]:
                lines.append(f"- [{a.get('severity')}] {a.get('headline_verdict') or a.get('news_title')} → {a.get('action_bias')}")
        return "\n".join(lines)

    def synthesize_etf_judgments(
        self,
        trade_date: str,
        checkpoint: str,
        session_tag: str,
        etf_positions: list[dict[str, Any]],
        intraday_checks: list[dict[str, Any]],
        overseas_quotes: list[dict[str, Any]],
        recent_analyses: list[dict[str, Any]],
        history_summary: dict[str, Any],
    ) -> dict[str, Any]:
        """Synthesize ONE unified decision + 3 plain-language reasons + next trigger per ETF."""
        chk_by_code = {c["etf_code"]: c for c in intraday_checks}
        imp_events = [a for a in recent_analyses if a.get("severity") in ("高", "中")][:6]

        if self.can_call_ai():
            sys_prompt = (
                "你是理性、克制的买方 ETF 投研助理。请把【近期事件】【当下位置与10日赔率】【今日实时盘面均价/量比】【隔夜海外映射】"
                "综合融合成对 588170、159507、159050 三只基金各自唯一且自洽的决策判断。\n"
                "核心要求：\n"
                "1. 禁止复读行情数字（不要写‘开盘-0.70%、现价-1.93%、量比0.97’），直接用通俗克制的中文讲清【为什么】和【怎么办】。\n"
                "2. 消息面、赔率面、盘面三者如果冲突，必须给出统一的最终态度，不能自相矛盾。\n"
                "3. 严格控制字数以便单行整齐排版，杜绝孤字换行：\n"
                "   - market_tone：不超过 30 字；\n"
                "   - stance：严格 4 字（如：等待企稳 / 观望等待 / 暂不接刀 / 警惕追高 / 剧本走通）；\n"
                "   - one_liner：严格 12~16 字（如：国产替代逻辑仍在，等待资金回流）；\n"
                "   - reason_news / reason_odds / reason_tape：各 10~16 字；\n"
                "   - next_trigger：严格 14~22 字（如：站回均价并缩量止跌，失守前低则放弃）。\n"
                "只返回合法 JSON：\n"
                "{\n"
                '  "market_tone": "一句30字以内的今日整体定调",\n'
                '  "judgments": [\n'
                "    {\n"
                '      "code": "588170",\n'
                '      "stance": "等待企稳",\n'
                '      "stance_tone": "go | wait | stop",\n'
                '      "one_liner": "12-16字单行核心判断",\n'
                '      "reason_news": "10-16字消息面依据",\n'
                '      "reason_odds": "10-16字赔率面依据",\n'
                '      "reason_tape": "10-16字盘面承接依据",\n'
                '      "next_trigger": "14-22字明确关注/放弃条件"\n'
                "    }\n"
                "  ]\n"
                "}"
            )
            payload = {
                "trade_date": trade_date,
                "checkpoint": checkpoint,
                "session": session_tag,
                "etfs": [
                    {
                        **p,
                        "intraday": chk_by_code.get(p["code"]),
                        "history_3y": history_summary.get(p["code"]),
                    }
                    for p in etf_positions
                ],
                "overseas": overseas_quotes,
                "important_events": [
                    {
                        "title": a.get("news_title"),
                        "severity": a.get("severity"),
                        "authenticity": a.get("authenticity_level"),
                        "stage": a.get("event_stage"),
                        "verdict": a.get("headline_verdict"),
                        "action_bias": a.get("action_bias"),
                        "etf_impacts": a.get("etf_impacts_json"),
                        "invalidation_rule": a.get("invalidation_rule"),
                    }
                    for a in imp_events
                ],
            }
            try:
                raw_text, usage = self._call_openai(sys_prompt, json.dumps(payload, ensure_ascii=False))
                self.db.record_ai_usage(usage["prompt_tokens"], usage["completion_tokens"])
                parsed = extract_json_object(raw_text)
                if isinstance(parsed.get("judgments"), list) and len(parsed["judgments"]) >= 1:
                    return {
                        "market_tone": str(parsed.get("market_tone") or "").strip(),
                        "judgments": parsed["judgments"],
                        "model": self.settings.openai_model,
                    }
            except Exception:
                pass

        # Clean plain-language deterministic fallback (never echoes robotic raw numbers)
        judgments: list[dict[str, Any]] = []
        for p in etf_positions:
            code = p["code"]
            chk = chk_by_code.get(code)
            verdict = chk.get("verdict") if chk else "观察"
            crowded = bool(p.get("crowded"))
            low_zone = (p.get("percentile_120d") or 50) <= 30
            related = [a for a in imp_events if code in (a.get("matched_etfs") or [])]

            if crowded and verdict == "放弃":
                stance, tone = "高位回避", "stop"
                one_liner = "短期涨幅偏大且盘面转弱，容易出现获利回吐，暂不接盘。"
                next_trigger = "等充分回踩消化浮筹并重新放量企稳后再考虑。"
            elif crowded:
                stance, tone = "警惕追高", "wait"
                one_liner = "近两周积累涨幅较多，赔率偏低，只观察不追高。"
                next_trigger = "回踩不破均线且出现新催化再看，冲高回落直接放弃。"
            elif verdict == "走通":
                stance, tone = "剧本走通", "go"
                one_liner = "盘面放量站稳均价线上方，资金承接明确，可顺势跟踪。"
                next_trigger = "守住分时均价与开盘价则持有观察，放量跌破即撤退。"
            elif low_zone and verdict == "放弃":
                stance, tone = "暂不接飞刀", "stop"
                one_liner = "虽然已回落至低位区间，但今日资金尚未进场承接，先等止跌。"
                next_trigger = "等放量重新站回分时均价上方或次日缩量企稳再看低吸。"
            elif low_zone:
                stance, tone = "低位等承接", "wait"
                one_liner = "位置已进入低位性价比区间，但盘面仍在震荡拉锯，耐心等右侧信号。"
                next_trigger = "观察放量翻红站稳均价线，无量阴跌则继续空仓等。"
            else:
                stance, tone = "观望等待", "wait"
                one_liner = "当前处于中位震荡，缺乏明确方向与增量资金，暂不动手。"
                next_trigger = "等待重磅催化落地或放量突破均价线后再评估。"

            reason_news = (
                f"{related[0].get('headline_verdict') or related[0].get('news_title')}"[:36]
                if related
                else "近期无直接重磅事件催化，跟随板块情绪波动。"
            )
            reason_odds = (
                "短期涨幅较大已偏拥挤，追高盈亏比不划算。"
                if crowded
                else "经历连续回调已处近半年低位，向下赔率相对友好。"
                if low_zone
                else "处于近半年中位区间，位置优势一般。"
            )
            reason_tape = (
                "盘中放量站稳分时均价上方，买盘承接积极。"
                if verdict == "走通"
                else "持续压在分时均价下方且承接乏力，卖压仍占上风。"
                if verdict == "放弃"
                else "围绕分时均价拉锯，量能一般，大资金仍在观望。"
            )
            judgments.append(
                {
                    "code": code,
                    "stance": stance,
                    "stance_tone": tone,
                    "one_liner": one_liner,
                    "reason_news": reason_news,
                    "reason_odds": reason_odds,
                    "reason_tape": reason_tape,
                    "next_trigger": next_trigger,
                }
            )
        return {
            "market_tone": f"{session_tag}：以位置赔率与资金承接为准，不追高位拥挤标的，低位标的等放量企稳。",
            "judgments": judgments,
            "model": "rule-fallback",
        }
