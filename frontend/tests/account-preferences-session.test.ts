import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { runInNewContext } from 'node:vm';
import ts from 'typescript';
import * as vue from 'vue';
import { createPreferencesSession } from '../app/utils/accountPreferencesSession.ts';

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (cause: unknown) => void;
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

function harness() {
  let now = 0;
  let timer: { end: number; run: () => void } | undefined;
  const calls: { path: string; options: unknown; result: ReturnType<typeof deferred<unknown>> }[] = [];
  const session = createPreferencesSession({
    request: (path, options) => {
      const result = deferred<unknown>();
      calls.push({ path, options, result });
      return result.promise;
    },
    now: () => now,
    schedule: (run, delay) => {
      timer = { end: now + delay, run };
      return () => { timer = undefined; };
    },
  });
  return {
    session, calls,
    advance(to: number) {
      now = to;
      if (timer && timer.end <= now) { const { run } = timer; timer = undefined; run(); }
    },
  };
}

const data = (user_id: string, theme = 'system') => ({ user_id, theme, locale: null, session_remaining_ms: 100 });
const tick = async () => { await Promise.resolve(); await Promise.resolve(); };

test('reads only in private client scope, once per document and session', async () => {
  const { session, calls } = harness();
  session.setContext(null, 0, false);
  session.setContext('a', 0, true);
  await tick();
  assert.equal(calls.length, 0);
  session.setContext('a', 0, false);
  await tick();
  assert.equal(calls[0]?.path, '/account/preferences');
  assert.equal(session.saved.value, null);
  calls[0]!.result.resolve(data('a'));
  await tick();
  assert.equal(session.saved.value?.theme, 'system');
  session.setContext('a', 0, false); // organization or focus changed, identity did not
  session.setContext('a', 0, true);
  assert.equal(await session.save({ theme: 'light' }), false);
  session.setContext('a', 0, false);
  await tick();
  assert.equal(calls.length, 1);
  session.setContext('a', 1, false);
  assert.equal(session.saved.value, null);
  await tick();
  assert.equal(calls.length, 2);
  const reopened = harness();
  reopened.session.setContext('a', 1, false);
  await tick();
  assert.equal(reopened.calls.length, 1);
});

test('session changes discard obsolete reads, and expiry subtracts request time without polling', async () => {
  const { session, calls, advance } = harness();
  session.setContext('a', 0, false);
  await tick();
  session.setContext('b', 1, false);
  await tick();
  advance(25);
  calls[1]!.result.resolve(data('b', 'light'));
  calls[0]!.result.resolve(data('a', 'dark'));
  await tick();
  assert.equal(session.owner.value, 'b');
  assert.equal(session.saved.value?.theme, 'light');
  advance(99);
  assert.equal(session.saved.value?.theme, 'light');
  advance(100);
  assert.equal(session.saved.value, null);
  assert.equal(session.owner.value, null);
  assert.equal(calls.length, 2);
});

test('partial save is confirmed by the server, failure preserves saved state, and 401 clears it', async () => {
  const { session, calls } = harness();
  session.setContext('a', 0, false);
  await tick();
  calls[0]!.result.resolve(data('a'));
  await tick();
  const draft = { locale: 'en' } as const;
  const failed = session.save(draft);
  assert.deepEqual(calls[1]?.options, { method: 'PATCH', body: { expected_user_id: 'a', locale: 'en' } });
  assert.equal(session.saved.value?.locale, null);
  calls[1]!.result.reject({ statusCode: 503 });
  assert.equal(await failed, false);
  assert.equal(session.saveError.value, 'failed');
  assert.deepEqual(draft, { locale: 'en' });
  const retry = session.save(draft);
  calls[2]!.result.resolve({ ...data('a'), locale: 'en' });
  assert.equal(await retry, true);
  assert.deepEqual(session.saved.value, { theme: 'system', locale: 'en' });
  const unauthorized = session.save({ theme: 'light' });
  calls[3]!.result.reject({ statusCode: 401 });
  assert.equal(await unauthorized, false);
  assert.equal(session.saved.value, null);
  assert.equal(session.owner.value, null);
});

