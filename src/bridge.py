#!/usr/bin/env python3
"""CardputerZero <-> xangi HTTP/SSE Bridge サーバー（Python 標準ライブラリのみ）。

機能:
  - GET  /health    : 稼働確認
  - *    /api/*     : 母艦上の xangi Web API (XANGI_BASE_URL) へ安全に中継（Bearer 認証保護付き）
    - GET /api/events/stream: バッファリングせず行単位でリアルタイム SSE 透過中継
    - GET /api/sessions/<id>?compact=1&limit=30: 母艦側で末尾トリム＆メタデータ除去し軽量返却

設定はすべて環境変数（または bridge/.env）で行う:
  CPZ_BRIDGE_HOST     待受アドレス（既定 0.0.0.0）
  CPZ_BRIDGE_PORT     待受ポート（既定 8795）
  CPZ_BRIDGE_TOKEN    Bearer トークン（設定時は全 /api/* で必須）
  XANGI_BASE_URL      中継先 xangi URL（既定 http://127.0.0.1:18888）
"""

from __future__ import annotations

import hmac
import ipaddress
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MAX_BODY_BYTES = int(os.environ.get("CPZ_BRIDGE_MAX_BODY_BYTES", str(2 * 1024 * 1024)))


def load_dotenv(path: Path) -> None:
    """bridge/.env が存在すれば未設定の環境変数へ読み込む。"""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key and key not in os.environ:
            os.environ[key] = val


load_dotenv(Path(__file__).resolve().parent.parent / ".env")

HOST = os.environ.get("CPZ_BRIDGE_HOST", "0.0.0.0").strip()
PORT = int(os.environ.get("CPZ_BRIDGE_PORT", "8795"))
TOKEN = os.environ.get("CPZ_BRIDGE_TOKEN", "").strip()
XANGI_BASE_URL = os.environ.get("XANGI_BASE_URL", "http://127.0.0.1:18888").strip().rstrip("/")
DEVICES_REGISTRY_PATH = Path(
    os.environ.get("CPZ_DEVICES_REGISTRY", str(Path.home() / ".config" / "xangi-cpz-devices.json"))
)
LEGACY_SENSOR_ENV_PATH = Path(
    os.environ.get("CPZ_SENSOR_ENV_PATH", str(Path.home() / ".config" / "xangi-cpz-sensor.env"))
)
_SAFE_TOKEN_RE = re.compile(r"[^a-zA-Z0-9._-]")


