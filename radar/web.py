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
  --surface-soft: #f2f4f8;
  --border: #e6e9f0;
  --border-strong: #d5dbe6;
  --ink: #111827;
  --ink-2: #4b5563;
  --muted: #8a94a6;
  --accent: #2563eb;
  --accent-soft: #eef4ff;
  --up: #dc2626;
  --up-soft: #fef2f2;
  --dn: #059669;
  --dn-soft: #ecfdf5;
  --warn: #b45309;
  --warn-soft: #fffbeb;
  --shadow: 0 1px 2px rgba(15, 23, 42, 0.04), 0 4px 16px rgba(15, 23, 42, 0.03);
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
  background: rgba(255, 255, 255, 0.92);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  border-bottom: 1px solid var(--border);
}
.topbar-inner {
  max-width: 1080px;
  margin: 0 auto;
  padding: 10px 20px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.brand-group {
  display: flex;
  align-items: center;
  gap: 10px;
}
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
  padding: 5px 12px;
  border-radius: 8px;
  font: 500 12px/1.3 inherit;
  cursor: pointer;
  white-space: nowrap;
}
.tab-btn.is-active {
  background: var(--surface);
  color: var(--ink);
  font-weight: 600;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.08);
}

.tool-group {
  display: flex;
  align-items: center;
  gap: 6px;
}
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
.btn.primary {
  background: var(--ink);
  border-color: transparent;
  color: #fff;
}
.btn.primary:hover { background: #1f2937; color: #fff; }
.btn:disabled { opacity: 0.45; cursor: default; }

.page {
  max-width: 1080px;
  margin: 0 auto;
  padding: 20px 20px 44px;
}
.panel[hidden] { display: none; }
.stack { display: flex; flex-direction: column; gap: 16px; }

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
.sec-title {
  margin: 0;
  font-size: 13px;
  font-weight: 650;
  color: var(--ink);
  letter-spacing: 0.01em;
}
.sec-sub { font-size: 12px; color: var(--muted); }

/* Hero Brief Card */
.hero-card {
  border-left: 3px solid var(--accent);
}
.hero-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}
.hero-title {
  font-size: 14px;
  font-weight: 650;
  color: var(--ink);
}
.hero-body {
  margin: 0;
  font-size: 13px;
  line-height: 1.7;
  color: var(--ink-2);
  white-space: pre-wrap;
}
.hero-body.is-clamped {
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.text-link {
  border: 0;
  background: transparent;
  color: var(--accent);
  font: 500 12px/1 inherit;
  padding: 6px 0 0;
  cursor: pointer;
}

/* 3-Column ETF Decision Cards */
.etf-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
}
@media (max-width: 860px) {
  .etf-grid { grid-template-columns: 1fr; }
}
.etf-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 16px 18px;
  box-shadow: var(--shadow);
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.etf-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
}
.etf-code {
  font-size: 12px;
  font-weight: 600;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
.etf-name {
  font-size: 15px;
  font-weight: 650;
  color: var(--ink);
  line-height: 1.3;
}
.etf-price-row {
  display: flex;
  align-items: baseline;
  gap: 10px;
  font-variant-numeric: tabular-nums;
}
.etf-price {
  font-size: 26px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--ink);
}
.etf-chg {
  font-size: 15px;
  font-weight: 650;
}
.etf-metrics {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}
.metric-box {
  background: var(--surface-soft);
  border-radius: 10px;
  padding: 8px 10px;
  font-variant-numeric: tabular-nums;
}
.metric-k {
  display: block;
  font-size: 11px;
  color: var(--muted);
}
.metric-v {
  display: block;
  margin-top: 2px;
  font-size: 13px;
  font-weight: 650;
  color: var(--ink);
}
.etf-foot {
  font-size: 12px;
  color: var(--ink-2);
  line-height: 1.55;
  padding-top: 8px;
  border-top: 1px solid var(--border);
}

