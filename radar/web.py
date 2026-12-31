from __future__ import annotations

import json
import logging
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import points
from .service import RadarEngine

log = logging.getLogger("ashare_radar.web")


DASHBOARD_CSS = """:root {
  color-scheme: light;
  --canvas: #fcfcfd;
  --surface: #fff;
  --surface-hover: #f7f7f8;
  --border: #e4e4e8;
  --border-subtle: #ebebed;
  --shadow-board: 0 12px 40px #2020230b;
  --shadow-pop: 0 8px 30px #20202326;
  --ink-1: #1c1c1d;
  --ink-2: #404044;
  --ink-3: #606065;
  --accent: #242426;
  --accent-soft: #e9e9ec;
  --up: #dd263f;
  --up-soft: #ff284b15;
  --dn: #00835a;
  --dn-soft: #00bd7d19;
  --warn: #925011;
  --warn-soft: #fff5de;
  --graphite: #29292c;
  --rise-line: #ff344e;
  --fall-line: #00aa75;
  --mean-line: #78787e;
  --frost: .52;
  --glint: inset 0 1px 1px #fff, inset 1px 0 1px #ffffffbc, inset -1px 0 1px #ffffff91,
    inset 0 -1px 1px #ffffffed;
  --lens-shadow: 0 0 0 .5px #25252a18, 0 2px 3px #2222290d, 0 6px 14px -6px #18182123;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  background: var(--canvas);
  color: var(--ink-1);
  font: 14px/1.5 -apple-system, BlinkMacSystemFont, "PingFang SC", "Helvetica Neue", sans-serif;
  -webkit-font-smoothing: antialiased;
  font-variant-numeric: tabular-nums;
}
h1, h2, p { margin: 0; }
button, summary { cursor: pointer; }
button {
  border: none;
  color: inherit;
  background: transparent;
  font: inherit;
  padding: 0;
}
[hidden] { display: none !important; }
button:disabled { opacity: .6; cursor: default; }
button:focus-visible, summary:focus-visible, a:focus-visible { outline: 2px solid #343436; outline-offset: 2px; }

/* A bright, flat reading area with a soft silver underlay behind the controls. */
.workspace {
  --rail: clamp(212px, 16.5vw, 256px);
  --edge: clamp(24px, 3vw, 52px);
  --inset: clamp(10px, 1vw, 15px);
  display: grid;
  grid-template-columns: var(--rail) minmax(0, 1fr);
  grid-template-rows: auto auto 1fr;
  min-height: 100dvh;
  max-width: 1640px;
  margin: 0 auto;
  position: relative;
  isolation: isolate;
  background:
    radial-gradient(ellipse 72% 50% at 75% 5%, #fff 32%, transparent 92%),
    radial-gradient(ellipse 65% 38% at 53% 72%, #e0e1e83b, transparent 96%),
    linear-gradient(140deg, #f5f5f7, #fff 44%, #f8f8fa 78%, #fefefe);
}
.workspace::before {
  content: "";
  position: absolute;
  inset: 0 auto 0 0;
  width: var(--rail);
  z-index: -1;
  background:
    radial-gradient(ellipse 116% 62% at 0 8%, #fff, transparent 95%),
    linear-gradient(147deg, #f0f0f390 12%, #e3e4e989 46%, #fff8 76%, #e3e4e95e);
  border-right: 1px solid #e8e8ec;
  box-shadow: inset -1px 0 1px #fff, 2px 0 12px #22223203;
  -webkit-backdrop-filter: blur(32px) saturate(0);
  backdrop-filter: blur(32px) saturate(0);
}
.brand-group, .tabs, .btn, .back-link, .section-head, .ov-line, .event-stats, .chart-title, .quote {
  display: flex;
  align-items: center;
}
.brand-group { grid-area: 1/1; gap: 7px; padding: 0 calc(var(--inset) + 10px); }
.radar-mark { width: 24px; height: 24px; color: var(--accent); }
h1 { font-size: 18px; letter-spacing: -.5px; font-weight: 730; }
.back-link { width: 23px; height: 36px; margin-left: -9px; color: var(--ink-2); }
.back-link svg { width: 20px; }
.brand-group { min-height: 76px; }
.actions { position: relative; margin-left: auto; z-index: 6; }
.actions summary, .dismiss {
  display: grid;
  place-items: center;
  list-style: none;
  color: var(--ink-3);
  border-radius: 50%;
  width: 30px;
  height: 30px;
}
.actions summary::-webkit-details-marker, .insight summary::-webkit-details-marker { display: none; }
.actions[open] summary, .actions summary:hover, .dismiss:hover, .actions-list button:hover { background: #2727300d; color: var(--ink-1); }
.actions-list, .evidence {
  position: absolute;
  background: var(--surface);
  box-shadow: 0 0 0 .5px #21212820, 0 6px 15px -9px #15151c2b, 0 18px 42px -12px #15151c29;
  border-radius: 17px;
}
.actions-list { right: 0; top: calc(100% + 5px); width: 144px; padding: 6px; }
.actions-list button { display: block; width: 100%; border-radius: 11px; text-align: left; padding: 8px 12px; font-size: 13px; }
.live-stamp { color: var(--ink-3); font-size: 11.5px; }
.btn {
  padding: 6px 13px;
  border-radius: 99px;
  background: var(--surface);
  box-shadow: var(--glint), var(--lens-shadow);
  font-size: 13px;
  font-weight: 550;
}
.btn:hover { background: var(--surface-hover); }
.btn:active, .watch-row:active { transform: scale(.985); }

/* Watchlist */
.watch { grid-area: 2/1; padding: 10px var(--inset) 0; }
.section-head { justify-content: space-between; gap: 10px; min-height: 26px; margin: 0 2px 12px; }
.section-head h2 { font-size: 16px; font-weight: 680; }
.watch .section-head, .markets .section-head { margin: 0 11px 10px; }
.watch .section-head h2, .markets .section-head h2 { font-size: 14px; color: var(--ink-2); }
.etf-stream { display: grid; gap: 5px; }
.watch-row {
  display: grid;
  grid-template-columns: minmax(0,1fr) auto;
  justify-items: start;
  align-items: baseline;
  gap: 4px 6px;
  border-radius: 15px;
  padding: 12px 11px;
  font-size: 13px;
  font-variant-numeric: tabular-nums;
  text-align: left;
  transition: background-color .18s;
}
.watch-row:hover { background-color: #ffffff57; }
.watch-row[aria-pressed="true"] {
  --rim: 1.8px;
  background:
    radial-gradient(ellipse 75% 150% at -5% -15%, #fff 0%, transparent 76%),
    radial-gradient(ellipse 85% 110% at 104% 108%, #fff9, transparent 80%),
    linear-gradient(131deg, #ffffff6b 10%, #fff2 41%, #ffffff80 60%, #fff2 83%);
  box-shadow: var(--glint), inset 0 3px 5px #ffffffce, inset 0 -3px 6px #ffffff7d,
    inset 0 -6px 12px -8px #50505b22, 0 0 0 .5px #2121281a, 0 3px 5px -2px #15151c19,
    0 10px 22px -10px #15151c30;
}
.watch-name { overflow-wrap: anywhere; font-size: 15px; font-weight: 650; }
.watch-row[aria-pressed="true"] .watch-name { font-weight: 720; }
.watch-price { font-size: 15px; font-weight: 600; }
.watch-row > :nth-child(even) { justify-self: end; }
.instrument small { font-size: 12px; color: var(--ink-3); margin-left: 4px; font-weight: 450; letter-spacing: .03em; }
.signal { font-size: 12.5px; overflow-wrap: anywhere; display: inline-flex; align-items: center; gap: 6px; font-weight: 600; color: var(--ink-2); }
.signal::before { flex-shrink: 0; content: ""; width: 6px; height: 6px; border-radius: 50%; background: #ff920c; }
.signal.go::before { background: var(--fall-line); }
.signal.stop::before { background: var(--rise-line); }
.markets { grid-area: 3/1; display: flex; flex-direction: column; padding: 0 var(--inset) 18px; margin-top: 18px; }
.markets .section-head { border-top: 1px solid #55555b22; padding-top: 20px; margin-bottom: 9px; }
.ov-matrix { margin: 0 11px; }
.ov-line { justify-content: space-between; padding: 7px 0; gap: 6px; font-size: 13px; color: var(--ink-2); }
.ov-line > :last-child { font-weight: 550; }
.event-stats { margin: 12px 0 0; gap: 16px; color: var(--ink-3); font-size: 12px; }

/* Security detail */
.panel { grid-area: 1/2/4/3; padding: 22px var(--edge) 30px; min-width: 0; }
/* Each strip has a translucent center and a narrow, directional rim. */
.cat-item, .market-outlook {
  background:
    linear-gradient(117deg, #ffffff80, #fff1 19%, transparent 34%, #fff5 53%, transparent 71%, #fff4),
    radial-gradient(ellipse 55% 84% at 90% 7%, #ffffff93, transparent 90%),
    linear-gradient(179deg, #ffffff47, #ffffff04 55%, #ffffff22),
    rgb(255 255 255 / var(--frost));
  box-shadow: var(--glint), inset 0 3px 3px -1px #ffffff99, inset 0 -2px 3px #ffffff8c,
    inset 0 -6px 9px -6px #27272918,
    0 0 0 .5px #26262d19, 0 1px 2px #22222a08, 0 5px 12px -7px #17172123;
}
.watch-row[aria-pressed="true"], .cat-item, .market-outlook {
  position: relative;
  -webkit-backdrop-filter: blur(16px) saturate(.3);
  backdrop-filter: blur(16px) saturate(.3);
}
@supports (mask-composite: exclude) or (-webkit-mask-composite: xor) {
  .watch-row[aria-pressed="true"]::before, .cat-item::before,
  .market-outlook::before {
    content: "";
    position: absolute;
    inset: 0;
    border-radius: inherit;
    padding: var(--rim, 1.5px);
    pointer-events: none;
    background: linear-gradient(125deg, #fff 9%, #ffffff54 20%, #64647020 34%,
      #ffffffdb 53%, #fff2 66%, #6767761a 82%, #fff 94%);
    -webkit-mask: linear-gradient(#fff 0 0) content-box, linear-gradient(#fff 0 0);
    -webkit-mask-composite: xor;
    mask: linear-gradient(#fff 0 0) content-box, linear-gradient(#fff 0 0);
    mask-composite: exclude;
  }
}
.focus-pane {
  display: grid;
  grid-template-columns: minmax(230px, 32fr) minmax(0, 68fr);
  gap: clamp(24px, 2.4vw, 40px);
  align-items: center;
  padding: 18px 2px 28px;
  border-bottom: 1px solid var(--border);
}

.instrument { min-width: 0; overflow-wrap: anywhere; }
.instrument h2 { font-size: clamp(18px, 1.55vw, 25px); font-weight: 680; letter-spacing: -.02em; }
.instrument small { display: inline-block; vertical-align: middle; }
.quote { margin-top: 6px; gap: 11px; font-size: 16px; font-weight: 550; align-items: baseline; }
.quote b { font-size: 25px; letter-spacing: -.02em; font-weight: 620; }
.verdict { margin-top: 22px; }
.judged { font-size: 12px; color: var(--ink-3); }
.stance { margin: 3px 0 8px; font-size: clamp(32px, 3vw, 48px); line-height: 1.25; font-weight: 730; letter-spacing: -.04em; }
.verdict p { color: var(--ink-2); line-height: 1.65; font-size: 15px; text-wrap: pretty; }

/* Overview fits the elapsed session. Details keeps the full trading day and VWAP. */
.chart-block { min-width: 0; position: relative; }
.trend { --price-gutter: 54px; min-width: 0; font-size: 12px; color: var(--ink-3); }
.chart-title { padding-right: 80px; min-height: 26px; }
.readout { font-variant-numeric: tabular-nums; color: var(--ink-2); }
.readout .avg-key { display: inline-block; color: var(--ink-3); }
.readout .avg-key::before { content: ""; display: inline-block; width: 13px; border-top: 1.5px dashed var(--mean-line); margin: 0 6px 3px 12px; }
.chart-empty { text-align: center; padding: 35px 0; }
.graph {
  color: var(--graphite);
  position: relative;
  margin: 12px var(--price-gutter) 4px 2px;
  height: clamp(166px, 14.25vw, 236px);
  touch-action: pan-y;
  cursor: crosshair;
}
.graph.detailed { margin-bottom: 9px; }
.graph.rise { color: var(--rise-line); }
.graph.fall { color: var(--fall-line); }
.minute-picker { position: absolute; inset: 0; margin: 0; width: 100%; height: 100%; opacity: 0; pointer-events: none; }
.graph:has(.minute-picker:focus-visible) { outline: 2px solid var(--ink-3); outline-offset: 5px; }
.chart-svg { width: 100%; height: 100%; display: block; overflow: visible; }
.price-line, .average, .guide { fill: none; vector-effect: non-scaling-stroke; }
.price-line { stroke: currentColor; stroke-width: 1.75; stroke-linejoin: round; stroke-linecap: round; }
.average { stroke: var(--mean-line); stroke-width: 1.4; stroke-dasharray: 5 4; }
.guide { stroke: #24243218; stroke-dasharray: 3 4; }
.volumes { stroke: #9999a2; opacity: .69; stroke-width: var(--bar-width); }
.volumes .rise { stroke: var(--rise-line); }
.volumes .fall { stroke: var(--fall-line); }
.price-axis {
  position: absolute;
  top: 0;
  right: calc(-1 * var(--price-gutter));
  height: 100%;
  width: var(--price-gutter);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  pointer-events: none;
}
.price-axis span {
  position: absolute;
  right: 0;
  padding: 0 5px;
  transform: translateY(-50%);
  line-height: 18px;
  color: var(--ink-3);
}
.price-axis .point-price {
  top: var(--point-y);
  font-weight: 650;
  background: var(--accent-soft);
  color: var(--graphite);
  border-radius: 5px;
}
.rise .point-price { background: var(--up-soft); color: var(--up); }
.fall .point-price { background: var(--dn-soft); color: var(--dn); }
.marker, .crosshair, .price-link { position: absolute; left: var(--point-x); pointer-events: none; }
.price-link { top: var(--point-y); right: -6px; border-top: 1px dashed currentColor; opacity: .38; }
.marker {
  top: var(--point-y);
  background: currentColor;
  width: 9px;
  height: 9px;
  border: 1.5px solid #fff;
  border-radius: 50%;
  transform: translate(-50%, -50%);
  box-shadow: 0 0 0 3px color-mix(in srgb, currentColor 11%, transparent);
}
.crosshair { inset-block: 0; border-left: 1px dashed #55555a9c; }
.detailed + .time-axis { margin-right: var(--price-gutter); }
.time-axis { display: flex; justify-content: space-between; font-size: 11px; }

/* Keep related news alongside the analysis on landscape displays. */
.panel {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.12fr);
  align-content: start;
  column-gap: clamp(18px, 2vw, 32px);
}
#security { display: contents; }
#market-flow { grid-column:1/-1; border-bottom:1px solid var(--border); padding:0 0 14px; margin-bottom:6px;
  color:var(--ink-2); line-height:1.65; font-size:13px; font-variant-numeric:tabular-nums; }
#market-flow summary { cursor:pointer; }
#market-flow > summary { display:flex; align-items:baseline; flex-wrap:wrap; gap:4px 18px; list-style:none; }
#market-flow > summary::-webkit-details-marker { display:none; }
#market-flow > summary::after { content:'查看全局 ›'; margin-left:auto; color:var(--ink-3); font-size:12px; }
#market-flow[open] > summary::after { content:'收起'; }
#market-flow strong { font-weight:680; font-size:16px; color:var(--ink-1); }
#flow-brief { color:var(--ink-3); font-size:12px; }
#flow-metrics { margin:16px 0; }
#periods { margin:14px 0 8px; }
#periods section > small { display:block; padding-top:8px; }
#outlook-region { padding-top:6px; }
#opportunity-grid { padding:6px 0 16px; }
#opportunity-grid b { color:var(--ink-1); }
#agenda-list a { color:var(--ink-2); text-underline-offset:3px; }
#agenda { padding-bottom:18px; }
.flow-columns { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr)); gap:10px 28px; }
#market-flow h3 { font-size:14px; margin:0; }
#market-flow p { margin:0; padding:9px 0; border-bottom:1px solid var(--border-subtle); overflow-wrap:anywhere; }
#market-flow small { color:var(--ink-3); font-size:12px; }
#market-flow details { margin:12px 0 0; }
#flow-industries { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(245px,100%),1fr)); gap:0 20px; }
#flow-industries b { margin-right:12px; }
#flow-industries em { float:right; font-style:normal; color:var(--ink-3); }

#directions { grid-column: 1/-1; font-size: 13px; padding-top: 14px; color: var(--ink-2); }
#directions summary { cursor: pointer; line-height: 1.8; }
#directions strong { color: var(--ink-1); font-size: 14px; margin-right: 14px; }
#direction-list { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(280px,100%),1fr)); gap: 8px 24px; }
#direction-list p { border-top: 1px solid var(--border); margin: 0; padding: 9px 0; line-height: 1.7; }
#directions small { color: var(--ink-3); font-size: 12px; }
.focus-pane { grid-column: 1/-1; }
.research, .feed { min-width: 0; margin-top: 22px; }
.research.expanded { grid-column: 1/-1; }
.research .section-head, .feed .section-head { min-height: 36px; }
.tabs { gap: clamp(14px, 1.6vw, 25px); }
.tab-btn { position: relative; font-weight: 550; color: var(--ink-3); padding: 6px 0; font-size: 16px; }
.tab-btn.is-active, .tab-btn:hover { color: var(--ink-1); }
.tab-btn.is-active { font-weight: 680; }
.tab-btn.is-active::after {
  content: "";
  position: absolute;
  bottom: 0;
  height: 2px;
  inset-inline: 0;
  border-radius: 1px;
  background: currentColor;
}
.insight { border-bottom: 1px solid var(--border-subtle); }
.insight:last-child { border: none; }
.insight summary {
  display: flex;
  align-items: baseline;
  gap: 14px;
  list-style: none;
  padding: 14px 2px;
  font-weight: 560;
  line-height: 1.65;
  overflow-wrap: anywhere;
}
.insight time { min-width: 42px; font-size: 12px; font-weight: 450; color: var(--ink-3); flex: none; }
.insight summary::after, .stance::after {
  content: "";
  flex: none;
  width: 6px;
  height: 6px;
  border: solid #88888e;
  border-width: 0 1.5px 1.5px 0;
  transform: translateY(-2px) rotate(45deg);
}
.insight summary::after { margin-left: auto; margin-right: 5px; }
.insight[open] summary::after, .stance[aria-expanded="true"]::after { transform: translateY(1px) rotate(225deg); }
.insight p { padding: 0 12px 14px 58px; line-height: 1.75; color: var(--ink-2); font-size: 13px; overflow-wrap: anywhere; }
.insight:not([open]) summary > span {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
}
.insight[open] summary { padding-bottom: 5px; }
.insight summary:hover, .stance:hover { color: var(--ink-2); }
.insight .outcome { margin-left: 14px; color: var(--ink-3); font-size: 12px; font-weight: 450; }
.reason-host { position: relative; width: fit-content; max-width: 100%; }
.stance { display: flex; text-align: left; align-items: center; gap: 14px; }
.stance::after { width: 9px; height: 9px; border-width: 0 2px 2px 0; }
.evidence {
  top: calc(100% + 8px);
  left: -8px;
  z-index: 4;
  width: min(376px, 100vw - 32px);
  padding: 13px 18px 16px;
  font-size: 13.5px;
  line-height: 1.65;
  overflow-wrap: anywhere;
}
.evidence::before { content: ""; position: absolute; inset: -9px 0 auto; height: 10px; }
.evidence .section-head { margin: 0 -6px 7px 0; }
.evidence .section-head h2 { font-size: 15px; }
.evidence .judged { margin-right: auto; font-weight: 450; }
.dismiss { font-size: 20px; line-height: 1; }
.r-item, .trigger-line { display: grid; gap: 12px; grid-template-columns: 42px minmax(0,1fr); padding-block: 5px; }
.r-item > :first-child { color: var(--ink-3); }
.trigger-line { border-top: 1px solid var(--border); margin-top: 9px; padding: 12px 0 0; font-weight: 560; }
#cat-list { display: grid; grid-template-columns: minmax(0, 1fr); gap: 7px; }
.cat-item { border-radius: 13px; }
.metrics { font-size: 12px; color: var(--ink-2); }
.metrics summary {
  position: absolute;
  right: 0;
  top: 0;
  min-height: 26px;
  display: flex;
  gap: 8px;
  align-items: center;
  list-style: none;
  padding: 0 3px;
}
.metrics summary::-webkit-details-marker { display: none; }
.metrics div { display: flex; gap: 6px 22px; flex-wrap: wrap; margin-top: 12px; }
.metrics span { white-space: nowrap; }
.text-link { color: var(--accent); font-size: 13px; font-weight: 530; min-height: 26px; }
.text-link span { padding-left: 2px; font-size: 17px; vertical-align: -1px; }
.cat-item { min-width: 0; }
.cat-item summary { display: grid; overflow-wrap: anywhere; padding-inline: 17px; list-style: none; grid-template-columns: minmax(0,1fr) auto auto; gap: 10px; padding-block: 14px; font-size: 14px; align-items: center; }
.cat-item summary::-webkit-details-marker { display: none; }
.metrics summary::after, .cat-item summary::after { content: ""; width: 5px; height: 5px; border: solid #68686b; border-width: 0 1.5px 1.5px 0; transform: translateY(-2px) rotate(45deg); }
.metrics[open] summary::after, .cat-item[open] summary::after { transform: translateY(2px) rotate(225deg); }
.cat-item[open], .cat-item:hover { background-color: #ffffffa6; }
.metrics summary:hover { color: var(--ink-1); }
.cat-headline { display: flex; align-items: baseline; gap: 8px; line-height: 1.6; text-wrap: pretty; }
.impact { flex: none; max-width: 58px; font-size: 11.5px; font-weight: 600; padding: 1px 6px; border-radius: 5px; }
.impact.up { background: var(--up-soft); }
.impact.dn { background: var(--dn-soft); }
.cat-time { font-size: 11.5px; color: var(--ink-3); }
.cat-detail, .brief-popover { font-size: 13px; color: var(--ink-2); white-space: pre-wrap; line-height: 1.75; overflow-wrap: anywhere; }
.cat-detail { padding: 0 17px 14px; }
#cat-list .empty-tip { padding: 14px 2px; }
.cat-detail p, .brief-popover { margin-top: 8px; }
.market-outlook { margin: 0 0 16px; border-radius: 16px; padding: 13px 18px; color: var(--ink-2); }
.market-outlook .section-head { display: inline-flex; margin: 0 13px 0 0; color: var(--ink-1); }

.market-outlook .section-head h2 { font-size: 14px; }
#tone-sentence { display: inline; font-size: 13px; }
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

/* Expanded research */
.scroll-page { padding: 0 0 24px; }
.sheet {
  min-width: 0;
  overflow-wrap: anywhere;
  max-width: 1140px;
  margin: 0 auto 16px;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 16px 20px;
  box-shadow: var(--shadow-board);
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
  font-size: 12px; font-weight: 500;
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

@media (max-width: 1100px) {
  .cat-item summary, .cat-detail { padding-inline: 14px; }
  .insight summary { font-size: 13px; gap: 10px; }
  .insight p { padding-left: 54px; }
  .cat-item summary { padding-block: 12px; font-size: 13px; gap: 8px; }
  .cat-time { font-size: 11px; }
  .workspace { --rail: 192px; --edge: 22px; --inset: 9px; }
  .watch-row { padding: 12px 10px; }
  .watch-name, .watch-price { font-size: 14px; }
  .ov-line { font-size: 12px; }
  .focus-pane { gap: 20px; padding-block: 12px 20px; }
  .verdict p { font-size: 14px; }
}
@media (max-width: 930px) {
  .brand-group { padding-inline: 14px; gap: 4px; }
  .live-stamp { font-size: 11px; }
  .workspace { --rail: 182px; --edge: 16px; --inset: 8px; }
  .instrument small { display: block; margin: 1px 0; }
  .focus-pane { grid-template-columns: minmax(180px, 37fr) minmax(0, 63fr); }
  .verdict { margin-top: 15px; }
  .stance { font-size: 30px; }
}
@media (max-width: 910px) {
  .panel { grid-template-columns: minmax(0,1fr); }
}
@media (max-width: 810px) {
  .focus-pane { grid-template-columns: minmax(0,1fr); }
  .instrument { display: grid; grid-template-columns: 1fr auto; align-items: baseline; gap: 0 6px; }
  .instrument small { display: inline; }
  .quote { margin: 0; font-size: 14px; gap: 6px; }
  .quote b { font-size: 18px; }
  .verdict { grid-column: 1/-1; }
}
@media (max-width: 690px) {
  .workspace { display: flex; flex-direction: column; --inset: 12px; --edge: 12px; }
  .workspace::before { display: none; }
  .brand-group { padding: 10px var(--edge) 0; min-height: 48px; }
  .panel { padding-top: 0; }
  .tab-btn { font-size: 15px; }
  .actions summary { min-width: 34px; }
  .research, .feed { margin-top: 15px; }
  .evidence { left: -4px; }
  .back-link { margin-left: 0; }
  .radar-mark { width: 23px; height: 23px; }
  h1 { font-size: 17px; }
  .watch { padding: 9px var(--inset) 8px; }
  .watch .section-head { position: absolute; top: 16px; right: 58px; margin: 0; }
  #watch-title { display: none; }
  .etf-stream { grid-template-columns: repeat(3, minmax(0,1fr)); }
  .watch-row { display: flex; flex-direction: column; gap: 3px; align-items: center; border-radius: 13px; padding: 10px 3px; font-size: 12px; text-align: center; overflow-wrap: anywhere; }
  .watch-name { font-size: 14px; }
  .watch-price { display: none; }
  .signal { font-size: 12px; gap: 4px; }
  .signal::before { width: 5px; height: 5px; }
  .markets { order: 1; margin: 0; }
  .markets .section-head { margin: 0 4px 10px; padding-top: 14px; }
  .ov-matrix { margin: 0 4px 10px; display: grid; grid-template-columns: repeat(2, minmax(0,1fr)); gap: 0 16px; }
  .scroll-page { padding: 10px 0; }
  .sheet { padding: 14px; }
  .sec-head { align-items: flex-start; }
  .instrument { display: flex; flex-wrap: wrap; justify-content: space-between; }
  .verdict { width: 100%; }
  .market-outlook { padding: 14px; font-size: 13px; }
  .section-head h2 { font-size: 15px; }
}
@media (max-width: 495px) {
  .quote { margin-top: 3px; }
  .chart-title { font-size: 11px; }
  .chart-title:has(+ .detailed) { min-height: 36px; }
  .brand-group { min-height: 44px; padding-top: 9px; gap: 4px; }
  .graph { height: 153px; }
  .btn { font-size: 11.5px; padding-inline: 9px; }
  .verdict { margin-top: 12px; }
  .focus-pane { padding: 14px 4px 18px; }
  .instrument h2 { font-size: 17px; }
}
@media (max-width: 380px) {
  .radar-mark { display: none; }
  .ov-matrix { grid-template-columns: 1fr; }
  .watch-name { font-size: 13px; }
  .signal::before { display: none; }
  .btn { padding-inline: 7px; }
  .cat-item summary { grid-template-columns: minmax(0,1fr) auto; }
  .cat-time { grid-area: 2/1; }
  .live-stamp { font-size: 10.5px; }
}
@media (pointer: coarse) {
  .chart-title, .chart-title:has(+ .detailed) { min-height: 44px; }
  .watch-row, .cat-item summary, .tab-btn, .btn, .text-link, .metrics summary { min-height: 44px; }
  .insight summary, .stance, .actions summary, .dismiss, .actions-list button { min-height: 44px; min-width: 44px; }
  .watch .section-head { right: 62px; }
  .brand-group { min-height: 54px; }
}
@media (prefers-reduced-transparency: reduce), (forced-colors: active) {
  .workspace { background: var(--canvas); }
  .workspace::before { background: #f6f6f8; border-color: var(--border); }
  .watch-row[aria-pressed="true"]::before, .cat-item::before,
  .market-outlook::before { display: none; }
  .btn, .cat-item, .market-outlook,
  .watch-row[aria-pressed="true"] { background: var(--surface); box-shadow: 0 0 0 1px var(--border); }
  .workspace::before, .btn, .cat-item,
  .market-outlook, .watch-row[aria-pressed="true"] { -webkit-backdrop-filter: none; backdrop-filter: none; }
}
.cycles { display: flex; gap: 4px; align-items: stretch; margin: 16px -6px 0; }
.cycles button { flex: 1; text-align:left; min-width: 0; padding: 6px; border-radius: 9px; }
.cycles button:hover, .cycles button:focus-visible { background: #78788012; }
.cycles small, .run-meta { color: var(--ink-3); font-size: 11px; }
.cycles b { display:block; font-size:clamp(12px,1vw,14px); margin-top: 3px; font-weight: 620; }
.run-meta { margin-top: 7px; display:flex; flex-wrap:wrap; gap:6px 12px; align-items:baseline; }
.run-meta button { font-weight:600; color:var(--ink-1); font-size:12px; }
#study { width:min(610px,calc(100% - 20px)); padding:0; max-height:90dvh; border:1px solid var(--border);
  background:var(--surface); color:var(--ink-1); border-radius:22px; box-shadow:0 16px 64px #12121929; }
#study::backdrop { background:#19192235; backdrop-filter:blur(5px); }
#study header { position:sticky; top:0; background:var(--surface); border-bottom:1px solid var(--border); padding:18px 22px; }
#study header h2 { font-size:17px; }
#study header button { font-size:14px; font-weight:600; }
#study article { padding: 4px clamp(16px,3vw,24px) 24px; font-size:14px; line-height:1.7; overflow-wrap:anywhere; }
#study article h3 { margin:18px 0 6px; font-size:15px; }
#study article p { margin: 6px 0; }
#study .dim { color:var(--ink-3); font-size:12px; }
#study .period {padding:12px 0; border-bottom:1px solid var(--border-subtle);}
#study .period b {font-size:17px;margin-right:12px;}
#study summary, .past-call summary { font-weight:600; padding-block: 9px; }
#study details, .past-call { border-top:1px solid var(--border-subtle); margin-top:10px; }
.past-call { font-size:13px; padding: 5px 2px; line-height:1.8; }
.past-call p {margin-bottom:7px;}
@media(max-width:480px){#study{border-radius:16px;} .cycles b{font-size:14px;}}
"""