test('mismatched, failed and late responses never become account presentation', async () => {
  const { session, calls } = harness();
  session.setContext('a', 0, false);
  await tick();
  calls[0]!.result.reject({ statusCode: 503 });
  await tick();
  assert.equal(session.readError.value, true);
  assert.equal(session.saved.value, null);
  session.setContext('a', 0, true);
  session.setContext('a', 0, false);
  await tick();
  assert.equal(calls.length, 1);
  const retry = session.load();
  calls[1]!.result.resolve(data('b'));
  await retry;
  assert.equal(session.saved.value, null);
  const recovery = session.load();
  calls[2]!.result.resolve(data('a'));
  await recovery;
  const pending = session.save({ theme: 'light' });
  session.setContext('b', 1, false);
  await tick();
  calls[4]!.result.resolve(data('b', 'dark'));
  calls[3]!.result.resolve(data('a', 'light'));
  assert.equal(await pending, false);
  assert.equal(session.owner.value, 'b');
  assert.equal(session.saved.value?.theme, 'dark');
  session.setContext(null, 2, false);
  assert.equal(session.saved.value, null);
});

for (const status of [200, 503, 409] as const) {
  test(`queues a second field behind PATCH ${status} without sharing its outcome`, async () => {
    const { session, calls } = harness();
    session.setContext('a', 0, false);
    await tick();
    calls[0]!.result.resolve(data('a'));
    await tick();

    const first = session.save({ theme: 'light' });
    const second = session.save({ locale: 'es' });
    assert.equal(calls.length, 2);
    if (status === 200) calls[1]!.result.resolve(data('a', 'light'));
    else calls[1]!.result.reject({ status });
    assert.equal(await first, status === 200);

    if (status === 409) {
      assert.equal(await second, false);
      assert.equal(session.saveError.value, 'context');
      assert.equal(calls.length, 2);
      return;
    }
    assert.equal(session.saving.value, true);
    assert.deepEqual(calls[2]?.options, { method: 'PATCH', body: { expected_user_id: 'a', locale: 'es' } });
    calls[2]!.result.resolve({ ...data('a', status === 200 ? 'light' : 'system'), locale: 'es' });
    assert.equal(await second, true);
    assert.equal(session.saved.value?.locale, 'es');
    assert.equal(session.saving.value, false);
  });
}

test('queued saves cannot cross a session generation, even for the same owner', async () => {
  const { session, calls } = harness();
  session.setContext('a', 0, false);
  await tick();
  calls[0]!.result.resolve(data('a'));
  await tick();
  const first = session.save({ theme: 'light' });
  const second = session.save({ locale: 'es' });
  session.setContext('a', 1, false);
  assert.equal(await second, false);
  calls[2]!.result.resolve(data('a', 'dark'));
  await tick();
  calls[1]!.result.resolve(data('a', 'light'));
  assert.equal(await first, false);
  assert.equal(session.saved.value?.theme, 'dark');
  assert.equal(calls.length, 3);
});

test('a successful queued selector does not clear the failed selector’s retry', async () => {
  const { session, calls } = harness();
  session.setContext('a', 0, false);
  await tick();
  calls[0]!.result.resolve(data('a'));
  await tick();
  const source = readFileSync(new URL('../app/composables/usePreferenceSelector.ts', import.meta.url), 'utf8');
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const exports = {} as { usePreferenceSelector(field: 'theme' | 'locale', localOnly: () => boolean): {
    saveChoice: (value: string) => Promise<void>;
    retryChoice: () => void;
    error: vue.Ref<string | null>;
    pending: vue.Ref<boolean>;
  } };
  runInNewContext(code, {
    ...vue, exports, require: () => ({ isThemePreference: (value: string) => value === 'light' }),
    usePreferencePresentation: () => ({ publicView: vue.ref(false) }),
    useAccountPreferences: () => session,
  });
  const theme = exports.usePreferenceSelector('theme', () => false);
  const locale = exports.usePreferenceSelector('locale', () => false);
  const failedTheme = theme.saveChoice('light');
  const queuedLocale = locale.saveChoice('en');
  assert.equal(locale.pending.value, true);
  assert.equal(calls.length, 2);
  calls[1]!.result.reject({ status: 503 });
  await failedTheme;
  assert.equal(theme.error.value, 'failed');
  assert.equal(locale.error.value, null);
  calls[2]!.result.resolve({ ...data('a'), locale: 'en' });
  await queuedLocale;
  assert.equal(theme.error.value, 'failed');
  theme.retryChoice();
  assert.deepEqual(calls[3]?.options, { method: 'PATCH', body: { expected_user_id: 'a', theme: 'light' } });
  calls[3]!.result.resolve({ ...data('a', 'light'), locale: 'en' });
  await tick();
  assert.equal(theme.error.value, null);
  assert.deepEqual(session.saved.value, { theme: 'light', locale: 'en' });
});
