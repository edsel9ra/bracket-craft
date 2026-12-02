import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const read = (file: string) => readFileSync(new URL(`../app/${file}`, import.meta.url), 'utf8');

test('057: linking requires the account mailbox and a separate confirmation action', () => {
  const page = read('pages/account/microsoft.vue');
  assert.match(page, /middleware: \['session'\]/);
  assert.match(page, /api\.requestMail\(operation\.value\)/);
  assert.match(page, /status\.can_link && !status\.linked/);
  assert.match(read('pages/email/microsoft.vue'), /@click="confirmMail\('link'\)"/);
});

test('057: privacy keeps Google and Microsoft account-security routes separate', () => {
  const privacy = read('pages/account/privacy.vue');
  assert.match(privacy, /setMicrosoftPassword/);
  assert.match(privacy, /unlinkMicrosoft/);
  assert.match(privacy, /auth\.clearSession\(\)/);
  assert.match(privacy, /setGooglePassword/);
  assert.match(privacy, /unlinkGoogle/);
});
