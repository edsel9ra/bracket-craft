import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

import { emailVerificationError, verificationTokenFromHash } from '../app/utils/emailVerification.ts';
import { catalogKeys } from '../app/utils/i18nCatalog.ts';

const read = (path: string) => readFileSync(new URL(`../app/${path}`, import.meta.url), 'utf8');

test('053: la espera viene de Retry-After y los detalles del servidor no se muestran', () => {
  const limited = (value: string) => ({
    response: { status: 429, headers: new Headers({ 'Retry-After': value }) },
    data: { detail: 'internal' },
  });
  assert.deepEqual(emailVerificationError(limited('300')), { key: 'emailVerification.error.wait', params: { seconds: 300 } });
  for (const value of ['', '0', '-1', '1.5', '1e3', '9007199254740992']) {
    assert.deepEqual(emailVerificationError(limited(value)), { key: 'emailVerification.error.limited' });
  }
  assert.deepEqual(emailVerificationError({ statusCode: 503 }), { key: 'emailVerification.error.unavailable' });
  assert.deepEqual(emailVerificationError({ statusCode: 401 }), { key: 'emailVerification.error.session' });
  assert.deepEqual(emailVerificationError(new Error('internal')), { key: 'emailVerification.error.unknown' });
});

test('053: estado y solicitud sin organización ni cuerpo, con mensajes ES/EN', () => {
  const api = read('composables/useEmailVerification.ts');
  const page = read('pages/account/email.vue');
  assert.match(api, /useApi\(\)/);
  assert.match(api, /request<\{ verified: boolean \}>\('\/auth\/email-verification'\)/);
  assert.match(api, /request\('\/auth\/email-verification\/resend', \{ method: 'POST' \}\)/);
  assert.match(page, /middleware: \['session'\]/);
  assert.match(page, /if \(sending\.value \|\| verified\.value !== false\) return/);
  assert.match(page, /v-else-if="verified !== null"/);
  for (const file of ['components/WorkspaceShell.vue', 'pages/login.vue']) {
    assert.match(read(file), /to="\/account\/email"/);
  }

  const catalog = read('composables/useI18n.ts');
  const en = catalog.indexOf('\n  en: {');
  const esKeys = catalogKeys(catalog.slice(0, en));
  const enKeys = catalogKeys(catalog.slice(en));
  for (const key of ['title', 'pending', 'verified', 'send', 'accepted', 'error.wait', 'error.limited',
    'error.unavailable', 'error.session', 'error.unknown']) {
    assert.ok(esKeys.includes(`emailVerification.${key}`), `ES: ${key}`);
    assert.ok(enKeys.includes(`emailVerification.${key}`), `EN: ${key}`);
  }
});

test('053: solo se acepta el fragmento de 43 caracteres base64url; el 400 es genérico', () => {
  const proof = 'abc-_'.repeat(8) + 'abc';
  assert.equal(verificationTokenFromHash(`#${proof}`), proof);
  for (const hash of ['', '#', proof, `#${proof}a`, `#${proof.slice(1)}`, `#/${proof.slice(1)}`, `#token=${proof}`]) {
    assert.equal(verificationTokenFromHash(hash), null, hash);
  }
  assert.deepEqual(emailVerificationError({ statusCode: 400, data: { detail: 'EMAIL_VERIFICATION_INVALID' } }),
    { key: 'emailVerification.error.invalid' });
  assert.deepEqual(emailVerificationError({ statusCode: 400, data: { detail: 'unexpected' } }),
    { key: 'emailVerification.error.unknown' });
});

test('053: retirar el fragmento no confirma; el POST lleva solo la prueba y no cambia sesión', () => {
  const page = read('pages/email/verify.vue');
  const api = read('composables/useEmailVerification.ts');
  const mount = page.slice(page.indexOf('onMounted('), page.indexOf('async function submit'));
  assert.match(mount, /verificationTokenFromHash\(window\.location\.hash\)/);
  assert.match(mount, /router\.replace\(/);
  assert.doesNotMatch(mount, /await confirm\(/);
  assert.match(page, /@click="submit"/);
  assert.match(api, /request\('\/auth\/email-verification\/confirm', \{ method: 'POST', body: \{ token \} \}\)/);
  assert.doesNotMatch(page, /clearSession|localStorage|sessionStorage|query:.*token/);
  assert.match(page, /to="\/login"/);
  assert.match(page, /to="\/account\/email"/);
});