/* Badges */
.badge {
  display: inline-flex;
  align-items: center;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 11px;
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

/* 6-Column Balanced Overseas Strip */
.ov-grid {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 10px;
}
@media (max-width: 780px) {
  .ov-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
}
.ov-cell {
  background: var(--surface-soft);
  border-radius: 10px;
  padding: 9px 11px;
  font-variant-numeric: tabular-nums;
}
.ov-name { font-size: 12px; color: var(--ink-2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.ov-val { margin-top: 3px; font-size: 14px; font-weight: 650; }
.ov-px { font-size: 11px; color: var(--muted); margin-top: 1px; }

/* Collapsible Event Cards */
.filter-row {
  display: flex;
  align-items: center;
  gap: 6px;
}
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

.event-list { display: flex; flex-direction: column; gap: 10px; }
.ev-card {
  border: 1px solid var(--border);
  border-radius: 12px;
  background: var(--surface);
  overflow: hidden;
}
.ev-card summary {
  list-style: none;
  padding: 12px 14px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.ev-card summary::-webkit-details-marker { display: none; }
.ev-card summary:hover { background: #fafbfd; }
.ev-top {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.ev-time {
  margin-left: auto;
  font-size: 11px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
.ev-headline {
  font-size: 14px;
  font-weight: 620;
  color: var(--ink);
  line-height: 1.45;
}
.ev-body {
  padding: 0 14px 14px;
  border-top: 1px solid var(--border);
  background: #fafbfd;
}
.ev-summary {
  margin: 10px 0 0;
  font-size: 13px;
  line-height: 1.72;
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
  line-height: 1.5;
}
.ev-src {
  margin-top: 8px;
  font-size: 11px;
  color: var(--muted);
}

/* Clean Tables (no cramped vertical wrapping) */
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
th {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--muted);
  background: #fafbfd;
}
tr:last-child td { border-bottom: 0; }

.empty-tip {
  padding: 18px 0;
  text-align: center;
  color: var(--muted);
  font-size: 13px;
}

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

  let state = { ov: null, bt: null, tab: 'overview', onlyImportant: true, briefExpanded: false };
  let toastTimer = null;

  function showToast(msg) {
    const el = document.getElementById('toast-bar');
    if (!el) return;
    el.textContent = msg;
    el.hidden = false;
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, 3400);
  }

  function verdictClass(v) {
    if (v === '走通') return 'go';
    if (v === '放弃') return 'stop';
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

  function renderEventCard(a, defaultOpen = false) {
    const timeStr = (a.published_at || '').slice(5, 16) || '';
    return `<details class="ev-card"${defaultOpen ? ' open' : ''}>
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

  function renderAll() {
    const { ov, bt } = state;
    if (!ov) return;

    const stamp = (ov.market.as_of_bj || '').slice(5, 16);
    document.getElementById('live-stamp').textContent = `${stamp} · AI ${ov.stats.ai_calls_today}次`;

    // Latest intraday verdict per ETF
    const latestCheckByEtf = new Map();
    for (const c of (ov.intraday_checks || [])) {
      if (!latestCheckByEtf.has(c.etf_code)) latestCheckByEtf.set(c.etf_code, c);
    }

    // 1. Hero Brief
    const latestBrief = (ov.briefs || [])[0];
    const heroBox = document.getElementById('hero-brief');
    if (latestBrief) {
      heroBox.hidden = false;
      document.getElementById('hero-title').textContent = latestBrief.title || '今日剧本简报';
      document.getElementById('hero-session').textContent = ov.market.session || '';
      const bodyEl = document.getElementById('hero-body');
      bodyEl.textContent = latestBrief.body_md || '';
      bodyEl.classList.toggle('is-clamped', !state.briefExpanded);
      document.getElementById('hero-toggle').textContent = state.briefExpanded ? '收起简报' : '展开完整简报';
    } else {
      heroBox.hidden = true;
    }

    // 2. 3 ETF Decision Cards
    document.getElementById('etf-grid').innerHTML = (ov.market.etf_positions || []).map(p => {
      const chk = latestCheckByEtf.get(p.code);
      const badgeText = chk ? `${chk.verdict} · ${chk.checkpoint}` : (p.crowded ? '高位拥挤' : '常规观察');
      const badgeCls = chk ? verdictClass(chk.verdict) : (p.crowded ? 'stop' : 'blue');
      const posShort = p.crowded ? '拥挤' : (p.percentile_120d <= 30 ? '低位' : '中位');
      const vwapStr = chk && chk.vwap_diff_pct != null ? fmtPct(chk.vwap_diff_pct) : '<span class="muted">—</span>';
      const volStr = chk && chk.vol_ratio != null ? `${Number(chk.vol_ratio).toFixed(2)}x` : '—';
      const foot = chk
        ? chk.reason
        : `${p.theme} · ${p.position_label}`;
      return `<article class="etf-card">
        <div class="etf-head">
          <div>
            <div class="etf-code">${esc(p.code)}</div>
            <div class="etf-name">${esc(p.name)}</div>
          </div>
          <span class="badge ${badgeCls}">${esc(badgeText)}</span>
        </div>
        <div class="etf-price-row">
          <span class="etf-price">${esc(Number(p.price).toFixed(3))}</span>
          <span class="etf-chg">${fmtPct(p.chg_pct)}</span>
          <span class="sec-sub">高开 ${fmtPct(p.open_gap_pct)}</span>
        </div>
        <div class="etf-metrics">
          <div class="metric-box"><span class="metric-k">近10日</span><span class="metric-v">${fmtPct(p.ret_10d_pct)}</span></div>
          <div class="metric-box"><span class="metric-k">120日分位</span><span class="metric-v">${esc(p.percentile_120d)}% · ${posShort}</span></div>
          <div class="metric-box"><span class="metric-k">较均价 / 量比</span><span class="metric-v">${vwapStr} · ${esc(volStr)}</span></div>
        </div>
        <div class="etf-foot">${esc(foot)}</div>
      </article>`;
    }).join('');

    // 3. Balanced 6-column Overseas Strip
    document.getElementById('ov-grid').innerHTML = (ov.market.overseas_quotes || []).map(q =>
      `<div class="ov-cell">
        <div class="ov-name">${esc(q.name)}</div>
        <div class="ov-val">${fmtPct(q.chg_pct)}</div>
        <div class="ov-px">${esc(q.price ?? '—')}</div>
      </div>`
    ).join('');

    // 4. Overview Top Events (important first, max 3)
    const allEvents = ov.analyses || [];
    const importantEvents = allEvents.filter(a => a.severity === '高' || a.severity === '中');
    const previewEvents = (importantEvents.length ? importantEvents : allEvents).slice(0, 3);
    document.getElementById('overview-events').innerHTML = previewEvents.length
      ? previewEvents.map((a, idx) => renderEventCard(a, idx === 0 && a.severity === '高')).join('')
      : '<div class="empty-tip">近期暂无高重要度催化事件，可点击右上角「扫描」手动刷新。</div>';

    // 5. Full Events Tab
    const shownEvents = state.onlyImportant ? importantEvents : allEvents;
    document.getElementById('events-count').textContent = `共 ${shownEvents.length} 条`;
    document.getElementById('all-events').innerHTML = shownEvents.length
      ? shownEvents.map(a => renderEventCard(a, false)).join('')
      : '<div class="empty-tip">当前筛选条件下暂无事件，可切换到「全部」查看常规过滤记录。</div>';

    // 6. History Tab: 3Y Backtest + Intraday Log + Review Ledger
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
          `<td><span class="badge ${verdictClass(c.verdict)}">${esc(c.verdict)}</span></td>` +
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
        showToast('盘中均价与量比验证已更新');
      } else if (path === '/api/premarket') {
        showToast('盘前简报已刷新');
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
  document.getElementById('hero-toggle')?.addEventListener('click', () => {
    state.briefExpanded = !state.briefExpanded;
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
  document.getElementById('btn-scan')?.addEventListener('click', e => trigger('/api/scan', e.currentTarget, '快讯扫描'));
  document.getElementById('btn-verify')?.addEventListener('click', e => trigger('/api/verify', e.currentTarget, '盘中验证'));
  document.getElementById('btn-premarket')?.addEventListener('click', e => trigger('/api/premarket', e.currentTarget, '盘前简报'));
  document.getElementById('btn-refresh')?.addEventListener('click', () => { showToast('正在刷新数据…'); loadAll(); });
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
      <button type="button" class="tab-btn is-active" data-tab="overview">今日概览</button>
      <button type="button" class="tab-btn" data-tab="events">事件研判</button>
      <button type="button" class="tab-btn" data-tab="history">历史与复盘</button>
    </nav>
    <div class="tool-group">
      <button type="button" class="btn primary" id="btn-scan">扫描快讯</button>
      <button type="button" class="btn" id="btn-verify">盘中验证</button>
      <button type="button" class="btn" id="btn-refresh">刷新</button>
    </div>
  </div>
</header>

<main class="page">
  <section class="panel stack" data-panel="overview">
    <article class="card hero-card" id="hero-brief" hidden>
      <div class="hero-top">
        <span class="hero-title" id="hero-title">盘前剧本简报</span>
        <span class="badge blue" id="hero-session"></span>
      </div>
      <p class="hero-body is-clamped" id="hero-body"></p>
      <button type="button" class="text-link" id="hero-toggle">展开完整简报</button>
    </article>

    <section class="etf-grid" id="etf-grid"></section>

    <section class="card">
      <div class="sec-head">
        <h2 class="sec-title">海外映射</h2>
        <span class="sec-sub">隔夜 / 实时涨跌参考</span>
      </div>
      <div class="ov-grid" id="ov-grid"></div>
    </section>

    <section class="card">
      <div class="sec-head">
        <h2 class="sec-title">重点事件推演</h2>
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
                if parsed.path == "/api/verify":
                    self._send_json(HTTPStatus.OK, {"checks": engine.run_intraday_verify()})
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
