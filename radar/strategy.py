"""Evidence boundaries and constrained, independently evaluated horizons."""

from __future__ import annotations

from .ladder import BUY
from .research import HORIZONS

RANGES = {"short": "5–10 个交易日", "medium": "2–8 周", "long": "3–12 个月"}
UP = {*BUY, "考虑买入", "考虑分批买入", "考虑配置"}
STOP = {"考虑卖出", "警惕破位", "留意卖点", "卖出等回踩", "风险退出", "暂不参与", "回避追高", "暂缓配置"}


def tone(label):
    return "go" if label in UP else "stop" if label in STOP else "wait"


def signed(v):
    return f"{v:+.2f}%" if v is not None else "暂无"


def candidates(ctx, allocation=None):
    t, chk = ctx["trend"], ctx["intraday"]
    ret = t.get("returns", {})
    ma = t.get("ma", {})
    b = ctx.get("basket") or {}
    fund = b.get("earnings")
    events = ctx["events"]
    market = ctx["benchmark"].get("phase")
    thesis = (events[0].get("logic") or events[0]["title"]) if events else "近期暂无直接重要消息"
    down = t.get("phase") == "持续下行"
    broad = b.get("up") is not None
    weak = broad and b["down"] / b["covered"] >= 0.7
    result = {}

    def row(key, options, why, change):
        result[key] = dict(action=options[0], allowed=options, reason=why, trigger=change)

    if points := ctx.get("points"):
        row("short", points["allowed"], points["reason"], points["trigger"])
    elif staged := ctx.get("ladder_view"):
        action = staged["action"]
        if action in BUY:
            row("short", ["继续观察", action], "待详细分析确认，暂不增加仓位。", "下一个收盘重新检查买盘和价格")
        else:
            row("short", [action], staged["reason"], "按下一次完整收盘的价格、换手和席位复核")
    elif not ctx["current"] or not chk or len(ma) < 2:
        row("short", ["等待确认"], ctx["data_note"] or "行情或样本不足", "等待有效的收盘数据")
    elif allocation:
        code = ctx["code"]
        idea = allocation["ideas"][code]
        if code in allocation["discipline"]["exits"]:
            row("short", ["暂不参与"], "连续收盘证据已推翻持有依据", "等待多日承接重新形成")
        elif allocation["target"] == code:
            row("short", ["考虑买入"], idea["thesis"][:75], idea["test"][:55])
        else:
            row("short", ["继续观察"], (ctx.get("entry_note") or idea["thesis"])[:75], idea["test"][:55])
    elif ctx["crowded"]:
        row("short", ["回避追高", "继续观察"], "近十日涨幅较大，等待多日确认", "观察后续收盘能否守住五日线")
    elif down:
        row("short", ["暂不参与", "等待企稳"], "近期趋势偏弱", "等待五日线企稳和板块修复")
    else:
        row("short", ["继续观察", "等待企稳"], "等待收盘后核对多日承接", "收盘后复核五日线、十日线和成分股表现")

    if "60" not in ma or not ctx["usable"] or not market:
        row("medium", ["等待确认"], "中期数据不足或行情陈旧", "等待趋势数据更新")
    elif down or ma["60"]["slope_5d"] < 0 and ma["20"]["gap"] < 0:
        row("medium", ["暂不参与", "等待企稳"], "价格和趋势仍偏弱", "收复20日均价并连续走强再看")
    elif (
        t["phase"] == "持续上行"
        and ma["60"]["slope_5d"] > 0
        and broad
        and not weak
        and market not in ("持续下行", "历史不足")
    ):
        row("medium", ["考虑分批买入", "继续观察"], "中期趋势向上，行业表现同步改善", "跌破20日均价且行业走弱则失效")
    else:
        row("medium", ["继续观察", "等待企稳"], "中期方向仍有分歧", "等待20日和60日趋势同向")

    if not ctx["usable"] or not fund or "120" not in ma or not b.get("median_positive_pe"):
        row("long", ["证据不足"], "长期走势、盈利或估值数据不完整", "等待季报和长期价格样本齐全")
    elif fund["profit_yoy"] <= 0 or fund["revenue_yoy"] <= 0 or ma["120"]["slope_5d"] < 0:
        row("long", ["暂缓配置", "持续跟踪"], "盈利增长与长期趋势未同步改善", "下一期财报和长期趋势改善再评估")
    else:
        row(
            "long",
            ["持续跟踪", "考虑配置"],
            "营收与盈利中位数增长，长期均线向上",
            "盈利转弱或长期趋势下行则重评",
        )

    if points:
        # Keep the longer horizons descriptive. The short view owns the current signal.
        labels = {"考虑分批买入": "趋势向好", "暂不参与": "走势偏弱",
                  "考虑配置": "长期向好", "暂缓配置": "长期承压"}
        for key in ("medium", "long"):
            v = result[key]
            row(key, [labels.get(x, x) for x in v["allowed"]], v["reason"], v["trigger"])

    # An intraday refresh should not re-roll unchanged, slower moving evidence.
    previous = ctx.get("last_research")
    if previous and ctx.get("mode") == "quick":
        for key in ("medium", "long"):
            old = previous["horizons"][key]
            if key in previous.get("unchanged", []) and old["action"] in result[key]["allowed"]:
                row(key, [old["action"]], old["reason"], old["trigger"])
                result[key]["carried_from"] = previous["as_of"]

    return dict(
        horizons=result,
        reason_news=thesis[:72],
        reason_odds=t.get("phase", "历史不足") + "，近20日 " + signed(ret.get("20")),
        reason_tape=chk["reason"] if chk else ctx["data_note"] or "无有效盘面",
    )


