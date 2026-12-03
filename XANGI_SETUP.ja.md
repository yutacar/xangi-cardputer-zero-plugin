# xangi-cardputer-zero-plugin セットアップ手順

[English](./XANGI_SETUP.md) | **日本語** | [中文](./XANGI_SETUP.zh.md)

`xangi` 側で **M5Stack CardputerZero** からの通信を高速・軽量に処理するためのプラグインです（`even-terminal-server.ts` の設定とは完全に独立して動作します）。

## 1. HTTP/SSE ブリッジの起動

### 方法 A: xangi Extension (`managed-http`) として登録
`xangi` の拡張管理から本リポジトリの `xangi-extension.json` を登録して有効化します（Python 3 標準ライブラリのみで動作するため仮想環境不要）。

### 方法 B: systemd ユーザーサービスとして常駐化
```bash
cp .env.example .env
chmod 600 .env
# 必要に応じて .env を編集（LAN 外公開時は CPZ_BRIDGE_TOKEN を必ず設定）
./scripts/install_systemd_service.sh
```

動作確認：
```bash
curl -s http://127.0.0.1:8795/health
```

## 2. CardputerZero 専用エンドポイント＋preflight スキップの適用（推奨）

母艦の `xangi` に専用エンドポイント（`POST /api/cardputer/inbox`）と `xangi-search-preflight` 条件付きラッパーを適用します。既存ファイルはすべて自動バックアップされ、ビルド失敗時は自動ロールバックされます。

```bash
HOST_TARGET=<user>@<xangi-host> ./scripts/apply_to_host.sh
```

### 専用環境変数（母艦 `~/xangi/.env`）
- `XANGI_CARDPUTER_ENABLED=true`
- `XANGI_CARDPUTER_BACKEND=antigravity`（未指定時は `AGENT_BACKEND` を継承）
- `XANGI_CARDPUTER_MODEL=gemini-4-hydrogen-low`（CardputerZero 専用の高速モデル）
- `XANGI_CARDPUTER_SHORT_REPLY=true`（320×170 小型画面向け短文ガイドを自動付与）
- `XANGI_CARDPUTER_TOKEN=`（LAN 外公開時に Bearer 認証を有効化）
