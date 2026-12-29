let token = "";
export function setToken(value) { token = value; }

const base = (
  import.meta.env?.VITE_API_BASE ||
  (import.meta.env?.DEV ? 'http://localhost:8000' : '')
).replace(/\/$/, '');

export async function request(path, payload, signal, key) {
  const options =
    payload === undefined
      ? {}
      : {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        };
  const response = await fetch(base + path, {
    ...options,
    redirect: "error",
    headers: { ...options.headers, ...(token ? { Authorization: "Bearer " + token } : {}), ...(key ? { "Idempotency-Key": key } : {}) },
    signal: signal || AbortSignal.timeout(60000),
    cache: 'no-store',
  });
  if (token && response.status === 401) window.location.reload();
  if (!response.ok) throw new Error('Request failed (' + response.status + ')');
  return response;
}

export async function json(path, payload, signal, key) {
  const response = await request(path, payload, signal, key);
  return response.json();
}

export async function readLesson(body, onText) {
  const reader = body.getReader();
  const decoder = new TextDecoder('utf-8', { fatal: true });
  let buffer = '';
  let size = 0;
  let meta;
  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      size += value?.byteLength || 0;
      if (size > 1024 * 1024) throw new Error('Lesson too large');
      const lines = buffer.split(/\r?\n/);
      buffer = lines.pop();
      for (const line of lines) {
        if (!line.startsWith('data: ')) continue;
        if (meta) throw new Error('Unexpected trailing event');
        const token = line.slice(6);
        if (!token.startsWith('[META]')) {
          onText(token.replace(/\\n/g, '\n'));
          continue;
        }
        meta = JSON.parse(token.slice(6));
        if (meta?.error || typeof meta?.roadmap_status !== 'string') {
          throw new Error('Lesson interrupted');
        }
      }
      if (done) break;
    }
    if (buffer.trim() || !meta) throw new Error('Incomplete lesson');
    return meta;
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
