from __future__ import annotations

import argparse
import json
import logging
import signal
import threading

from .config import load_settings
from .service import RadarEngine, start_scheduler
from .web import create_server


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(description="A-share event-driven ETF radar")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("serve", help="Run 7x24 scheduler + local web dashboard")
    sub.add_parser("snapshot", help="Fetch live quotes and position odds for 588170/159507/159050")
    p_bt = sub.add_parser("backtest", help="Run 3-year historical playbook empirical stats")
    p_bt.add_argument("--category", default=None)
    p_scan = sub.add_parser("scan", help="Run one-shot 4-source news scan and AI deduction")
    p_scan.add_argument("--no-official", action="store_true")
    p_scan.add_argument("--max-ai", type=int, default=2)
    p_scan.add_argument("--min-score", type=int, default=5)
    p_ver = sub.add_parser("verify", help="Run intraday VWAP & gap verification")
    p_ver.add_argument("--checkpoint", default=None)
    p_jdg = sub.add_parser("judge", help="Analyze one watchlist ETF")
    p_jdg.add_argument("--code", help="ETF code from the watchlist")
    p_jdg.add_argument("--checkpoint", default=None)
    p_jdg.add_argument("--mode", choices=("quick", "deep"), default="quick")
    sub.add_parser("premarket", help="Generate pre-market briefing")
    sub.add_parser("review", help="Backfill T+1/T+3/T+5 review ledger")

    sector = sub.add_parser("sectors", help="补齐行业资金和自选收盘观察")
    sector.add_argument("--from-date", help="开始日期 YYYY-MM-DD，默认回补近 75 个自然日")
    args = parser.parse_args()
    settings = load_settings()
    if args.cmd == "sectors":
        from datetime import datetime
        from .config import BJ_TZ
        from .sector_book import SectorBook
        book = SectorBook(settings.data_dir, [x["code"] for x in settings.load_watchlist()["etfs"]])
        print(json.dumps(book.refresh(datetime.now(BJ_TZ), args.from_date), ensure_ascii=False, indent=2))
        return
    engine = RadarEngine(settings)

    try:
        if args.cmd == "snapshot":
            print(json.dumps(engine.snapshot_market(), ensure_ascii=False, indent=2))
        elif args.cmd == "backtest":
            print(json.dumps(engine.run_backtest(category=args.category), ensure_ascii=False, indent=2))
        elif args.cmd == "scan":
            res = engine.run_news_scan(
                include_official=not args.no_official,
                max_ai_items=args.max_ai,
                min_rule_score=args.min_score,
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
        elif args.cmd == "verify":
            print(json.dumps(engine.run_intraday_verify(checkpoint=args.checkpoint), ensure_ascii=False, indent=2))
        elif args.cmd == "judge":
            print(json.dumps(engine.run_etf_judgments(checkpoint=args.checkpoint, mode=args.mode, code=args.code), ensure_ascii=False, indent=2))
        elif args.cmd == "premarket":
            print(json.dumps(engine.run_premarket_brief(), ensure_ascii=False, indent=2))
        elif args.cmd == "review":
            print(json.dumps(engine.run_review_backfill(), ensure_ascii=False, indent=2))
        elif args.cmd == "serve":
            stop_event = threading.Event()
            server = create_server(engine)
            start_scheduler(engine, stop_event)

            def _shutdown(*_a: object) -> None:
                stop_event.set()
                threading.Thread(target=server.shutdown, daemon=True).start()

            signal.signal(signal.SIGTERM, _shutdown)
            signal.signal(signal.SIGINT, _shutdown)
            logging.getLogger("ashare_radar").info(
                "Web dashboard listening on http://%s:%d", settings.web_host, settings.web_port
            )
            server.serve_forever()
            server.server_close()
    finally:
        engine.close()


if __name__ == "__main__":
    main()
