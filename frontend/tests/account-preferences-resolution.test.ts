import assert from 'node:assert/strict';
import test from 'node:test';
import { isPublicPreferencesRoute, resolvePreferences } from '../app/utils/accountPreferences.ts';

test('account values win independently without copying local values', () => {
  const local = { theme: 'light', locale: 'en' };
  assert.deepEqual(resolvePreferences(local, { theme: 'system', locale: null }), { theme: 'system', locale: 'en' });
  assert.deepEqual(resolvePreferences(local, { theme: null, locale: 'es' }), { theme: 'light', locale: 'es' });
  assert.deepEqual(resolvePreferences({ ...local, theme: 'dark' }, { theme: 'system', locale: null }), { theme: 'system', locale: 'en' });
  assert.deepEqual(local, { theme: 'light', locale: 'en' });
});

test('invalid or absent values fall back independently and system is not resolved to a color', () => {
  assert.deepEqual(resolvePreferences({}, null), { theme: 'dark', locale: 'es' });
  assert.deepEqual(resolvePreferences({ theme: 'system', locale: 'fr' }, { theme: 'sepia', locale: 'en' }), { theme: 'system', locale: 'en' });
});

test('public presentation ignores confirmed account values from its first render', () => {
  for (const path of ['/', '/tournaments/cup', '/Tournaments/cup', '/players/player']) {
    assert.equal(isPublicPreferencesRoute(path), true);
    assert.deepEqual(
      resolvePreferences({ theme: 'light', locale: 'es' }, { theme: 'dark', locale: 'en' }, isPublicPreferencesRoute(path)),
      { theme: 'light', locale: 'es' },
    );
  }
  for (const path of ['/workspace', '/admin', '/organization', '/account/preferences']) {
    assert.equal(isPublicPreferencesRoute(path), false);
  }
});
