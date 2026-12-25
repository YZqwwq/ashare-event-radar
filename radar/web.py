from __future__ import annotations

import json
import logging
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from .service import RadarEngine

log = logging.getLogger("ashare_radar.web")


DASHBOARD_CSS = """:root {
  --bg: #f6f7f9;
  --surface: #ffffff;
  --surface-soft: #f3f5f8;
  --border: #e6e9f0;
  --ink: #111827;
  --ink-2: #4b5563;
  --muted: #8a94a6;
  --accent: #2563eb;
  --accent-soft: #eff6ff;
  --up: #dc2626;
  --up-soft: #fef2f2;
  --dn: #059669;
  --dn-soft: #ecfdf5;
  --warn: #b45309;
  --warn-soft: #fffbeb;
  --shadow: 0 1px 2px rgba(15, 23, 42, 0.04), 0 4px 14px rgba(15, 23, 42, 0.025);
}
* { box-sizing: border-box; }
body {
  margin: 0;
  font: 14px/1.6 -apple-system, BlinkMacSystemFont, "PingFang SC", "Helvetica Neue", sans-serif;
  background: var(--bg);
  color: var(--ink);
  -webkit-font-smoothing: antialiased;
}
.topbar {
  position: sticky;
  top: 0;
  z-index: 10;
  background: rgba(255, 255, 255, 0.94);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  border-bottom: 1px solid var(--border);
}
.topbar-inner {
  max-width: 1020px;
  margin: 0 auto;
  padding: 10px 20px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.brand-group { display: flex; align-items: center; gap: 10px; }
.back-link {
  display: inline-flex;
  align-items: center;
  height: 30px;
  padding: 0 10px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--ink-2);
  text-decoration: none;
  font-size: 12px;
  font-weight: 500;
}
.back-link:hover { background: var(--surface-soft); color: var(--ink); }
.back-link[hidden] { display: none; }
h1 { margin: 0; font-size: 15px; font-weight: 650; letter-spacing: -0.01em; }
.live-stamp { font-size: 12px; color: var(--muted); font-variant-numeric: tabular-nums; }

.tabs {
  display: inline-flex;
  background: var(--surface-soft);
  padding: 3px;
  border-radius: 10px;
  gap: 2px;
}
.tab-btn {
  border: 0;
  background: transparent;
  color: var(--ink-2);
  padding: 5px 13px;
  border-radius: 8px;
  font: 500 12.5px/1.3 inherit;
  cursor: pointer;
  white-space: nowrap;
}
.tab-btn.is-active {
  background: var(--surface);
  color: var(--ink);
  font-weight: 600;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.08);
}

.tool-group { display: flex; align-items: center; gap: 6px; }
.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 30px;
  padding: 0 11px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--ink-2);
  font: 500 12px/1 inherit;
  cursor: pointer;
  white-space: nowrap;
}
.btn:hover { background: var(--surface-soft); color: var(--ink); }
.btn.primary { background: var(--ink); border-color: transparent; color: #fff; }
.btn.primary:hover { background: #1f2937; color: #fff; }
.btn:disabled { opacity: 0.45; cursor: default; }

.page {
  max-width: 1020px;
  margin: 0 auto;
  padding: 18px 20px 44px;
}
.panel[hidden] { display: none; }
.stack { display: flex; flex-direction: column; gap: 14px; }

.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 16px 18px;
  box-shadow: var(--shadow);
}
.sec-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 12px;
}
.sec-title { margin: 0; font-size: 13px; font-weight: 650; color: var(--ink); }
.sec-sub { font-size: 12px; color: var(--muted); }
.text-link {
  border: 0;
  background: transparent;
  color: var(--accent);
  font: 500 12px/1 inherit;
  padding: 0;
  cursor: pointer;
  white-space: nowrap;
}

/* Badges */
.badge {
  display: inline-flex;
  align-items: center;
  padding: 3px 10px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 600;
  white-space: nowrap;
  flex-shrink: 0;
  background: var(--surface-soft);
  color: var(--ink-2);
}
.badge.go { background: var(--dn-soft); color: var(--dn); }
.badge.stop { background: var(--up-soft); color: var(--up); }
.badge.wait { background: var(--warn-soft); color: var(--warn); }
.badge.blue { background: var(--accent-soft); color: var(--accent); }
.up { color: var(--up); }
.dn { color: var(--dn); }
.muted { color: var(--muted); }

/* 1-Line Market Tone Strip */
.tone-bar {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 11px 16px;
  box-shadow: var(--shadow);
}
.tone-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.tone-text {
  flex: 1;
  min-width: 220px;
  font-size: 13.5px;
  font-weight: 520;
  color: var(--ink);
}
.brief-fold {
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px solid var(--border);
  font-size: 13px;
  line-height: 1.72;
  color: var(--ink-2);
  white-space: pre-wrap;
}
.brief-fold[hidden] { display: none; }

/* Decision-First ETF Cards */
.decision-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.etf-decision {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 16px 20px 14px;
  box-shadow: var(--shadow);
  border-left: 3px solid var(--border);
}
.etf-decision.tone-go { border-left-color: var(--dn); }
.etf-decision.tone-wait { border-left-color: #d97706; }
.etf-decision.tone-stop { border-left-color: var(--up); }

.dec-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.dec-id {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.dec-code {
  font-size: 12px;
  font-weight: 650;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
.dec-name {
  font-size: 15px;
  font-weight: 680;
  color: var(--ink);
}
.dec-stance {
  display: inline-flex;
  align-items: center;
  padding: 4px 11px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 650;
  white-space: nowrap;
}
.dec-stance.go { background: var(--dn-soft); color: var(--dn); }
.dec-stance.wait { background: var(--warn-soft); color: var(--warn); }
.dec-stance.stop { background: var(--up-soft); color: var(--up); }

.dec-quote {
  display: flex;
  align-items: baseline;
  gap: 7px;
  font-size: 13px;
  font-variant-numeric: tabular-nums;
  color: var(--ink-2);
}
.dec-quote b { font-size: 14px; color: var(--ink); font-weight: 650; }

.dec-verdict {
  margin: 10px 0 12px;
  font-size: 15.5px;
  font-weight: 620;
  line-height: 1.5;
  color: var(--ink);
}

.reason-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}
@media (max-width: 760px) {
  .reason-grid { grid-template-columns: 1fr; }
}
.reason-cell {
  background: var(--surface-soft);
  border-radius: 10px;
  padding: 10px 12px;
}
.reason-k {
  display: block;
  font-size: 11px;
  font-weight: 650;
  color: var(--muted);
  margin-bottom: 3px;
}
.reason-v {
  display: block;
  font-size: 13px;
  line-height: 1.55;
  color: var(--ink-2);
}

.dec-next {
  margin-top: 11px;
  padding: 8px 12px;
  border-radius: 9px;
  background: #f8fafc;
  border: 1px dashed var(--border);
  font-size: 12.5px;
  line-height: 1.55;
  color: var(--ink);
}
.dec-next b { color: var(--accent); font-weight: 620; }

.dec-foot {
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px solid #f0f2f6;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  font-size: 11.5px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
.foot-stats { display: flex; flex-wrap: wrap; gap: 12px; }

/* Ultra-slim Overseas Strip */
.ov-strip {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 10px 14px;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.ov-label { font-weight: 620; color: var(--muted); margin-right: 4px; }
.ov-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 9px;
  border-radius: 8px;
  background: var(--surface-soft);
  color: var(--ink-2);
}

/* Collapsible Events */
.filter-row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.chip-btn {
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--ink-2);
  padding: 4px 10px;
  border-radius: 999px;
  font: 500 12px/1.2 inherit;
  cursor: pointer;
}
.chip-btn.is-active {
  background: var(--accent-soft);
  border-color: transparent;
  color: var(--accent);
  font-weight: 600;
}
.event-list { display: flex; flex-direction: column; gap: 8px; }
.ev-card {
  border: 1px solid var(--border);
  border-radius: 11px;
  background: var(--surface);
  overflow: hidden;
}
.ev-card summary {
  list-style: none;
  padding: 11px 14px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.ev-card summary::-webkit-details-marker { display: none; }
.ev-card summary:hover { background: #fafbfd; }
.ev-top { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.ev-time { margin-left: auto; font-size: 11px; color: var(--muted); font-variant-numeric: tabular-nums; }
.ev-headline { font-size: 13.5px; font-weight: 600; color: var(--ink); line-height: 1.45; }
.ev-body {
  padding: 0 14px 13px;
  border-top: 1px solid var(--border);
  background: #fafbfd;
}
.ev-summary {
  margin: 10px 0 0;
  font-size: 13px;
  line-height: 1.7;
  color: var(--ink-2);
  white-space: pre-wrap;
}
.ev-inv {
  margin-top: 10px;
  padding: 8px 11px;
  border-radius: 9px;
  background: var(--warn-soft);
  color: var(--warn);
  font-size: 12px;
}
.ev-src { margin-top: 8px; font-size: 11px; color: var(--muted); }

/* Tables */
.table-wrap { overflow-x: auto; }
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12.5px;
  font-variant-numeric: tabular-nums;
}
th, td {
  text-align: left;
  padding: 9px 10px;
  border-bottom: 1px solid var(--border);
  white-space: nowrap;
}
td.wrap-col { white-space: normal; min-width: 240px; color: var(--ink-2); }
th { font-size: 11.5px; font-weight: 600; color: var(--muted); background: #fafbfd; }
tr:last-child td { border-bottom: 0; }
.empty-tip { padding: 16px 0; text-align: center; color: var(--muted); font-size: 13px; }

.toast-bar {
  position: fixed;
  left: 50%;
  bottom: 22px;
  transform: translateX(-50%);
  padding: 9px 16px;
  border-radius: 999px;
  background: var(--ink);
  color: #fff;
  font-size: 12.5px;
  font-weight: 500;
  box-shadow: 0 8px 24px rgba(15, 23, 42, 0.22);
  z-index: 50;
}
.toast-bar[hidden] { display: none; }
"""


