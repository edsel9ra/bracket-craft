import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import test from 'node:test';
import ts from 'typescript';
import * as vue from 'vue';
import { compileScript, parse } from 'vue/compiler-sfc';

const read = (path: string) => readFileSync(new URL(`../app/${path}`, import.meta.url), 'utf8');

function pageHarness() {
  const owner = vue.ref<string | null>('first');
  const saving = vue.ref(false);
  const saved = vue.ref({ theme: null, locale: null });
  const payloads: unknown[] = [];
  let accept = false;
  const { descriptor } = parse(read('pages/account/preferences.vue'));
  const source = compileScript(descriptor, { id: 'preferences-test' }).content;
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const exports = {} as { default: { setup: (props: object, context: { expose: () => void }) => {
    submit: () => Promise<void>;
    confirmed: vue.Ref<boolean>;
    draftTheme: vue.Ref<string>;
    draftLocale: vue.Ref<string>;
  } } };
  runInNewContext(code, {
    ...vue, exports, require: (path: string) => path === 'vue' ? vue : {},
    definePageMeta() {}, useHead() {},
    useAuthStore: () => ({ organizationId: null }),
    useI18n: () => ({ t: (key: string) => key, locale: vue.ref('es') }),
    useTheme: () => ({ preference: vue.ref('dark') }),
    useAccountPreferences: () => ({
      owner, saved, saving, loading: vue.ref(false), readError: vue.ref(false), saveError: vue.ref(null),
      load() {},
      async save(patch: unknown, user: unknown) { payloads.push(JSON.stringify({ patch, user })); return accept; },
    }),
  });
  return { owner, payloads, page: exports.default.setup({}, { expose() {} }), allowSave: () => { accept = true; } };
}

test('the session-only form allows an explicit save of a local default and retries only that field', async () => {
  const { owner, page, payloads, allowSave } = pageHarness();
  await page.submit();
  assert.deepEqual(payloads, []);
  page.draftTheme.value = 'dark';
  await page.submit();
  assert.equal(page.draftTheme.value, 'dark');
  assert.equal(page.confirmed.value, false);
  allowSave();
  await page.submit();
  assert.deepEqual(payloads.map((value) => JSON.parse(String(value))), [
    { patch: { theme: 'dark' }, user: 'first' },
    { patch: { theme: 'dark' }, user: 'first' },
  ]);
  assert.equal(page.draftTheme.value, '');
  assert.equal(page.confirmed.value, true);
  page.draftLocale.value = 'en';
  owner.value = 'second';
  await page.submit();
  assert.equal(payloads.length, 2);
  assert.equal(page.draftLocale.value, '');
  assert.equal(page.confirmed.value, false);
});

test('account entry points, localized feedback and local-only public selectors are wired', () => {
  const page = read('pages/account/preferences.vue');
  assert.match(page, /middleware: \['session'\]/);
  assert.match(page, /@submit\.prevent="submit"/);
  assert.match(page, /role="status"/);
  assert.match(page, /role="alert"/);
  assert.match(read('pages/organization.vue'), /to="\/account\/preferences"/);
  assert.equal([...read('components/WorkspaceShell.vue').matchAll(/to="\/account\/preferences"/g)].length, 2);
  const publicGroup = read('components/PublicPreferences.vue');
  assert.match(publicGroup, /<ThemeSwitcher :local-only="props.localOnly"/);
  assert.match(publicGroup, /<LanguageSwitcher :local-only="props.localOnly"/);
  for (const key of ['title', 'browser', 'account', 'save', 'saved', 'failed', 'context', 'session']) {
    assert.equal([...read('composables/useI18n.ts').matchAll(new RegExp(`'preferences\\.${key}':`, 'g'))].length, 2, key);
  }
});
