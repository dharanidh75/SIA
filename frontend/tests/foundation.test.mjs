import test from 'node:test';
import assert from 'node:assert/strict';
import { readLesson, request } from '../src/api.mjs';
import { validCard } from '../src/workspace.mjs';

function stream(text) {
  return new ReadableStream({
    start(controller) {
      for (const byte of new TextEncoder().encode(text))
        controller.enqueue(Uint8Array.of(byte));
      controller.close();
    },
  });
}

test('SSE preserves UTF-8 and metadata at every byte boundary', async () => {
  let value = '';
  const meta = await readLesson(
    stream(
      'data: கற்றல் 🌱\\n\r\n\r\ndata: [META]{"roadmap_status":"active"}\n\n',
    ),
    (t) => (value += t),
  );
  assert.equal(value, 'கற்றல் 🌱\n');
  assert.equal(meta.roadmap_status, 'active');
});

test('malformed, failed and incomplete lessons never complete', async () => {
  for (const event of [
    'partial',
    '[META]{}',
    '[META]{',
    '[META]{"error":"failed"}',
  ]) {
    await assert.rejects(
      readLesson(stream('data: ' + event + '\n\n'), () => {}),
    );
  }
});

test('reject arbitrary UI and oversized payloads', () => {
  const valid = {
    type: 'study-card.v1',
    example: 'sample',
    question: 'Why?',
    answer: 'A',
  };
  assert.ok(validCard(valid));
  for (const extra of [
    { type: 'script' },
    { example: 42 },
    { answer: '' },
    { onClick: 'untrusted' },
    { example: 'x'.repeat(4001) },
  ]) {
    assert.equal(validCard({ ...valid, ...extra }), false);
  }
});

test('HTTP errors reject before a mutation can be shown as saved', async (t) => {
  t.mock.method(
    globalThis,
    'fetch',
    async () => new Response('private', { status: 409 }),
  );
  await assert.rejects(request('/attempt', {}), {
    message: 'Request failed (409)',
  });
});
