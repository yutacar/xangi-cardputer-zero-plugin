# xangi-cardputer-zero-plugin Setup Guide

**English** | [日本語](./XANGI_SETUP.ja.md) | [中文](./XANGI_SETUP.zh.md)

Host-side **xangi** plugin for fast, lightweight communication with **M5Stack CardputerZero** (runs completely independently of `even-terminal-server.ts` settings).

## 1. Start the HTTP/SSE Bridge

### Option A: Register as a xangi Extension (`managed-http`)
Register and enable this repository's `xangi-extension.json` from the `xangi` extension manager (runs with the Python 3 standard library only; no virtual environment required).

### Option B: Run as a `systemd` User Service
```bash
cp .env.example .env
chmod 600 .env
# Edit .env as needed (be sure to set CPZ_BRIDGE_TOKEN if exposing outside your LAN)
./scripts/install_systemd_service.sh
```

Verify health:
```bash
curl -s http://127.0.0.1:8795/health
```

## 2. Apply the Dedicated CardputerZero Endpoint & Preflight Skip (Recommended)

Applies the dedicated endpoint (`POST /api/cardputer/inbox`) and the conditional `xangi-search-preflight` wrapper to your `xangi` host. Existing files are automatically backed up, and changes are automatically rolled back if the build fails.

```bash
HOST_TARGET=<user>@<xangi-host> ./scripts/apply_to_host.sh
```

### Dedicated Environment Variables (Host `~/xangi/.env`)
- `XANGI_CARDPUTER_ENABLED=true`
- `XANGI_CARDPUTER_BACKEND=antigravity` (inherits `AGENT_BACKEND` if unset)
- `XANGI_CARDPUTER_MODEL=gemini-4-hydrogen-low` (fast model dedicated to CardputerZero)
- `XANGI_CARDPUTER_SHORT_REPLY=true` (automatically appends a concise-reply guide for the 320×170 display)
- `XANGI_CARDPUTER_TOKEN=` (enables Bearer authentication when exposing outside your LAN)
