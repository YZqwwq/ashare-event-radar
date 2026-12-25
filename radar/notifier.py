from __future__ import annotations

import json
import urllib.request
from typing import Any


class Notifier:
    """Optional webhook push (Feishu / WeCom / DingTalk / custom JSON webhook)."""

    def __init__(self, webhook_url: str = "") -> None:
        self.webhook_url = webhook_url.strip()

    def send(self, title: str, text: str, meta: dict[str, Any] | None = None) -> bool:
        if not self.webhook_url:
            return False
        payload: dict[str, Any]
        if "open.feishu.cn" in self.webhook_url:
            payload = {"msg_type": "text", "content": {"text": f"【{title}】\n{text}"}}
        elif "qyapi.weixin.qq.com" in self.webhook_url:
            payload = {"msgtype": "markdown", "markdown": {"content": f"### {title}\n{text}"}}
        else:
            payload = {"title": title, "text": text, "meta": meta or {}}
        req = urllib.request.Request(
            self.webhook_url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                return 200 <= resp.status < 300
        except Exception:
            return False