DASHBOARD_JS = """(() => {
  const BASE = document.documentElement.dataset.base || '';
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fmtPct = v => v == null ? '<span class="muted">—</span>' : `<span class="${Number(v) >= 0 ? 'up' : 'dn'}">${Number(v) >= 0 ? '+' : ''}${Number(v).toFixed(2)}%</span>`;

  let state = { ov: null, bt: null, tab: 'overview', onlyImportant: true, briefOpen: false };
  let toastTimer = null;

  function showToast(msg) {
    const el = document.getElementById('toast-bar');
    if (!el) return;
    el.textContent = msg;
    el.hidden = false;
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, 3400);
  }

  function toneClass(t) {
    if (t === 'go' || t === '走通') return 'go';
    if (t === 'stop' || t === '放弃') return 'stop';
    return 'wait';
  }

  function severityClass(s) {
    if (s === '高') return 'stop';
    if (s === '中') return 'wait';
    return '';
  }

  function switchTab(next) {
    state.tab = next;
    for (const btn of document.querySelectorAll('.tab-btn')) {
      btn.classList.toggle('is-active', btn.dataset.tab === next);
    }
    for (const p of document.querySelectorAll('.panel')) {
      p.hidden = p.dataset.panel !== next;
    }
  }

  function renderEventCard(a) {
    const timeStr = (a.published_at || '').slice(5, 16) || '';
    return `<details class="ev-card">
      <summary>
        <div class="ev-top">
          <span class="badge ${severityClass(a.severity)}">${esc(a.severity || '低')}</span>
          ${a.authenticity_level ? `<span class="badge">${esc(a.authenticity_level)}</span>` : ''}
          ${a.event_stage ? `<span class="badge blue">${esc(a.event_stage)}</span>` : ''}
          ${a.action_bias ? `<span class="badge go">${esc(a.action_bias)}</span>` : ''}
          <span class="ev-time">${esc(timeStr)}</span>
        </div>
        <div class="ev-headline">${esc(a.headline_verdict || a.news_title)}</div>
      </summary>
      <div class="ev-body">
        <p class="ev-summary">${esc(a.summary_md || a.news_summary || '')}</p>
        ${a.invalidation_rule ? `<div class="ev-inv"><b>盘中证伪条件：</b>${esc(a.invalidation_rule)}</div>` : ''}
        <div class="ev-src">原文：${esc(a.news_title)} · 来源 ${esc(a.source)} · ${esc(a.session_tag)}</div>
      </div>
    </details>`;
  }

  function buildFallbackJudgment(p, chk) {
    const verdict = chk ? chk.verdict : '观察';
    const crowded = Boolean(p.crowded);
    const low = Number(p.percentile_120d) <= 30;
    if (crowded && verdict === '放弃') {
      return {
        stance: '高位回避', stance_tone: 'stop',
        one_liner: '短期涨幅偏大且盘面转弱，容易出现获利回吐，暂不接盘。',
        reason_news: '点击右上角「更新判断」结合最新快讯合成综合理由。',
        reason_odds: '近两周累计涨幅较大，当前位置偏拥挤，追高性价比低。',
        reason_tape: '盘中弱势回落并位于均价下方，卖压占优。',
        next_trigger: '等回踩消化浮筹并重新放量企稳后再看。',
      };
    }
    if (low && verdict === '放弃') {
      return {
        stance: '暂不接飞刀', stance_tone: 'stop',
        one_liner: '虽然位置已进入低位区间，但今日资金尚未进场承接，先等止跌。',
        reason_news: '点击右上角「更新判断」结合最新事件合成完整理由。',
        reason_odds: '近期连续回调，处于近半年低位区间，赔率相对友好。',
        reason_tape: '全天压在分时均价下方，暂无大资金进场信号。',
        next_trigger: '等放量重新站稳分时均价上方或次日缩量企稳再看低吸。',
      };
    }
    return {
      stance: verdict === '走通' ? '剧本走通' : (low ? '低位等承接' : '观望等待'),
      stance_tone: verdict === '走通' ? 'go' : 'wait',
      one_liner: low ? '当前位置性价比不错，但盘面还在拉锯，耐心等右侧资金信号。' : '当前多空拉锯，缺乏明确催化与放量方向，暂不动手。',
      reason_news: '点击右上角「更新判断」可立即结合最新消息刷新综合判断。',
      reason_odds: crowded ? '短期涨幅较多略偏拥挤，不宜追高。' : (low ? '处于近半年低位区间，向下空间相对可控。' : '处于中位区间，赔率一般。'),
      reason_tape: verdict === '走通' ? '放量站稳均价线上方，资金承接明确。' : '围绕均价线震荡，大资金仍在观望。',
      next_trigger: '等放量站稳分时均价上方或明确催化落地后再动作。',
    };
  }

  function renderAll() {
    const { ov, bt } = state;
    if (!ov) return;

    const stamp = (ov.market.as_of_bj || '').slice(5, 16);
    document.getElementById('live-stamp').textContent = `${stamp}`;

    const latestCheckByEtf = new Map();
    for (const c of (ov.intraday_checks || [])) {
      if (!latestCheckByEtf.has(c.etf_code)) latestCheckByEtf.set(c.etf_code, c);
    }
    const judgmentByEtf = new Map();
    for (const j of (ov.judgments || [])) {
      judgmentByEtf.set(j.etf_code, j);
    }

    // 1. 1-Line Market Tone Bar
    const latestBrief = (ov.briefs || [])[0];
    const firstJ = (ov.judgments || [])[0];
    const toneText = (firstJ && firstJ.market_tone)
      || (latestBrief ? (latestBrief.body_md || '').split('\\n')[0].slice(0, 72) : '点击右上角「更新判断」，结合最新消息与盘面生成今日综合结论。');
    document.getElementById('tone-session').textContent = ov.market.session || '观察中';
    document.getElementById('tone-text').textContent = toneText;
    const briefBtn = document.getElementById('tone-brief-btn');
    const briefFold = document.getElementById('brief-fold');
    if (latestBrief && latestBrief.body_md) {
      briefBtn.hidden = false;
      briefBtn.textContent = state.briefOpen ? '收起盘前全文 ▴' : '盘前全文 ▾';
      briefFold.textContent = latestBrief.body_md;
      briefFold.hidden = !state.briefOpen;
    } else {
      briefBtn.hidden = true;
      briefFold.hidden = true;
    }

    // 2. Decision-First ETF Cards (Hero of the entire page)
    document.getElementById('decision-list').innerHTML = (ov.market.etf_positions || []).map(p => {
      const chk = latestCheckByEtf.get(p.code);
      const j = judgmentByEtf.get(p.code) || buildFallbackJudgment(p, chk);
      const cls = toneClass(j.stance_tone);
      const updatedTag = j.checkpoint ? `${j.checkpoint} 更新` : (chk ? `${chk.checkpoint} 验证` : '待刷新');
      const vwapStr = chk && chk.vwap_diff_pct != null ? fmtPct(chk.vwap_diff_pct) : '<span class="muted">—</span>';
      const volStr = chk && chk.vol_ratio != null ? `${Number(chk.vol_ratio).toFixed(2)}x` : '—';
      return `<article class="etf-decision tone-${cls}">
        <div class="dec-head">
          <div class="dec-id">
            <span class="dec-code">${esc(p.code)}</span>
            <span class="dec-name">${esc(p.name)}</span>
            <span class="dec-stance ${cls}">${esc(j.stance)}</span>
          </div>
          <div class="dec-quote">
            <b>${esc(Number(p.price).toFixed(3))}</b>
            <span>${fmtPct(p.chg_pct)}</span>
          </div>
        </div>
        <div class="dec-verdict">${esc(j.one_liner)}</div>
        <div class="reason-grid">
          <div class="reason-cell"><span class="reason-k">消息面</span><span class="reason-v">${esc(j.reason_news)}</span></div>
          <div class="reason-cell"><span class="reason-k">赔率面</span><span class="reason-v">${esc(j.reason_odds)}</span></div>
          <div class="reason-cell"><span class="reason-k">盘面承接</span><span class="reason-v">${esc(j.reason_tape)}</span></div>
        </div>
        <div class="dec-next"><b>下一步等什么：</b>${esc(j.next_trigger)}</div>
        <div class="dec-foot">
          <div class="foot-stats">
            <span>开盘 ${fmtPct(p.open_gap_pct)}</span>
            <span>近10日 ${fmtPct(p.ret_10d_pct)}</span>
            <span>120日分位 ${esc(p.percentile_120d)}%</span>
            <span>较均价 ${vwapStr}</span>
            <span>量比 ${esc(volStr)}</span>
          </div>
          <span>${esc(updatedTag)}</span>
        </div>
      </article>`;
    }).join('');

    // 3. Slim Overseas Strip
    document.getElementById('ov-strip').innerHTML =
      '<span class="ov-label">海外映射</span>' +
      (ov.market.overseas_quotes || []).map(q =>
        `<span class="ov-pill"><span>${esc(q.name)}</span>${fmtPct(q.chg_pct)}</span>`
      ).join('');

    // 4. Compact Key Events Preview (2-3 rows)
    const allEvents = ov.analyses || [];
    const importantEvents = allEvents.filter(a => a.severity === '高' || a.severity === '中');
    const previewEvents = (importantEvents.length ? importantEvents : allEvents).slice(0, 3);
    document.getElementById('overview-events').innerHTML = previewEvents.length
      ? previewEvents.map(a => renderEventCard(a)).join('')
      : '<div class="empty-tip">近期暂无高重要度催化事件</div>';

    // 5. Tab 2: Events
    const shownEvents = state.onlyImportant ? importantEvents : allEvents;
    document.getElementById('events-count').textContent = `共 ${shownEvents.length} 条`;
    document.getElementById('all-events').innerHTML = shownEvents.length
      ? shownEvents.map(a => renderEventCard(a)).join('')
      : '<div class="empty-tip">当前筛选条件下暂无事件，可切换「全部」查看。</div>';

    // 6. Tab 3: History & Review
    const sum = (bt && bt.summary_by_etf) || {};
    document.getElementById('backtest-wrap').innerHTML = Object.keys(sum).length
      ? `<table><tr><th>ETF</th><th>样本</th><th>开盘跳空均值</th><th>T+1均值</th><th>T+3均值</th><th>T+5均值</th><th>T+1胜率</th><th>T+5胜率</th><th>高开回落率</th></tr>` +
        Object.entries(sum).map(([code, s]) =>
          `<tr><td><b>${esc(code)}</b> ${esc(s.name)}</td><td>${esc(s.sample_count)}</td>` +
          `<td>${fmtPct(s.avg_open_gap_pct)}</td><td>${fmtPct(s.avg_t1_pct)}</td><td>${fmtPct(s.avg_t3_pct)}</td><td>${fmtPct(s.avg_t5_pct)}</td>` +
          `<td>${esc(s.t1_win_rate_pct)}%</td><td>${esc(s.t5_win_rate_pct)}%</td>` +
          `<td>${s.high_open_fade_rate_pct == null ? '—' : esc(s.high_open_fade_rate_pct) + '%'}</td></tr>`
        ).join('') + `</table>`
      : '<div class="empty-tip">暂无回测统计</div>';

    const checks = ov.intraday_checks || [];
    document.getElementById('checks-wrap').innerHTML = checks.length
      ? `<table><tr><th>日期</th><th>时点</th><th>ETF</th><th>开盘</th><th>现涨跌</th><th>较均价</th><th>量比</th><th>结论</th><th>说明</th></tr>` +
        checks.slice(0, 15).map(c =>
          `<tr><td>${esc(c.trade_date)}</td><td>${esc(c.checkpoint)}</td><td><b>${esc(c.etf_code)}</b> ${esc(c.etf_name)}</td>` +
          `<td>${fmtPct(c.open_gap_pct)}</td><td>${fmtPct(c.cur_chg_pct)}</td><td>${fmtPct(c.vwap_diff_pct)}</td>` +
          `<td>${c.vol_ratio != null ? esc(Number(c.vol_ratio).toFixed(2)) + 'x' : '—'}</td>` +
          `<td><span class="badge ${toneClass(c.verdict)}">${esc(c.verdict)}</span></td>` +
          `<td class="wrap-col">${esc(c.reason)}</td></tr>`
        ).join('') + `</table>`
      : '<div class="empty-tip">暂无盘中验证记录</div>';

    const reviews = ov.reviews || [];
    document.getElementById('reviews-wrap').innerHTML = reviews.length
      ? `<table><tr><th>日期</th><th>ETF</th><th>方向</th><th>事件定性</th><th>T+1</th><th>T+3</th><th>T+5</th><th>复盘</th></tr>` +
        reviews.slice(0, 20).map(r =>
          `<tr><td>${esc(r.event_date)}</td><td><b>${esc(r.etf_code)}</b></td><td>${esc(r.direction)}</td>` +
          `<td class="wrap-col">${esc(r.headline)}</td><td>${fmtPct(r.t1_pct)}</td><td>${fmtPct(r.t3_pct)}</td><td>${fmtPct(r.t5_pct)}</td>` +
          `<td><span class="badge">${esc(r.outcome)}</span></td></tr>`
        ).join('') + `</table>`
      : '<div class="empty-tip">暂无赛后复盘记录</div>';
  }

  async function loadAll() {
    try {
      const [ovRes, btRes] = await Promise.all([
        fetch(BASE + '/api/overview', { credentials: 'same-origin', cache: 'no-store' }),
        fetch(BASE + '/api/backtest', { credentials: 'same-origin', cache: 'no-store' }),
      ]);
      if (!ovRes.ok || !btRes.ok) throw Error(`HTTP ${ovRes.status}/${btRes.status}`);
      state.ov = await ovRes.json();
      state.bt = await btRes.json();
      renderAll();
    } catch (e) {
      document.getElementById('live-stamp').textContent = '加载失败：' + e.message;
    }
  }

  async function trigger(path, btn, label) {
    btn.disabled = true;
    showToast(`正在执行：${label}…`);
    try {
      const r = await fetch(BASE + path, { method: 'POST', credentials: 'same-origin' });
      if (!r.ok) throw Error(`HTTP ${r.status}`);
      const d = await r.json();
      if (path === '/api/scan') {
        showToast(`扫描完成：抓 ${d.fetched_raw} 条，新研判 ${d.analyzed_count} 条`);
      } else if (path === '/api/verify') {
        showToast('已结合最新盘面与事件刷新 3 只基金综合判断');
      } else if (path === '/api/premarket') {
        showToast('盘前简报与综合判断已更新');
      } else {
        showToast(`${label}已完成`);
      }
      await loadAll();
    } catch (e) {
      showToast(`${label}失败：${e.message}`);
    } finally {
      btn.disabled = false;
    }
  }

  for (const btn of document.querySelectorAll('.tab-btn')) {
    btn.addEventListener('click', () => switchTab(btn.dataset.tab));
  }
  document.getElementById('tone-brief-btn')?.addEventListener('click', () => {
    state.briefOpen = !state.briefOpen;
    renderAll();
  });
  document.getElementById('filter-imp')?.addEventListener('click', () => {
    state.onlyImportant = true;
    document.getElementById('filter-imp').classList.add('is-active');
    document.getElementById('filter-all').classList.remove('is-active');
    renderAll();
  });
  document.getElementById('filter-all')?.addEventListener('click', () => {
    state.onlyImportant = false;
    document.getElementById('filter-all').classList.add('is-active');
    document.getElementById('filter-imp').classList.remove('is-active');
    renderAll();
  });
  document.getElementById('btn-judge')?.addEventListener('click', e => trigger('/api/verify', e.currentTarget, '更新综合判断'));
  document.getElementById('btn-scan')?.addEventListener('click', e => trigger('/api/scan', e.currentTarget, '扫描快讯'));
  document.getElementById('btn-premarket')?.addEventListener('click', e => trigger('/api/premarket', e.currentTarget, '更新盘前简报'));
  document.getElementById('btn-refresh')?.addEventListener('click', () => { showToast('正在刷新…'); loadAll(); });
  document.getElementById('goto-events')?.addEventListener('click', () => switchTab('events'));

  loadAll();
})();
"""


