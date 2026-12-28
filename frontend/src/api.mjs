const base = (
  import.meta.env?.VITE_API_BASE ||
  (import.meta.env?.DEV ? 'http://localhost:8000' : '')
).replace(/\/$/, '');

export async function request(path, payload, signal) {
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
    signal: signal || AbortSignal.timeout(60000),
    cache: 'no-store',
  });
  if (!response.ok) throw new Error('Request failed (' + response.status + ')');
  return response;
}

export async function json(path, payload, signal) {
  const response = await request(path, payload, signal);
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
