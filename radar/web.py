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
  --canvas: #f3f5f8;
  --surface: #ffffff;
  --surface-hover: #f8fafc;
  --border: #e3e7ef;
  --border-subtle: #edf0f5;
  --shadow-card: 0 1px 2px rgba(15, 23, 42, 0.04), 0 6px 20px rgba(15, 23, 42, 0.045);
  --shadow-pop: 0 14px 36px rgba(15, 23, 42, 0.14), 0 2px 6px rgba(15, 23, 42, 0.05);
  --ink-1: #0f172a;
  --ink-2: #475569;
  --ink-3: #8c96a8;
  --accent: #2563eb;
  --accent-soft: #eff6ff;
  --up: #dc2626;
  --up-soft: #fef2f2;
  --up-border: #fecaca;
  --dn: #059669;
  --dn-soft: #ecfdf5;
  --dn-border: #a7f3d0;
  --warn: #b45309;
  --warn-soft: #fffbeb;
  --warn-border: #fde68a;
}
* { box-sizing: border-box; }
html, body {
  margin: 0;
  padding: 0;
  height: 100%;
  font: 14px/1.5 -apple-system, BlinkMacSystemFont, "PingFang SC", "Helvetica Neue", sans-serif;
  background: var(--canvas);
  color: var(--ink-1);
  -webkit-font-smoothing: antialiased;
}
body {
  display: flex;
  flex-direction: column;
  min-height: 100dvh;
}

/* Topbar */
.topbar {
  flex: 0 0 auto;
  background: var(--surface);
  border-bottom: 1px solid var(--border);
  z-index: 20;
}
.topbar-inner {
  width: 100%;
  max-width: 1480px;
  margin: 0 auto;
  padding: 9px 24px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
}
.brand-group { display: flex; align-items: center; gap: 10px; }
.back-link {
  display: inline-flex;
  align-items: center;
  height: 28px;
  padding: 0 8px;
  border-radius: 7px;
  color: var(--ink-2);
  text-decoration: none;
  font-size: 12.5px;
  font-weight: 500;
}
.back-link:hover { background: var(--canvas); color: var(--ink-1); }
.back-link[hidden] { display: none; }
h1 { margin: 0; font-size: 15px; font-weight: 700; letter-spacing: -0.01em; }
.live-stamp { font-size: 12px; color: var(--ink-3); font-variant-numeric: tabular-nums; }

.tabs {
  display: inline-flex;
  gap: 3px;
  padding: 3px;
  border-radius: 9px;
  background: var(--canvas);
}
.tab-btn {
  border: 0;
  background: transparent;
  color: var(--ink-2);
  padding: 4px 13px;
  border-radius: 7px;
  font: 500 12.5px/1.35 inherit;
  cursor: pointer;
  white-space: nowrap;
}
.tab-btn.is-active {
  background: var(--surface);
  color: var(--ink-1);
  font-weight: 600;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08);
}