def render_dashboard_html(base: str = "") -> str:
    clean_base = base.rstrip("/")
    back_attr = "" if clean_base else " hidden"
    return f"""<!doctype html>
<html lang="zh-CN" data-base="{clean_base}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#ffffff">
<title>A股雷达 · 588170 / 159507 / 159050</title>
<link rel="stylesheet" href="{clean_base}/app.css">
</head>
<body>
<header class="topbar">
  <div class="topbar-inner">
    <div class="brand-group">
      <a class="back-link" href="/"{back_attr}>← 返回</a>
      <h1>A股雷达</h1>
      <span class="live-stamp" id="live-stamp">加载中…</span>
    </div>
    <nav class="tabs" aria-label="视图切换">
      <button type="button" class="tab-btn is-active" data-tab="overview">今日决策</button>
      <button type="button" class="tab-btn" data-tab="events">事件研判</button>
      <button type="button" class="tab-btn" data-tab="history">历史与复盘</button>
    </nav>
    <div class="tool-group">
      <button type="button" class="btn primary" id="btn-judge">更新判断</button>
      <button type="button" class="btn" id="btn-scan">扫描快讯</button>
      <button type="button" class="btn" id="btn-refresh">刷新</button>
    </div>
  </div>
</header>

<main class="page">
  <section class="panel stack" data-panel="overview">
    <div class="tone-bar">
      <div class="tone-row">
        <span class="badge blue" id="tone-session">观察中</span>
        <span class="tone-text" id="tone-text">正在读取最新综合判断…</span>
        <button type="button" class="text-link" id="tone-brief-btn" hidden>盘前全文 ▾</button>
      </div>
      <div class="brief-fold" id="brief-fold" hidden></div>
    </div>

    <section class="decision-list" id="decision-list"></section>

    <div class="ov-strip" id="ov-strip"></div>

    <section class="card">
      <div class="sec-head">
        <h2 class="sec-title">近期重要催化事件</h2>
        <button type="button" class="text-link" id="goto-events">查看全部 →</button>
      </div>
      <div class="event-list" id="overview-events"></div>
    </section>
  </section>

  <section class="panel stack" data-panel="events" hidden>
    <section class="card">
      <div class="sec-head">
        <div>
          <h2 class="sec-title">事件分级与多米诺推演</h2>
          <span class="sec-sub" id="events-count"></span>
        </div>
        <div class="filter-row">
          <button type="button" class="chip-btn is-active" id="filter-imp">仅看中高重要度</button>
          <button type="button" class="chip-btn" id="filter-all">全部</button>
          <button type="button" class="btn" id="btn-premarket">更新盘前简报</button>
        </div>
      </div>
      <div class="event-list" id="all-events"></div>
    </section>
  </section>

  <section class="panel stack" data-panel="history" hidden>
    <section class="card">
      <div class="sec-head">
        <h2 class="sec-title">3 年历史同类事件统计</h2>
        <span class="sec-sub">上市不满 3 年自动衔接底层代理标的</span>
      </div>
      <div class="table-wrap" id="backtest-wrap"></div>
    </section>

    <section class="card">
      <div class="sec-head">
        <h2 class="sec-title">盘中验证历史（09:35 / 10:00 / 14:40）</h2>
        <span class="sec-sub">结合开盘跳空、均价线与量比判定</span>
      </div>
      <div class="table-wrap" id="checks-wrap"></div>
    </section>

    <section class="card">
      <div class="sec-head">
        <h2 class="sec-title">赛后复盘账本</h2>
        <span class="sec-sub">盘后自动回填 T+1 / T+3 / T+5 真实收益</span>
      </div>
      <div class="table-wrap" id="reviews-wrap"></div>
    </section>
  </section>
</main>

<div id="toast-bar" class="toast-bar" role="status" hidden></div>
<script src="{clean_base}/app.js" defer></script>
</body>
</html>
"""


