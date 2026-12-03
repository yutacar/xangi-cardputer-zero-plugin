#!/usr/bin/env bash
# 母艦側で xangi-cardputer-zero-plugin の HTTP/SSE ブリッジを systemd ユーザーサービスとして常駐化するスクリプト
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
UNIT_DIR="${HOME}/.config/systemd/user"
mkdir -p "${UNIT_DIR}"

if [[ ! -f "${ROOT_DIR}/.env" ]]; then
  cp "${ROOT_DIR}/.env.example" "${ROOT_DIR}/.env"
  chmod 600 "${ROOT_DIR}/.env"
fi

cat > "${UNIT_DIR}/xangi-cpz-bridge.service" <<EOF
[Unit]
Description=CardputerZero xangi HTTP/SSE Bridge
After=network-online.target

[Service]
Type=simple
WorkingDirectory=${ROOT_DIR}
ExecStart=/usr/bin/python3 ${ROOT_DIR}/bin/xangi-cardputer-extension
Restart=always
RestartSec=3
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=default.target
EOF

systemctl --user daemon-reload
systemctl --user enable --now xangi-cpz-bridge.service
systemctl --user restart xangi-cpz-bridge.service
loginctl enable-linger "${USER}" 2>/dev/null || true

echo "==> xangi-cpz-bridge.service を起動しました"
systemctl --user status --no-pager xangi-cpz-bridge.service | head -n 15
