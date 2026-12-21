"""把芝麻网页上的操作录下来（受控 Chrome 窗口 + 持久化配置，只需登录一次）。

用法：
    C:\\Python314\\python.exe scripts\\capture_zhima.py

窗口里登录后，选 deepseek-v4.1-flash，贴一张图发送。所有请求会写进
data/zm-capture/requests.jsonl，疑似带图的请求单独写 data/zm-capture/media.jsonl。
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "data" / "zm-profile"
OUT = ROOT / "data" / "zm-capture"
OUT.mkdir(parents=True, exist_ok=True)
ALL_LOG = OUT / "requests.jsonl"
MEDIA_LOG = OUT / "media.jsonl"
ENTRY = "https://zhima.taiji.com.cn/agent/"

MEDIA_HINTS = ("base64", "image", "attachment", "fileId", "file_id", "media", "upload")


def stamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def append(path: Path, record: dict) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def main() -> int:
    ALL_LOG.write_text("", encoding="utf-8")
    MEDIA_LOG.write_text("", encoding="utf-8")
    with sync_playwright() as pw:
        context = pw.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE),
            channel="chrome",
            headless=False,
            no_viewport=True,
            args=["--start-maximized"],
        )

        def on_request(request) -> None:
            try:
                body = request.post_data
            except Exception:  # noqa: BLE001
                body = None
            record = {
                "ts": stamp(),
                "method": request.method,
                "url": request.url,
                "type": request.resource_type,
                "body_len": len(body) if body else 0,
                "body": (body or "")[:1200],
            }
            append(ALL_LOG, record)
            lowered = (body or "").lower()
            if request.method in {"POST", "PUT", "PATCH"} and any(h.lower() in lowered for h in MEDIA_HINTS):
                record["body"] = (body or "")[:6000]
                append(MEDIA_LOG, record)

        def on_response(response) -> None:
            request = response.request
            if request.method not in {"POST", "PUT", "PATCH", "GET"}:
                return
            content_type = response.headers.get("content-type", "")
            if "json" not in content_type and "event-stream" not in content_type:
                return
            try:
                text = response.text()
            except Exception:  # noqa: BLE001
                return
            if not any(word in text for word in ("sessionId", "不支持图片", "attachment", "fileId")):
                return
            append(OUT / "responses.jsonl", {
                "ts": stamp(),
                "status": response.status,
                "url": response.url,
                "body": text[:4000],
            })

        context.on("request", on_request)
        context.on("response", on_response)

        page = context.pages[0] if context.pages else context.new_page()
        page.goto(ENTRY, timeout=60000, wait_until="domcontentloaded")
        print("窗口已打开：", ENTRY, flush=True)
        print("请在这里登录 → 选 deepseek-v4.1-flash → 贴图 → 发送。", flush=True)
        print(f"录制写入：{OUT}", flush=True)

        deadline = time.time() + 20 * 60
        while time.time() < deadline:
            try:
                if not context.pages:
                    break
                time.sleep(2)
            except Exception:  # noqa: BLE001
                break
        try:
            context.close()
        except Exception:  # noqa: BLE001
            pass
    print("录制结束。", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