def create_server(engine: RadarEngine) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            log.info("%s - " + fmt, self.address_string(), *args)

        def _send_bytes(self, code: int, content_type: str, raw: bytes) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _send_json(self, code: int, payload: Any) -> None:
            self._send_bytes(code, "application/json; charset=utf-8", json.dumps(payload, ensure_ascii=False).encode("utf-8"))

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path in ("/", "/index.html"):
                base = (self.headers.get("X-Radar-Base") or "").strip()
                if base and not base.startswith("/"):
                    base = ""
                self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", render_dashboard_html(base).encode("utf-8"))
                return
            if parsed.path == "/app.css":
                self._send_bytes(HTTPStatus.OK, "text/css; charset=utf-8", DASHBOARD_CSS.encode("utf-8"))
                return
            if parsed.path == "/app.js":
                self._send_bytes(HTTPStatus.OK, "application/javascript; charset=utf-8", DASHBOARD_JS.encode("utf-8"))
                return
            if parsed.path == "/health":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "service": "ashare-event-radar",
                        "ai_configured": bool(engine.settings.openai_api_key),
                        "model": engine.settings.openai_model,
                        "stats": engine.db.stats_summary(),
                    },
                )
                return
            if parsed.path == "/api/overview":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "market": engine.snapshot_market(),
                        "stats": engine.db.stats_summary(),
                        "judgments": engine.db.get_etf_judgments(),
                        "analyses": engine.db.recent_analyses(25),
                        "intraday_checks": engine.db.recent_intraday_checks(20),
                        "briefs": engine.db.recent_briefs(5),
                        "reviews": engine.db.recent_reviews(20),
                    },
                )
                return
            if parsed.path == "/api/backtest":
                qs = parse_qs(parsed.query)
                category = qs.get("category", [None])[0]
                self._send_json(HTTPStatus.OK, engine.run_backtest(category=category))
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            try:
                if parsed.path == "/api/scan":
                    self._send_json(HTTPStatus.OK, engine.run_news_scan(include_official=True, max_ai_items=3))
                    return
                if parsed.path in ("/api/verify", "/api/judge"):
                    self._send_json(HTTPStatus.OK, engine.run_etf_judgments(refresh_intraday=True))
                    return
                if parsed.path == "/api/premarket":
                    self._send_json(HTTPStatus.OK, engine.run_premarket_brief())
                    return
                if parsed.path == "/api/review":
                    self._send_json(HTTPStatus.OK, engine.run_review_backfill())
                    return
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            except Exception as exc:
                log.exception("POST %s failed", parsed.path)
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    return ThreadingHTTPServer((engine.settings.web_host, engine.settings.web_port), Handler)
