import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import test from 'node:test';
import { runInNewContext } from 'node:vm';
import ts from 'typescript';

import { completeFirstStep, isTotpRequired, totpDestination, totpError } from '../app/utils/totp.ts';

const read = (path: string) => readFileSync(new URL(`../app/${path}`, import.meta.url), 'utf8');

test('054 review: platform user without an organization reaches administration after TOTP', async () => {
  const source = read('pages/auth/totp.vue');
  const verify = source.slice(source.indexOf('async function verify('), source.indexOf('async function cancel('));
  const routes: unknown[] = [];
  const success = async () => ({ user_id: 'platform', organization_id: null, return_destination: null });
  const realNavigate = async (target: unknown) => { routes.push(target); };
  for (const allowed of [true, false]) {
    const globals = {
      api: { verify: success }, auth: { completeLogin: async () => {}, organizationId: null },
      busy: { value: false }, state: { value: 'verify' }, error: { value: null },
      disposed: false, route: { query: {} }, navigateTo: realNavigate, totpDestination,
      request: async () => { if (!allowed) throw { status: 403 }; },
      fail: (error: unknown) => { throw error; },
    };
    const fn = runInNewContext(ts.transpile(verify + '\nverify'), globals) as (proof: object) => Promise<void>;
    if (existsSync(new URL('../app/composables/useLoginLanding.ts', import.meta.url))) {
      const composable = read('composables/useLoginLanding.ts');
      const initialize = runInNewContext(ts.transpile(composable.replace(/^import .*\n/gm, '').replace('export function', 'function') + '\nuseLoginLanding'), {
        useAuthStore: () => globals.auth, useApi: () => ({ request: globals.request }), isTotpRequired,
      });
      Object.assign(globals, { loginLanding: initialize() });
    }
    await fn({ type: 'totp', code: '000000' });
    assert.equal(routes.pop(), allowed ? '/admin' : '/organization');
  }
  assert.match(read('pages/login.vue'), /useLoginLanding\(\)/);
});

test('054: only a completed first step is adopted as a session', async () => {
  const adopted: string[] = [];
  const adopt = async ({ user_id }: { user_id: string }) => { adopted.push(user_id); };
  const pending = { next: 'totp' as const };
  const session = { user_id: 'user', organization_id: null };
  assert.equal(await completeFirstStep(pending, adopt), pending);
  assert.deepEqual(adopted, []);
  assert.equal(await completeFirstStep(session, adopt), session);
  assert.deepEqual(adopted, ['user']);
  assert.match(read('stores/auth.ts'), /return await completeFirstStep\(response,/);
});

test('054: use the safe server destination first, with no challenge or login loops', () => {
  assert.equal(totpDestination('/invitations/example', '/workspace', false), '/invitations/example');
  assert.equal(totpDestination(null, '/workspace?q=one#anchor', true), '/workspace?q=one#anchor');
  assert.equal(totpDestination('https://example.test', '//example.test', false), '/organization');
  assert.equal(totpDestination('/auth/totp?redirect=/login', '/%6cogin', true), '/workspace');
});

test('054: a challenge error is generic and the role guard only handles its exact 403', () => {
  assert.deepEqual(totpError({ status: 401, data: { detail: 'internal' } }), { key: 'totp.error.invalid' });
  assert.deepEqual(totpError({ response: { status: 429, headers: new Headers({ 'Retry-After': '60' }) } }),
    { key: 'totp.error.wait', params: { seconds: 60 } });
  assert.deepEqual(totpError({ status: 429 }), { key: 'totp.error.limited' });
  assert.deepEqual(totpError({ statusCode: 503 }), { key: 'totp.error.unavailable' });
  assert.deepEqual(totpError(null), { key: 'totp.error.unknown' });
  assert.equal(isTotpRequired({ status: 403, data: { code: 'TOTP_REQUIRED' } }), true);
  assert.equal(isTotpRequired({ status: 403 }), false);
  assert.equal(isTotpRequired({ status: 401, data: { code: 'TOTP_REQUIRED' } }), false);
  for (const route of ['auth', 'platform']) {
    assert.match(read(`middleware/${route}.ts`), /if \(isTotpRequired\(cause\)\)/);
  }
  assert.match(read('pages/auth/totp.vue'), /onMounted\(load\)/);
});