class DeviceRegistry:
    """複数台 CardputerZero の端末 ID と最新 IP をスレッドセーフに自動追跡・永続化する。"""

    def __init__(self, registry_path: Path, legacy_env_path: Path) -> None:
        self.registry_path = registry_path
        self.legacy_env_path = legacy_env_path
        self._lock = threading.Lock()
        self._data: dict = {"default_device": "", "devices": {}}
        self._load()

    def _load(self) -> None:
        try:
            if self.registry_path.is_file():
                loaded = json.loads(self.registry_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and isinstance(loaded.get("devices"), dict):
                    self._data = {
                        "default_device": str(loaded.get("default_device") or ""),
                        "devices": dict(loaded["devices"]),
                    }
        except (OSError, ValueError):
            pass

    @staticmethod
    def _sanitize_token(raw: str, fallback: str) -> str:
        cleaned = _SAFE_TOKEN_RE.sub("", (raw or "").strip())[:32]
        return cleaned or fallback

    @staticmethod
    def _normalize_remote_ip(raw_ip: str) -> str | None:
        try:
            ip_obj = ipaddress.ip_address(raw_ip.strip())
        except ValueError:
            return None
        if ip_obj.is_loopback or ip_obj.is_unspecified:
            return None
        return str(ip_obj)

    def _save_atomic(self) -> None:
        self.registry_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.registry_path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp_path, 0o600)
        except OSError:
            pass
        os.replace(tmp_path, self.registry_path)

        default_id = self._data.get("default_device", "")
        default_entry = self._data.get("devices", {}).get(default_id)
        if isinstance(default_entry, dict) and default_entry.get("ssh_target"):
            self.legacy_env_path.parent.mkdir(parents=True, exist_ok=True)
            env_tmp = self.legacy_env_path.with_suffix(".tmp")
            env_tmp.write_text(
                f"CPZ_SSH_TARGET={default_entry['ssh_target']}\nCPZ_DEVICE_ID={default_id}\n",
                encoding="utf-8",
            )
            try:
                os.chmod(env_tmp, 0o600)
            except OSError:
                pass
            os.replace(env_tmp, self.legacy_env_path)

    def record(self, device_id: str, client_ip: str, ssh_user: str = "pi") -> bool:
        """CardputerZero からのアクセス元 IP を記録し、変更時のみディスクへ永続化する。"""
        ip_str = self._normalize_remote_ip(client_ip)
        if not ip_str:
            return False
        norm_id = self._sanitize_token(device_id, "default")
        norm_user = self._sanitize_token(ssh_user, "pi")
        ssh_target = f"{norm_user}@{ip_str}"
        now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        with self._lock:
            devices = self._data.setdefault("devices", {})
            prev = devices.get(norm_id)
            changed = (
                prev is None
                or prev.get("ip") != ip_str
                or prev.get("ssh_user") != norm_user
                or self._data.get("default_device") != norm_id
            )
            devices[norm_id] = {
                "device_id": norm_id,
                "ip": ip_str,
                "ssh_user": norm_user,
                "ssh_target": ssh_target,
                "last_seen": now_iso,
            }
            self._data["default_device"] = norm_id
            if changed:
                try:
                    self._save_atomic()
                except OSError as exc:
                    sys.stderr.write(f"[cpz-bridge] device registry save error: {exc}\n")
            return changed

    def snapshot(self) -> dict:
        """登録済み全デバイスのスナップショットを返す。"""
        with self._lock:
            return {
                "default_device": self._data.get("default_device", ""),
                "devices": dict(self._data.get("devices", {})),
            }


DEVICE_REGISTRY = DeviceRegistry(DEVICES_REGISTRY_PATH, LEGACY_SENSOR_ENV_PATH)

_HOOK_BLOCK_RE = re.compile(
    r"\[USER PROMPT HOOK CONTEXT:[^\]]*\].*?\[END USER PROMPT HOOK CONTEXT:[^\]]*\]",
    re.DOTALL,
)
_HOOK_TAIL_RE = re.compile(r"\[USER PROMPT HOOK CONTEXT:[^\]]*\].*$", re.DOTALL)
_XML_BLOCK_RE = re.compile(
    r"<(system-reminder|system_instruction|context|metadata|tool_call|tool_response|xangi_search_preflight)[^>]*>.*?</\1>",
    re.DOTALL | re.IGNORECASE,
)


def _extract_compact_text(value: object) -> str:
    """dict / list / 文字列から人間が読む本文のみを抽出して軽量化する。"""
    if value is None:
        return ""
    if isinstance(value, str):
        text = _HOOK_BLOCK_RE.sub("", value)
        text = _HOOK_TAIL_RE.sub("", text)
        text = _XML_BLOCK_RE.sub("", text)
        return text.strip()
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, dict) and str(item.get("type") or "") in (
                "tool_use",
                "tool_result",
                "thinking",
                "reasoning",
            ):
                continue
            extracted = _extract_compact_text(item)
            if extracted:
                parts.append(extracted)
        return "\n".join(parts)
    if isinstance(value, dict):
        if str(value.get("type") or "") in ("tool_use", "tool_result", "thinking", "reasoning"):
            return ""
        for key in ("text", "result", "response", "message", "content"):
            if key in value:
                extracted = _extract_compact_text(value.get(key))
                if extracted:
                    return extracted
        return ""
    return str(value)


