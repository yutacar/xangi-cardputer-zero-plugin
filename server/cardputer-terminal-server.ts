/**
 * CardputerZero 専用 HTTP エンドポイント (`POST /api/cardputer/inbox`)。
 *
 * `even-terminal-server.ts` と `pet-inbox-server.ts` を参考にしつつ、
 * Even Terminal (`XANGI_EVEN_TERMINAL_*`) や Pet Inbox の設定とは完全に独立して
 * CardputerZero 向けのバックエンド・モデル・短文応答ガイドを制御する。
 *
 * 応答は既存の `GET /api/events/stream` (SSE) で配信されるため、
 * CardputerZero 側の SSE ストリーミング表示とそのまま連携できる。
 */

import * as crypto from 'crypto';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import type { IncomingMessage, ServerResponse } from 'http';
import type { AgentRunner } from './agent-runner.js';
import type { LocalLlmMode } from './backend-resolver.js';
import { runWithBubbleEvents } from './bubble-events-runner.js';
import { getAllAgentBackends, type AgentBackend } from './config.js';
import { conversationBusy } from './conversation-locks.js';
import { threadIdFor, turnIdFor } from './events-emitter.js';
import { isLocalOrPrivate } from './pet-inbox-server.js';
import { isSecretSession } from './secret.js';
import {
  WEB_CHAT_CONTEXT_PREFIX,
  createWebSession,
  ensureSession,
  getSession,
  getSessionEntry,
  incrementMessageCount,
  listAllSessions,
  setProviderSessionId,
  setSession,
} from './sessions.js';
import { readJsonObjectBody, sendJson } from './web-http.js';
import { webSessionTurns } from './web-session-turns.js';

const CARDPUTER_INBOX_PATH = '/api/cardputer/inbox';
const CARDPUTER_CHANNEL_PREFIX = 'cardputer-zero:';
const MAX_BODY_BYTES = 2 * 1024 * 1024;
const MAX_IMAGE_BYTES = Math.floor(1.5 * 1024 * 1024);
const MAX_STORED_IMAGES = 20;
const MAX_TEXT_LENGTH = 8000;
const SUPPORTED_LOCAL_LLM_MODES = new Set<LocalLlmMode>(['agent', 'chat']);
const SUPPORTED_IMAGE_MIMES: Record<string, string> = {
  'image/jpeg': '.jpg',
  'image/png': '.png',
};

const DEFAULT_SHORT_REPLY_GUIDE =
  '[応答ガイド: 320x170小型液晶向け。結論を先に、Markdown装飾なし、3〜5行以内で簡潔に日本語で回答してください。]';

export function isCardputerInboxPath(pathname: string): boolean {
  return pathname === CARDPUTER_INBOX_PATH;
}

function isCardputerInboxEnabled(): boolean {
  return process.env.XANGI_CARDPUTER_ENABLED !== 'false';
}

function readCardputerBackend(): AgentBackend | undefined {
  const value = process.env.XANGI_CARDPUTER_BACKEND?.trim();
  if (!value) return undefined;
  if (getAllAgentBackends().includes(value)) return value;
  console.warn(`[cardputer-terminal] Ignoring invalid XANGI_CARDPUTER_BACKEND=${value}`);
  return undefined;
}

function readCardputerModel(): string | undefined {
  const value = process.env.XANGI_CARDPUTER_MODEL?.trim();
  return value || undefined;
}

function readCardputerLocalLlmMode(): LocalLlmMode | undefined {
  const value = process.env.XANGI_CARDPUTER_LOCAL_LLM_MODE?.trim();
  if (!value) return undefined;
  if (SUPPORTED_LOCAL_LLM_MODES.has(value as LocalLlmMode)) return value as LocalLlmMode;
  console.warn(`[cardputer-terminal] Ignoring invalid XANGI_CARDPUTER_LOCAL_LLM_MODE=${value}`);
  return undefined;
}

function isShortReplyEnabled(bodyFlag: unknown): boolean {
  if (bodyFlag === false) return false;
  if (bodyFlag === true) return true;
  return process.env.XANGI_CARDPUTER_SHORT_REPLY !== 'false';
}

function verifyBearerToken(req: IncomingMessage, expectedToken: string): boolean {
  const auth = req.headers.authorization || '';
  const prefix = 'Bearer ';
  if (!auth.startsWith(prefix)) return false;
  const provided = Buffer.from(auth.slice(prefix.length).trim(), 'utf8');
  const expected = Buffer.from(expectedToken, 'utf8');
  if (provided.length !== expected.length) return false;
  return crypto.timingSafeEqual(provided, expected);
}

