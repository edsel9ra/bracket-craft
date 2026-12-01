import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { runInNewContext } from 'node:vm';
import ts from 'typescript';
import { computed, ref, shallowRef, watch } from 'vue';

import * as api from '../app/utils/api.ts';
import { organizationCreationErrorKey } from '../app/utils/organizationCreation.ts';

const source = (path: string) => readFileSync(new URL(`../app/${path}`, import.meta.url), 'utf8');

test('the additional form requires a session, not Workspace access', () => {
  const form = source('pages/organization-new.vue');
  assert.match(form, /path: '\/organization\/new', middleware: \['session'\]/);
  assert.match(form, /!auth\.organizations\.length/);
  assert.match(form, /if \(submitting\.value/);
  assert.match(form, /alert\.value\?\.focus\(\)/);
  assert.match(source('pages/organization.vue'), /if \(auth\.organizationId\)/);
});

test('eligible users can open the form from Workspace and TOTP enrollment', () => {
  assert.match(source('components/WorkspaceShell.vue'), /v-if="auth\.organizations\.length" to="\/organization\/new"/);
  assert.match(source('pages/account/totp.vue'), /v-if="requiresEnrollment && auth\.organizations\.length" to="\/organization\/new"/);
});

test('additional creation maps only its applicable failures to localized keys', () => {
  assert.equal(organizationCreationErrorKey('ORGANIZATION_SLUG_TAKEN', 409, true), 'organization.slugTaken');
  assert.equal(organizationCreationErrorKey(null, 403, true), 'organization.additional.ineligible');
  assert.equal(organizationCreationErrorKey(null, 429, true), 'organization.additional.rateLimited');
  assert.equal(organizationCreationErrorKey(null, 503, true), 'organization.additional.unavailable');
  assert.equal(organizationCreationErrorKey(null, 409, true), 'organization.error');
});

function switchHarness(outcome?: object) {
  const calls: string[] = [];
  const auth = {
    userId: 'user',
    organizationId: 'source',
    captureOrganizationContext: () => {
      const organization = auth.organizationId;
      return () => auth.organizationId === organization;
    },
    verifyWorkspace: async () => {
      calls.push(`verify:${auth.organizationId}`);
      if (auth.organizationId === 'new' && outcome) throw outcome;
    },
    logout: async () => { auth.organizationId = ''; calls.push('logout'); },
  };
  const exports = {} as typeof import('../app/composables/useOrganizationSwitch.ts');
  runInNewContext(ts.transpileModule(source('composables/useOrganizationSwitch.ts'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS },
  }).outputText, {
    exports, shallowRef,
    require: (module: string) => ({
      '~/utils/api': api,
      '~/utils/navigation': { safeInternalRedirect: (path: string) => path },
      '~/utils/totp': {
        isTotpRequired: (cause: unknown) => api.getApiCode(cause) === 'TOTP_REQUIRED',
        totpRedirect: (path: string) => path,
      },
    })[module],
    useAuthStore: () => auth,
    useRoute: () => ({ path: '/organization/new', fullPath: '/organization/new' }),
    useTournamentsStore: () => ({ clear: () => calls.push('clear') }),
    useI18n: () => ({ t: (key: string) => key, errorMessage: (_: unknown, key: string) => key }),
    navigateTo: async (path: string | { path: string }) => { calls.push(typeof path === 'string' ? path : path.path); },
  });
  return { auth, calls, ...exports.useOrganizationSwitch() };
}

test('creation uses the shared switch and retries only access after the POST succeeds', async () => {
  const h = switchHarness();
  assert.equal(await h.switchOrganization('new'), true);
  assert.equal(h.auth.organizationId, 'new');
  assert.deepEqual(h.calls, ['clear', 'verify:new', '/workspace']);
  const form = source('pages/organization-new.vue');
  assert.match(form, /await request<OrganizationSummary>\('\/organizations\/additional'[\s\S]+created\.value = organization[\s\S]+await openCreated\(\)/);
  assert.match(form, /@click="openCreated"/);
});

test('enrollment keeps the new organization selected; access failure rolls back', async () => {
  const gated = switchHarness({ status: 403, data: { code: 'TOTP_REQUIRED' } });
  assert.equal(await gated.switchOrganization('new'), true);
  assert.equal(gated.auth.organizationId, 'new');
  assert.deepEqual(gated.calls, ['clear', 'verify:new', '/account/totp']);

  const failed = switchHarness({ status: 503 });
  assert.equal(await failed.switchOrganization('new'), false);
  assert.equal(failed.auth.organizationId, 'source');
  assert.deepEqual(failed.calls, ['clear', 'verify:new', 'verify:source']);
  assert.ok(failed.organizationError.value);
});

test('a late access response cannot restore permissions after a switch, including a round trip', async () => {
  const organizationId = ref<string | null>('source');
  let resolve!: (response: object) => void;
  const response = new Promise<object>(done => { resolve = done; });
  const exports = {} as { useAuthStore: () => {
    access: { value: object | null };
    loadAccess: () => Promise<unknown>;
  } };
  runInNewContext(ts.transpileModule(source('stores/auth.ts').replaceAll('import.meta.dev', 'true'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS },
  }).outputText, {
    exports, computed, ref, watch,
    require: (module: string) => ({
      pinia: { defineStore: (_: string, setup: () => object) => setup },
      '~/utils/organizationSelection': { organizationHistoryEntry: () => null },
    })[module],
    useCookie: () => ref('user'),
    useApi: () => ({ request: () => response, organizationId }),
    useI18n: () => ({}),
  });
  const auth = exports.useAuthStore();
  const access = { organization_id: 'source', permissions: ['PRIVATE'] };
  auth.access.value = access;
  const pending = auth.loadAccess();
  organizationId.value = 'new';
  assert.equal(auth.access.value, null);
  organizationId.value = 'source';
  resolve(access);
  await pending;
  assert.equal(auth.access.value, null);
});
