import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

import { managementActions } from '../app/utils/totp.ts';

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
