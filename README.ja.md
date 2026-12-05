# xangi-cardputer-zero-plugin

[English](./README.md) | **日本語** | [中文](./README.zh.md)

M5Stack **CardputerZero** から自作 AI アシスタント基盤 **xangi** を快適・高速に利用するための母艦側プラグイン（`xangi-extension.json` schemaVersion 2 対応）です。

> CardputerZero 実機側のクライアントアプリは別リポジトリ [`xangi-cardputer-zero`](https://github.com/yutacar/xangi-cardputer-zero) を参照してください。

## 主な機能

1. **軽量 HTTP/SSE ブリッジ（`src/bridge.py` / `bin/xangi-cardputer-extension`）**
   - Python 3 標準ライブラリのみで動作（依存パッケージ・venv 不要）。
   - `GET /api/events/stream`（SSE）をバッファリングせず行単位でリアルタイム透過中継。
   - `GET /api/sessions/<id>?compact=1&limit=30` で母艦側にて末尾抽出＆不要メタデータ除去を行い、RAM 512MB の端末負荷を大幅に削減。
   - Bearer トークン定数時間比較・パストラバーサル防止・ボディ上限（画像添付対応 2MB）を実装。
   - `X-CPZ-Device-Id` による複数台 CardputerZero の IP 自動追従（`~/.config/xangi-cpz-devices.json`・`GET /api/cardputer/devices`）に対応。
2. **CardputerZero 専用エンドポイント（`server/cardputer-terminal-server.ts`）**
   - `even-terminal-server.ts`（`XANGI_EVEN_TERMINAL_*`）とは完全に独立した `POST /api/cardputer/inbox`。
   - マジックバイト検証・1.5MB 上限・自動クリーンアップ付きの JPEG/PNG 写真添付（コメント付き画像送信）に対応。
   - `XANGI_CARDPUTER_BACKEND` / `XANGI_CARDPUTER_MODEL` / `XANGI_CARDPUTER_SHORT_REPLY` で CardputerZero 専用の高速モデルと短文応答ガイドを制御。
3. **preflight フック条件付きスキップ（`hooks/xangi-search-preflight-wrapper.py`）**
   - `channel_id` が `cardputer-zero:` のターンのみ `xangi-search-preflight` をスキップし、Discord や通常 Web チャットの動作を一切変えずに初動を高速化。

## 導入手順

詳細は [XANGI_SETUP.ja.md](./XANGI_SETUP.ja.md) を参照してください。

```bash
HOST_TARGET=<user>@<xangi-host> ./scripts/apply_to_host.sh
```

## テスト

```bash
python3 -m unittest discover -s tests -v
```

## ライセンス

[MIT License](./LICENSE)