function resolveSessionId(requestedId: string): { sessionId: string } | { error: string; status: number } {
  if (requestedId) {
    const entry = getSessionEntry(requestedId);
    if (!entry) {
      return { status: 404, error: `Session ${requestedId} not found` };
    }
    if (entry.platform !== 'web') {
      return {
        status: 409,
        error: `Session ${requestedId} is not a web session (platform: ${entry.platform})`,
      };
    }
    return { sessionId: requestedId };
  }

  // 未指定時は最新の CardputerZero Web セッションを再利用し、無ければ新規作成する
  const existing = listAllSessions()
    .filter((s) => s.platform === 'web' && !isSecretSession(s.id))
    .sort((a, b) => (b.updatedAt || '').localeCompare(a.updatedAt || ''));
  const preferred = existing.find((s) => (s.title || '').toLowerCase().startsWith('cardputerzero'));
  if (preferred) {
    return { sessionId: preferred.id };
  }
  const createdId = createWebSession({ title: 'CardputerZero' });
  return { sessionId: createdId };
}

function saveValidatedImage(
  rawImage: unknown
): { filePath: string; bytes: number } | { error: string; status: number } | null {
  if (rawImage === undefined || rawImage === null) {
    return null;
  }
  if (typeof rawImage !== 'object' || Array.isArray(rawImage)) {
    return { status: 400, error: 'Invalid image payload' };
  }
  const imgObj = rawImage as Record<string, unknown>;
  const mimeType = typeof imgObj.mimeType === 'string' ? imgObj.mimeType.trim().toLowerCase() : '';
  const ext = SUPPORTED_IMAGE_MIMES[mimeType];
  if (!ext) {
    return { status: 400, error: 'Unsupported image mimeType (allowed: image/jpeg, image/png)' };
  }
  const dataBase64 = typeof imgObj.dataBase64 === 'string' ? imgObj.dataBase64.trim() : '';
  if (!dataBase64) {
    return { status: 400, error: 'Missing image.dataBase64' };
  }
  const buf = Buffer.from(dataBase64, 'base64');
  if (buf.length === 0) {
    return { status: 400, error: 'Empty image data' };
  }
  if (buf.length > MAX_IMAGE_BYTES) {
    return { status: 413, error: `Image exceeds max size (${MAX_IMAGE_BYTES} bytes)` };
  }
  const isJpeg = buf.length >= 3 && buf[0] === 0xff && buf[1] === 0xd8 && buf[2] === 0xff;
  const isPng =
    buf.length >= 4 && buf[0] === 0x89 && buf[1] === 0x50 && buf[2] === 0x4e && buf[3] === 0x47;
  if ((mimeType === 'image/jpeg' && !isJpeg) || (mimeType === 'image/png' && !isPng)) {
    return { status: 400, error: 'Image magic bytes do not match mimeType' };
  }

  const uploadDir =
    process.env.XANGI_CARDPUTER_UPLOAD_DIR?.trim() ||
    path.join(os.homedir(), 'ai-assistant-workspace', '.xangi', 'uploads', 'cardputer');
  fs.mkdirSync(uploadDir, { recursive: true });

  const fileName = `cpz-${Date.now()}-${crypto.randomBytes(4).toString('hex')}${ext}`;
  const filePath = path.join(uploadDir, fileName);
  fs.writeFileSync(filePath, buf, { mode: 0o600 });

  // ディスク肥大化を防ぐため最新 MAX_STORED_IMAGES 枚だけ残して古い画像を削除
  try {
    const files = fs
      .readdirSync(uploadDir)
      .filter((f) => f.startsWith('cpz-'))
      .sort();
    while (files.length > MAX_STORED_IMAGES) {
      const oldest = files.shift();
      if (oldest) {
        fs.unlinkSync(path.join(uploadDir, oldest));
      }
    }
  } catch {
    // クリーンアップ失敗は送信自体を止めない
  }

  return { filePath, bytes: buf.length };
}

function buildPrompt(text: string, shortReply: boolean, imagePath?: string): string {
  const lines = ['[プラットフォーム: Web (CardputerZero)]'];
  if (shortReply) {
    const customGuide = process.env.XANGI_CARDPUTER_SHORT_REPLY_GUIDE?.trim();
    lines.push(customGuide || DEFAULT_SHORT_REPLY_GUIDE);
  }
  if (imagePath) {
    lines.push(`[添付ファイル: ${imagePath}]`);
    lines.push('[添付画像を確認し、ユーザーのコメントに対して簡潔に回答してください。]');
  }
  lines.push(text);
  return lines.join('\n');
}