.tool-group { display: flex; align-items: center; gap: 6px; }
.btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 29px;
  padding: 0 11px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--ink-2);
  font: 500 12px/1 inherit;
  cursor: pointer;
  white-space: nowrap;
}
.btn svg { width: 13px; height: 13px; flex-shrink: 0; }
.btn:hover { background: var(--surface-hover); color: var(--ink-1); }
.btn.primary { background: var(--ink-1); border-color: transparent; color: #fff; }
.btn.primary:hover { background: #1e293b; color: #fff; }
.btn:disabled { opacity: 0.45; cursor: default; }

/* Workspace */
.workspace {
  flex: 1 1 auto;
  width: 100%;
  max-width: 1480px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.panel { flex: 1 1 auto; min-height: 0; }
.panel[hidden] { display: none; }

/* 2-Column Financial Decision Cockpit */
.cockpit {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 296px;
  gap: 22px;
  height: 100%;
  padding: 14px 24px 16px;
  min-height: 0;
}
.cockpit-main {
  display: flex;
  flex-direction: column;
  gap: 11px;
  min-height: 0;
}
.cockpit-aside {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 2px 0 2px 18px;
  border-left: 1px solid var(--border);
  min-height: 0;
  overflow: hidden;
}

/* Quiet Level-0 Header Strip: Market Tone + Horizontal Peer Rank */
.tone-header {
  position: relative;
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 1px 2px;
  flex-wrap: wrap;
}
.tone-left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  flex: 1 1 360px;
}
.tone-tag {
  font-size: 11.5px;
  font-weight: 650;
  color: var(--accent);
  white-space: nowrap;
}
.tone-sep { color: #cbd5e1; }
.tone-sentence {
  font-size: 13px;
  font-weight: 460;
  color: var(--ink-2);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.tone-right {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
}
.peer-bar {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
  color: var(--ink-3);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.peer-sep { color: #cbd5e1; font-size: 11px; }
.peer-item { color: var(--ink-2); font-weight: 500; }
.text-link {
  border: 0;
  background: transparent;
  color: var(--ink-2);
  font: 500 12px/1 inherit;
  padding: 4px 6px;
  border-radius: 6px;
  cursor: pointer;
  white-space: nowrap;
}
.text-link:hover { background: rgba(15, 23, 42, 0.05); color: var(--ink-1); }

.brief-popover {
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  width: min(560px, 100%);
  max-height: 55vh;
  overflow: auto;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 16px 18px;
  box-shadow: var(--shadow-pop);
  font-size: 13px;
  line-height: 1.72;
  color: var(--ink-2);
  white-space: pre-wrap;
  z-index: 30;
}
.brief-popover[hidden] { display: none; }

/* Level 1 Focal Stage: 3 Parallel Elevated ETF Decision Columns */
.etf-stream {
  flex: 1 1 auto;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  min-height: 0;
  align-items: stretch;
}
.etf-card {
  display: flex;
  flex-direction: column;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 15px 16px 14px;
  box-shadow: var(--shadow-card);
  min-height: 0;
  overflow: hidden;
  border-top: 2px solid var(--border);
}
.etf-card.tone-go { border-top-color: var(--dn); }
.etf-card.tone-wait { border-top-color: #d97706; }
.etf-card.tone-stop { border-top-color: var(--up); }

/* 1. Card Header: Name + Peer Badge + Live Price */
.card-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
}
.card-titles { min-width: 0; }
.etf-name-row {
  display: flex;
  align-items: center;
  gap: 6px;
}
.etf-name {
  font-size: 14px;
  font-weight: 700;
  color: var(--ink-1);
  line-height: 1.25;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.etf-meta-row {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 2px;
}
.etf-code {
  font-size: 11.5px;
  font-weight: 500;
  color: var(--ink-3);
  font-variant-numeric: tabular-nums;
}
.rel-tag {
  font-size: 10.5px;
  font-weight: 600;
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--canvas);
  color: var(--ink-2);
}
.rel-tag.strong { background: var(--accent-soft); color: var(--accent); }
.rel-tag.weak { background: #f1f5f9; color: var(--ink-3); }

.card-quote {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  line-height: 1.2;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.quote-px { font-size: 17px; font-weight: 700; color: var(--ink-1); letter-spacing: -0.02em; }
.quote-chg { font-size: 12px; font-weight: 650; margin-top: 2px; }

/* 2. Decision Anchor: Semantic Stance Pill (only meaningful status icon!) + Hero Thesis */
.decision-head {
  margin-top: 11px;
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.stance-badge {
  align-self: flex-start;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 680;
  white-space: nowrap;
  border: 1px solid transparent;
}
.stance-badge svg { width: 12px; height: 12px; flex-shrink: 0; }
.stance-badge.go { background: var(--dn-soft); color: var(--dn); border-color: var(--dn-border); }
.stance-badge.wait { background: var(--warn-soft); color: var(--warn); border-color: var(--warn-border); }
.stance-badge.stop { background: var(--up-soft); color: var(--up); border-color: var(--up-border); }

.card-thesis {
  margin: 0;
  font-size: 15.5px;
  font-weight: 700;
  line-height: 1.42;
  color: var(--ink-1);
  letter-spacing: -0.012em;
  min-height: 44px;
}

/* 3. Interactive Intraday SVG Chart (Price + VWAP + Prev Close + Volume Bars) */
.chart-block {
  margin-top: 10px;
  padding: 8px 0 4px;
  border-top: 1px solid var(--border-subtle);
}
.chart-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  font-size: 11px;
  color: var(--ink-3);
  font-variant-numeric: tabular-nums;
  margin-bottom: 4px;
  min-height: 16px;
}
.chart-legend {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.lg-dot {
  display: inline-flex;
  align-items: center;
  gap: 3px;
}
.lg-line {
  display: inline-block;
  width: 10px;
  height: 2px;
  border-radius: 2px;
}
.lg-line.px-up { background: var(--up); }
.lg-line.px-dn { background: var(--dn); }
.lg-line.vwap { background: #d97706; }
.chart-readout {
  color: var(--ink-2);
  font-weight: 500;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.chart-svg-wrap {
  position: relative;
  width: 100%;
  height: 120px;
}
.chart-svg {
  display: block;
  width: 100%;
  height: 100%;
  cursor: crosshair;
  overflow: visible;
}
.chart-axis {
  display: flex;
  justify-content: space-between;
  font-size: 10px;
  color: var(--ink-3);
  font-variant-numeric: tabular-nums;
  margin-top: 2px;
}
.chart-empty {
  height: 120px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  color: var(--ink-3);
  background: var(--surface-hover);
  border-radius: 8px;
}

/* 4. Promoted 3-Column Key Metrics (Clear Decision Evidence, High Readability) */
.kpi-strip {
  margin-top: 8px;
  padding: 9px 0;
  border-top: 1px solid var(--border-subtle);
  border-bottom: 1px solid var(--border-subtle);
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
  font-variant-numeric: tabular-nums;
}
.kpi-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.kpi-k {
  font-size: 10.5px;
  font-weight: 550;
  color: var(--ink-3);
}
.kpi-v {
  font-size: 14px;
  font-weight: 700;
  color: var(--ink-1);
  line-height: 1.2;
}
.kpi-v.hot { color: var(--warn); }
.kpi-sub {
  font-size: 10.5px;
  font-weight: 500;
  color: var(--ink-3);
}

/* 5. Clean Typographic 3-Line Reasoning (Zero repetitive icons!) */
.reason-list {
  margin-top: 10px;
  display: flex;
  flex-direction: column;
  gap: 7px;
  flex: 1 1 auto;
}
.r-row {
  display: grid;
  grid-template-columns: 32px minmax(0, 1fr);
  gap: 8px;
  align-items: baseline;
}
.r-k {
  font-size: 11px;
  font-weight: 650;
  color: var(--ink-3);
}
.r-v {
  font-size: 12.5px;
  font-weight: 420;
  line-height: 1.46;
  color: var(--ink-2);
}

/* 6. Tight Action Condition Strip (No huge hollow gap!) */
.trigger-box {
  margin-top: 10px;
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--surface-hover);
  border-left: 2.5px solid var(--accent);
  font-size: 12.2px;
  line-height: 1.46;
  color: var(--ink-1);
  font-weight: 520;
}
.trigger-k {
  font-size: 11px;
  font-weight: 700;
  color: var(--accent);
  margin-right: 6px;
}

/* Right Recessed Aside */
.aside-sec { display: flex; flex-direction: column; min-height: 0; }
.aside-sec.grow { flex: 1 1 auto; }
.aside-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 9px;
}
.aside-title {
  margin: 0;
  font-size: 11.5px;
  font-weight: 680;
  color: var(--ink-3);
  letter-spacing: 0.04em;
}
.ov-matrix {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 4px 14px;
  padding-bottom: 13px;
  border-bottom: 1px solid var(--border);
}
.ov-line {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  padding: 2px 0;
}
.ov-n { color: var(--ink-2); }
.ov-v { font-weight: 560; }

.cat-list {
  flex: 1 1 auto;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
}
.cat-item { border-bottom: 1px solid var(--border-subtle); }
.cat-item:last-child { border-bottom: 0; }
.cat-item summary { list-style: none; padding: 9px 0; cursor: pointer; }
.cat-item summary::-webkit-details-marker { display: none; }
.cat-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  color: var(--ink-3);
  margin-bottom: 3px;
}
.dot { width: 5px; height: 5px; border-radius: 50%; background: var(--ink-3); flex-shrink: 0; }
.dot.high { background: var(--up); }
.dot.mid { background: #d97706; }
.cat-time { margin-left: auto; font-variant-numeric: tabular-nums; }
.cat-title { font-size: 12.5px; font-weight: 450; color: var(--ink-2); line-height: 1.46; }
.cat-item[open] .cat-title { color: var(--ink-1); font-weight: 560; }
.cat-detail { padding: 0 0 10px; font-size: 12px; line-height: 1.6; color: var(--ink-2); white-space: pre-wrap; }
.cat-inv { margin-top: 6px; color: var(--warn); font-size: 11.5px; }

.aside-foot {
  flex: 0 0 auto;
  padding-top: 10px;
  border-top: 1px solid var(--border);
  font-size: 11px;
  color: var(--ink-3);
  font-variant-numeric: tabular-nums;
  display: flex;
  justify-content: space-between;
}

/* Shared colors & badges */
.up { color: var(--up); }
.dn { color: var(--dn); }
.muted { color: var(--ink-3); }
.badge {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
  background: var(--canvas);
  color: var(--ink-2);
}
.badge.go { background: var(--dn-soft); color: var(--dn); }
.badge.stop { background: var(--up-soft); color: var(--up); }
.badge.wait { background: var(--warn-soft); color: var(--warn); }
.badge.blue { background: var(--accent-soft); color: var(--accent); }

/* Tab 2 & Tab 3 */
.scroll-page { height: 100%; overflow-y: auto; padding: 18px 24px 44px; }
.sheet {
  max-width: 1140px;
  margin: 0 auto 16px;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 16px 20px;
  box-shadow: var(--shadow-card);
}
.sec-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--border-subtle);
  margin-bottom: 8px;
  flex-wrap: wrap;
}
.sec-title { margin: 0; font-size: 14px; font-weight: 680; color: var(--ink-1); }
.sec-sub { font-size: 12px; color: var(--ink-3); }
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
.chip-btn.is-active { background: var(--accent-soft); border-color: transparent; color: var(--accent); font-weight: 600; }
.ev-row { border-bottom: 1px solid var(--border-subtle); }
.ev-row:last-child { border-bottom: 0; }
.ev-row summary { list-style: none; padding: 11px 2px; cursor: pointer; display: flex; flex-direction: column; gap: 5px; }
.ev-row summary::-webkit-details-marker { display: none; }
.ev-row summary:hover { background: var(--surface-hover); }
.ev-top { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.ev-time { margin-left: auto; font-size: 11.5px; color: var(--ink-3); font-variant-numeric: tabular-nums; }
.ev-headline { font-size: 13.5px; font-weight: 560; color: var(--ink-1); }
.ev-body { padding: 0 4px 13px; }
.ev-summary { margin: 4px 0 0; font-size: 13px; line-height: 1.7; color: var(--ink-2); white-space: pre-wrap; }
.ev-inv { margin-top: 8px; padding: 7px 11px; border-radius: 8px; background: var(--warn-soft); color: var(--warn); font-size: 12px; }
.ev-src { margin-top: 6px; font-size: 11px; color: var(--ink-3); }

.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: 12.5px; font-variant-numeric: tabular-nums; }
th, td { text-align: left; padding: 9px 10px; border-bottom: 1px solid var(--border-subtle); white-space: nowrap; }
td.wrap-col { white-space: normal; min-width: 240px; color: var(--ink-2); }
th { font-size: 11.5px; font-weight: 600; color: var(--ink-3); border-bottom: 1px solid var(--border); }
.empty-tip { padding: 16px 0; color: var(--ink-3); font-size: 12.5px; }

.toast-bar {
  position: fixed;
  left: 50%;
  bottom: 18px;
  transform: translateX(-50%);
  padding: 8px 16px;
  border-radius: 999px;
  background: var(--ink-1);
  color: #fff;
  font-size: 12.5px;
  font-weight: 500;
  box-shadow: var(--shadow-pop);
  z-index: 50;
}
.toast-bar[hidden] { display: none; }

@media (min-width: 1140px) and (min-height: 700px) {
  body { height: 100dvh; overflow: hidden; }
}
@media (max-width: 1139px) {
  .cockpit { grid-template-columns: 1fr; height: auto; padding: 14px; gap: 16px; }
  .cockpit-aside { border-left: 0; border-top: 1px solid var(--border); padding: 14px 0 0; overflow: visible; }
  .etf-stream { grid-template-columns: 1fr; }
  .card-thesis { min-height: 0; }
  .tone-sentence { white-space: normal; }
  .peer-bar { display: none; }
  .topbar-inner { padding: 9px 14px; }
}
"""


DASHBOARD_JS = """(() => {
  const BASE = document.documentElement.dataset.base || '';
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fmtPct = v => v == null ? '<span class="muted">—</span>' : `<span class="${Number(v) >= 0 ? 'up' : 'dn'}">${Number(v) >= 0 ? '+' : ''}${Number(v).toFixed(2)}%</span>`;

  const STATUS_ICONS = {
    go: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>',
    wait: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
    stop: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="m5.6 5.6 12.8 12.8"/></svg>',
  };

  let state = { ov: null, bt: null, tab: 'overview', onlyImportant: true, briefOpen: false };
  let toastTimer = null;

  function showToast(msg) {
    const el = document.getElementById('toast-bar');
    if (!el) return;
    el.textContent = msg;
    el.hidden = false;
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, 3200);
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

  function dedupEvents(items) {
    const kept = [];
    const grams = text => {
      const s = String(text || '').replace(/[\\s，。！？：；、,.!?:;“”"'（）()【】\\[\\]·\\-—]+/g, '');
      const set = new Set();
      for (let i = 0; i < Math.max(0, s.length - 1); i++) set.add(s.slice(i, i + 2));
      return set;
    };
    for (const item of items) {
      const g = grams((item.headline_verdict || '') + (item.news_title || '').slice(0, 24));
      let dup = false;
      for (const prev of kept) {
        const pg = prev._g;
        if (!g.size || !pg.size) continue;
        let inter = 0;
        for (const k of g) if (pg.has(k)) inter++;
        if (inter / Math.min(g.size, pg.size) >= 0.45) { dup = true; break; }
      }
      if (!dup) kept.push({ ...item, _g: g });
    }
    return kept;
  }

  function switchTab(next) {
    state.tab = next;
    state.briefOpen = false;
    const pop = document.getElementById('brief-popover');
    if (pop) pop.hidden = true;
    for (const btn of document.querySelectorAll('.tab-btn')) {
      btn.classList.toggle('is-active', btn.dataset.tab === next);
    }
    for (const p of document.querySelectorAll('.panel')) {
      p.hidden = p.dataset.panel !== next;
    }
  }

  function buildIntradayChartHtml(code, series) {
    const pts = series && Array.isArray(series.points) ? series.points : [];
    if (pts.length < 2) {
      return '<div class="chart-empty">暂无当日分时走势</div>';
    }
    const W = 320, H = 120;
    const priceTop = 8, priceBot = 86, volTop = 94, volBot = 118;
    const prevClose = Number(series.prev_close) || pts[0][1];
    const lastPt = pts[pts.length - 1];
    const isUp = lastPt[1] >= prevClose;
    const strokeHex = isUp ? '#dc2626' : '#059669';
    const gradId = 'g_' + code;

    let minP = prevClose, maxP = prevClose, maxVol = 1;
    for (const pt of pts) {
      if (pt[1] < minP) minP = pt[1];
      if (pt[1] > maxP) maxP = pt[1];
      if (pt[2] < minP) minP = pt[2];
      if (pt[2] > maxP) maxP = pt[2];
      if (pt[3] > maxVol) maxVol = pt[3];
    }
    const padP = Math.max((maxP - minP) * 0.14, prevClose * 0.004);
    minP -= padP;
    maxP += padP;
    const spanP = Math.max(maxP - minP, 1e-6);

    // Map across full 241-minute trading day so morning session occupies natural left half
    const totalSlots = Math.max(240, pts.length - 1);
    const xAt = i => (i / totalSlots) * W;
    const yAt = p => priceTop + ((maxP - p) / spanP) * (priceBot - priceTop);

    const priceCoords = pts.map((pt, i) => `${xAt(i).toFixed(1)},${yAt(pt[1]).toFixed(1)}`);
    const vwapCoords = pts.map((pt, i) => `${xAt(i).toFixed(1)},${yAt(pt[2]).toFixed(1)}`);
    const lastX = xAt(pts.length - 1);
    const lastY = yAt(lastPt[1]);
    const prevY = yAt(prevClose);
    const areaD = `M ${priceCoords[0]} L ${priceCoords.join(' L ')} L ${lastX.toFixed(1)},${priceBot} L 0,${priceBot} Z`;

    // Sample volume bars (~60 crisp bars max)
    const step = Math.max(1, Math.ceil(pts.length / 64));
    const barW = Math.max(1.6, Math.min(3.4, (W / totalSlots) * step * 0.72));
    const bars = [];
    for (let i = 0; i < pts.length; i += step) {
      let vSum = 0;
      for (let j = i; j < Math.min(pts.length, i + step); j++) vSum += pts[j][3];
      const vAvg = vSum / Math.min(step, pts.length - i);
      const bh = Math.max(1.5, (vAvg / maxVol) * (volBot - volTop));
      const prevPx = i > 0 ? pts[i - 1][1] : prevClose;
      const barColor = pts[i][1] >= prevPx ? 'rgba(220,38,38,0.30)' : 'rgba(5,150,105,0.30)';
      bars.push(`<rect x="${xAt(i).toFixed(1)}" y="${(volBot - bh).toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="0.8" fill="${barColor}"/>`);
    }

    const highPct = prevClose > 0 ? ((maxP - padP) / prevClose - 1) * 100 : 0;
    const lowPct = prevClose > 0 ? ((minP + padP) / prevClose - 1) * 100 : 0;

    return `<div class="chart-bar">
        <span class="chart-legend">
          <span class="lg-dot"><i class="lg-line ${isUp ? 'px-up' : 'px-dn'}"></i>现价</span>
          <span class="lg-dot"><i class="lg-line vwap"></i>均价</span>
        </span>
        <span class="chart-readout" data-readout="${esc(code)}">高 ${highPct >= 0 ? '+' : ''}${highPct.toFixed(1)}% · 低 ${lowPct >= 0 ? '+' : ''}${lowPct.toFixed(1)}%</span>
      </div>
      <div class="chart-svg-wrap">
        <svg class="chart-svg" data-chart-code="${esc(code)}" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-label="分时走势图">
          <defs>
            <linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="${strokeHex}" stop-opacity="0.14"/>
              <stop offset="100%" stop-color="${strokeHex}" stop-opacity="0.01"/>
            </linearGradient>
          </defs>
          <line x1="0" y1="${prevY.toFixed(1)}" x2="${W}" y2="${prevY.toFixed(1)}" stroke="#cbd5e1" stroke-width="1" stroke-dasharray="3 3"/>
          <path d="${areaD}" fill="url(#${gradId})"/>
          <polyline points="${vwapCoords.join(' ')}" fill="none" stroke="#d97706" stroke-width="1.25" stroke-dasharray="3 2.5" opacity="0.9"/>
          <polyline points="${priceCoords.join(' ')}" fill="none" stroke="${strokeHex}" stroke-width="1.75" stroke-linejoin="round" stroke-linecap="round"/>
          <circle cx="${lastX.toFixed(1)}" cy="${lastY.toFixed(1)}" r="3.2" fill="${strokeHex}" stroke="#ffffff" stroke-width="1.5"/>
          <g>${bars.join('')}</g>
          <line class="hover-line" x1="0" y1="0" x2="0" y2="${H}" stroke="#94a3b8" stroke-width="1" stroke-dasharray="2 2" visibility="hidden"/>
          <circle class="hover-dot" cx="0" cy="0" r="3.5" fill="${strokeHex}" stroke="#ffffff" stroke-width="1.5" visibility="hidden"/>
        </svg>
      </div>
      <div class="chart-axis">
        <span>09:30</span>
        <span>11:30 / 13:00</span>
        <span>15:00</span>
      </div>`;
  }

  function wireChartHover(intradayMap) {
    for (const svg of document.querySelectorAll('.chart-svg[data-chart-code]')) {
      const code = svg.dataset.chartCode;
      const series = intradayMap && intradayMap[code];
      const pts = series && Array.isArray(series.points) ? series.points : [];
      if (pts.length < 2) continue;
      const prevClose = Number(series.prev_close) || pts[0][1];
      const readout = document.querySelector(`[data-readout="${code}"]`);
      const defaultReadout = readout ? readout.textContent : '';
      const hLine = svg.querySelector('.hover-line');
      const hDot = svg.querySelector('.hover-dot');

      let minP = prevClose, maxP = prevClose;
      for (const pt of pts) {
        if (pt[1] < minP) minP = pt[1];
        if (pt[1] > maxP) maxP = pt[1];
        if (pt[2] < minP) minP = pt[2];
        if (pt[2] > maxP) maxP = pt[2];
      }
      const padP = Math.max((maxP - minP) * 0.14, prevClose * 0.004);
      minP -= padP;
      maxP += padP;
      const spanP = Math.max(maxP - minP, 1e-6);
      const totalSlots = Math.max(240, pts.length - 1);

      svg.addEventListener('pointermove', e => {
        const rect = svg.getBoundingClientRect();
        if (!rect.width) return;
        const frac = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
        const idx = Math.max(0, Math.min(pts.length - 1, Math.round(frac * totalSlots)));
        const pt = pts[idx];
        const x = (idx / totalSlots) * 320;
        const y = 8 + ((maxP - pt[1]) / spanP) * (86 - 8);
        if (hLine) {
          hLine.setAttribute('x1', x.toFixed(1));
          hLine.setAttribute('x2', x.toFixed(1));
          hLine.setAttribute('visibility', 'visible');
        }
        if (hDot) {
          hDot.setAttribute('cx', x.toFixed(1));
          hDot.setAttribute('cy', y.toFixed(1));
          hDot.setAttribute('visibility', 'visible');
        }
        if (readout) {
          const chg = prevClose > 0 ? ((pt[1] / prevClose - 1) * 100) : 0;
          readout.textContent = `${pt[0]} · 价 ${pt[1].toFixed(3)} (${chg >= 0 ? '+' : ''}${chg.toFixed(2)}%) · 均 ${pt[2].toFixed(3)}`;
        }
      });
      svg.addEventListener('pointerleave', () => {
        if (hLine) hLine.setAttribute('visibility', 'hidden');
        if (hDot) hDot.setAttribute('visibility', 'hidden');
        if (readout) readout.textContent = defaultReadout;
      });
    }
  }

  function buildFallbackJudgment(p, chk) {
    const verdict = chk ? chk.verdict : '观察';
    const crowded = Boolean(p.crowded);
    const low = Number(p.percentile_120d) <= 30;
    return {
      stance: verdict === '走通' ? '剧本走通' : (crowded ? '高位回避追高' : (low ? '等企稳低吸' : '观望等待')),
      stance_tone: verdict === '走通' ? 'go' : (crowded ? 'stop' : 'wait'),
      one_liner: crowded ? '短期涨幅偏大，谨防盘中兑现回撤。' : (low ? '已处低位区间，等待资金放量承接信号。' : '多空拉锯，缺乏明确催化，暂不动手。'),
      reason_news: '点击右上角「更新判断」结合最新快讯合成结论。',
      reason_odds: crowded ? '短期涨多位置偏拥挤，追高性价比差。' : (low ? '回调较深处于低位，向下赔率可控。' : '处于近半年中位区间。'),
      reason_tape: verdict === '走通' ? '放量站稳均价线上方，资金承接积极。' : '压在均价下方偏弱震荡，暂无接力。',
      next_trigger: '等放量重新站稳分时均价上方再考虑。',
    };
  }

  function renderFullEventRow(a) {
    const timeStr = (a.published_at || '').slice(5, 16) || '';
    return `<details class="ev-row">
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
    document.getElementById('live-stamp').textContent = stamp;

    const latestCheckByEtf = new Map();
    for (const c of (ov.intraday_checks || [])) {
      if (!latestCheckByEtf.has(c.etf_code)) latestCheckByEtf.set(c.etf_code, c);
    }
    const judgmentByEtf = new Map();
    for (const j of (ov.judgments || [])) {
      judgmentByEtf.set(j.etf_code, j);
    }

    // 1. Tone + Horizontal Peer Comparison Bar
    const latestBrief = (ov.briefs || [])[0];
    const firstJ = (ov.judgments || [])[0];
    const toneText = (firstJ && firstJ.market_tone)
      || (latestBrief ? (latestBrief.body_md || '').split('\\n')[0].slice(0, 72) : '点击右上角「更新判断」合成今日结论。');
    document.getElementById('tone-tag').textContent = ov.market.session || '观察中';
    document.getElementById('tone-sentence').textContent = toneText;

    const ranked = [...(ov.market.etf_positions || [])]
      .filter(p => p.chg_pct != null)
      .sort((a, b) => Number(b.chg_pct) - Number(a.chg_pct));
    const shortName = name => String(name || '').replace(/ETF.*$/, '');
    document.getElementById('peer-bar').innerHTML = ranked.length
      ? '<span>强弱</span>' + ranked.map((p, i) =>
          `<span class="peer-item">${esc(shortName(p.name))} ${fmtPct(p.chg_pct)}</span>${i < ranked.length - 1 ? '<span class="peer-sep">›</span>' : ''}`
        ).join('')
      : '';

    const briefBtn = document.getElementById('tone-brief-btn');
    const briefPop = document.getElementById('brief-popover');
    if (latestBrief && latestBrief.body_md) {
      briefBtn.hidden = false;
      briefBtn.textContent = state.briefOpen ? '收起简报 ▴' : '盘前简报 ▾';
      briefPop.textContent = latestBrief.body_md;
      briefPop.hidden = !state.briefOpen;
    } else {
      briefBtn.hidden = true;
      briefPop.hidden = true;
    }

    // 2. 3 Elevated Vertical ETF Decision Cards with Live Intraday Charts + Promoted KPIs
    const intradayMap = ov.market.intraday_series || {};
    document.getElementById('etf-stream').innerHTML = (ov.market.etf_positions || []).map(p => {
      const chk = latestCheckByEtf.get(p.code);
      const j = judgmentByEtf.get(p.code) || buildFallbackJudgment(p, chk);
      const cls = toneClass(j.stance_tone);
      const stanceIco = STATUS_ICONS[cls] || STATUS_ICONS.wait;
      const vwapDiff = p.live_vwap_diff_pct != null ? p.live_vwap_diff_pct : (chk ? chk.vwap_diff_pct : null);
      const volRatio = p.live_vol_ratio != null ? p.live_vol_ratio : (chk ? chk.vol_ratio : null);
      const posHint = p.crowded ? '高位拥挤' : (Number(p.percentile_120d) <= 30 ? `低位 ${p.percentile_120d}%` : `分位 ${p.percentile_120d}%`);
      const volHint = volRatio != null ? (volRatio >= 1.5 ? '显著放量' : (volRatio >= 1.15 ? '温和放量' : '量能偏平')) : '—';
      const vwapHint = vwapDiff != null ? (vwapDiff >= 0 ? '站上均价' : '均价下方') : '—';
      const relBadge = p.day_rank === 1
        ? '<span class="rel-tag strong">今日偏强</span>'
        : p.day_rank === 3
          ? '<span class="rel-tag weak">今日偏弱</span>'
          : '';

      return `<article class="etf-card tone-${cls}">
        <div class="card-top">
          <div class="card-titles">
            <div class="etf-name-row">
              <span class="etf-name">${esc(p.name)}</span>
            </div>
            <div class="etf-meta-row">
              <span class="etf-code">${esc(p.code)}</span>
              ${relBadge}
            </div>
          </div>
          <div class="card-quote">
            <span class="quote-px">${esc(Number(p.price).toFixed(3))}</span>
            <span class="quote-chg">${fmtPct(p.chg_pct)}</span>
          </div>
        </div>

        <div class="decision-head">
          <span class="stance-badge ${cls}">${stanceIco}${esc(j.stance)}</span>
          <p class="card-thesis">${esc(j.one_liner)}</p>
        </div>

        <div class="chart-block">
          ${buildIntradayChartHtml(p.code, intradayMap[p.code])}
        </div>

        <div class="kpi-strip">
          <div class="kpi-cell">
            <span class="kpi-k">10日表现</span>
            <span class="kpi-v">${fmtPct(p.ret_10d_pct)}</span>
            <span class="kpi-sub">${esc(posHint)}</span>
          </div>
          <div class="kpi-cell">
            <span class="kpi-k">均价偏离</span>
            <span class="kpi-v">${fmtPct(vwapDiff)}</span>
            <span class="kpi-sub">${esc(vwapHint)}</span>
          </div>
          <div class="kpi-cell">
            <span class="kpi-k">实时量比</span>
            <span class="kpi-v ${volRatio != null && volRatio >= 1.5 ? 'hot' : ''}">${volRatio != null ? esc(Number(volRatio).toFixed(2)) + 'x' : '—'}</span>
            <span class="kpi-sub">${esc(volHint)}</span>
          </div>
        </div>

        <div class="reason-list">
          <div class="r-row"><span class="r-k">消息</span><span class="r-v">${esc(j.reason_news)}</span></div>
          <div class="r-row"><span class="r-k">赔率</span><span class="r-v">${esc(j.reason_odds)}</span></div>
          <div class="r-row"><span class="r-k">盘面</span><span class="r-v">${esc(j.reason_tape)}</span></div>
        </div>

        <div class="trigger-box"><span class="trigger-k">下一步</span>${esc(j.next_trigger)}</div>
      </article>`;
    }).join('');

    wireChartHover(intradayMap);

    // 3. Right Recessed Aside
    document.getElementById('ov-matrix').innerHTML = (ov.market.overseas_quotes || []).map(q =>
      `<div class="ov-line"><span class="ov-n">${esc(q.name)}</span><span class="ov-v">${fmtPct(q.chg_pct)}</span></div>`
    ).join('');

    const allEvents = ov.analyses || [];
    const importantEvents = allEvents.filter(a => a.severity === '高' || a.severity === '中');
    const dedupedAside = dedupEvents(importantEvents.length ? importantEvents : allEvents).slice(0, 4);
    document.getElementById('cat-list').innerHTML = dedupedAside.length
      ? dedupedAside.map(a => {
          const dotCls = a.severity === '高' ? 'high' : (a.severity === '中' ? 'mid' : '');
          const t = (a.published_at || '').slice(11, 16) || (a.published_at || '').slice(5, 10);
          return `<details class="cat-item">
            <summary>
              <div class="cat-meta">
                <span class="dot ${dotCls}"></span>
                <span>${esc(a.event_stage || '动态')}</span>
                <span class="cat-time">${esc(t)}</span>
              </div>
              <div class="cat-title">${esc(a.headline_verdict || a.news_title)}</div>
            </summary>
            <div class="cat-detail">${esc(a.summary_md || a.news_summary || '')}${a.invalidation_rule ? `<div class="cat-inv">证伪：${esc(a.invalidation_rule)}</div>` : ''}</div>
          </details>`;
        }).join('')
      : '<div class="empty-tip">近期暂无高重要度催化</div>';

    const jTime = firstJ && firstJ.checkpoint ? firstJ.checkpoint : '—';
    document.getElementById('aside-foot').innerHTML =
      `<span>判断 ${esc(jTime)}</span><span>监测 ${esc(ov.stats.total_news)} · AI ${esc(ov.stats.ai_calls_today)}</span>`;

    // 4. Tab 2: Events
    const shownEvents = dedupEvents(state.onlyImportant ? importantEvents : allEvents);
    document.getElementById('events-count').textContent = `去重后 ${shownEvents.length} 条`;
    document.getElementById('all-events').innerHTML = shownEvents.length
      ? shownEvents.map(a => renderFullEventRow(a)).join('')
      : '<div class="empty-tip">当前筛选条件下暂无事件，可切换「全部」查看。</div>';

    // 5. Tab 3: History & Review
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
        showToast('已结合最新分时与事件刷新 3 只基金综合判断');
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
  document.getElementById('tone-brief-btn')?.addEventListener('click', e => {
    e.stopPropagation();
    state.briefOpen = !state.briefOpen;
    renderAll();
  });
  document.addEventListener('click', e => {
    if (!state.briefOpen) return;
    const pop = document.getElementById('brief-popover');
    const btn = document.getElementById('tone-brief-btn');
    if (pop && !pop.contains(e.target) && e.target !== btn) {
      state.briefOpen = false;
      renderAll();
    }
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
      <button type="button" class="btn" id="btn-refresh" aria-label="刷新"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><path d="M21 3v6h-6"/></svg></button>
    </div>
  </div>
</header>

<main class="workspace">
  <section class="panel" data-panel="overview">
    <div class="cockpit">
      <div class="cockpit-main">
        <div class="tone-header">
          <div class="tone-left">
            <span class="tone-tag" id="tone-tag">观察中</span>
            <span class="tone-sep">·</span>
            <span class="tone-sentence" id="tone-sentence">正在读取最新综合判断…</span>
          </div>
          <div class="tone-right">
            <div class="peer-bar" id="peer-bar"></div>
            <button type="button" class="text-link" id="tone-brief-btn" hidden>盘前简报 ▾</button>
          </div>
          <div class="brief-popover" id="brief-popover" hidden></div>
        </div>
        <div class="etf-stream" id="etf-stream"></div>
      </div>

      <aside class="cockpit-aside">
        <section class="aside-sec">
          <div class="aside-head">
            <h2 class="aside-title">海外映射</h2>
          </div>
          <div class="ov-matrix" id="ov-matrix"></div>
        </section>

        <section class="aside-sec grow">
          <div class="aside-head">
            <h2 class="aside-title">精选催化</h2>
            <button type="button" class="text-link" id="goto-events">全部 →</button>
          </div>
          <div class="cat-list" id="cat-list"></div>
        </section>

        <div class="aside-foot" id="aside-foot"></div>
      </aside>
    </div>
  </section>

  <section class="panel" data-panel="events" hidden>
    <div class="scroll-page">
      <div class="sheet">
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
        <div id="all-events"></div>
      </div>
    </div>
  </section>

  <section class="panel" data-panel="history" hidden>
    <div class="scroll-page">
      <div class="sheet">
        <div class="sec-head">
          <h2 class="sec-title">3 年历史同类事件统计</h2>
          <span class="sec-sub">上市不满 3 年自动衔接底层代理标的</span>
        </div>
        <div class="table-wrap" id="backtest-wrap"></div>
      </div>

      <div class="sheet">
        <div class="sec-head">
          <h2 class="sec-title">盘中验证历史（09:35 / 10:00 / 14:40）</h2>
          <span class="sec-sub">结合开盘跳空、均价线与量比判定</span>
        </div>
        <div class="table-wrap" id="checks-wrap"></div>
      </div>

      <div class="sheet">
        <div class="sec-head">
          <h2 class="sec-title">赛后复盘账本</h2>
          <span class="sec-sub">盘后自动回填 T+1 / T+3 / T+5 真实收益</span>
        </div>
        <div class="table-wrap" id="reviews-wrap"></div>
      </div>
    </div>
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
                        "market": engine.snapshot_market(include_intraday=True),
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