DASHBOARD_JS = r"""(() => {
  const BASE = document.documentElement.dataset.base || '';
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fmtPct = v => v == null ? '<span class="muted">—</span>' : `<span class="${Number(v) >= 0 ? 'up' : 'dn'}">${Number(v) >= 0 ? '+' : ''}${Number(v).toFixed(2)}%</span>`;

  let state = { ov: null, bt: null, tab: 'events', expanded: false, onlyImportant: true, briefOpen: false, detailed: false, selected: null };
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
      const s = String(text || '').replace(/[\s，。！？：；、,.!?:;“”"'（）()【】\[\]·\-—]+/g, '');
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

  function renderHighlights() {
    const host = document.getElementById('highlights');
    const { ov, selected, tab } = state;
    if (!ov || !selected) {
      host.innerHTML = '';
      return;
    }
    const day = String(ov.market.as_of_bj || '').slice(0, 10);
    const stamp = (date, time) => date && date !== day ? date.slice(5, 10) : time;
    const item = (time, headline, detail) => `<details class="insight">
      <summary><time>${esc(time)}</time><span>${headline}</span></summary><p>${esc(detail)}</p>
    </details>`;
    if (tab === 'history') {
      const decisions = (ov.history?.[selected] || []).slice(0,2).map(pastCall);
      const checks = (ov.intraday_checks || []).filter(c => String(c.etf_code) === selected);
      const reviews = (ov.reviews || []).filter(r => String(r.etf_code) === selected && r.t1_pct != null);
      const rows = checks.slice(0, 3).map(c => item(
        stamp(c.trade_date, c.checkpoint),
        esc(c.verdict) + `<span class="outcome">当时涨跌 ${fmtPct(c.cur_chg_pct)}</span>`,
        [c.trade_date, c.checkpoint, c.reason].filter(Boolean).join('　')
      ));
      if (reviews.length) {
        const r = reviews[0];
        rows.push(item(String(r.event_date || '').slice(5, 10), esc(r.outcome || '事件复盘') +
          `<span class="outcome">首日 ${fmtPct(r.t1_pct)}</span>`, r.headline));
      }
      host.innerHTML = decisions.concat(rows).join('') || '<div class="empty-tip">暂无该 ETF 的复盘记录</div>';
      return;
    }
    const events = dedupEvents(matchedEvents(ov.analyses || [], selected));
    host.innerHTML = events.slice(0, 3).map(a => {
      const date = String(a.published_at || '');
      const headline = a.impact?.logic || a.headline_verdict || a.news_title;
      const context = [a.headline_verdict, a.impact?.odds_note, a.summary_md, a.news_summary, a.news_title]
        .find(text => text && text !== headline);
      return item(stamp(date.slice(0, 10), date.slice(11, 16)), esc(headline), context || '暂无补充信息');
    }).join('') || '<div class="empty-tip">暂无该 ETF 的事件研判</div>';
  }

  function switchTab(next, expanded = state.expanded) {
    if (expanded && state.ov && (!state.expanded || next !== state.tab)) {
      if (next === 'events') renderEvents();
      else renderHistory(state.ov, state.bt);
    }
    state.tab = next;
    state.expanded = expanded;
    if (state.ov) renderMarkets(state.ov.market);
    for (const btn of document.querySelectorAll('.tab-btn')) {
      btn.setAttribute('aria-pressed', String(btn.dataset.tab === next));
      btn.classList.toggle('is-active', btn.dataset.tab === next);
    }
    const toggle = document.getElementById('expand-research');
    toggle.textContent = expanded ? '收起' : '展开';
    toggle.setAttribute('aria-expanded', String(expanded));
    document.getElementById('research').classList.toggle('expanded', expanded);
    document.getElementById('highlights').hidden = expanded;
    document.getElementById('feed').hidden = expanded;
    document.getElementById('research-detail').hidden = !expanded;
    for (const p of document.querySelectorAll('.scroll-page')) p.hidden = p.dataset.panel !== next;
    renderHighlights();
  }

  // Keep the same panel for a hover preview and for a pinned, keyboard-accessible disclosure.
  function bindReasons(host) {
    const wrap = host.querySelector('.reason-host');
    const button = wrap.querySelector('.stance');
    const panel = wrap.querySelector('.evidence');
    let pinned = false;
    let timer;
    function show(visible) {
      clearTimeout(timer);
      panel.hidden = !visible;
      button.setAttribute('aria-expanded', String(visible));
      if (!visible) pinned = false;
    }
    function dismiss() {
      show(false);
      button.focus({ preventScroll: true });
    }
    wrap.addEventListener('pointerenter', e => {
      if (e.pointerType !== 'mouse' || pinned) return;
      clearTimeout(timer);
      timer = setTimeout(() => show(true), 180);
    });
    wrap.addEventListener('pointerleave', () => {
      clearTimeout(timer);
      if (!pinned && !panel.contains(document.activeElement)) timer = setTimeout(() => show(false), 150);
    });
    button.addEventListener('click', () => {
      pinned = !pinned;
      show(pinned);
      if (pinned) panel.scrollIntoView({ block: 'nearest' });
    });
    wrap.addEventListener('focusout', e => {
      if (e.relatedTarget && !wrap.contains(e.relatedTarget)) show(false);
    });
    panel.querySelector('.dismiss').addEventListener('click', dismiss);
    // Keep one set of document listeners when switching ETFs.
    closeReasons = (target, restoreFocus) => {
      if (wrap.contains(target)) return;
      clearTimeout(timer);
      if (!panel.hidden) {
        if (restoreFocus && wrap.contains(document.activeElement)) dismiss();
        else show(false);
      }
    };
  }

  let closeReasons;
  const actions = document.getElementById('actions');
  document.addEventListener('pointerdown', e => {
    closeReasons?.(e.target, false);
    if (!actions.contains(e.target)) actions.open = false;
  });
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape') return;
    closeReasons?.(null, true);
    if (actions.open) {
      actions.open = false;
      actions.querySelector('summary').focus();
    }
  });
  actions.addEventListener('focusout', e => {
    if (e.relatedTarget && !actions.contains(e.relatedTarget)) actions.open = false;
  });
  actions.addEventListener('click', e => {
    if (e.target.closest('button')) {
      actions.open = false;
      actions.querySelector('summary').focus();
    }
  });

  function buildFallbackJudgment() {
    return {stance:'待更新',stance_tone:'wait',one_liner:'暂无完整判断。',next_trigger:'可从雷达菜单运行分析。'};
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
        ${a.invalidation_rule ? `<div class="ev-inv"><b>验证条件　</b>${esc(a.invalidation_rule)}</div>` : ''}
        <div class="ev-src">原文：${esc(a.news_title)} · 来源 ${esc(a.source)} · ${esc(a.session_tag)}</div>
      </div>
    </details>`;
  }

  function priceText(value) {
    return Number(value) > 0 && Number.isFinite(+value) ? Number(value).toFixed(3) : '—';
  }

  // Keep 11:30 and 13:00 separate when a feed includes both minute bars.
  const closeSlot = 241;
  function intradayPoints(series) {
    const points = [];
    for (const row of Array.isArray(series?.points) ? series.points : []) {
      if (!Array.isArray(row)) continue;
      const [time, price, vwap, volume] = row;
      if (typeof time !== 'string' || !/^\d{2}:[0-5]\d$/.test(time) || !Number.isFinite(+price) || +price <= 0) continue;
      const minute = Number(time.slice(0, 2)) * 60 + Number(time.slice(3));
      // A股午休不占交易时间。缺失的分钟不挤占其他时间点。
      const slot = minute >= 780 ? 121 + (minute - 780) : minute - 570;
      if (slot < 0 || slot > closeSlot || (minute > 690 && minute < 780)) continue;
      points.push({ time, slot, price: +price, avg: +vwap > 0 && Number.isFinite(+vwap) ? +vwap : null,
        volume: volume != null && volume !== '' && +volume >= 0 && Number.isFinite(+volume) ? +volume : null });
    }
    return points.sort((a, b) => a.slot - b.slot);
  }

  function direction(change) {
    return change > 0 ? 'rise' : change < 0 ? 'fall' : 'flat';
  }

  function renderTrend(series, detailed, changePct, day) {
    const box = document.getElementById('trend');
    const points = intradayPoints(series);
    if (points.length < 2) {
      box.innerHTML = '<div class="chart-empty">暂无分时数据</div>';
      return;
    }
    const last = points[points.length - 1];
    const hasAvg = detailed && points.some(p => p.avg != null);
    const prices = points.map(p => p.price);
    const values = hasAvg ? prices.concat(points.filter(p => p.avg != null).map(p => p.avg)) : prices;
    const min = Math.min(...values), max = Math.max(...values);
    const pad = Math.max(0.001, (max - min) * 0.1);
    const prev = Number(series.prev_close);
    const hasClose = Number.isFinite(prev) && prev > 0;
    const trend = direction(hasClose ? last.price - prev : changePct);
    const peak = Math.max(...points.map(p => p.volume ?? 0));
    // Leave a small gap between the last sample and the right-hand price.
    // All marks and pointer lookups use the same trading-minute coordinates.
    const start = detailed ? 0 : points[0].slot;
    const span = detailed ? closeSlot : Math.max(1, last.slot - start) / .965;
    const x = p => +((p.slot - start) / span * 600).toFixed(2);
    const barWidth = Math.min(5, 600 / span * .66).toFixed(2);
    const volumeHeight = 44;
    const baseline = peak ? 164 - volumeHeight - 6 : 164;
    const high = Math.ceil((max + pad) * 1000) / 1000;
    const low = Math.max(0.001, Math.floor((min - pad) * 1000) / 1000);
    const y = v => +(baseline * (high - v) / (high - low)).toFixed(2);
    const ticks = [high, +((high + low) / 2).toFixed(3), low];
    const guides = ticks.map(v => `M0 ${y(v)}H600`).join('');
    const line = points.map(p => x(p) + ',' + y(p.price)).join(' ');
    const avgLine = !hasAvg ? '' : points.map((p, i) => p.avg == null ? '' :
      (points[i - 1]?.avg == null ? 'M' : 'L') + x(p) + ',' + y(p.avg)).join('');
    const bars = !peak ? '' : points.map((p, i) => {
      if (!p.volume) return '';
      const previous = i ? points[i - 1].price : (hasClose ? prev : p.price);
      const height = (p.volume / peak * volumeHeight).toFixed(2);
      return `<path class="${direction(p.price - previous)}" d="M${x(p)},164 v-${height}"/>`;
    }).join('');
    const date = String(series.trade_date || '');
    const showStamp = detailed || (date && date !== day);
    box.innerHTML = `<div class="chart-title"><span class="readout"></span></div>
      <div class="graph ${trend}${detailed ? ' detailed' : ''}">
        <svg class="chart-svg" viewBox="0 0 600 164" preserveAspectRatio="none" role="img" aria-label="分时走势${bars ? '与每分钟成交量' : ''}，最低 ${priceText(Math.min(...prices))}，最高 ${priceText(Math.max(...prices))}">
          <defs><linearGradient id="price-fill" x1="0" x2="0" y1="0" y2="1">
            <stop stop-color="currentColor" stop-opacity=".065"/><stop offset="100%" stop-color="currentColor" stop-opacity="0"/>
          </linearGradient></defs>
          <path class="guide" d="${guides}"/>
          <polygon points="${x(points[0])},${baseline} ${line} ${x(last)},${baseline}" fill="url(#price-fill)"/>
          ${hasAvg ? `<path class="average" d="${avgLine}"/>` : ''}
          <polyline class="price-line" points="${line}"/>
          ${bars ? `<g class="volumes">${bars}</g>` : ''}
        </svg>
        <span class="price-axis">
          ${ticks.map(v => `<span class="price-tick">${priceText(v)}</span>`).join('')}
          <span class="point-price"></span>
        </span>
        <i class="price-link"></i><i class="crosshair" hidden></i><i class="marker"></i>
        <input class="minute-picker" aria-label="按分钟查看行情" type="range" min="0" max="${points.length - 1}" value="${points.length - 1}">
      </div>
      ${detailed ? '<div class="time-axis"><span>09:30</span><span>11:30 / 13:00</span><span>15:00</span></div>' : ''}`;
    const graph = box.querySelector('.graph');
    const pointPrice = box.querySelector('.point-price');
    const tickLabels = box.querySelectorAll('.price-tick');
    // The mobile proxy disallows inline style attributes. Set geometry through the CSSOM.
    graph.style.setProperty('--bar-width', barWidth);
    tickLabels.forEach((label, i) => {
      label.style.top = y(ticks[i]) / 164 * 100 + '%';
    });
    const guide = box.querySelector('.crosshair');
    const readout = box.querySelector('.readout');
    const picker = box.querySelector('.minute-picker');
    function show(p, active) {
      guide.hidden = !active;
      graph.style.setProperty('--point-x', x(p) / 600 * 100 + '%');
      graph.style.setProperty('--point-y', y(p.price) / 164 * 100 + '%');
      pointPrice.textContent = priceText(p.price);
      // Suppress the nearest tick when the moving price would cover it.
      tickLabels.forEach((label, i) => {
        label.hidden = Math.abs(p.price - ticks[i]) < (high - low) * .18;
      });
      const volume = p.volume == null ? '' : '　成交量 ' + p.volume.toLocaleString('zh-CN') + ' 手';
      const sample = p.time + '　' + priceText(p.price) + volume;
      picker.value = points.indexOf(p);
      picker.setAttribute('aria-valuetext', sample);
      readout.textContent = active ? sample
        : (showStamp ? [date.slice(5, 10), last.time].filter(Boolean).join(' ') : '');
      if (hasAvg) {
        const label = document.createElement('span');
        label.className = 'avg-key';
        label.textContent = '均价 ' + priceText(p.avg);
        readout.append(label);
      }
    }
    function inspect(e) {
      const rect = graph.getBoundingClientRect();
      if (!rect.width) return;
      const slot = start + (e.clientX - rect.left) / rect.width * span;
      const closest = points.reduce((a, b) => Math.abs(b.slot - slot) <= Math.abs(a.slot - slot) ? b : a);
      show(closest, true);
    }
    const readMinute = () => show(points[Number(picker.value)], true);
    picker.addEventListener('focus', readMinute);
    picker.addEventListener('input', readMinute);
    picker.addEventListener('blur', () => show(last, false));
    graph.addEventListener('pointermove', inspect);
    graph.addEventListener('pointerdown', inspect);
    graph.addEventListener('pointerleave', () => {
      if (document.activeElement !== picker) show(last, false);
    });
    graph.addEventListener('pointercancel', () => show(last, false));
    show(last, false);
  }

  function linkedQuotes(position, quotes) {
    const refs = new Set(Array.isArray(position?.overseas_refs) ? position.overseas_refs : []);
    return quotes.filter(q => refs.has(q.symbol));
  }

  function renderMarkets(market) {
    const selected = (market.etf_positions || []).find(p => String(p.code) === state.selected);
    const quotes = market.overseas_quotes || [];
    const rows = state.expanded ? quotes : linkedQuotes(selected, quotes);
    document.getElementById('market-title').textContent = state.expanded ? '海外市场' : '海外关联';
    document.getElementById('ov-matrix').innerHTML = rows.map(q =>
      '<div class="ov-line"><span>' + esc(q.name) + '</span>' + fmtPct(q.price > 0 ? q.chg_pct : null) + '</div>'
    ).join('') || '<div class="empty-tip">暂无关联行情</div>';
  }

  function overseasSummary(position, quotes) {
    const linked = linkedQuotes(position, quotes).filter(q => q.price > 0 && Number.isFinite(q.chg_pct));
    if (!linked.length) return '';
    const paired = linked.filter(q=>q.history?.next_session_corr!=null);
    if (paired.length) {
      const clear = paired.filter(q=>Math.abs(q.history.next_session_corr)>=0.3);
      if (!clear.length) return '海外走势与这只 ETF 近期联动较弱，参考有限。';
      const signs=clear.map(q=>q.chg_pct*q.history.next_session_corr);
      if (signs.every(v=>v>0)) return '有历史联动的海外标的表现偏利好，仍需本地行情确认。';
      if (signs.every(v=>v<0)) return '有历史联动的海外标的表现偏利空，注意本地能否扛住压力。';
      return '相关海外标的信号不一致，对这只 ETF 的影响尚不明确。';
    }
    const rising = linked.filter(q => q.chg_pct > 0).length;
    const falling = linked.filter(q => q.chg_pct < 0).length;
    const direction = rising > linked.length / 2 ? '多数上涨' : falling > linked.length / 2 ? '多数下跌'
      : rising + falling ? '涨跌不一' : '持平';
    const names = linked.slice(0, 2).map(q => q.name).join('、');
    if (linked.length === 1) return names + (rising ? '上涨' : falling ? '下跌' : '持平');
    if (linked.length === 2) return names + (rising === 2 ? '均上涨' : falling === 2 ? '均下跌' : direction);
    return '海外关联标的' + direction + '（' + rising + ' 涨、' + falling + ' 跌'
      + (linked.length - rising - falling ? '、' + (linked.length - rising - falling) + ' 平' : '') + '）';
  }

  function matchedEvents(analyses, code) {
    const matched = [];
    for (const item of analyses) {
      const impacts = Array.isArray(item.etf_impacts_json) ? item.etf_impacts_json : [];
      // Some analyses score every ETF. Respect the explicit match list first.
      const codes = Array.isArray(item.matched_etfs) ? item.matched_etfs : [];
      if (codes.length && !codes.some(value => String(value) === code)) continue;
      const impact = impacts.find(i => String(i?.code) === code);
      if (!impact && !codes.length) continue;
      matched.push({ ...item, impact });
    }
    return matched;
  }

  function relatedNews(analyses, code, day) {
    const directional = matchedEvents(analyses, code).filter(a =>
      ['偏多', '偏空', '利好', '利空'].includes(a.impact?.direction));
    const rows = dedupEvents(directional).slice(0, 3);
    document.getElementById('cat-list').innerHTML = rows.map(a => {
      const [label, cls] = ['偏多', '利好'].includes(a.impact.direction) ? ['利好', 'up'] : ['利空', 'dn'];
      const stamp = String(a.published_at || '');
      const date = day && stamp.startsWith(day) && stamp.length >= 16 ? stamp.slice(11, 16) : stamp.slice(5, 10);
      const headline = a.news_title || a.headline_verdict || a.impact?.logic;
      const detail = [a.impact?.logic, a.summary_md || a.news_summary].filter(Boolean).join(String.fromCharCode(10));
      return `<details class="cat-item">
        <summary><span class="cat-headline"><span class="impact ${cls}">${esc(label)}</span>${esc(headline)}</span>
          <span class="cat-time">${esc(date)}</span></summary>
        <div class="cat-detail">${esc(detail || a.event_stage || '暂无更多信息')}${a.domino_json?.layer3_overseas ? `<p>海外影响　${esc(a.domino_json.layer3_overseas)}</p>` : ''}
          ${a.invalidation_rule ? `<p>失效条件　${esc(a.invalidation_rule)}</p>` : ''}</div>
      </details>`;
    }).join('') || '<div class="empty-tip">近期暂无明确利好或利空</div>';
  }

  // Selection stays on the same code when a refresh reorders the watchlist.
  function renderWatchlist(ov) {
    const market = ov.market;
    const positions = market.etf_positions || [];
    const rows = positions.map(p => {
      const chk = (ov.intraday_checks || []).find(c => c.etf_code === p.code && c.trade_date===String(market.as_of_bj || '').slice(0,10));
      const j = (ov.judgments || []).find(j => j.etf_code === p.code) || buildFallbackJudgment();
      return { p, chk, j };
    });
    const active = rows.find(row => String(row.p.code) === (state.selected || ov.focus_code)) || rows[0];
    state.selected = active ? String(active.p.code) : null;
    const list = document.getElementById('etf-stream');
    list.innerHTML = rows.map(({ p, j }) => {
      const name = String(p.name || p.code).split('ETF')[0] || p.name;
      return `<button type="button" class="watch-row" data-code="${esc(p.code)}" aria-pressed="${String(p.code) === state.selected}">
        <span class="watch-name">${esc(name)}</span>
        <span class="watch-price">${priceText(p.price)}</span>
        <span class="signal ${toneClass(j.stale?'wait':j.stance_tone)}">${esc(j.stale?'待更新':j.stance)}</span>
        ${fmtPct(p.chg_pct)}
      </button>`;
    }).join('') || '<div class="empty-tip">暂无自选标的</div>';
    renderMarkets(market);
    renderSecurity(ov, active);
    renderHighlights();
  }

  const horizons = [['short','短期'],['medium','中期'],['long','长期']];
  const stampOf = value => String(value || '').slice(5,16).replace('T',' ');
  const modeName = row => (row.mode === 'deep' ? '详细' : '快速') + (row.model === 'rule-fallback' ? ' · 规则' : row.partial_fallback ? ' · 部分规则' : ' · AI');
  const point = n => n == null ? '—' : (n>0?'+':'') + Number(n).toFixed(2) + ' 个百分点';

  const fundName = c => ({"588170":"科创半导体","159507":"通信","159050":"机器人","现金":"现金"})[c] || "未知";
  function intentText(i,code) {
    const cash = i.target === "现金" ? "继续空仓" : "模拟买入"+fundName(i.target);
    const held = i.from_held === code ? "持有" :
      i.from_held === "现金" ? "退出" : "换到"+fundName(i.from_held);
    if (!i.discipline) return "空仓时"+cash+"　持有"+fundName(code)+"时"+held;
    const exit = i.discipline.exits.includes(code);
    const choice = exit ? "支撑失效，退出至现金" : i.from_held === code ? "继续持有" : "持满 5 日后"+held;
    return "空仓时"+cash+"　已持有"+fundName(code)+"则"+choice;
  }
  function movingAverageText(i, key) {
    const points = i.swing.closes;
    const last = points.at(-1)[key], prior = points.at(-2)[key];
    const direction = last > prior ? "上行" : last < prior ? "下行" : "走平";
    return (key === "ma5" ? "5" : "10")+" 日线"+direction+" "+Number(last).toFixed(4);
  }
  function flowText(t) {
    return String(t || "").replace(/\bstretched\b/g,"短期涨幅过快").replace(/\bsupported\b/g,"趋势获确认")
      .replace(/\bintact\b/g,"趋势仍在").replace(/\bbroken\b/g,"趋势转弱");
  }
  function flowStudy(i,code,historical) {
    if (!i) return "";
    const rows = i.board?.rows || [];
    const averages = i.swing?.closes?.at(-1);
    const trend = averages ? '<p><b>'+esc(i.flow?"模型判断 · "+i.phase:i.phase)+'</b>　截至 '+esc(averages.day)+'</p>'+
      ["ma5","ma10"].map(key=>'<p>'+esc(movingAverageText(i,key))+
        '　<span class="dim">较前日 '+fmtPct(i.swing.slope_pct[key]["1"])+
        '　近 3 日 '+fmtPct(i.swing.slope_pct[key]["3"])+'</span></p>').join("") : "";
    const state = i.regime;
    const rate = v => v == null ? "—" : esc(Number(v).toFixed(2))+"%";
    const mult = v => v == null ? "对比样本不足" : "为近期中位数的 "+esc(v)+" 倍";
    const cycle = state ? "<p><b>"+esc(state.stage)+"</b>　沪深 300 "+esc(state.market.stage)+"</p>"+
      "<p>"+esc(state.reason)+"</p><details><summary>换手与资金假设</summary>"+
      "<p>基金换手 "+rate(i.capital?.turnover_pct)+"　"+mult(state.turnover_multiple)+"</p>"+
      "<p>成分股换手中位数 "+rate(i.observed?.member_turnover_pct)+"　"+mult(state.member_multiple)+"</p>"+
      "<p>前五大以外上涨占比 "+rate(state.outside_up_pct)+"　份额变化 "+fmtPct(i.capital?.units_change)+"</p>"+
      "<p>"+esc(state.capital_note)+"</p>"+
      (state.surge?"<p>"+(state.surge.streak > 1 ? esc(state.surge.start_day)+" 至 " : "")+
        esc(state.surge.day)+" 普涨　距今 "+esc(state.surge.age)+" 个交易日，保留最后一日涨幅 "+rate(state.retained_pct)+"</p>":"")+
      (state.previous_test?"<p>上次预期　"+esc(state.previous_test)+" · "+esc(state.verdict)+"</p>":"")+
      "<p>待辨别　"+esc(state.hypothesis)+" / "+esc(state.alternative)+"</p>"+
      "<p>下一收盘验证　"+esc(state.expectation)+"</p></details>" : "";
    const flow = i.flow;
    const review = flow ? "<p><b>"+esc(flow.status)+"</b>　"+esc(flow.reason)+"</p>"+
      '<p class="dim">此前 4 日中有 '+esc(flow.prior_strength)+' 日相对强，'+esc(flow.resilient_days)+
      ' 日逆市回升。可核实成分股的 '+esc(flow.breadth_days)+' 日中，'+esc(flow.prior_backing)+' 日有承接。</p>'+
      (i.prior_test?"<p>上次条件　"+esc(i.prior_test)+"</p>":"")+
      "<p><b>上次假设 · "+esc(flow.verdict)+"</b>　"+esc(flowText(i.revision))+"</p>" : "";
    return "<h3>"+(historical?"历史推演":flow?"波段预案 · 5–10 个交易日":"下一交易日推演")+" · "+esc(stampOf(i.as_of))+"</h3>"+
      "<p><b>"+esc(intentText(i,code))+"</b></p>"+cycle+review+trend+
      "<p>当日 "+fmtPct(i.change)+"　成分股 "+esc(i.up)+" 涨 / "+esc(i.down)+" 跌　覆盖 "+esc(i.covered)+" 只</p>"+
      "<p><b>"+esc(i.driver)+"</b>　"+esc(flowText(i.rotation))+"</p>"+
      "<details><summary>模型的判断与反证</summary><p>"+esc(flowText(i.thesis))+"</p>"+
      "<p>反证　"+esc(flowText(i.counter))+"</p>"+
      (i.review?"<p>"+esc(stampOf(i.review.as_of))+" 预计"+(i.review.horizon?"五日后":"次日")+esc(i.review.direction)+"，"+esc(i.review.session)+"收盘相对当时价格 "+fmtPct(i.review.actual)+(i.review.matched==null?"":i.review.matched?"，方向一致":"，方向不符")+"</p>":"")+
      (flow?"":"<p>变化　"+esc(flowText(i.revision))+"</p>")+"</details><p>验证　"+esc(flowText(i.test))+"</p>"+
      (rows.length?"<details><summary>成分股机构席位 · "+esc(i.board.day)+"</summary>"+
        rows.map(x=>"<p>"+esc(x.name)+"　净额 "+esc(x.net_wan)+" 万元<br>"+esc(x.reason)+"</p>").join("")+
        "<p class="+'"dim"'+">只覆盖上榜席位，重叠区间不能相加。</p></details>":"")+
      (flow?'<p class="dim">普通换仓至少持有 5 个交易日。支撑失效可提前退回现金，当日不换入。卖出后等两个收盘再评估原标的。</p>':'')+
      '<p class="dim">资金行为是推测。按一万元单账户模拟，最多两笔，不自动交易。</p>';
  }
  function pastCall(h) {
    const pnl = h.realized || {};
    return '<details class="past-call"><summary>' + esc(stampOf(h.as_of))+'　'+esc(h.stance)+'　'+esc(modeName(h))+'</summary>'+
      (h.intent ? '<p>'+esc(h.intent.driver)+'　'+esc(h.intent.thesis)+'<br>'+esc(h.intent.rotation)+'</p>' : '')+
      horizons.map(([k,name]) => '<p><b>'+name+'　'+esc(h.horizons[k].action)+'</b>　'+esc(h.horizons[k].reason)+'<br>重评条件　'+esc(h.horizons[k].trigger)+'</p>').join('')+
      '参考价 '+esc(h.price)+'　'+(pnl.first ? '自 '+esc(pnl.first)+' 起，收盘相对参考价' : '等待首个完整交易日')+
      '<p>'+[1,5,20,120].map(n => n+' 日 '+fmtPct(pnl[n])).join('　')+'</p>'+
      (pnl.first ? '截至 '+esc(pnl.through)+'　期间最高 '+fmtPct(pnl.best)+'　最低 '+fmtPct(pnl.worst) : '')+
      '</details>';
  }

  function cycles(j) {
    if (!j.horizons) return '';
    if (j.stale) return '<div class="run-meta"><button type="button" data-cycle="all" aria-haspopup="dialog">查看上次研判 ›</button></div>';
    return '<div class="cycles">'+horizons.map(([k,name]) =>
      '<button data-cycle="'+k+'" type="button" aria-haspopup="dialog"><small>'+name+'</small><b>'+esc(j.horizons[k].action)+'</b></button>'
    ).join('')+'</div><div class="run-meta"><span>'+esc(modeName(j))+'　'+esc(stampOf(j.as_of))+
      '</span><button type="button" data-cycle="all" aria-haspopup="dialog">查看研判 ›</button></div>';
  }

  const study = document.getElementById('study');
  study.querySelector('button').addEventListener('click', () => study.close());
  study.addEventListener('click', e => { if (e.target === study) study.close(); });
  function pointStudy(p) {
    if (!p) return '';
    const range = p.low != null && p.high != null ?
      '<p class="dim">此前 20 日收盘区间　'+priceText(p.low)+' – '+priceText(p.high)+'　截至 '+esc(p.through)+'</p>' : '';
    const c = p.cycle;
    const cycle = c ? '<h3>近月推演　'+esc(c.transition || c.state)+'</h3><p>'+esc(c.funds.text)+'</p><p>'+
      esc(c.reaction.text)+'</p>'+(c.clearance ? '<p>'+esc(c.clearance)+'</p>' : '')+
      (c.failures.length ? '<p class="dim">近期冲高回落　'+c.failures.map(x => esc(x.day.slice(5))).join('、')+'</p>' : '') : '';
    const t = p.tracking;
    const tracking = t ? '<h3>行业跟踪　'+esc(t.level)+'</h3><p>'+esc(t.text)+'</p>'+
      '<p>'+esc([t.thesis,t.change].filter(Boolean).join('，'))+'</p>'+
      (t.next ? '<p>下次核对　'+esc(t.next)+'</p>' : '') : '';
    const plan = t?.plan;
    const more = plan ? '<p><b>主题卖压　</b>'+esc(plan.pressure.stage+' · '+plan.pressure.reason)+'</p>'+
      (plan.event?'<p><b>待验证　</b>'+esc(plan.event.date.slice(5)+' '+plan.event.title+'　'+plan.expectation)+'</p>':'') : '';
    const outlook = t?.outlook;
    const period = outlook?.expectation ? '<h3>'+esc(outlook.phase.state)+' · 主题收益参考</h3>'+
      [7,14].map(h=>'<p><b>'+h+' 天　</b>'+esc(analogText(outlook.expectation[h]))+'</p>').join('')+
      '<p>'+esc(outlook.defense)+'</p>' : '';
    return cycle+tracking+period+more+'<h3>买卖点判断</h3><p><b>买点　</b>'+esc(p.buy)+'</p><p><b>卖点　</b>'+esc(p.sell)+'</p>'+range;
  }

  function ladderStudy(info, code) {
    if (!info) return '';
    const a = info.account, f = info.evidence, o = a.pending;
    const rows = [];
    if (a.day) rows.push('截至 '+a.day+'　权益 '+a.equity.toFixed(2)+' 元　现金 '+a.cash.toFixed(2)+' 元');
    rows.push(a.units ? a.code+'　'+a.units+' 份　已买 '+a.batches+' / '+info.max_batches+' 批　含费均价 '+(a.spent/a.units).toFixed(4)
                      : '空仓');
    if (a.units) rows.push('风险线 '+priceText(Math.max(a.anchor.first_cost,a.spent/a.units)*.92)+'　原支撑 '+priceText(a.anchor.low));
    if (a.fill) rows.push('当日模拟成交　'+a.fill.reason+'　'+a.fill.code+'　'+a.fill.units+' 份 × '+priceText(a.fill.price));
    if (a.note) rows.push(a.note);
    if (f) {
      const anchor = a.code === code ? a.anchor : f;
      if (f.review && ((!a.code && f.low_zone) || (a.code === code && a.batches === 1 && info.max_batches > 1 && !f.upper))) {
        const r = f.review;
        rows.push(r.label+(r.test_day ? '　回踩 '+r.test_day : '')+'　'+r.why);
      }
      rows.push('参考价 '+priceText(anchor.target)+'　低位区上限 '+priceText(Math.min(f.cap,anchor.cap))+
                '　成分股上涨 '+f.up_pct+'%');
      rows.push('换手 '+(f.multiple == null ? '样本不足' : '为近期中位数的 '+f.multiple+' 倍')+
                (f.seats ? '　上榜成分股中机构净买 '+f.seats.buy+' 只、净卖 '+f.seats.sell+' 只' :
                  '　机构席位未知'));
      if (o) rows.push('次日模拟　'+o.code+'　'+o.reason+
        (o.side === '买' ? '　10:00 '+priceText(o.lower)+'–'+priceText(o.limit)+'　预算 '+o.percent+'%' : '　开盘卖出'));
    }
    return '<h3>分批模拟账户</h3>'+rows.map(t=>'<p>'+esc(t)+'</p>').join('');
  }

  function openStudy(p,j,selected) {
    const r=j.research, t=r.trend, b=r.basket, f=b.earnings, a=r.analogs, chk=r.intraday;
    const base=t.relative?.['20'], before=t.before20;
    study.querySelector('h2').textContent = p.name + ' · ' + modeName(j);
    const group = horizons.slice().sort(([x],[y]) => Number(y===selected)-Number(x===selected));
    const values = group.map(([key,name])=>{
      const h=j.horizons[key];
      return '<div class="period"><b>'+name+'　'+esc(h.action)+'</b><span class="dim">'+esc(h.period)+'</span>'+(h.carried_from?'<div class="dim">沿用 '+esc(stampOf(h.carried_from))+' 详细分析</div>':'')+'<p>'+esc(h.reason)+'</p><div class="dim">重评条件　'+esc(h.trigger)+'</div></div>';
    }).join('');
    const biasTitle = key => key==='偏多'?'利好':key==='偏空'?'利空':'消息混合';
    const reactions = Object.entries(r.reaction.summary).filter(([bias,row]) => bias!=='混合'||row.n).map(([bias,row]) => '<p>'+biasTitle(bias)+'　'+esc(row.n)+' 个交易日'+
      (row.n?' · 首日平均 '+fmtPct(row.avg)+' · 对沪深 300 '+point(row.excess):'')+
      (row.up_pct == null ? ' · 样本不足' : ' · 上涨占比 '+esc(row.up_pct)+'%')+'</p>').join('');
    const related = r.overseas.map(q=>'<p>'+esc(q.name||q.symbol)+'　'+fmtPct(q.price ? q.chg_pct : null)+
      (q.history ? '　后续交易日相关系数 '+esc(q.history.next_session_corr??'—')+'（'+esc(q.history.n)+' 组）':'　历史不足')+'</p>').join('');
    const title = j.stale || r.data_note || '';
    study.querySelector('article').innerHTML =
      '<p class="dim">'+esc(stampOf(j.as_of))+'　'+esc(title)+'</p>'+
      pointStudy(r.points)+ladderStudy(r.ladder,p.code)+flowStudy(r.intent || r.past_intent,p.code,Boolean(j.stale || !r.intent))+values+
      '<h3>与上次相比</h3><p>'+esc(r.change)+'</p>'+
      (r.changes?.length?'<p>'+esc(r.changes.join('，'))+'</p>':'')+
      (r.review?'<p>'+esc(r.review)+'</p>':'')+
      (r.previous?pastCall(r.previous):'')+
      (r.dossier?'<details><summary>上次详细分析 · '+esc(stampOf(r.dossier.as_of))+'</summary><p>'+esc(r.dossier.review || r.dossier.horizons.long.reason)+'</p></details>':'')+
      '<h3>走势与资金表现</h3><p>'+esc(t.phase || '历史不足')+'　沪深 300 · '+esc(r.benchmark.phase || '数据不足')+'</p>'+
      (r.regime && !r.intent ? '<p>收盘观察　'+esc(r.regime.stage)+'　'+esc(r.regime.reason)+'</p>' : '')+
      '<p>'+esc(r.flows.join('，'))+'</p>'+
      (r.turnover_pct!=null ? '<p>基金换手 '+esc(r.turnover_pct)+'%　成分股换手中位数 '+
        (b.member_turnover_pct!=null?esc(b.member_turnover_pct)+'%':'样本不足')+
        '　覆盖 '+esc(b.turnover_covered??0)+' / '+esc(b.total??'—')+'</p>' : '')+
      (chk ? '<p>'+esc(chk.checkpoint)+'　'+esc(chk.volume_basis)+'量比 '+esc(chk.vol_ratio)+'×　近 15 分钟 '+fmtPct(chk.path?.returns?.[15])+'</p>':'')+
      (base ? '<p>近 20 日，大盘下跌的 '+esc(base.down_n)+' 天平均相对表现 '+point(base.down_excess)+'，上涨的 '+esc(base.up_n)+' 天平均相对表现 '+point(base.up_excess)+'</p>'+
        '<p class="dim">前 20 日相对表现　下跌时 '+point(before.down_excess)+'　上涨时 '+point(before.up_excess)+'</p>':'')+
      '<p class="dim">日线截至 '+esc(t.as_of || '—')+'　5 日 '+fmtPct(t.returns?.[5])+'　20 日 '+fmtPct(t.returns?.[20])+'　60 日 '+fmtPct(t.returns?.[60])+'</p>'+
      '<h3>行业内部</h3>'+
      (b.leaders ? '<p>'+esc(b.quote_day || b.as_of)+' 申赎清单覆盖 '+esc(b.covered)+' / '+esc(b.total)+' 只，'+esc(b.up)+' 涨、'+esc(b.down)+' 跌。前五只估算占比 '+esc(b.top5_weight)+'%，贡献 '+point(b.top5_contribution)+'</p>'+
      '<p class="dim">'+esc(b.leaders.map(x=>x.name).join('、'))+'　正市盈率中位数 '+esc(b.median_positive_pe??'—')+'</p>':'<p>暂无足够的成分数据</p>')+
      (f ? '<p>'+esc(f.period)+' 季报 · '+esc(f.count)+' 家成分公司营收同比中位数 '+fmtPct(f.revenue_yoy)+'，净利润同比中位数 '+fmtPct(f.profit_yoy)+'</p>':'')+
      '<p>折溢价 '+fmtPct(r.premium_pct)+'　较上一交易日份额 '+fmtPct(r.units_change)+'</p>'+
      '<h3>消息后的首个完整交易日</h3>'+reactions+
      r.reaction.cases.map(c=>'<details><summary>'+esc(c.first)+'　'+biasTitle(c.direction)+'　'+esc(c.title)+'</summary>消息前 5 日 '+fmtPct(c.pre5)+'　首日相对大盘 '+point(c.excess)+'　开盘跳空 '+fmtPct(c.gap)+'　首日 '+fmtPct(c['1'])+'　3 日 '+fmtPct(c['3'])+'　5 日 '+fmtPct(c['5'])+'　10 日 '+fmtPct(c['10'])+'</details>').join('')+
      '<details><summary>海外关联</summary><p>'+esc(overseasSummary(p,r.overseas))+'</p>'+related+'</details>'+
      '<h3>相似行情与历史判断</h3>'+
      (a.n!=null ? '<p>相似行情 '+esc(a.n)+' 次，后 5 日涨跌中位数 '+fmtPct(a.median_5d)+(a.positive_pct!=null?'，上涨占比 '+esc(a.positive_pct)+'%':'，样本不足以估计胜率')+'</p>':'<p>详细分析将重新查找相似行情</p>')+
      (a.examples||[]).map(x=>esc(x.date)+'　'+fmtPct(x.after5)+'<br>').join('')+
      (r.similar.length?r.similar.map(pastCall).join(''):'<p class="dim">暂无相似且已完成 5 日复盘的判断</p>')+
      '<p class="dim">历史表现未扣交易费用，资金行为无法确认交易者身份。研究结果仅供参考。</p>';
    study.showModal();
    study.scrollTop=0;
  }

  function renderSecurity(ov, row) {
    closeReasons?.(null, false);
    closeReasons = null;
    const host = document.getElementById('security');
    if (!row) {
      host.innerHTML = '';
      document.getElementById('cat-list').innerHTML = '';
      return;
    }
    const { p, j, chk } = row;
    const day = String(ov.market.as_of_bj || '').slice(0, 10);
    const older = j.stale || (j.trade_date && j.trade_date !== day);
    const stamp = [older ? j.trade_date : '', j.checkpoint].filter(Boolean).join(' ');
    const diff = p.live_vwap_diff_pct ?? (chk?.trade_date===day ? chk.vwap_diff_pct : null);
    const ratio = p.live_vol_ratio ?? (chk?.trade_date===day ? chk.vol_ratio : null);
    const points = j.research?.points;
    const reasons = [
      ['买点', points?.buy],
      ['卖点', points?.sell],
      ['近月', points?.cycle?.transition || points?.cycle?.state],
      ['收盘跟踪', points?.tracking?.level],
      ['行业', points?.tracking?.text],
      ['推演', points?.tracking?.thesis && [points.tracking.thesis, points.tracking.change].join('，')],
      ['失效条件', ['提前观察','布局观察','买点候选'].includes(points?.tracking?.level) && points.tracking.invalidation],
      ['资金变化', points?.cycle?.funds?.text],
      ['消息反应', points?.cycle?.reaction?.count ? points.cycle.reaction.text : ''],
      ['抛压', points?.cycle?.clearance],
      ['换手', points?.turnover_multiple != null ? '为近期中位数的 '+points.turnover_multiple+' 倍' : ''],
      ['资金', j.research?.ladder?.evidence ?
        (j.research.ladder.evidence.multiple == null ? '换手样本不足' :
         '换手为近期中位数的 '+j.research.ladder.evidence.multiple+' 倍') :
        j.research?.intent?.swing ?
        (j.research.intent.flow?.status || j.research.intent.phase)+" · "+movingAverageText(j.research.intent,"ma5")+"，"+movingAverageText(j.research.intent,"ma10") :
        j.research?.intent?.thesis],
      ['消息', j.reason_news],
      ['位置', j.reason_odds],
      ['盘面', j.reason_tape],
      ['海外', overseasSummary(p, j.research?.overseas || ov.market.overseas_quotes || [])],
    ].filter(([, text]) => text);
    host.innerHTML = `<article class="focus-pane">
      <div class="instrument">
        <h2>${esc(p.name)} <small>${esc(p.code)}</small></h2>
        <div class="quote"><b>${priceText(p.price)}</b> ${fmtPct(p.chg_pct)}</div>
        <div class="verdict">
          ${older ? `<div class="judged">${esc(j.stale || '上次判断')}　${esc(stamp)}</div>` : ''}
          <div class="reason-host">
            <button type="button" class="stance" aria-controls="evidence" aria-expanded="false"
              aria-label="${esc(j.stale?'待更新':j.stance)}，查看判断依据">${esc(j.stale?'待更新':j.stance)}</button>
            <section class="evidence" id="evidence" aria-label="判断依据" hidden>
              <div class="section-head">
                <h2>判断依据</h2><span class="judged">${esc(stamp)}</span>
                <button type="button" class="dismiss" aria-label="关闭判断依据">×</button>
              </div>
              ${reasons.map(([key, text]) =>
                `<div class="r-item"><span>${key}</span><span>${esc(text)}</span></div>`).join('')}
              ${j.next_trigger ? `<div class="trigger-line"><strong>接下来</strong><span>${esc(j.next_trigger)}</span></div>` : ''}
            </section>
          </div>
          <p>${esc(j.stale?'上次判断为「'+j.stance+'」':j.one_liner)}</p>
          ${j.research?.intent && !older ? '<button class="text-link" type="button" data-cycle="all" aria-haspopup="dialog">'+(j.research.intent.flow?"波段预案":"次日预案")+'　'+esc(intentText(j.research.intent,p.code))+' ›</button>' : ''}
          ${j.research?.ladder && !older ? '<button class="text-link" type="button" data-cycle="all" aria-haspopup="dialog">分批模拟　'+
            esc(j.research.ladder.account.code ? j.research.ladder.account.code+' · '+j.research.ladder.account.batches+'/'+j.research.ladder.max_batches+' 批' : '空仓')+' ›</button>' : ''}
          ${cycles(j)}
        </div>
      </div>
      <div class="chart-block">
        <div id="trend" class="trend"></div>
        <details class="metrics"${state.detailed ? ' open' : ''}>
          <summary>更多行情</summary>
          <div>${stamp && !older ? `<span>判断时间 ${esc(stamp)}</span>` : ''}<span>10 日涨跌 ${fmtPct(p.ret_10d_pct)}</span><span>较均价 ${fmtPct(diff)}</span><span>${esc(p.volume_basis || "")}量比 ${ratio == null ? '—' : Number(ratio).toFixed(2) + '×'}</span></div>
        </details>
      </div>
    </article>`;
    bindReasons(host);
    if (j.horizons) {
      host.querySelectorAll('[data-cycle]').forEach(btn=>btn.addEventListener('click',()=>openStudy(p,j,btn.dataset.cycle)));
    }
    const series = ov.market.intraday_series?.[p.code];
    renderTrend(series, state.detailed, p.chg_pct, day);
    const metrics = host.querySelector('.metrics');
    metrics.addEventListener('toggle', () => {
      if (!metrics.isConnected || state.detailed === metrics.open) return;
      state.detailed = metrics.open;
      renderTrend(series, state.detailed, p.chg_pct, day);
    });
    relatedNews(ov.analyses || [], String(p.code), day);
  }


  function updateBrief(brief) {
    const btn = document.getElementById('tone-brief-btn');
    const pop = document.getElementById('brief-popover');
    if (!brief?.body_md) state.briefOpen = false;
    btn.hidden = !brief?.body_md;
    btn.textContent = state.briefOpen ? '收起简报 ▴' : '盘前简报 ▾';
    btn.setAttribute('aria-expanded', String(state.briefOpen));
    pop.hidden = !state.briefOpen;
    pop.textContent = brief?.body_md || '';
  }

  function renderQuotes(ov) {
    document.getElementById('live-stamp').textContent = (ov.market.as_of_bj || '').slice(5, 16);
    renderWatchlist(ov);
  }

  function analogText(a) {
    if (a?.median == null) return '相似记录 '+(a?.n || 0)+' 天，样本不足';
    const pct = x => (x>0?'+':'')+x+'%';
    return '历史中位数 '+pct(a.median)+'　中间一半 '+pct(a.low)+' 至 '+pct(a.high)+
      '　上涨占比 '+a.positive+'%（'+a.n+' 天）';
  }

  function renderMarket(r) {
    const el = id => document.getElementById(id);
    const p = r?.panorama;
    el('market-flow').hidden = !p;
    if (!p) return;
    const m = p.market, b = m.breadth, s = p.summary;
    const label = k => k==='theme'?'ETF 主题':'申万行业';
    const line = (head, body) => '<p><b>'+esc(head)+'</b><br><small>'+esc(body)+'</small></p>';
    const flow = Object.entries(p.calls);
    const calls = flow.filter(([,x])=>x.target).map(([,x])=>x.target);
    const outlook = r.outlook;
    el('flow-title').textContent = outlook?.phase.state || m.state;
    el('flow-brief').textContent = r.day+' 收盘'+(b?'　'+b.up+' 涨　'+b.down+' 跌　中位数 '+b.median+'%':'');
    el('flow-call').textContent = calls.length?'待验证　'+calls.join('、'):s.scenario;
    el('outlook-region').hidden = !outlook;
    if (outlook) {
      const {phase,horizons,defense,check} = outlook;
      el('flow-call').textContent = [7,14].map(h=>h+' 天观察　'+(horizons[h].picks[0]?.name || '暂无')).join('　');
      el('phase-note').textContent = m.state+'　'+phase.reason+'。'+check+'。';
      el('periods').innerHTML = [7,14].map(h=>{
        const w = horizons[h], v = w.record;
        const rows = w.picks.map(x=>line(x.name+'　'+x.role,
          [analogText(x.estimate),'五日净申购 '+x.net+' 亿',x.event,x.risk && '风险参考 · '+x.risk].filter(Boolean).join('　')));
        const record = v?.n ? '已到期首选 '+v.n+' 期，预估中位数平均 '+v.expected+'%，实际平均 '+v.realized+
          '%，平均误差 '+v.error+' 个百分点' : '暂无到期的数值预期';
        return '<section><h3>'+h+' 天　<small>至 '+esc(w.due)+'</small></h3>'+
          (rows.join('') || '<p>暂无明确方向</p>')+'<small>'+esc(record)+'</small></section>';
      }).join('');
      el('defensive-flow').innerHTML = defense.map(x=>line(x.name+'　'+x.condition,
        '五日净申购 '+x.net+' 亿，近三日涨跌 '+x.change+'%')).join('') || '暂无数据';
    }
    const plan = r.opportunities;
    el('opportunity-grid').hidden = el('agenda').hidden = !plan;
    if (plan) {
      const lead = plan.watch.find(x=>x.label==='布局观察' && !x.cooled);
      const alert = plan.watch.find(x=>x.label==='提前观察' && !x.cooled);
      const signal = lead || alert;
      if (!outlook && signal) el('flow-call').textContent = signal.label+'　'+signal.name;
      const funding = x=>'五日净申购 '+x.net+' 亿，'+x.positive+'/'+x.covered+' 只净申购';
      const event = x=>x.event?x.event.date.slice(5)+' '+x.event.title+' · '+x.event.check:'暂无已核实的近期日程';
      el('op-active').innerHTML = plan.active.map(x=>
        line(x.name+'　'+x.label,funding(x)+'。'+event(x))).join('') || '暂无持续走强的主题';
      el('op-watch').innerHTML = plan.watch.map(x=>line(
        x.name+'　'+x.label,
        [x.branch+'方向，'+x.since.slice(5)+' 起关注',x.source+(x.cooled?'已降温':'尚未确认退潮'),
         funding(x),'风险参考 · '+x.pressure.reason,
         x.pressure.ratio!=null && '下跌成交压力为此前的 '+x.pressure.ratio.toFixed(2)+' 倍', x.check!==x.pressure.reason && x.check, event(x)].filter(Boolean).join('　')
      )).join('') || '暂无满足条件的方向';
      el('op-watch').innerHTML += plan.ended.map(x=>line(x.name+'　结束观察',x.reason)).join('');
      const next = plan.calendar.find(x=>x.days>0 && !x.hint);
      el('agenda-title').textContent = '预期日历　'+(next?next.date.slice(5)+' '+next.title:'暂无已核实的近期日程');
      el('agenda-list').innerHTML = plan.calendar.map(x=>{
        const url = /^https?:\/\//i.test(x.url) ? '　<a target="_blank" rel="noopener noreferrer" href="'+esc(x.url)+'">来源</a>' : '';
        return '<p><b>'+esc(x.date+'　'+x.title)+'</b>'+url+'<br><small>'+
          esc(x.status+' · '+x.themes.join('、')+'　'+x.check)+'</small></p>';
      }).join('') || '<small>未来 30 天暂无日程</small>';
    }
    el('flow-metrics').textContent = [
      s.transition!==s.state && s.transition,
      m.amount && '沪深 A 股成交 '+(m.amount/1e8).toFixed(0)+' 亿',
      m.activity && '近十日中位数的 '+m.activity+' 倍',
      m.top_share && m.leaders.join('、')+' 占行业成交 '+m.top_share+'%',
      m.total && m.funded+'/'+m.total+' 个主题近五日净申购',
      '行业、席位、融资和申赎截至 '+s.through
    ].filter(Boolean).join('　');
    el('flow-hypotheses').innerHTML = line(s.scenario,s.check)+flow.map(([k,x])=>{
      const from = x.sources.length?x.sources.join('、')+' 降温':'';
      const title = [label(k), from, x.target && '观察 '+x.target].filter(Boolean).join('　');
      return line(title,[x.reason,x.invalid,!x.target && x.watch.length && '日常关注 '+x.watch.join('、')].filter(Boolean).join('。'));
    }).join('')+p.updates.map(x=>line(x.day+'　'+x.target,x.status)).join('')+
      '<small>行业成交份额与 ETF 申赎分别验证，无法据此识别同一笔资金。</small>';
    el('flow-actors').innerHTML = p.behavior.map(x=>line(x.label+'　'+x.finding,x.evidence)).join('')+
      p.branches.map(x=>line(x.name+'　近十日上榜 '+x.days+' 天','最近 '+x.last+'，榜单净额合计 '+x.net+' 亿')).join('');
    el('flow-industries').innerHTML = Object.entries(p.industries).sort((a,b)=>b[1].share-a[1].share)
      .map(([name,x])=>'<p><em>'+esc(x.share.toFixed(2))+'%</em><b>'+esc(name)+'</b>'+esc(x.change)+
        '<br><small>近三日成交份额为此前的 '+esc(x.power)+' 倍　相对沪深 300 '+esc(x.rel3)+' 个百分点</small></p>')
      .join('') || '当期数据不足';
    el('flow-history').innerHTML = '<p>近 21 期公布的五日结果　'+Object.entries(s.recent_grades).map(([k,g])=>
      esc(label(k))+' '+esc(g.wins)+'/'+esc(g.count)).join('　')+
      '<br><small>命中要求跑赢沪深 300、在同类中排名前四分之一，并且行业成交份额上升或主题净申购。</small></p>'+
      [...p.verified.filter(x=>x.h!==5 || x.win==null), ...p.recent.slice().reverse()].map(x=>
        line(x.day+'　'+label(x.kind)+'　'+(x.target || '未提名')+'　'+x.h+'日 '+x.status,
          x.excess!=null?'相对沪深 300 '+x.excess+' 个百分点，'+
          (x.kind==='theme'?'净申购 '+x.change+' 亿':'成交份额变化 '+x.change+' 个百分点'):x.reason)).join('');
  }

  function renderDirections(r) {
    const view = document.getElementById('directions');
    view.hidden = !r?.day;
    if (view.hidden) return;
    const watch = r.watch.map(k=>k+' · '+r.items[k].discovery);
    document.getElementById('direction-summary').textContent =
      r.day.slice(5)+'　'+(watch.slice(0,3).join('　') || '暂无明确回流方向');
    document.getElementById('direction-status').textContent = [
      r.market, '转弱方向　'+(r.fading.join('、') || '暂无'),
      '截至 '+r.through+' 的申赎估算', '可评估 '+r.quality.directions+' / '+Object.keys(r.items).length+' 个方向'
    ].join('　');
    const money = n=>(n>0?'+':'')+(n/1e8).toFixed(2)+' 亿';
    document.getElementById('direction-list').innerHTML =
      [...new Set([...r.watch,...r.fading,...Object.keys(r.items)])].map(name=>{
        const v = r.items[name], f = v.flow;
        const pressure = r.opportunities?.detail?.[name]?.pressure;
      const label = [v.discovery || v.stage,pressure?.stage].filter(Boolean).join(' · ');
        const text = f.valid ? '近 5 日 '+money(f.net['5'])+'　近 20 日 '+money(f.net['20'])+
          ' · '+f.positive+'/'+f.covered+' 只净申购' : '披露不足 '+f.covered+'/'+f.total;
        return '<p'+(pressure?' title="'+esc(pressure.reason)+'"':'')+'><strong>'+esc(name)+'</strong>'+esc(label)+'<br><small>'+esc(text)+'</small></p>';
      }).join('');
    const matched = r.followups.filter(x=>r.fading.includes(x.source) && r.watch.includes(x.target));
    document.getElementById('direction-record').textContent = matched.map(x=>
      x.source+'转弱后，'+x.target+'五日跑赢沪深 300 共 '+x.wins+'/'+x.n+' 次'+(x.sparse?'（样本少）':'')
    ).join('　');
  }

  function renderAll() {
    const { ov, bt } = state;
    if (!ov) return;

    renderQuotes(ov);
    renderMarket(ov.sectors);
    renderDirections(ov.sectors);

    const latestBrief = (ov.briefs || []).find(b=>!ov.focus_code || b.kind==='premarket-'+state.selected);
    const firstJ = (ov.judgments || []).find(j=>j.etf_code===state.selected);
    const toneText = (firstJ && firstJ.market_tone)
      || (latestBrief ? (latestBrief.body_md || '').split('\n')[0].slice(0, 60) : '暂无综合判断。');
    document.getElementById('tone-tag').textContent = ov.market.session || '观察中';
    document.getElementById('tone-sentence').textContent = toneText;

    updateBrief(latestBrief);
    document.getElementById('event-stats').innerHTML =
      '<span>监测 ' + esc(ov.stats.total_news) + ' 条快讯</span><span>AI ' + esc(ov.stats.ai_calls_today) + ' 次</span>';

    if (state.expanded) {
      if (state.tab === 'events') renderEvents();
      else renderHistory(ov, bt);
    }
  }

  function renderEvents() {
    if (!state.ov) return;
    const allEvents = state.ov.focus_code
      ? matchedEvents(state.ov.analyses || [], state.selected) : state.ov.analyses || [];
    const importantEvents = allEvents.filter(a => a.severity === '高' || a.severity === '中');

    const shownEvents = dedupEvents(state.onlyImportant ? importantEvents : allEvents);
    document.getElementById('events-count').textContent = `去重后 ${shownEvents.length} 条`;
    document.getElementById('all-events').innerHTML = shownEvents.length
      ? shownEvents.map(a => renderFullEventRow(a)).join('')
      : '<div class="empty-tip">当前筛选条件下暂无事件，可切换「全部」查看。</div>';
  }

  function renderHistory(ov, bt) {
    const list = ov.history?.[state.selected] || [];
    document.getElementById('ledger').innerHTML = list.map(pastCall).join('') || '<p>尚无判断记录</p>';
    const stats = bt?.summary_by_etf || {};
    const sum = ov.focus_code ? (stats[state.selected] ? {[state.selected]:stats[state.selected]} : {}) : stats;
    document.getElementById('backtest-wrap').innerHTML = Object.keys(sum).length
      ? `<table><tr><th>ETF</th><th>样本</th><th>开盘跳空均值</th><th>T+1均值</th><th>T+3均值</th><th>T+5均值</th><th>T+1胜率</th><th>T+5胜率</th><th>高开回落率</th></tr>` +
        Object.entries(sum).map(([code, s]) =>
          `<tr><td><b>${esc(code)}</b> ${esc(s.name)}</td><td>${esc(s.sample_count)}</td>` +
          `<td>${fmtPct(s.avg_open_gap_pct)}</td><td>${fmtPct(s.avg_t1_pct)}</td><td>${fmtPct(s.avg_t3_pct)}</td><td>${fmtPct(s.avg_t5_pct)}</td>` +
          `<td>${(s.sample_count >= 10 ? esc(s.t1_win_rate_pct)+'%' : '样本不足')}</td><td>${(s.sample_count >= 10 ? esc(s.t5_win_rate_pct)+'%' : '样本不足')}</td>` +
          `<td>${s.high_open_samples < 10 || s.high_open_fade_rate_pct == null ? '—' : esc(s.high_open_fade_rate_pct) + '%'}</td></tr>`
        ).join('') + `</table>`
      : '<div class="empty-tip">暂无回测统计</div>';

    const checks = (ov.intraday_checks || []).filter(r=>!ov.focus_code || r.etf_code===state.selected);
    document.getElementById('checks-wrap').innerHTML = checks.length
      ? `<table><tr><th>日期</th><th>时点</th><th>ETF</th><th>开盘</th><th>现涨跌</th><th>较均价</th><th>量比</th><th>结论</th><th>说明</th></tr>` +
        checks.slice(0, 15).map(c =>
          `<tr><td>${esc(c.trade_date)}</td><td>${esc(c.checkpoint)}</td><td><b>${esc(c.etf_code)}</b> ${esc(c.etf_name)}</td>` +
          `<td>${fmtPct(c.open_gap_pct)}</td><td>${fmtPct(c.cur_chg_pct)}</td><td>${fmtPct(c.vwap_diff_pct)}</td>` +
          `<td>${c.vol_ratio != null ? esc(Number(c.vol_ratio).toFixed(2)) + '×' : '—'}</td>` +
          `<td><span class="badge ${toneClass(c.verdict)}">${esc(c.verdict)}</span></td>` +
          `<td class="wrap-col">${esc(c.reason)}</td></tr>`
        ).join('') + `</table>`
      : '<div class="empty-tip">暂无盘中验证记录</div>';

    const reviews = (ov.reviews || []).filter(r=>!ov.focus_code || r.etf_code===state.selected);
    document.getElementById('reviews-wrap').innerHTML = reviews.length
      ? `<table><tr><th>日期</th><th>ETF</th><th>方向</th><th>事件定性</th><th>T+1</th><th>T+3</th><th>T+5</th><th>复盘</th></tr>` +
        reviews.slice(0, 20).map(r =>
          `<tr><td>${esc(r.event_date)}</td><td><b>${esc(r.etf_code)}</b></td><td>${esc(r.direction)}</td>` +
          `<td class="wrap-col">${esc(r.headline)}</td><td>${fmtPct(r.t1_pct)}</td><td>${fmtPct(r.t3_pct)}</td><td>${fmtPct(r.t5_pct)}</td>` +
          `<td><span class="badge">${esc(r.outcome)}</span></td></tr>`
        ).join('') + `</table>`
      : '<div class="empty-tip">暂无赛后复盘记录</div>';
  }

  let requestVersion = 0;
  let loading = false;

  function canRefreshQuotes() {
    if (document.hidden || actions.open || study.open) return false;
    // Do not replace a chart being inspected, an expanded article or a focused control.
    return !document.querySelector('.minute-picker:focus, .crosshair:not([hidden]), .cat-item[open], .insight[open], .evidence:not([hidden]), #security :focus-visible, .watch-row:focus-visible');
  }

  async function loadAll(automatic = false) {
    const version = ++requestVersion;
    loading = true;
    const get = async path => {
      const response = await fetch(BASE + path, { credentials: 'same-origin', cache: 'no-store' });
      if (!response.ok) throw Error(`HTTP ${response.status}`);
      return response.json();
    };
    try {
      const [ov, bt] = await Promise.all([
        get('/api/overview'),
        automatic ? state.bt : get('/api/backtest').catch(() => null),
      ]);
      if (version !== requestVersion || (automatic && !canRefreshQuotes())) return;
      state.ov = ov;
      state.bt = bt;
      if (automatic && state.expanded) {
        // Keep the open article or review table intact while refreshing the visible quote.
        renderQuotes(ov);
      } else {
        renderAll();
      }
    } catch (e) {
      if (version !== requestVersion) return;
      document.getElementById('live-stamp').textContent = state.ov ? '行情更新失败' : '加载失败';
      if (!automatic) showToast('加载失败：' + e.message);
    } finally {
      if (version === requestVersion) loading = false;
    }
  }

  // China standard time, with one extra minute to pick up the session's closing print.
  function refreshQuotes() {
    if (loading || !canRefreshQuotes()) return;
    const now = new Date(Date.now() + 8 * 3600000);
    const minute = now.getUTCHours() * 60 + now.getUTCMinutes();
    const weekday = now.getUTCDay();
    if (weekday === 0 || weekday === 6) return;
    if ((minute >= 570 && minute <= 691) || (minute >= 780 && minute <= 901)) loadAll(true);
  }

  async function trigger(path, btn, label) {
    btn.disabled = true;
    showToast(`正在执行：${label}…`);
    try {
      const r = await fetch(BASE + path, { method: 'POST', credentials: 'same-origin' });
      if (r.status === 409) throw Error('已有研判正在进行');
      if (!r.ok) throw Error(`HTTP ${r.status}`);
      const d = await r.json();
      if (path === '/api/scan') {
        showToast(`扫描完成：抓 ${d.fetched_raw} 条，新研判 ${d.analyzed_count} 条`);
      } else if (path.startsWith('/api/verify')) {
        const fallback = d.judgments.some(j=>j.model==='rule-fallback'||j.partial_fallback);
        showToast(label+'完成'+(fallback?'，部分或全部采用规则判断':''));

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
  document.getElementById('expand-research').addEventListener('click', () => {
    switchTab(state.tab, !state.expanded);
  });
  const watchlist = document.getElementById('etf-stream');
  watchlist.addEventListener('click', e => {
    const choice = e.target.closest('button[data-code]');
    if (!choice || !state.ov) return;
    if (state.expanded) switchTab(state.tab, false);
    if (state.selected === choice.dataset.code) return;
    state.selected = choice.dataset.code;
    state.briefOpen = false;
    renderAll();
    watchlist.querySelector('[aria-pressed="true"]')?.focus({ preventScroll: true });
  });
  document.getElementById('tone-brief-btn').addEventListener('click', () => {
    state.briefOpen = !state.briefOpen;
    updateBrief(state.ov?.briefs?.[0]);
  });
  function setEventFilter(important) {
    state.onlyImportant = important;
    for (const [id, active] of [['filter-imp', important], ['filter-all', !important]]) {
      const option = document.getElementById(id);
      option.classList.toggle('is-active', active);
      option.setAttribute('aria-pressed', String(active));
    }
    if (state.expanded && state.tab === 'events') renderEvents();
  }
  document.getElementById('filter-imp').addEventListener('click', () => setEventFilter(true));
  document.getElementById('filter-all').addEventListener('click', () => setEventFilter(false));
  function analyzeSelected(mode, button) {
    if (!state.selected || !state.ov) return showToast('请先选择一只基金');
    const query = new URLSearchParams({mode});
    if (state.ov.focus_code) query.set('code',state.selected);
    return trigger('/api/verify?'+query, button, state.selected+(mode==='deep'?' 详细分析':' 快速分析'));
  }
  document.getElementById('btn-deep')?.addEventListener('click', e => analyzeSelected('deep', e.currentTarget));
  document.getElementById('btn-judge')?.addEventListener('click', e => analyzeSelected('quick', e.currentTarget));
  document.getElementById('btn-scan')?.addEventListener('click', e => trigger('/api/scan', e.currentTarget, '扫描快讯'));
  document.getElementById('btn-premarket')?.addEventListener('click', e => trigger('/api/premarket', e.currentTarget, '更新盘前简报'));
  document.getElementById('btn-refresh')?.addEventListener('click', () => { showToast('正在刷新…'); loadAll(); });
  document.getElementById('goto-events')?.addEventListener('click', () => {
    setEventFilter(false);
    switchTab('events', true);
    const toggle = document.getElementById('expand-research');
    toggle.focus({ preventScroll: true });
    toggle.scrollIntoView({ block: 'nearest' });
  });

  loadAll();
  setInterval(refreshQuotes, 60000);
  document.addEventListener('visibilitychange', refreshQuotes);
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
<meta name="theme-color" content="#f5f5f6">
<title>A股雷达</title>
<link rel="stylesheet" href="{clean_base}/app.css">
</head>
<body>
<main class="workspace">
  <div class="brand-group">
    <a class="back-link" href="/"{back_attr} aria-label="返回 Famila"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="m15 5-7 7 7 7"/></svg></a>
    <svg class="radar-mark" viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" aria-hidden="true">
      <path d="M16 2a14 14 0 1 0 14 14M16 8a8 8 0 1 0 8 8"/>
      <path d="M16 16 26.5 5.5"/><circle cx="16" cy="16" r="2.9" fill="currentColor" stroke="none"/>
    </svg>
    <h1>A股雷达</h1>
    <details class="actions" id="actions">
      <summary aria-label="雷达操作"><svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="1.65"/><circle cx="12" cy="12" r="1.65"/><circle cx="19" cy="12" r="1.65"/></svg></summary>
      <div class="actions-list">
        <button type="button" id="btn-refresh">刷新行情</button>
        <button type="button" id="btn-judge">快速分析</button>
        <button type="button" id="btn-deep">详细分析</button>
        <button type="button" id="btn-scan">扫描快讯</button>
      </div>
    </details>
  </div>
  <section class="watch" aria-labelledby="watch-title">
    <div class="section-head"><h2 id="watch-title">自选</h2><span id="live-stamp" class="live-stamp" role="status">加载中…</span></div>
    <div class="etf-stream" id="etf-stream"></div>
  </section>
  <aside class="markets">
    <div class="section-head"><h2 id="market-title">海外关联</h2></div>
    <div class="ov-matrix" id="ov-matrix"></div>
  </aside>
  <section class="panel">
    <details id="market-flow" hidden>
      <summary><strong id="flow-title"></strong><span id="flow-brief"></span><span id="flow-call"></span></summary>
      <div id="outlook-region" hidden>
        <p id="phase-note"></p>
        <div id="periods" class="flow-columns"></div>
        <small>按自然日比较主题收盘涨跌。相似日期可能重叠，区间不代表保底收益。</small>
        <details><summary>银行、红利、电力与沪深 300</summary><div class="flow-columns" id="defensive-flow"></div></details>
      </div>
      <div id="flow-metrics"></div>
      <div class="flow-columns" id="opportunity-grid" hidden>
        <section><h3>当前走强</h3><div id="op-active"></div></section>
        <section><h3>潜伏观察</h3><div id="op-watch"></div></section>
      </div>
      <details id="agenda" hidden><summary id="agenda-title">预期日历</summary><div id="agenda-list"></div></details>
      <div class="flow-columns">
        <section><h3>退潮与可能去向</h3><div id="flow-hypotheses"></div></section>
        <section><h3>资金行为线索</h3><div id="flow-actors"></div></section>
      </div>
      <details><summary>行业成交与变化</summary><div id="flow-industries"></div></details>
      <details><summary>追踪与验证</summary><div id="flow-history"></div></details>
    </details>
    <div id="security" aria-live="polite"></div>
    <details id="directions" hidden>
      <summary><strong>行业资金</strong><span id="direction-summary"></span></summary>
      <p id="direction-status"></p>
      <div id="direction-list"></div>
      <small id="direction-record"></small>
    </details>
    <section class="research" id="research" aria-label="研判与复盘">
      <div class="section-head">
        <nav class="tabs" aria-label="研判与复盘">
          <button type="button" class="tab-btn is-active" data-tab="events" aria-pressed="true">事件研判</button>
          <button type="button" class="tab-btn" data-tab="history" aria-pressed="false">历史与复盘</button>
        </nav>
        <button type="button" class="text-link" id="expand-research" aria-expanded="false" aria-controls="research-detail">展开</button>
      </div>
      <div id="highlights"></div>
      <div id="research-detail" hidden>
        <div class="scroll-page" data-panel="events">
          <section class="market-outlook">
            <div class="section-head">
              <h2 id="tone-tag">市场概况</h2>
              <button type="button" class="text-link" id="tone-brief-btn" aria-controls="brief-popover" aria-expanded="false" hidden>盘前简报 ▾</button>
            </div>
            <div id="tone-sentence">正在读取最新综合判断…</div>
            <div class="brief-popover" id="brief-popover" hidden></div>
          </section>
          <div class="sheet">
            <div class="sec-head">
              <div>
                <h2 class="sec-title">事件分级与多米诺推演</h2>
                <span class="sec-sub" id="events-count"></span>
              </div>
              <div class="filter-row">
                <button type="button" class="chip-btn is-active" id="filter-imp" aria-pressed="true">仅看中高重要度</button>
                <button type="button" class="chip-btn" id="filter-all" aria-pressed="false">全部</button>
                <button type="button" class="btn" id="btn-premarket">更新盘前简报</button>
              </div>
            </div>
            <div id="all-events"></div>
            <div class="event-stats" id="event-stats"></div>
          </div>
        </div>

        <div class="scroll-page" data-panel="history" hidden>
          <div class="sheet">
            <div class="sec-head">
              <h2 class="sec-title">当前 ETF · 近期判断与到期复盘</h2>
            </div>
            <div id="ledger"></div>
          </div>
          <div class="sheet">
            <div class="sec-head">
              <h2 class="sec-title">历史事件样本</h2>
              <span class="sec-sub">缺失历史使用代理标的，事件日期后的首个交易日为第 1 日</span>
            </div>
            <div class="table-wrap" id="backtest-wrap"></div>
          </div>

          <div class="sheet">
            <div class="sec-head">
              <h2 class="sec-title">盘中验证历史</h2>
              <span class="sec-sub">结合开盘跳空、均价线与量比判定</span>
            </div>
            <div class="table-wrap" id="checks-wrap"></div>
          </div>

          <div class="sheet">
            <div class="sec-head">
              <h2 class="sec-title">事件复盘账本</h2>
              <span class="sec-sub">盘后自动回填 T+1 / T+3 / T+5 真实收益</span>
            </div>
            <div class="table-wrap" id="reviews-wrap"></div>
          </div>
        </div>
      </div>
    </section>
    <section class="feed" id="feed">
      <div class="section-head">
        <h2>相关消息</h2><button type="button" class="text-link" id="goto-events">全部事件 <span aria-hidden="true">›</span></button>
      </div>
      <div id="cat-list"></div>
    </section>
  </section>
</main>

<dialog id="study" aria-label="周期研判">
  <header class="section-head"><h2>周期研判</h2><button type="button">关闭</button></header>
  <article></article>
</dialog>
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
                        "focus_code": engine.focus_code(),
                        "judgments": engine.judgments(),
                        "history": engine.records(),
                        "sectors": book.overview() if (book := getattr(engine, "sector_book", None)) else {},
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
                    query = parse_qs(parsed.query, keep_blank_values=True)
                    modes, codes = query.get("mode", ["quick"]), query.get("code", [None])
                    if len(modes) != 1 or modes[0] not in ("quick", "deep") or len(codes) != 1:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid parameters"})
                        return
                    if codes[0] is not None and (not points.enabled(engine.watchlist)
                            or codes[0] not in {e["code"] for e in engine.watchlist["etfs"]}):
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid fund"})
                        return
                    self._send_json(HTTPStatus.OK, engine.run_etf_judgments(mode=modes[0], code=codes[0]))
                    return
                if parsed.path == "/api/premarket":
                    self._send_json(HTTPStatus.OK, engine.run_premarket_brief())
                    return
                if parsed.path == "/api/review":
                    self._send_json(HTTPStatus.OK, engine.run_review_backfill())
                    return
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            except BlockingIOError:
                self._send_json(HTTPStatus.CONFLICT, {"error":"busy"})
            except Exception as exc:
                log.exception("POST %s failed", parsed.path)
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    return ThreadingHTTPServer((engine.settings.web_host, engine.settings.web_port), Handler)
