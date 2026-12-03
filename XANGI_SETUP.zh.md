# xangi-cardputer-zero-plugin 安装与配置指南

[English](./XANGI_SETUP.md) | [日本語](./XANGI_SETUP.ja.md) | **中文**

本插件用于在 `xangi` 主机端高速、轻量地处理来自 **M5Stack CardputerZero** 的通信（与 `even-terminal-server.ts` 的配置完全独立运行）。

## 1. 启动 HTTP/SSE 网桥

### 方式 A：作为 xangi 扩展（`managed-http`）注册
在 `xangi` 的扩展管理中注册并启用本仓库的 `xangi-extension.json`（仅依赖 Python 3 标准库运行，无需虚拟环境）。

### 方式 B：作为 `systemd` 用户服务常驻运行
```bash
cp .env.example .env
chmod 600 .env
# 按需编辑 .env（若对外网公开，请务必设置 CPZ_BRIDGE_TOKEN）
./scripts/install_systemd_service.sh
```

健康检查：
```bash
curl -s http://127.0.0.1:8795/health
```

## 2. 应用 CardputerZero 专用接口与 preflight 跳过封装（推荐）

在 `xangi` 主机上部署专用接口（`POST /api/cardputer/inbox`）与 `xangi-search-preflight` 条件封装器。所有现有文件都会自动备份，若构建失败则自动回滚。

```bash
HOST_TARGET=<user>@<xangi-host> ./scripts/apply_to_host.sh
```

### 专用环境变量（主机 `~/xangi/.env`）
- `XANGI_CARDPUTER_ENABLED=true`
- `XANGI_CARDPUTER_BACKEND=antigravity`（未指定时继承 `AGENT_BACKEND`）
- `XANGI_CARDPUTER_MODEL=gemini-4-hydrogen-low`（CardputerZero 专用高速模型）
- `XANGI_CARDPUTER_SHORT_REPLY=true`（自动附加面向 320×170 小屏的短回复引导）
- `XANGI_CARDPUTER_TOKEN=`（对外网公开时启用 Bearer 认证）
