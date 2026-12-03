#!/usr/bin/env bash
# 母艦上の xangi に CardputerZero 専用エンドポイントと
# preflight 条件付きラッパーを安全に適用するスクリプト。
#
# 使い方:
#   HOST_TARGET=user@<xangi-host> ./host/apply_to_host.sh
#   HOST_TARGET=user@<xangi-host> CARDPUTER_MODEL=gemini-4-hydrogen-low ./host/apply_to_host.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
HOST_TARGET="${HOST_TARGET:-${1:-}}"
if [[ -z "${HOST_TARGET}" ]]; then
  echo "使い方: HOST_TARGET=user@<xangi-host> $0" >&2
  exit 1
fi
CARDPUTER_BACKEND="${CARDPUTER_BACKEND:-antigravity}"
CARDPUTER_MODEL="${CARDPUTER_MODEL:-gemini-4-hydrogen-low}"

echo "==> [1/3] ファイル転送 (${HOST_TARGET})"
scp "${ROOT_DIR}/server/cardputer-terminal-server.ts" "${HOST_TARGET}:~/xangi/src/cardputer-terminal-server.ts"
scp "${ROOT_DIR}/hooks/xangi-search-preflight-wrapper.py" "${HOST_TARGET}:~/ai-assistant-workspace/hooks/xangi-search-preflight-wrapper.py"

echo "==> [2/3] 母艦設定反映・ビルド検証"
ssh "${HOST_TARGET}" "CARDPUTER_BACKEND='${CARDPUTER_BACKEND}' CARDPUTER_MODEL='${CARDPUTER_MODEL}' bash -s" <<'REMOTE_EOF'
set -euo pipefail

XANGI_DIR="$HOME/xangi"
WS_DIR="$HOME/ai-assistant-workspace"
TS_STAMP="$(date +%Y%m%d%H%M%S)"

# 非対話 SSH でも nvm / fnm / volta 等の npm を確実に検出する
[ -f "$HOME/.profile" ] && source "$HOME/.profile" >/dev/null 2>&1 || true
[ -s "$HOME/.nvm/nvm.sh" ] && source "$HOME/.nvm/nvm.sh" >/dev/null 2>&1 || true
if ! command -v npm >/dev/null 2>&1; then
  for d in "$HOME/.nvm/versions/node"/*/bin "$HOME/.fnm/aliases/default/bin" "$HOME/.local/share/fnm/aliases/default/bin" "$HOME/.volta/bin" "$HOME/.asdf/shims" "$HOME/.nodenv/shims" /usr/local/bin; do
    if [ -x "$d/npm" ]; then
      export PATH="$d:$PATH"
      break
    fi
  done
fi

chmod +x "$WS_DIR/hooks/xangi-search-preflight-wrapper.py"

# 1) web-chat.ts へ /api/cardputer/inbox のマウントを追加（バックアップ作成・冪等）
WEB_CHAT="$XANGI_DIR/src/web-chat.ts"
WEB_CHAT_BAK="${WEB_CHAT}.bak.${TS_STAMP}"
cp "$WEB_CHAT" "$WEB_CHAT_BAK"

python3 - "$WEB_CHAT" <<'PYEOF'
import sys
from pathlib import Path

path = Path(sys.argv[1])
text = path.read_text(encoding="utf-8")

import_line = "import { handleCardputerTerminalRequest } from './cardputer-terminal-server.js';"
if import_line not in text:
    anchor = "import { handleEvenTerminalRequest } from './even-terminal-server.js';"
    if anchor not in text:
        raise SystemExit(f"anchor not found in {path}: {anchor}")
    text = text.replace(anchor, f"{anchor}\n{import_line}", 1)

route_marker = "handleCardputerTerminalRequest(req, res, agentRunner)"
if route_marker not in text:
    route_anchor = "    // Even Terminal compatibility API (`@evenrealities/even-terminal`)"
    if route_anchor not in text:
        raise SystemExit(f"route anchor not found in {path}")
    route_block = """    // CardputerZero 専用エンドポイント (/api/cardputer/inbox)
    if (url.startsWith('/api/cardputer/')) {
      try {
        const handled = await handleCardputerTerminalRequest(req, res, agentRunner);
        if (handled) return;
      } catch (err) {
        if (!res.headersSent) {
          sendJson(res, 500, { error: err instanceof Error ? err.message : String(err) });
        }
        return;
      }
    }

"""
    text = text.replace(route_anchor, route_block + route_anchor, 1)

path.write_text(text, encoding="utf-8")
print("web-chat.ts updated successfully.")
PYEOF

# 2) TypeScript ビルド検証（失敗時は web-chat.ts を自動ロールバック）
echo "Running npm run build in $XANGI_DIR ..."
if ! (cd "$XANGI_DIR" && npm run build); then
  echo "ERROR: build failed! Rolling back web-chat.ts ..."
  cp "$WEB_CHAT_BAK" "$WEB_CHAT"
  exit 1
fi

# 3) hooks.json の exec.file をラッパーへ切替（バックアップ作成・冪等）
HOOKS_JSON="$WS_DIR/hooks/hooks.json"
if [ -f "$HOOKS_JSON" ]; then
  cp "$HOOKS_JSON" "${HOOKS_JSON}.bak.${TS_STAMP}"
  python3 - "$HOOKS_JSON" "$WS_DIR/hooks/xangi-search-preflight-wrapper.py" <<'PYEOF'
import json
import sys
from pathlib import Path

hooks_path = Path(sys.argv[1])
wrapper_path = sys.argv[2]
data = json.loads(hooks_path.read_text(encoding="utf-8"))

updated = False
for item in data.get("hooks", {}).get("UserPromptSubmit", []):
    if isinstance(item, dict) and item.get("id") == "xangi-search-preflight":
        exec_cfg = item.setdefault("exec", {})
        exec_cfg["file"] = wrapper_path
        updated = True

if updated:
    hooks_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("hooks.json updated to use wrapper.")
else:
    print("hooks.json: xangi-search-preflight entry not found (skipped).")
PYEOF
fi

# 4) ~/xangi/.env に CardputerZero 専用設定が無ければ追記（既存キーは上書きしない）
ENV_FILE="$XANGI_DIR/.env"
if [ -f "$ENV_FILE" ] && ! grep -q "^XANGI_CARDPUTER_ENABLED=" "$ENV_FILE"; then
  cp "$ENV_FILE" "${ENV_FILE}.bak.${TS_STAMP}"
  cat >> "$ENV_FILE" <<ENVEOF

# CardputerZero 専用設定（Even Terminal とは完全独立）
XANGI_CARDPUTER_ENABLED=true
XANGI_CARDPUTER_BACKEND=${CARDPUTER_BACKEND}
XANGI_CARDPUTER_MODEL=${CARDPUTER_MODEL}
XANGI_CARDPUTER_SHORT_REPLY=true
ENVEOF
  echo ".env updated with XANGI_CARDPUTER_* settings."
else
  echo ".env already contains XANGI_CARDPUTER_ENABLED (left untouched)."
fi

# 5) pm2 が利用可能であれば自動で xangi を再起動（--update-env 付き）
if command -v pm2 >/dev/null 2>&1; then
  pm2 restart xangi --update-env
fi
REMOTE_EOF

echo "==> [3/3] 完了！"