def compact_session_payload(payload: dict, limit: int = 30, max_chars: int = 2000) -> dict:
    """xangi のセッション詳細 JSON を CardputerZero 向けに末尾 limit 件へ軽量化する。"""
    if not isinstance(payload, dict):
        return {}
    raw_messages = payload.get("messages")
    if not isinstance(raw_messages, list):
        return payload

    safe_limit = max(1, min(int(limit), 100))
    trimmed: list[dict] = []
    for msg in reversed(raw_messages):
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "")
        if role not in ("user", "assistant"):
            continue
        text = _extract_compact_text(msg.get("content"))
        if not text:
            continue
        if len(text) > max_chars:
            text = text[: max_chars - 1].rstrip() + "…"
        trimmed.append(
            {
                "id": str(msg.get("id") or ""),
                "role": role,
                "content": text,
                "createdAt": str(msg.get("createdAt") or ""),
            }
        )
        if len(trimmed) >= safe_limit:
            break
    trimmed.reverse()

    return {
        "id": payload.get("id"),
        "title": payload.get("title"),
        "platform": payload.get("platform"),
        "updatedAt": payload.get("updatedAt"),
        "messageCount": payload.get("messageCount", len(raw_messages)),
        "messages": trimmed,
    }


def is_safe_api_path(pathname: str) -> bool:
    """/api/ 配下の安全なパスかを検証する（パストラバーサル防止）。"""
    if not pathname.startswith("/api/"):
        return False
    decoded = urllib.parse.unquote(pathname)
    segments = [seg for seg in decoded.split("/") if seg]
    return ".." not in segments and "\\" not in decoded


