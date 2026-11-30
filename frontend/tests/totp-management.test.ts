import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { runInNewContext } from 'node:vm';
import ts from 'typescript';
import { shallowRef } from 'vue';

import * as api from '../app/utils/api.ts';
import * as navigation from '../app/utils/navigation.ts';
import { isTotpRequired, managementActions, totpRedirect } from '../app/utils/totp.ts';

const read = (path: string) => readFileSync(new URL(`../app/${path}`, import.meta.url), 'utf8');

test('054: an inactive factor can be activated, but a required factor cannot be disabled', () => {
  assert.deepEqual(managementActions(null), []);
  assert.deepEqual(managementActions({ active: false, required: true }), ['setup']);
  assert.deepEqual(managementActions({ active: true, required: true }), ['replacement', 'regenerate']);
  assert.deepEqual(managementActions({ active: true, required: false }), ['replacement', 'regenerate', 'disable']);
});

test('054: setup and replacement keep material local and always offer manual entry', () => {
  const material = read('components/totp/TotpSetupForm.vue');
  assert.match(material, /manual_key/);
  assert.match(material, /qr_image/);
  const management = read('pages/account/totp.vue');
  assert.match(management, /middleware: \['session'\]/);
  assert.match(management, /useConfirm\(\{ singleFlight: true \}\)/);
  for (const source of [management, read('pages/auth/totp.vue'), material]) {
    assert.doesNotMatch(source, /useState\(|(?:local|session)Storage|console\./);
  }
  assert.match(read('composables/useTotp.ts'), /\/auth\/totp\/challenge\/replacement/);
});

test('054: logout or a session change invalidates in-flight account material', () => {
  const source = read('pages/account/totp.vue');
  assert.match(source, /watch\(\(\) => auth\.sessionVersion, clear/);
  assert.match(source, /onBeforeUnmount\(clear\)/);
  assert.match(source, /if \(current\(\)\) material\.value = next/);
});

test('054 review: enrollment offers a switch from a protected organization to another membership', async () => {
  const source = read('pages/account/totp.vue');
  assert.match(
    source,
    /v-if="requiresEnrollment && auth\.organizations\.length > 1"[^>]*>\s*<OrganizationSelect\b[^>]*@change="switchOrganization"/,
    'an owner in A who is also a member of B must be able to select B without enrolling',
  );

  const roles: Record<string, string> = { A: 'owner', B: 'member' };
  const redirects: unknown[] = [];
  let unavailable = false;
  const route = { path: '/account/totp', fullPath: '/account/totp?redirect=/workspace' };
  const workspace = { fullPath: '/workspace' };
  async function checkAccess() {
    if (unavailable) throw { status: 503 };
    if (roles[auth.organizationId] === 'owner') throw { status: 403, data: { code: 'TOTP_REQUIRED' } };
  }
  const auth = {
    userId: 'user',
    organizationId: 'A',
    loadAccess: checkAccess,
    verifyWorkspace: checkAccess,
    logout: () => assert.fail('organization switching must not end the session'),
  };
  const navigateTo = async (target: unknown) => {
    redirects.push(structuredClone(target));
    if (target === '/workspace') await guard(workspace);
  };
  const globals = {
    shallowRef,
    navigateTo,
    useAuthStore: () => auth,
    useRoute: () => route,
    useTournamentsStore: () => ({ clear() {} }),
    useI18n: () => ({ t: (key: string) => key, errorMessage: (_cause: unknown, fallback: string) => fallback }),
    useApi: () => ({ organizationId: { get value() { return auth.organizationId; } }, request: checkAccess }),
    defineNuxtRouteMiddleware: (handler: unknown) => handler,
    require: (specifier: string) => ({
      '~/utils/api': api, '~/utils/navigation': navigation, '~/utils/totp': { isTotpRequired, totpRedirect },
    })[specifier],
  };
  function loadModule(path: string) {
    const exports = {};
    const script = ts.transpileModule(read(path), { compilerOptions: { module: ts.ModuleKind.CommonJS } });
    runInNewContext(script.outputText, { ...globals, exports });
    return exports;
  }
  const { default: guard } = loadModule('middleware/auth.ts') as {
    default: (to: typeof workspace) => Promise<void>;
  };
  const { useOrganizationSwitch } = loadModule('composables/useOrganizationSwitch.ts') as {
    useOrganizationSwitch: () => {
      switchOrganization: (id: string) => Promise<void>;
      organizationError: { value: string | null };
    };
  };
  const { switchOrganization, organizationError } = useOrganizationSwitch();

  await guard(workspace);
  assert.deepEqual(redirects, [{ path: '/account/totp', query: { redirect: '/workspace' } }]);
  await switchOrganization('');
  await switchOrganization('A');
  assert.equal(redirects.length, 1);

  unavailable = true;
  await switchOrganization('B');
  assert.equal(auth.organizationId, 'A');
  assert.equal(organizationError.value, 'shell.organizationSwitchError');
  assert.equal(redirects.length, 1);

  unavailable = false;
  await switchOrganization('B');
  assert.equal(auth.organizationId, 'B');
  assert.equal(organizationError.value, null);
  assert.deepEqual(redirects.slice(1), ['/workspace']);
});

test('054 review: TOTP password forms accept 128 Unicode code points without browser truncation', async () => {
  const source = read('pages/account/totp.vue');
  const value = '🔐'.repeat(128);
  const inputs = [...source.matchAll(/<input[^>]+type="password"[^>]*>/g)];
  assert.equal(inputs.length, 2);
  for (const [input] of inputs) {
    const maximum = Number(input.match(/\bmaxlength="(\d+)"/)?.[1] ?? Infinity);
    assert.equal(value.slice(0, maximum), value, 'a valid password must reach the submit handler intact');
  }
  const { currentPasswordError } = await import('../app/utils/passwordRecovery.ts');
  assert.equal(currentPasswordError(value), null);
  assert.equal(currentPasswordError('x'), null);
  assert.deepEqual(currentPasswordError(''), { key: 'validation.required' });
  assert.deepEqual(currentPasswordError(value + 'x'), { key: 'validation.maxLength', params: { max: 128 } });
  assert.match(source, /if \(passwordValidation.value\) return/);
  assert.match(read('pages/login.vue'), /currentPasswordError\(password.value\)/);
});
