import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { runInNewContext } from 'node:vm';
import ts from 'typescript';

import { completeFirstStep, isTotpRequired, totpDestination, totpError, totpRedirect } from '../app/utils/totp.ts';
import { safeInternalRedirect } from '../app/utils/navigation.ts';

const read = (path: string) => readFileSync(new URL(`../app/${path}`, import.meta.url), 'utf8');

function createLoginLanding(auth: { organizationId: string | null }, request: () => Promise<unknown>) {
  const source = read('composables/useLoginLanding.ts');
  const initialize = runInNewContext(ts.transpile(source.replace(/^import .*\n/gm, '').replace('export function', 'function') + '\nuseLoginLanding'), {
    useAuthStore: () => auth, useApi: () => ({ request }), isTotpRequired, totpRedirect, totpDestination, URL,
  });
  return initialize() as (destination?: unknown, withoutOrganization?: string) => Promise<unknown>;
}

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
    Object.assign(globals, { loginLanding: createLoginLanding(globals.auth, globals.request) });
    await fn({ type: 'totp', code: '000000' });
    assert.equal(routes.pop(), allowed ? '/admin' : '/organization');
  }
  assert.match(read('pages/login.vue'), /useLoginLanding\(\)/);
});

test('054 review: a platform user without an organization keeps a requested account page', async () => {
  let probes = 0;
  const landing = createLoginLanding({ organizationId: null }, async () => { probes++; });
  const destination = '/account/email?notice=changed#settings';
  assert.equal(await landing(destination), destination);
  assert.equal(probes, 0);
  assert.equal(await landing(undefined), '/admin');
  assert.equal(await landing('//external.invalid'), '/admin');
  assert.equal(probes, 2);
});

test('054 review: Workspace destinations require an organization after sign-in', async () => {
  const target = '/workspace/tournaments?q=uno#agenda';
  const member = createLoginLanding({ organizationId: 'org' }, async () => assert.fail('unexpected platform probe'));
  const staff = createLoginLanding({ organizationId: null }, async () => {});
  const visitor = createLoginLanding({ organizationId: null }, async () => { throw { status: 403 }; });
  assert.equal(await staff(target), '/admin');
  assert.equal(await visitor(target), '/organization');
  assert.equal(await staff('/workspace?tab=matches'), '/admin');
  assert.equal(await member(target), target);
  assert.equal(await staff('/account/totp'), '/account/totp');
});

test('local sign-in creates a session then opens the first organization form unless an invitation takes priority', async () => {
  const source = read('pages/login.vue');
  const submit = source.slice(source.indexOf('async function submit('), source.indexOf('</script>'));
  for (const [query, expected] of [
    [undefined, '/organization'],
    ['/invitations/example?source=mail', '/invitations/example?source=mail'],
    ['//external.invalid', '/organization'],
  ] as const) {
    const routes: unknown[] = [];
    const auth = {
      organizationId: null,
      error: null,
      login: async () => ({ user_id: 'user', organization_id: null }),
    };
    const loginLanding = createLoginLanding(auth, async () => { throw { status: 403 }; });
    const runSubmit = runInNewContext(ts.transpile(submit + '\nsubmit'), {
      formTouched: { value: false }, emailError: { value: null }, passwordError: { value: null },
      isRegister: { value: false }, email: { value: 'user@example.test' }, password: { value: 'fixture-password' },
      auth, requestedDestination: { value: totpDestination(query) }, loginLanding,
      navigateTo: (target: unknown) => { routes.push(target); }, t: (key: string) => key,
    }) as () => Promise<void>;
    await runSubmit();
    assert.deepEqual(routes, [expected]);
    assert.equal(auth.error, null);
  }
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
  assert.equal(totpDestination('/invitations/example', '/workspace'), '/invitations/example');
  assert.equal(totpDestination(null, '/workspace?q=one#anchor'), '/workspace?q=one#anchor');
  assert.equal(totpDestination('https://example.test', '//example.test'), '');
  assert.equal(totpDestination('/auth/totp?redirect=/login', '/%6cogin'), '');
});

test('054 review: an enrolled member can return to the account TOTP page after the challenge', async () => {
  const landing = createLoginLanding({ organizationId: 'org' }, async () => assert.fail('unexpected platform probe'));
  const target = '/account/totp?view=status#factor';
  assert.equal(await landing(totpDestination(null, target), '/organization'), target);
  assert.equal(await landing(totpDestination(target, '/workspace'), '/organization'), target);
  assert.deepEqual(totpRedirect('/account/totp', target), { path: '/account/totp', query: {} });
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

test('054 review: role gates retain the internal destination through enrollment and sign-in', async () => {
  const target = '/workspace/tournaments?q=uno#agenda';
  for (const [name, destination] of [['auth', target], ['platform', '/admin/users?page=2#active']]) {
    const source = read(`middleware/${name}.ts`).replace(/^import .*\n/gm, '').replace('export default ', '');
    const routes: unknown[] = [];
    const denied = { status: 403, data: { code: 'TOTP_REQUIRED' } };
    const totpUtils = await import('../app/utils/totp.ts');
    const middleware = runInNewContext(ts.transpile(source), {
      ...totpUtils, safeInternalRedirect, defineNuxtRouteMiddleware: (fn: unknown) => fn,
      useAuthStore: () => ({
        userId: 'user', captureOrganizationContext: () => () => true,
        logout: () => assert.fail('unexpected logout'),
      }),
      useApi: () => ({ organizationId: { value: 'org' }, request: async () => { throw denied; } }),
      navigateTo: (route: unknown) => routes.push(route),
    });
    await middleware({ fullPath: destination });
    assert.deepEqual(JSON.parse(JSON.stringify(routes[0])), {
      path: '/account/totp', query: { redirect: destination },
    });
  }
  const { totpRedirect } = await import('../app/utils/totp.ts');
  assert.deepEqual(totpRedirect('/login', target), { path: '/login', query: { redirect: target } });
  for (const bad of ['//evil.test/path', '/%6cogin', undefined]) {
    assert.deepEqual(totpRedirect('/login', bad), { path: '/login', query: {} });
  }
  assert.match(read('pages/account/totp.vue'), /:to="loginDestination"/);
});
