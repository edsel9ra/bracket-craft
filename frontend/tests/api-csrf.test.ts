import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { runInNewContext } from 'node:vm';
import ts from 'typescript';
import type { useApi } from '../app/composables/useApi.ts';
import * as validation from '../app/utils/validation.ts';

const cookieName = 'bc_csrf_token';
const initial = 'original-csrf-token';
const renewed = 'renewed-csrf-token';
const detail = 'Token CSRF inválido';
const source = readFileSync(new URL('../app/composables/useApi.ts', import.meta.url), 'utf8');

function harness({ server = false, initialToken = initial } = {}) {
  const calls: { path: string; method: string; token: string | null; cookie: string | null; body: unknown }[] = [];
  const cookieHeader = (token: string) => [server ? 'session=fixture' : '', token && `${cookieName}=${token}`].filter(Boolean).join('; ');
  const document = { cookie: cookieHeader(initialToken) };
  const csrfRef = { value: initialToken };
  let refreshFails = false;
  let response: ((path: string) => string | undefined) | undefined;
  const setResponse = (next?: typeof response) => { response = next; };
  function rotate(token = renewed) { document.cookie = cookieHeader(token); csrfRef.value = token; }
  function cookieToken(cookie: string | null) { return cookie?.match(/(?:^|; *)bc_csrf_token=([^;]+)/)?.[1]; }
  async function fetchRaw(path: string, options: { method?: string; headers: Headers; body?: unknown; onResponse?: (ctx: { response: { headers: Headers } }) => void }) {
    const method = options.method ?? 'GET';
    const token = options.headers.get('X-CSRF-Token');
    const cookie = options.headers.get('cookie');
    calls.push({ path, method, token, cookie, body: options.body });
    if (path === '/auth/csrf') {
      if (refreshFails) throw Object.assign(new Error('Offline'), { statusCode: 503 });
      const value = cookieToken(server ? cookie : document.cookie) || renewed;
      if (!server) rotate(value);
      return { _data: { csrf_token: value }, headers: new Headers() };
    }
    const rejection = response?.(path) ?? ((method !== 'GET' && method !== 'HEAD'
      && (!token || token !== cookieToken(server ? cookie : document.cookie))) ? detail : undefined);
    const result = { _data: { saved: true }, headers: new Headers() };
    options.onResponse?.({ response: result });
    if (rejection) throw Object.assign(new Error(rejection), { statusCode: 403, data: { detail: rejection } });
    return result;
  }
  const exports = {} as { useApi: typeof useApi };
  const code = source.replaceAll('import.meta.server', String(server)).replaceAll('import.meta.dev', 'true');
  runInNewContext(ts.transpileModule(code, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText, {
    exports, require: () => validation, Headers, document,
    useRuntimeConfig: () => ({ public: { apiBase: 'http://api.test' } }),
    useCookie: (name: string) => name === cookieName ? csrfRef : { value: null },
    useRequestHeaders: () => ({ cookie: document.cookie }),
    $fetch: Object.assign(async (...args: Parameters<typeof fetchRaw>) => (await fetchRaw(...args))._data, { raw: fetchRaw }),
  });
  return { use: exports.useApi, calls, rotate, setResponse, failRefresh: () => { refreshFails = true; } };
}

for (const [path, method] of [['/account/preferences', 'PATCH'], ['/notification-preferences', 'PUT']]) {
  test(`${method} ${path} uses a renewed cookie in an existing instance`, async () => {
    const h = harness();
    const { request } = h.use();
    const body = { example: true };
    await request(path, { method, body });
    h.rotate('');
    h.rotate();
    await request(path, { method, body });
    assert.deepEqual(h.calls.map(call => [call.path, call.token]), [[path, initial], [path, renewed]]);
  });
}

test('a missing cookie bootstraps on write, without bootstrapping on reads', async () => {
  const h = harness();
  const { request } = h.use();
  h.rotate('');
  await request('/account/preferences');
  await request('/account/preferences', { method: 'PATCH' });
  assert.deepEqual(h.calls.map(call => [call.path, call.token]), [
    ['/account/preferences', null], ['/auth/csrf', null], ['/account/preferences', renewed],
  ]);
});

test('a pre-endpoint CSRF 403 renews and replays the same POST once', async () => {
  const h = harness();
  const { request } = h.use();
  h.setResponse(() => {
    h.setResponse();
    h.rotate();
    return detail;
  });
  const body = { name: 'Tournament' };
  await request('/tournaments', { method: 'POST', body });
  assert.deepEqual(h.calls.map(call => [call.path, call.method, call.token, call.body]), [
    ['/tournaments', 'POST', initial, body], ['/auth/csrf', 'GET', null, undefined], ['/tournaments', 'POST', renewed, body],
  ]);
});

test('a second CSRF rejection or a failed renewal does not replay again', async () => {
  for (const bootstrapFails of [false, true]) {
    const h = harness();
    const { request } = h.use();
    if (bootstrapFails) h.failRefresh();
    h.setResponse(() => detail);
    await assert.rejects(request('/tournaments', { method: 'POST' }), { message: detail, statusCode: 403 });
    assert.deepEqual(h.calls.map(call => call.path), bootstrapFails
      ? ['/tournaments', '/auth/csrf']
      : ['/tournaments', '/auth/csrf', '/tournaments']);
  }
});

test('a different 403 is not retried', async () => {
  const h = harness();
  const { request } = h.use();
  h.setResponse(() => 'Origen no permitido');
  await assert.rejects(request('/tournaments', { method: 'POST' }), { message: 'Origen no permitido', statusCode: 403 });
  assert.deepEqual(h.calls.map(call => call.path), ['/tournaments']);
});

test('SSR forwards a bootstrapped token as header and cookie while retaining the incoming session', async () => {
  const h = harness({ server: true, initialToken: '' });
  const { request } = h.use();
  await request('/account/preferences', { method: 'PATCH' });
  assert.deepEqual(h.calls.map(call => [call.path, call.token, call.cookie]), [
    ['/auth/csrf', null, 'session=fixture'], ['/account/preferences', renewed, `session=fixture; ${cookieName}=${renewed}`],
  ]);
});
