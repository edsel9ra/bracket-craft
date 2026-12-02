import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { microsoftErrorKey, microsoftOperation, microsoftTotpAction } from '../app/utils/microsoftAuth.ts';

const read = (file: string) => readFileSync(new URL(`../app/${file}`, import.meta.url), 'utf8');

test('057: login only offers Microsoft when enabled and sends a safe return destination', () => {
  const login = read('pages/login.vue');
  assert.match(login, /v-if="microsoftEnabled"/);
  assert.match(login, /microsoft\.start\('login', requestedDestination\.value\)/);
});

test('057: mailbox proof is cleared from the URL before an explicit confirmation', () => {
  const page = read('pages/email/microsoft.vue');
  assert.match(page, /verificationTokenFromHash\(window\.location\.hash\)/);
  assert.match(page, /router\.replace/);
  assert.match(page, /@click="confirmMail\('login'\)"/);
  assert.doesNotMatch(page, /(?:local|session)Storage|useState\(/);
});

test('057: TOTP selects Microsoft only for the returned operation, never a Google proof', () => {
  const totp = read('pages/account/totp.vue');
  assert.match(totp, /microsoftTotpAction\(route\.query\.notice, route\.query\.action\)/);
  assert.match(totp, /microsoftProof\.value === selected/);
  assert.match(totp, /type: 'microsoft'/);
  assert.equal(microsoftTotpAction('MICROSOFT_TOTP_VERIFIED', 'replacement'), 'replacement');
  assert.equal(microsoftTotpAction('GOOGLE_TOTP_VERIFIED', 'replacement'), null);
  assert.equal(microsoftTotpAction('MICROSOFT_TOTP_VERIFIED', ['setup']), null);
});

test('057: only operation identifiers and known error keys reach the Microsoft mail flow', () => {
  const operation = 'a52edf95-8790-40c9-b0c1-e89a181bc386';
  assert.equal(microsoftOperation(operation), operation);
  assert.equal(microsoftOperation(undefined), null);
  assert.equal(microsoftOperation([operation]), null);
  assert.equal(microsoftErrorKey({ data: { detail: { code: 'MICROSOFT_MAIL_CONFLICT' } } }), 'microsoft.conflict');
  assert.equal(microsoftErrorKey('untrusted input'), 'microsoft.invalid');
});
