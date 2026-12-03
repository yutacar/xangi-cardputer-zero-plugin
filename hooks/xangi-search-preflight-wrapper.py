#!/usr/bin/env python3
"""xangi-search-preflight フックの条件付きラッパー。

CardputerZero 経由（channel_id が "cardputer-zero:" で始まるターン）では
毎ターンの事前検索（preflight）をスキップしてレスポンスを高速化する。
Discord / Telegram / 通常 Web / Even Terminal などは従来どおり元のフックを実行する。

フェイルオープン設計: 解析エラー等が発生しても本体応答は止めない。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

DEFAULT_ORIGINAL_HOOK = os.path.join(
    os.path.expanduser("~"),
    "ai-assistant-workspace",
    ".xangi",
    "extensions",
    "sources",
    "karaage0703--xangi-search",
    ".venv",
    "bin",
    "xangi-search-preflight-hook",
)
SKIP_CHANNEL_PREFIXES = ("cardputer-zero:",)


def should_skip_preflight(payload: object) -> bool:
    """UserPromptSubmit フック入力から preflight をスキップすべきか判定する。"""
    if not isinstance(payload, dict):
        return False
    channel_id = str(payload.get("channel_id") or "").strip().lower()
    if any(channel_id.startswith(prefix) for prefix in SKIP_CHANNEL_PREFIXES):
        return True
    return False


def main() -> int:
    """stdin の JSON を検査し、対象外のみ元の preflight フックへ透過転送する。"""
    raw_stdin = sys.stdin.buffer.read()
    try:
        payload = json.loads(raw_stdin.decode("utf-8")) if raw_stdin else {}
    except (UnicodeDecodeError, json.JSONDecodeError):
        payload = {}

    if should_skip_preflight(payload):
        return 0

    original_hook = os.environ.get("XANGI_PREFLIGHT_ORIGINAL_HOOK", DEFAULT_ORIGINAL_HOOK).strip()
    if not original_hook or not os.path.isfile(original_hook):
        return 0

    try:
        completed = subprocess.run(
            [original_hook, *sys.argv[1:]],
            input=raw_stdin,
            stdout=subprocess.PIPE,
            stderr=sys.stderr.buffer,
            check=False,
        )
        if completed.stdout:
            sys.stdout.buffer.write(completed.stdout)
            sys.stdout.buffer.flush()
        return int(completed.returncode)
    except OSError:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
