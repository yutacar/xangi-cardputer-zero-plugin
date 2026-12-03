"""xangi-cardputer-zero-plugin の単体テスト。"""

from __future__ import annotations

import importlib.util
import json
import unittest
from pathlib import Path

from src.bridge import compact_session_payload, is_safe_api_path

ROOT = Path(__file__).resolve().parent.parent


class TestXangiCardputerPlugin(unittest.TestCase):
    """マニフェスト・ブリッジ軽量化・セキュリティ・preflight ラッパーを検証する。"""

    def test_extension_manifest_schema(self) -> None:
        manifest_path = ROOT / "xangi-extension.json"
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(data["schemaVersion"], 2)
        self.assertEqual(data["id"], "xangi-cardputer-zero-plugin")
        self.assertEqual(data["runtime"]["kind"], "managed-http")
        self.assertTrue((ROOT / data["entrypoint"]).is_file())
        self.assertTrue((ROOT / data["setup"]["instructions"]).is_file())

    def test_compact_session_payload(self) -> None:
        raw_payload = {
            "id": "s1",
            "title": "CardputerZero",
            "platform": "web",
            "messages": [
                {"id": "1", "role": "user", "content": "古いメッセージ1"},
                {"id": "2", "role": "assistant", "content": [{"type": "tool_use", "name": "ls"}]},
                {
                    "id": "3",
                    "role": "user",
                    "content": "新しい質問\n[USER PROMPT HOOK CONTEXT: xangi-search-preflight]\n大量データ",
                },
                {"id": "4", "role": "assistant", "content": {"text": "簡潔な回答"}},
            ],
        }
        compacted = compact_session_payload(raw_payload, limit=2)
        self.assertEqual(len(compacted["messages"]), 2)
        self.assertEqual(compacted["messages"][0]["content"], "新しい質問")
        self.assertEqual(compacted["messages"][1]["content"], "簡潔な回答")

    def test_is_safe_api_path_blocks_traversal(self) -> None:
        self.assertTrue(is_safe_api_path("/api/sessions/abc"))
        self.assertTrue(is_safe_api_path("/api/events/stream"))
        self.assertFalse(is_safe_api_path("/api/../etc/passwd"))
        self.assertFalse(is_safe_api_path("/api/%2e%2e/secret"))
        self.assertFalse(is_safe_api_path("/health"))

    def test_preflight_wrapper_skips_cardputer_channel_only(self) -> None:
        wrapper_path = ROOT / "hooks" / "xangi-search-preflight-wrapper.py"
        spec = importlib.util.spec_from_file_location("preflight_wrapper", wrapper_path)
        self.assertIsNotNone(spec)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        self.assertTrue(mod.should_skip_preflight({"channel_id": "cardputer-zero:abc123", "prompt": "おはよう"}))
        self.assertFalse(mod.should_skip_preflight({"channel_id": "discord:123456", "prompt": "おはよう"}))
        self.assertFalse(mod.should_skip_preflight({"channel_id": "web:abc123", "prompt": "おはよう"}))


if __name__ == "__main__":
    unittest.main()
