import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const read = (path: string) => readFileSync(new URL(`../app/${path}`, import.meta.url), 'utf8');

test('055 T7: account privacy is available without Workspace or an organization', () => {
  const page = read('pages/account/privacy.vue');
  assert.match(page, /middleware: \['session'\]/);
  for (const surface of ['pages/organization.vue', 'pages/account/google.vue', 'components/WorkspaceShell.vue']) {
    assert.match(read(surface), /to="\/account\/privacy"/);
  }
});

test('055 T7: sensitive account operations use an explicit confirmation and keep secrets local', () => {
  const page = read('pages/account/privacy.vue');
  assert.match(page, /useConfirm\(\{ singleFlight: true \}\)/);
  assert.match(page, /platform_blocked/);
  assert.match(page, /confirmation: preview\.value\.confirmation/);
  assert.match(page, /onBeforeUnmount\(clear\)/);
  assert.match(page, /auth\.clearSession\(\)/);
  assert.doesNotMatch(page, /(?:local|session)Storage|useState\(/);
  const api = read('composables/usePersonalData.ts');
  assert.match(api, /useApi\(\)/);
  for (const path of ['erasure-preview', 'confirm-export', 'google/privacy/start', 'google/password', 'google/unlink']) {
    assert.ok(api.includes(path), path);
  }
});
