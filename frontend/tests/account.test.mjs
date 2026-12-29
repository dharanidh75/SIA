import test from 'node:test';
import assert from 'node:assert/strict';
import { request, setToken } from '../src/api.mjs';

test('bearer and retry key are request headers only', async (t) => {
  const calls = [];
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push({ url, options });
    return new Response('{}');
  });
  setToken('test-token');
  await request('/attempt', {}, undefined, 'same-answer');
  setToken('');
  await request('/health');
  assert.equal(calls[0].options.headers.Authorization, 'Bearer test-token');
  assert.equal(calls[0].options.headers['Idempotency-Key'], 'same-answer');
  assert.equal(calls[0].options.redirect, 'error');
  assert.equal(calls[0].options.body, '{}');
  assert.equal(calls[1].options.headers.Authorization, undefined);
});