def signature(t, chk):
    ret = t.get("returns", {})
    if "20" not in ret:
        return None
    return [
        ret["5"] / 4,
        ret["20"] / 8,
        t["drawdown"] / 6,
        (t["up_down_vol"] or 1) - 1,
        (chk or {}).get("vwap_diff_pct", 0) / 2,
    ]


def brief_context(s, deep):
    keep = (
        "code",
        "name",
        "theme",
        "price",
        "price_day",
        "chg_pct",
        "quote_time",
        "turnover_pct",
        "regime",
        "crowded",
        "position_label",
        "units_change",
        "percentile_120d",
        "day_rank",
        "premium_pct",
        "intraday",
        "data_note",
        "trend",
        "benchmark",
        "basket",
        "flows",
        "overseas",
        "events",
        "analogs",
        "reaction",
        "recent",
        "changes",
        "similar",
        "last_research",
    )
    data = {k: s[k] for k in keep if k in s}
    if deep:
        data["history"] = s["history"]
        data["daily_columns"] = [
            "日期",
            "涨跌%",
            "开盘至收盘%",
            "较前一日量倍数",
            "沪深300涨跌%",
            "收盘",
            "日内最高相对昨收%",
            "日内最低相对昨收%",
        ]
        data["daily"] = s["daily"]
        data["event_history"] = s["event_history"]
    if "points" in s:
        data.pop("day_rank", None)
        data["points"] = s["points"]
        if deep:
            data.update(notices=s.get("notices") or [], board=s.get("board"),
                        observations=sorted(s.get("observations", []), key=lambda o: o["day"])[-10:])
    if "ladder_view" in s:
        for k in ("regime", "crowded", "similar", "recent", "last_research"):
            data.pop(k, None)
        data["ladder_view"] = s["ladder_view"]
        if deep:
            data["notices"] = s.get("notices") or []
    return data


