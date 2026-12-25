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
  --bg: #0f1218;
  --card: #171c26;
  --line: #273042;
  --ink: #edf1f7;
  --sub: #98a4b8;
  --accent: #5b8cff;
  --up: #ef5350;
  --dn: #26a69a;
  --warn: #f59e0b;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  font: 14px/1.6 -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif;
  background: var(--bg);
  color: var(--ink);
}
header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 20px;
  border-bottom: 1px solid var(--line);
  background: #131720;
  position: sticky;
  top: 0;
  z-index: 5;
  flex-wrap: wrap;
}
.head-left { display: flex; align-items: center; gap: 12px; }
.back-link {
  display: inline-flex;
  align-items: center;
  padding: 5px 10px;
  border-radius: 8px;
  border: 1px solid var(--line);
  color: var(--ink);
  text-decoration: none;
  font-size: 12px;
  background: var(--card);
}
.back-link:hover { border-color: var(--accent); color: #fff; }
.back-link[hidden] { display: none; }
h1 { margin: 0; font-size: 16px; font-weight: 650; }
.sub { color: var(--sub); font-size: 12px; }
.actions { display: flex; gap: 8px; flex-wrap: wrap; }
button {
  border: 1px solid var(--line);
  background: var(--card);
  color: var(--ink);
  padding: 6px 12px;
  border-radius: 8px;
  cursor: pointer;
  font: inherit;
  font-size: 12px;
}
button.primary {
  background: var(--accent);
  border-color: transparent;
  color: #fff;
  font-weight: 600;
}
button:disabled { opacity: 0.5; cursor: default; }
main {
  max-width: 1180px;
  margin: 0 auto;
  padding: 18px;
  display: grid;
  gap: 16px;
}
.grid-3 {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: 12px;
}
.card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 14px 16px;
  overflow-x: auto;
}
.card h2 {
  margin: 0 0 10px;
  font-size: 14px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.pill {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  background: #232b3b;
  color: var(--sub);
}
.pill.high { background: rgba(239, 83, 80, 0.2); color: #ff8a80; }
.pill.mid { background: rgba(245, 158, 11, 0.2); color: #ffd180; }
.pill.ok { background: rgba(38, 166, 154, 0.2); color: #80cbc4; }
.up { color: var(--up); }
.dn { color: var(--dn); }
.ov-strip { display: flex; flex-wrap: wrap; gap: 8px; }
.ov-chip {
  padding: 6px 10px;
  border-radius: 8px;
  background: #121620;
  border: 1px solid var(--line);
  font-size: 12px;
}
.meta-row { margin-top: 6px; }
.theme-row { margin-top: 4px; }
.event-head { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.event-meta { margin-top: 4px; }
.inv-rule { margin-top: 5px; color: #ffd180; font-size: 12px; }
.reviews-wrap { margin-top: 12px; }
.toast-bar {
  position: fixed;
  right: 18px;
  bottom: 18px;
  padding: 9px 14px;
  border-radius: 10px;
  background: #232b3b;
  border: 1px solid var(--line);
  color: var(--ink);
  font-size: 12px;
  box-shadow: 0 10px 28px rgba(0, 0, 0, 0.35);
  z-index: 50;
}
.toast-bar[hidden] { display: none; }
table { width: 100%; border-collapse: collapse; font-size: 12px; }
th, td { text-align: left; padding: 7px 8px; border-bottom: 1px solid var(--line); }
th { color: var(--sub); font-weight: 500; white-space: nowrap; }
.event-item { padding: 10px 0; border-bottom: 1px solid var(--line); }
.event-item:last-child { border-bottom: 0; }
pre {
  white-space: pre-wrap;
  font-family: inherit;
  margin: 6px 0 0;
  color: #d7dfeb;
}
"""


DASHBOARD_JS = """(() => {
  const BASE = document.documentElement.dataset.base || '';
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fmtPct = v => v == null ? '—' : `<span class="${Number(v) >= 0 ? 'up' : 'dn'}">${Number(v) >= 0 ? '+' : ''}${Number(v).toFixed(2)}%</span>`;

  let toastTimer = null;
  function showToast(msg) {
    const el = document.getElementById('toast-bar');
    if (!el) return;
    el.textContent = msg;
    el.hidden = false;
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, 3600);
  }

  async function trigger(path, btn, label) {
    btn.disabled = true;
    showToast(`正在执行：${label}…`);
    try {
      const r = await fetch(BASE + path, { method: 'POST', credentials: 'same-origin' });
      if (!r.ok) throw Error(`HTTP ${r.status}`);
      const d = await r.json();
      if (path === '/api/scan') {
        showToast(`扫描完成：抓取 ${d.fetched_raw} 条，新增 ${d.inserted_new} 条，AI 研判 ${d.analyzed_count} 条`);
      } else if (path === '/api/verify') {
        showToast(`盘中验证完成（${(d.checks || []).length} 只标的已更新）`);
      } else if (path === '/api/premarket') {
        showToast(`已更新盘前简报：${d.title || ''}`);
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

  async function loadAll() {
    try {
      const [ovRes, btRes] = await Promise.all([
        fetch(BASE + '/api/overview', { credentials: 'same-origin', cache: 'no-store' }),
        fetch(BASE + '/api/backtest', { credentials: 'same-origin', cache: 'no-store' }),
      ]);
      if (!ovRes.ok || !btRes.ok) throw Error(`HTTP ${ovRes.status}/${btRes.status}`);
      const [ov, bt] = await Promise.all([ovRes.json(), btRes.json()]);

      document.getElementById('meta').textContent =
        `北京时间 ${ov.market.as_of_bj} · 今日AI调用 ${ov.stats.ai_calls_today} 次 · 累计监测 ${ov.stats.total_news} 条`;
      document.getElementById('session-tag').textContent = ov.market.session || '';

      document.getElementById('overseas').innerHTML = (ov.market.overseas_quotes || []).map(q =>
        `<div class="ov-chip"><b>${esc(q.name)}</b> ${esc(q.price ?? '—')} ${fmtPct(q.chg_pct)}</div>`
      ).join('');

      document.getElementById('etfs').innerHTML = (ov.market.etf_positions || []).map(p => `
        <div class="card">
          <h2><span>${esc(p.code)} ${esc(p.name)}</span><span class="pill ${p.crowded ? 'high' : 'ok'}">${esc(p.position_label)}</span></h2>
          <div>现价 <b>${esc(p.price)}</b>（当日 ${fmtPct(p.chg_pct)}，开盘跳空 ${fmtPct(p.open_gap_pct)}）</div>
          <div class="sub meta-row">5日 ${fmtPct(p.ret_5d_pct)} · 10日 ${fmtPct(p.ret_10d_pct)} · 20日 ${fmtPct(p.ret_20d_pct)} · 120日分位 ${esc(p.percentile_120d)}%</div>
          <div class="sub theme-row">${esc(p.theme)}</div>
        </div>`).join('');

      document.getElementById('checks').innerHTML = !(ov.intraday_checks || []).length
        ? '<div class="sub">暂无盘中验证记录</div>'
        : `<table><tr><th>日期</th><th>时点</th><th>ETF</th><th>高开</th><th>当前</th><th>较均价</th><th>量比</th><th>结论</th><th>说明</th></tr>` +
          ov.intraday_checks.slice(0, 12).map(c =>
            `<tr><td>${esc(c.trade_date)}</td><td>${esc(c.checkpoint)}</td><td>${esc(c.etf_code)} ${esc(c.etf_name)}</td>` +
            `<td>${fmtPct(c.open_gap_pct)}</td><td>${fmtPct(c.cur_chg_pct)}</td><td>${fmtPct(c.vwap_diff_pct)}</td>` +
            `<td>${esc(c.vol_ratio ?? '—')}</td>` +
            `<td><span class="pill ${c.verdict === '走通' ? 'ok' : c.verdict === '放弃' ? 'high' : 'mid'}">${esc(c.verdict)}</span></td>` +
            `<td>${esc(c.reason)}</td></tr>`
          ).join('') + `</table>`;

      document.getElementById('analyses').innerHTML = !(ov.analyses || []).length
        ? '<div class="sub">暂无高相关事件分析（可点右上角手动扫描）</div>'
        : ov.analyses.map(a => `<div class="event-item">
            <div class="event-head">
              <span class="pill ${a.severity === '高' ? 'high' : a.severity === '中' ? 'mid' : ''}">${esc(a.severity)}</span>
              <span class="pill">${esc(a.authenticity_level || '未分级')}</span>
              <span class="pill">${esc(a.event_stage || '')}</span>
              <span class="pill ok">${esc(a.action_bias || '')}</span>
              <b>${esc(a.headline_verdict || a.news_title)}</b>
            </div>
            <div class="sub event-meta">来源：${esc(a.source)} · ${esc(a.published_at)} · ${esc(a.session_tag)}</div>
            <pre>${esc(a.summary_md || a.news_summary || '')}</pre>
            ${a.invalidation_rule ? `<div class="inv-rule">证伪条件：${esc(a.invalidation_rule)}</div>` : ''}
          </div>`).join('');

      const sum = bt.summary_by_etf || {};
      document.getElementById('backtest').innerHTML =
        `<table><tr><th>ETF</th><th>样本数</th><th>平均开盘跳空</th><th>T+1均值</th><th>T+3均值</th><th>T+5均值</th><th>T+1胜率</th><th>T+5胜率</th><th>高开回落率</th></tr>` +
        Object.entries(sum).map(([code, s]) =>
          `<tr><td>${esc(code)} ${esc(s.name)}</td><td>${esc(s.sample_count)}</td>` +
          `<td>${fmtPct(s.avg_open_gap_pct)}</td><td>${fmtPct(s.avg_t1_pct)}</td><td>${fmtPct(s.avg_t3_pct)}</td><td>${fmtPct(s.avg_t5_pct)}</td>` +
          `<td>${esc(s.t1_win_rate_pct)}%</td><td>${esc(s.t5_win_rate_pct)}%</td>` +
          `<td>${s.high_open_fade_rate_pct == null ? '—' : esc(s.high_open_fade_rate_pct) + '%'}</td></tr>`
        ).join('') + `</table>`;

      document.getElementById('briefs').innerHTML = !(ov.briefs || []).length
        ? '<div class="sub">暂无简报</div>'
        : ov.briefs.slice(0, 3).map(b => `<div class="event-item"><b>${esc(b.title)}</b><pre>${esc(b.body_md)}</pre></div>`).join('');

      document.getElementById('reviews').innerHTML = !(ov.reviews || []).length
        ? ''
        : `<table><tr><th>日期</th><th>ETF</th><th>方向</th><th>事件</th><th>T+1</th><th>T+3</th><th>T+5</th><th>复盘</th></tr>` +
          ov.reviews.slice(0, 15).map(r =>
            `<tr><td>${esc(r.event_date)}</td><td>${esc(r.etf_code)}</td><td>${esc(r.direction)}</td>` +
            `<td>${esc(r.headline)}</td><td>${fmtPct(r.t1_pct)}</td><td>${fmtPct(r.t3_pct)}</td><td>${fmtPct(r.t5_pct)}</td>` +
            `<td>${esc(r.outcome)}</td></tr>`
          ).join('') + `</table>`;
    } catch (e) {
      document.getElementById('meta').textContent = '加载失败：' + e.message;
    }
  }

  document.getElementById('btn-scan')?.addEventListener('click', e => trigger('/api/scan', e.currentTarget, '快讯扫描'));
  document.getElementById('btn-verify')?.addEventListener('click', e => trigger('/api/verify', e.currentTarget, '盘中验证'));
  document.getElementById('btn-premarket')?.addEventListener('click', e => trigger('/api/premarket', e.currentTarget, '盘前简报'));
  document.getElementById('btn-refresh')?.addEventListener('click', () => { showToast('正在刷新…'); loadAll(); });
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
<title>A股事件预判雷达 · 588170 / 159507 / 159050</title>
<link rel="stylesheet" href="{clean_base}/app.css">
</head>
<body>
<header>
  <div class="head-left">
    <a class="back-link" href="/"{back_attr}>← 返回 Famila</a>
    <div>
      <h1>A股事件预判雷达</h1>
      <div class="sub" id="meta">加载中…</div>
    </div>
  </div>
  <div class="actions">
    <button type="button" class="primary" id="btn-scan">立即扫描快讯</button>
    <button type="button" id="btn-verify">盘中验证</button>
    <button type="button" id="btn-premarket">生成盘前简报</button>
    <button type="button" id="btn-refresh">刷新</button>
  </div>
</header>
<main>
  <section class="card">
    <h2>隔夜 / 实时海外映射 <span class="sub" id="session-tag"></span></h2>
    <div class="ov-strip" id="overseas"></div>
  </section>
  <section class="grid-3" id="etfs"></section>
  <section class="card">
    <h2>最新盘中剧本验证（09:35 / 10:00 / 14:40）</h2>
    <div id="checks" class="sub">暂无记录</div>
  </section>
  <section class="card">
    <h2>事件分级与多米诺推演</h2>
    <div id="analyses" class="sub">暂无记录</div>
  </section>
  <section class="card">
    <h2>3年历史同类事件剧本统计（自动对齐底层代理指数）</h2>
    <div id="backtest" class="sub">加载中…</div>
  </section>
  <section class="card">
    <h2>盘前简报 &amp; 赛后复盘账本</h2>
    <div id="briefs" class="sub">暂无简报</div>
    <div id="reviews" class="reviews-wrap"></div>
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
                        "analyses": engine.db.recent_analyses(20),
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