class BridgeHandler(BaseHTTPRequestHandler):
    """CardputerZero からの /health, /api/* リクエストを処理するハンドラ。"""

    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: object) -> None:
        sys.stderr.write(f"[cpz-bridge] {self.address_string()} - {fmt % args}\n")

    def _send_json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        if not TOKEN:
            return True
        auth = self.headers.get("Authorization", "")
        given = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        if hmac.compare_digest(given.encode("utf-8"), TOKEN.encode("utf-8")):
            return True
        self._send_json(401, {"error": "unauthorized"})
        return False

    def _read_body(self) -> bytes | None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length < 0 or length > MAX_BODY_BYTES:
            self._send_json(413, {"error": f"payload too large (max {MAX_BODY_BYTES} bytes)"})
            return None
        return self.rfile.read(length) if length > 0 else b""

    def _proxy_sse_to_xangi(self, upstream_url: str) -> None:
        """SSE (/api/events/stream) をバッファリングせず行単位でリアルタイム透過中継する。"""
        headers = {"Accept": "text/event-stream"}
        req = urllib.request.Request(upstream_url, method="GET", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=300.0) as resp:
                self.close_connection = True
                self.send_response(resp.status)
                self.send_header(
                    "Content-Type",
                    resp.headers.get("Content-Type", "text/event-stream; charset=utf-8"),
                )
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.send_header("X-Accel-Buffering", "no")
                self.end_headers()
                for raw_line in resp:
                    try:
                        self.wfile.write(raw_line)
                        self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        break
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            self.send_response(exc.code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except Exception as exc:
            self._send_json(502, {"error": f"xangi SSE upstream error: {exc}"})

    def _proxy_to_xangi(self, method: str, body: bytes | None = None) -> None:
        """/api/* リクエストを母艦上の xangi Web API へ中継する。"""
        parsed = urllib.parse.urlsplit(self.path)
        pathname = parsed.path
        if not is_safe_api_path(pathname):
            self._send_json(400, {"error": "invalid api path"})
            return

        query_params = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)

        # SSE エンドポイントは必ず透過ストリーミング中継する
        if method == "GET" and pathname == "/api/events/stream":
            self._proxy_sse_to_xangi(f"{XANGI_BASE_URL}{self.path}")
            return

        # CardputerZero 向けのセッション詳細軽量化 (GET /api/sessions/<id>?compact=1&limit=30)
        want_compact = (
            method == "GET"
            and pathname.startswith("/api/sessions/")
            and pathname.count("/") == 3
            and query_params.get("compact", [""])[0] in ("1", "true", "yes")
        )
        compact_limit = 30
        if want_compact:
            try:
                compact_limit = int(query_params.get("limit", ["30"])[0])
            except ValueError:
                compact_limit = 30
            upstream_query_items = [
                (k, v)
                for k, values in query_params.items()
                if k not in ("compact", "limit")
                for v in values
            ]
            upstream_query = urllib.parse.urlencode(upstream_query_items)
            upstream_path = f"{pathname}?{upstream_query}" if upstream_query else pathname
        else:
            upstream_path = self.path

        upstream_url = f"{XANGI_BASE_URL}{upstream_path}"
        headers = {}
        content_type = self.headers.get("Content-Type")
        if content_type:
            headers["Content-Type"] = content_type
        accept = self.headers.get("Accept")
        if accept:
            headers["Accept"] = accept
        req = urllib.request.Request(upstream_url, data=body, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=120.0) as resp:
                resp_ct = resp.headers.get("Content-Type", "application/json; charset=utf-8")
                if "text/event-stream" in resp_ct.lower():
                    self.close_connection = True
                    self.send_response(resp.status)
                    self.send_header("Content-Type", resp_ct)
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "close")
                    self.send_header("X-Accel-Buffering", "no")
                    self.end_headers()
                    for raw_line in resp:
                        try:
                            self.wfile.write(raw_line)
                            self.wfile.flush()
                        except (BrokenPipeError, ConnectionResetError, OSError):
                            break
                    return

                raw = resp.read()
                if want_compact and resp.status == 200:
                    try:
                        parsed_json = json.loads(raw.decode("utf-8"))
                        compacted = compact_session_payload(parsed_json, limit=compact_limit)
                        raw = json.dumps(compacted, ensure_ascii=False).encode("utf-8")
                        resp_ct = "application/json; charset=utf-8"
                    except (ValueError, UnicodeDecodeError):
                        pass

                self.send_response(resp.status)
                self.send_header("Content-Type", resp_ct)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            self.send_response(exc.code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except Exception as exc:
            self._send_json(502, {"error": f"xangi upstream error: {exc}"})

    def _record_client_device(self) -> None:
        """認証済み CardputerZero リクエストの端末 ID と接続元 IP を自動追跡する。"""
        device_id = self.headers.get("X-CPZ-Device-Id", "")
        ssh_user = self.headers.get("X-CPZ-Device-User", "pi")
        client_ip = self.client_address[0] if self.client_address else ""
        if DEVICE_REGISTRY.record(device_id=device_id, client_ip=client_ip, ssh_user=ssh_user):
            sys.stderr.write(
                f"[cpz-bridge] device updated: id={device_id or 'default'} ip={client_ip} user={ssh_user}\n"
            )

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0].rstrip("/")
        if path in ("", "/", "/health"):
            self._send_json(200, {"ok": True, "xangi": XANGI_BASE_URL})
            return
        if not self._authorized():
            return
        self._record_client_device()
        if path == "/api/cardputer/devices":
            self._send_json(200, DEVICE_REGISTRY.snapshot())
            return
        if path.startswith("/api/"):
            self._proxy_to_xangi("GET")
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if not self._authorized():
            return
        self._record_client_device()
        body = self._read_body()
        if body is None:
            return
        path = self.path.split("?", 1)[0].rstrip("/")
        if path.startswith("/api/"):
            self._proxy_to_xangi("POST", body)
            return
        self._send_json(404, {"error": "not found"})

    def do_PATCH(self) -> None:  # noqa: N802
        if not self._authorized():
            return
        self._record_client_device()
        body = self._read_body()
        if body is None:
            return
        path = self.path.split("?", 1)[0].rstrip("/")
        if path.startswith("/api/"):
            self._proxy_to_xangi("PATCH", body)
            return
        self._send_json(404, {"error": "not found"})


def main() -> int:
    """Bridge サーバーを起動する。"""
    print(
        f"[cpz-bridge] listening on http://{HOST}:{PORT}\n"
        f"             xangi = {XANGI_BASE_URL}\n"
        f"             auth  = {'ON' if TOKEN else 'OFF (LAN only)'}",
        file=sys.stderr,
        flush=True,
    )
    server = ThreadingHTTPServer((HOST, PORT), BridgeHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
