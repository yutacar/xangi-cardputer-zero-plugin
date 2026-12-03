# xangi-cardputer-zero-plugin

**English** | [日本語](./README.ja.md) | [中文](./README.zh.md)

Host-side **xangi** extension plugin (`xangi-extension.json` schemaVersion 2) optimized for **M5Stack CardputerZero**.

> For the CardputerZero device client app, see [`xangi-cardputer-zero`](https://github.com/yutacar/xangi-cardputer-zero).

## Features

1. **Lightweight HTTP/SSE Bridge (`src/bridge.py` / `bin/xangi-cardputer-extension`)**
   - Uses Python 3 standard library only (no virtualenv or external dependencies).
   - Streams `GET /api/events/stream` (SSE) line-by-line with immediate flush (no buffering).
   - Offloads `GET /api/sessions/<id>?compact=1&limit=30` on the host by trimming to the latest messages and stripping hook/tool JSON blocks for 512MB RAM devices.
   - Security hardened: constant-time Bearer token check (`hmac.compare_digest`), 64KB body cap, and path-traversal protection.
2. **Dedicated CardputerZero Inbox Endpoint (`server/cardputer-terminal-server.ts`)**
   - Completely independent of `even-terminal-server.ts` (`XANGI_EVEN_TERMINAL_*`), exposing `POST /api/cardputer/inbox`.
   - Independently configures `XANGI_CARDPUTER_BACKEND`, `XANGI_CARDPUTER_MODEL`, and `XANGI_CARDPUTER_SHORT_REPLY` for fast, concise responses on a 320×170 display.
3. **Conditional Preflight Hook Wrapper (`hooks/xangi-search-preflight-wrapper.py`)**
   - Skips `xangi-search-preflight` only for `channel_id` starting with `cardputer-zero:`, keeping Discord and standard Web Chat untouched.

## Setup

See [XANGI_SETUP.md](./XANGI_SETUP.md) for detailed instructions.

### Quick Start
1. Register `xangi-extension.json` in `xangi` (or run `./scripts/install_systemd_service.sh` for standalone `systemd --user`).
2. Apply the dedicated endpoint and preflight wrapper to your `xangi` host:
   ```bash
   HOST_TARGET=<user>@<xangi-host> ./scripts/apply_to_host.sh
   ```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

[MIT License](./LICENSE)
