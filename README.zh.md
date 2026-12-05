# xangi-cardputer-zero-plugin

[English](./README.md) | [日本語](./README.ja.md) | **中文**

面向 **M5Stack CardputerZero** 优化的主机端 **xangi** 扩展插件（支持 `xangi-extension.json` schemaVersion 2）。

> CardputerZero 设备端应用请参见 [`xangi-cardputer-zero`](https://github.com/yutacar/xangi-cardputer-zero)。

## 主要功能

1. **轻量级 HTTP/SSE 网桥（`src/bridge.py` / `bin/xangi-cardputer-extension`）**
   - 仅使用 Python 3 标准库运行（无需虚拟环境或额外依赖）。
   - `GET /api/events/stream`（SSE）逐行实时透传并立即刷新，无缓冲延迟。
   - 针对 `GET /api/sessions/<id>?compact=1&limit=30`，在主机端完成最近消息裁剪与多余元数据清理，大幅降低 512MB 内存设备的负载。
   - 安全加固：常量时间 Bearer Token 校验（`hmac.compare_digest`）、2MB 请求体上限（支持图片上传）、路径穿越防护。
   - 通过 `X-CPZ-Device-Id` 自动追踪多台 CardputerZero 的最新 IP（`~/.config/xangi-cpz-devices.json` 与 `GET /api/cardputer/devices`）。
2. **CardputerZero 专用接口（`server/cardputer-terminal-server.ts`）**
   - 与 `even-terminal-server.ts`（`XANGI_EVEN_TERMINAL_*`）完全独立，提供 `POST /api/cardputer/inbox`。
   - 支持带备注的 JPEG/PNG 照片附件（魔数校验、1.5MB 上限与旧文件自动清理）。
   - 通过 `XANGI_CARDPUTER_BACKEND` / `XANGI_CARDPUTER_MODEL` / `XANGI_CARDPUTER_SHORT_REPLY` 独立控制高速模型与 320×170 小屏短回复引导。
3. **preflight 钩子条件跳过封装（`hooks/xangi-search-preflight-wrapper.py`）**
   - 仅针对 `channel_id` 以 `cardputer-zero:` 开头的对话跳过 `xangi-search-preflight`，完全不影响 Discord 或常规 Web 聊天。

## 安装与使用

详细步骤请参见 [XANGI_SETUP.zh.md](./XANGI_SETUP.zh.md)。

```bash
HOST_TARGET=<user>@<xangi-host> ./scripts/apply_to_host.sh
```

## 测试

```bash
python3 -m unittest discover -s tests -v
```

## 许可证

[MIT License](./LICENSE)
