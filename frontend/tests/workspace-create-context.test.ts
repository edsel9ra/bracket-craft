import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { runInNewContext } from 'node:vm';
import ts from 'typescript';
import { computed, reactive, ref, shallowRef, watch } from 'vue';
import * as api from '../app/utils/api.ts';
import * as reload from '../app/utils/realtimeReload.ts';
import * as bodies from '../app/utils/requestBodies.ts';

function evaluate(source: string, globals: object) {
  return runInNewContext(ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ESNext },
  }).outputText, globals);
}

async function workspaceHarness(responses: Promise<unknown>[] = []) {
  const submissions: { organization: string; name: string }[] = [];
  const navigations: unknown[] = [];
  let context = 0;
  const auth = reactive({
    organizationId: 'source',
    userId: 'user',
    sessionVersion: 1,
    hasPermission: () => true,
    verifyWorkspace: async () => {},
    captureOrganizationContext() {
      const captured = context;
      return () => context === captured;
    },
  });
  watch(() => auth.organizationId, () => { context += 1; }, { flush: 'sync' });
  const globals = {
    computed, reactive, ref, shallowRef, watch,
    require: (module: string) => ({
      '~/utils/api': api,
      '~/utils/realtimeReload': reload,
      '~/utils/requestBodies': bodies,
      '~/utils/totp': { isTotpRequired: () => false },
    })[module],
    definePageMeta: () => {},
    useHead: () => {},
    useAuthStore: () => auth,
    useRoute: () => ({ path: '/workspace', fullPath: '/workspace' }),
    useTournamentsStore: () => ({ clear: () => {}, load: async () => {} }),
    useRealtime: () => ({}),
    useApi: () => ({
      request: async (path: string, options: { method: string; body: { name: string } }) => {
        assert.equal(path, '/tournaments');
        assert.equal(options.method, 'POST');
        submissions.push({ organization: auth.organizationId, name: options.body.name });
        return await responses.shift();
      },
    }),
    useI18n: () => ({ t: (key: string) => key, errorMessage: (_: unknown, key: string) => key }),
    useConfirm: () => ({}),
    callOnce: async (_: string, init: () => Promise<void>) => await init(),
    onMounted: () => {},
    onBeforeUnmount: () => {},
    navigateTo: async (to: unknown) => { navigations.push(to); },
  };
  const exports = {} as typeof import('../app/composables/useOrganizationSwitch.ts');
  const source = (path: string) => readFileSync(new URL(`../app/${path}`, import.meta.url), 'utf8');
  evaluate(source('composables/useOrganizationSwitch.ts'), { ...globals, exports });
  const setup = source('pages/workspace/index.vue').split('<script setup lang="ts">')[1]!.split('</script>')[0]!
    .replace(/^import [\s\S]*?;\n/gm, '')
    .replaceAll('import.meta.client', 'true');
  const form = await evaluate(`(async () => {
    ${setup}
    return { openCreateForm, createTournament, createForm, showCreateForm, creating, createError };
  })()`, {
    ...globals,
    buildTournamentDraftBody: bodies.buildTournamentDraftBody,
    createReloadCoordinator: reload.createReloadCoordinator,
    isForbidden: api.isForbidden,
    isUnauthorized: api.isUnauthorized,
    isNotFound: api.isNotFound,
    isTotpRequired: () => false,
  });
  return { ...form, ...exports.useOrganizationSwitch(), submissions, navigations };
}

test('changing organization in Workspace cannot submit the previous organization’s tournament form', async () => {
  const h = await workspaceHarness();
  h.openCreateForm();
  Object.assign(h.createForm, { name: 'Source draft', season: 'Source season', start_date: '2000-01-01' });
  await h.switchOrganization('source');
  assert.equal(h.createForm.name, 'Source draft');

  await h.switchOrganization('destination');
  await h.createTournament();
  assert.deepEqual(h.submissions, []);
  assert.equal(h.showCreateForm.value, false);

  h.openCreateForm();
  assert.equal(h.createForm.name, '');
  assert.notEqual(h.createForm.season, 'Source season');
  assert.notEqual(h.createForm.start_date, '2000-01-01');
  h.createForm.name = 'Destination draft';
  await h.createTournament();
  assert.deepEqual(h.submissions, [{ organization: 'destination', name: 'Destination draft' }]);
});

test('a late tournament creation failure cannot redirect or reset a new organization’s form', async () => {
  let rejectSource!: (reason: unknown) => void;
  const source = new Promise((_, reject) => { rejectSource = reject; });
  const h = await workspaceHarness([source]);
  h.openCreateForm();
  h.createForm.name = 'Source draft';
  const pending = h.createTournament();

  await h.switchOrganization('destination');
  h.openCreateForm();
  h.createForm.name = 'Destination draft';
  rejectSource({ status: 403 });
  await pending;
  assert.deepEqual(h.navigations, []);
  assert.equal(h.createError.value, null);
  assert.equal(h.showCreateForm.value, true);
  assert.equal(h.createForm.name, 'Destination draft');
});