export async function handleCardputerTerminalRequest(
  req: IncomingMessage,
  res: ServerResponse,
  agentRunner: AgentRunner
): Promise<boolean> {
  const parsedUrl = new URL(req.url || '/', 'http://127.0.0.1');
  if (!isCardputerInboxPath(parsedUrl.pathname)) {
    return false;
  }

  if (req.method !== 'POST') {
    sendJson(res, 405, { error: 'Method Not Allowed' });
    return true;
  }

  if (!isCardputerInboxEnabled()) {
    sendJson(res, 503, { error: 'CardputerZero inbox is disabled' });
    return true;
  }

  const configuredToken = (process.env.XANGI_CARDPUTER_TOKEN || '').trim();
  if (configuredToken) {
    if (!verifyBearerToken(req, configuredToken)) {
      sendJson(res, 401, { error: 'Unauthorized' });
      return true;
    }
  } else if (!isLocalOrPrivate(req.socket.remoteAddress)) {
    sendJson(res, 403, {
      error: 'Forbidden: set XANGI_CARDPUTER_TOKEN for non-private network access',
    });
    return true;
  }

  let body: Record<string, unknown>;
  try {
    body = await readJsonObjectBody(req, MAX_BODY_BYTES);
  } catch (err) {
    sendJson(res, 400, { error: err instanceof Error ? err.message : 'Invalid JSON body' });
    return true;
  }

  const text = typeof body.text === 'string' ? body.text.trim() : '';
  if (!text) {
    sendJson(res, 400, { error: 'Missing required field: text' });
    return true;
  }
  if (text.length > MAX_TEXT_LENGTH) {
    sendJson(res, 400, { error: `text exceeds max length (${MAX_TEXT_LENGTH})` });
    return true;
  }

  const savedImage = saveValidatedImage(body.image);
  if (savedImage && 'error' in savedImage) {
    sendJson(res, savedImage.status, { error: savedImage.error });
    return true;
  }
  const imagePath = savedImage ? savedImage.filePath : undefined;

  const requestedAppSessionId =
    typeof body.appSessionId === 'string' ? body.appSessionId.trim() : '';
  const resolved = resolveSessionId(requestedAppSessionId);
  if ('error' in resolved) {
    sendJson(res, resolved.status, { error: resolved.error });
    return true;
  }

  const appSessionId = resolved.sessionId;
  const ctxKey = `${WEB_CHAT_CONTEXT_PREFIX}${appSessionId}`;
  if (webSessionTurns.has(appSessionId) || conversationBusy(ctxKey)) {
    sendJson(res, 409, { error: 'Session is busy' });
    return true;
  }

  ensureSession(ctxKey, { platform: 'web' });
  const providerSessionId = getSession(ctxKey);
  const entry = getSessionEntry(appSessionId);
  const threadId = threadIdFor('web', appSessionId);
  const turnId = turnIdFor('web', `cardputer-${Date.now()}`);
  const eventsUrl = `/api/events/stream?thread_id=${encodeURIComponent(threadId)}`;

  const backend = readCardputerBackend();
  const model = readCardputerModel();
  const localLlmMode = readCardputerLocalLlmMode();
  const shortReply = isShortReplyEnabled(body.shortReply);
  const prompt = buildPrompt(text, shortReply, imagePath);
  const displayUserText = imagePath ? `[Photo] ${text}` : text;

  console.log(
    `[cardputer-terminal] accepted session=${appSessionId} backend=${backend || 'default'} model=${model || 'default'} shortReply=${shortReply} textChars=${text.length} imageBytes=${savedImage ? savedImage.bytes : 0}`
  );

  webSessionTurns.add(appSessionId);

  // クライアントは 202 を受け取ったら直ちに eventsUrl (SSE) へ接続して逐次描画する
  sendJson(res, 202, {
    ok: true,
    sessionId: appSessionId,
    threadId,
    turnId,
    eventsUrl,
  });

  const runPromise = (async () => {
    try {
      await runWithBubbleEvents(
        agentRunner,
        prompt,
        {
          threadId,
          turnId,
          threadLabel: entry?.title || 'CardputerZero',
          platform: 'web',
          userText: displayUserText,
        },
        {
          onComplete: (completedResult) => {
            setProviderSessionId(appSessionId, completedResult.sessionId);
            setSession(ctxKey, completedResult.sessionId);
            incrementMessageCount(appSessionId);
          },
          onError: (err) => {
            console.error(`[cardputer-terminal] turn error session=${appSessionId}:`, err.message);
          },
        },
        {
          sessionId: providerSessionId,
          // hooks.json のラッパーで CardputerZero 経由と識別できるよう専用接頭辞を渡す
          channelId: `${CARDPUTER_CHANNEL_PREFIX}${appSessionId}`,
          appSessionId,
          defaultBackend: backend,
          defaultModel: model,
          defaultLocalLlmMode: localLlmMode,
        }
      );
    } catch (err) {
      console.error(
        `[cardputer-terminal] unexpected error session=${appSessionId}:`,
        err instanceof Error ? err.message : String(err)
      );
    } finally {
      webSessionTurns.delete(appSessionId);
    }
  })();
  void runPromise;

  return true;
}
