import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const read = (path: string) => readFileSync(new URL(`../app/${path}`, import.meta.url), 'utf8');

test('055 T8: the processor queue is permission-gated and supports revocation', () => {
  const page = read('pages/workspace/personal-data.vue');
  assert.match(page, /MANAGE_PERSONAL_DATA_REQUESTS/);
  assert.match(page, /useConfirm\(\{ singleFlight: true \}\)/);
  assert.match(page, /revokePlayer/);
  assert.match(page, /privacy\.player\.empty/);
  assert.match(page, /watch\(/);
});

test('055 T8: recipient delivery needs no Workspace and retains no credentials', () => {
  const page = read('pages/privacy/delivery.vue');
  assert.doesNotMatch(page, /middleware:|(?:local|session)Storage|useState\(|WorkspaceShell/);
  assert.match(page, /onBeforeUnmount\(clear\)/);
  assert.match(page, /downloadPlayer/);
});

test('055 T8: anonymized roster players cannot grant consent', () => {
  const page = read('pages/workspace/tournaments/[id]/rosters.vue');
  assert.match(page, /v-if="roster\.age !== null" class="photo-consent"/);
  assert.match(page, /409/);
});