def decide(ctx, choices, ai):
    def clean(value, limit):
        if "points" in ctx and isinstance(value, str) and any(w in value for w in (
                "轮动", "账户", "持仓", "仓位", "换仓", "换股", "分批", "加仓", "减仓", "清仓", "本金",
                "主力出清完毕", "主力已出清", "主力已经出清", "出清完成", "主力全部撤离",
                "满仓", "做T", "下单", "第一笔", "第二笔", "五日线", "十日线", "MA5", "MA10")):
            return ""
        if not isinstance(value, str) or any(
            word in value
            for word in (
                "国家队",
                "游资",
                "量化控盘",
                "机构进场",
                "保证收益",
                "必涨",
                "稳赚",
                "满仓",
                "梭哈",
                "胜率",
            )
        ):
            return ""
        return value.strip()[:limit]

    hs = {}
    for key, rule in choices["horizons"].items():
        proposal = ai.get(key)
        valid = isinstance(proposal, dict) and proposal.get("action") in rule["allowed"]
        if valid and ctx.get("points") and not (clean(proposal.get("reason"), 75)
                                                 and clean(proposal.get("trigger"), 55)):
            valid = False
        # Hard data gates cannot be overridden by narrative.
        if len(rule["allowed"]) == 1:
            valid = False
        hs[key] = dict(
            period=RANGES[key],
            action=proposal["action"] if valid else rule["action"],
            reason=(clean(proposal.get("reason"), 75) if valid else "") or rule["reason"],
            trigger=(clean(proposal.get("trigger"), 55) if valid else "") or rule["trigger"],
        )
        if rule.get("carried_from"):
            hs[key]["carried_from"] = rule["carried_from"]
    short = hs["short"]
    if short["action"] in BUY:
        view = ctx["ladder_view"]
        order = view["account"]["pending"]
        short["reason"] = view["reason"]
        short["trigger"] = f"次日 10:00 模拟第{order['batch']}笔，价格须在 {order['lower']:.3f}–{order['limit']:.3f}。"
    last = ctx["recent"][0] if ctx["recent"] else None
    delta = "首次记录"
    if last:
        delta = (
            "、".join(
                k + "由" + last["horizons"][key]["action"] + "转为" + hs[key]["action"]
                for k, key in zip(("短期", "中期", "长期"), HORIZONS)
                if last["horizons"][key]["action"] != hs[key]["action"]
            )
            or "三个周期判断维持不变"
        )
    research = {
        key: ctx[key]
        for key in (
            "trend",
            "benchmark",
            "basket",
            "flows",
            "overseas",
            "reaction",
            "analogs",
            "similar",
            "intraday",
            "price_day",
            "premium_pct",
            "data_note",
            "units_change",
        )
    }
    research["turnover_pct"] = ctx.get("turnover_pct")
    if ctx.get("points"):
        research["points"] = ctx["points"]
    if ctx.get("regime"):
        research["regime"] = ctx["regime"]
    research["changes"] = ctx.get("changes", [])
    research["events"] = ctx["events"]
    research["change"] = delta
    research["previous"] = last
    research["dossier"] = ctx.get("last_research")
    research["review"] = clean(ai.get("review"), 180)
    return dict(
        code=ctx["code"],
        facts=dict(
            trend=ctx["trend"].get("phase"),
            period=(ctx["basket"].get("earnings") or {}).get("period"),
            vwap=(ctx["intraday"] or {}).get("vwap_diff_pct"),
            volume=ctx["intraday"].get("vol_ratio")
            if (ctx["intraday"] or {}).get("volume_basis") == "同期"
            else None,
        ),
        stance=short["action"],
        stance_tone=tone(short["action"]),
        one_liner=short["reason"],
        next_trigger=short["trigger"],
        horizons=hs,
        research=research,
        reason_news=choices["reason_news"],
        reason_odds=choices["reason_odds"],
        reason_tape=choices["reason_tape"],
    )


def response_schema(choices):
    """Constrain each ETF independently, including single-choice data quality gates."""

    def obj(properties):
        return dict(type="object", properties=properties, required=list(properties), additionalProperties=False)

    text = dict(type="string")
    response = {}
    for code, rule in choices.items():
        fields = {
            k: obj(dict(action=dict(type="string", enum=v["allowed"]), reason=text, trigger=text))
            for k, v in rule["horizons"].items()
        }
        response[code] = obj(dict(**fields, review=text))
    return obj(response)
