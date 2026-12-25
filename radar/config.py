from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

BJ_TZ = ZoneInfo("Asia/Shanghai")
ROOT_DIR = Path(__file__).resolve().parent.parent


def load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


@dataclass(frozen=True)
class Settings:
    root_dir: Path
    data_dir: Path
    db_path: Path
    watchlist_path: Path
    playbook_path: Path
    openai_api_key: str
    openai_base_url: str
    openai_model: str
    daily_ai_limit: int
    web_host: str
    web_port: int
    webhook_url: str
    scan_interval_sec: int
    official_interval_sec: int

    def load_watchlist(self) -> dict[str, Any]:
        return json.loads(self.watchlist_path.read_text(encoding="utf-8"))

    def load_playbook(self) -> list[dict[str, Any]]:
        return json.loads(self.playbook_path.read_text(encoding="utf-8"))


def load_settings() -> Settings:
    env_file = os.environ.get("RADAR_ENV_FILE")
    if env_file:
        load_dotenv(Path(env_file))
    load_dotenv(ROOT_DIR / ".env")
    load_dotenv(Path("/etc/ashare-radar/radar.env"))

    data_dir = Path(os.environ.get("RADAR_DATA_DIR", str(ROOT_DIR / "data")))
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = Path(os.environ.get("RADAR_DB_PATH", str(data_dir / "radar.db")))

    openai_key = (
        os.environ.get("OPENAI_API_KEY")
        or os.environ.get("RADAR_OPENAI_API_KEY")
        or os.environ.get("FAMILA_OPENAI_API_KEY")
        or ""
    ).strip()
    openai_base = (
        os.environ.get("OPENAI_BASE_URL")
        or os.environ.get("RADAR_OPENAI_BASE_URL")
        or "https://api.openai.com/v1"
    ).strip().rstrip("/")
    openai_model = os.environ.get("OPENAI_MODEL", "gpt-5.4-mini").strip()

    return Settings(
        root_dir=ROOT_DIR,
        data_dir=data_dir,
        db_path=db_path,
        watchlist_path=ROOT_DIR / "config" / "watchlist.json",
        playbook_path=ROOT_DIR / "config" / "history_playbook.json",
        openai_api_key=openai_key,
        openai_base_url=openai_base,
        openai_model=openai_model,
        daily_ai_limit=max(1, int(os.environ.get("DAILY_AI_CALL_LIMIT", "40"))),
        web_host=os.environ.get("RADAR_WEB_HOST", "127.0.0.1").strip(),
        web_port=int(os.environ.get("RADAR_WEB_PORT", "8788")),
        webhook_url=os.environ.get("RADAR_WEBHOOK_URL", "").strip(),
        scan_interval_sec=max(60, int(os.environ.get("RADAR_SCAN_INTERVAL_SEC", "180"))),
        official_interval_sec=max(300, int(os.environ.get("RADAR_OFFICIAL_INTERVAL_SEC", "900"))),
    )
