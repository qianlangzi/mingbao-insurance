import type { ChatResult, Session } from './types';

export const API_BASE = '/api/v1';
const KEY = 'motor-insurance-session';
export function readSession(): Session | null { try { return JSON.parse(localStorage.getItem(KEY) || 'null'); } catch { return null; } }
export function saveSession(session: Session | null) { session ? localStorage.setItem(KEY, JSON.stringify(session)) : localStorage.removeItem(KEY); }
export class ApiError extends Error { constructor(message: string, readonly status: number) { super(message); } }

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = readSession()?.token;
  const headers = { ...(init.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }), ...(token ? { Authorization: `Bearer ${token}` } : {}), ...init.headers };
  const response = await fetch(API_BASE + path, { ...init, headers });
  if (!response.ok) { const error = await response.json().catch(() => ({})); throw new ApiError(error.message || '请求失败，请稍后重试', response.status); }
  return response.json();
}
export const post = <T,>(path: string, body: unknown = {}) => request<T>(path, { method: 'POST', body: JSON.stringify(body) });
export const put = <T,>(path: string, body: unknown) => request<T>(path, { method: 'PUT', body: JSON.stringify(body) });

// 改编自课程 src/api.ts 的 fetch SSE 读取器；沿用 message/additional_info 事件。
export async function streamChat(caseId: string, message: string, onMessage: (text: string) => void): Promise<ChatResult> {
  return streamResult(`/cases/${caseId}/messages`, { message }, onMessage);
}

export async function streamResult<T>(path: string, body: unknown, onMessage: (text: string) => void): Promise<T> {
  const response = await fetch(`${API_BASE}${path}?stream=true`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${readSession()?.token || ''}` },
    body: JSON.stringify(body),
  });
  if (!response.ok || !response.body) { const error = await response.json().catch(() => ({})); throw new ApiError(error.message || '消息发送失败', response.status); }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let result: T | undefined;
  function handle(eventText: string) {
    const lines = eventText.split(/\r?\n/);
    const event = lines.find(line => line.startsWith('event:'))?.slice(6).trim();
    const data = lines.filter(line => line.startsWith('data:')).map(line => line.slice(5).trimStart()).join('\n');
    if (!data) return;
    if (event === 'message') onMessage(JSON.parse(data));
    if (event === 'additional_info') result = JSON.parse(data);
  }
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split(/\r?\n\r?\n/);
      buffer = parts.pop() || '';
      parts.forEach(handle);
    }
    buffer += decoder.decode();
    if (buffer.trim()) handle(buffer);
  } finally { reader.releaseLock(); }
  if (!result) throw new Error('响应未完成，请刷新会话查看已保存进度');
  return result;
}

export async function download(path: string, filename: string) {
  const response = await fetch(API_BASE + path, { headers: { Authorization: `Bearer ${readSession()?.token || ''}` } });
  if (!response.ok) throw new Error('文件下载失败，请重试');
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement('a'); link.href = url; link.download = filename; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
