import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import test from 'node:test';
import { resolvePreferences } from '../app/utils/accountPreferences.ts';
import ts from 'typescript';
import * as vue from 'vue';
import { compileScript, parse } from 'vue/compiler-sfc';
import * as microsoftAuth from '../app/utils/microsoftAuth.ts';

const CASE = '2cd9c52a-f727-479e-abb5-7a4bea9a7fce';
const source = readFileSync(new URL('../app/pages/account/privacy.vue', import.meta.url), 'utf8');
const { descriptor } = parse(source);
const code = ts.transpileModule(compileScript(descriptor, { id: 'privacy' }).content, {
  compilerOptions: { module: ts.ModuleKind.CommonJS },
}).outputText;

const i18nSource = readFileSync(new URL('../app/composables/useI18n.ts', import.meta.url), 'utf8');
const i18nCode = ts.transpileModule(i18nSource.replace('import.meta.dev', 'false'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS },
}).outputText;

function translate(locale: 'es' | 'en') {
  const exports = {} as { useI18n: () => { t: (key: string, values?: Record<string, string>) => string } };
  runInNewContext(i18nCode, {
    exports, ...vue, useCookie: () => vue.ref(locale),
    require: () => ({ resolvePreferences, normalizeLocale: (value: string) => value }),
    usePreferencePresentation: () => ({ effectiveAccount: vue.shallowRef(null) }),
  });
  return exports.useI18n().t;
}

async function setupPage(
  query: Record<string, unknown>,
  { status, google = true, microsoft = true, t = (key: string) => key }: {
    status?: number; google?: boolean; microsoft?: boolean; t?: ReturnType<typeof translate>;
  } = {},
) {
  const reads: string[] = [];
  const writes: string[] = [];
  const exports: { default?: { setup: (props: object, context: { expose: () => void }) => unknown } } = {};
  let mounted!: () => Promise<void>;
  runInNewContext(code, {
    ...vue, exports,
    require: (name: string) => name === 'vue' ? vue : name.endsWith('/microsoftAuth') ? microsoftAuth : {
      getApiStatus: (cause: { status: number }) => cause.status,
    },
    definePageMeta() {}, useHead() {}, onBeforeUnmount() {}, watch() {},
    useRoute: () => ({ query }),
    onMounted: (callback: typeof mounted) => { mounted = callback; },
    useAuthStore: () => ({ googleStatus: () => true, googleLinkStatus: () => google }),
    useI18n: () => ({ t }),
    useConfirm: () => ({ confirm: async () => true }),
    useMicrosoft: () => ({ status: () => true, linkStatus: async () => ({ linked: microsoft }) }),
    useTotp: () => ({ hasPassword: () => false, status: () => ({ active: false }) }),
    usePersonalData: () => ({
      setGooglePassword: async () => { writes.push('Google'); if (status) throw { status }; },
      setMicrosoftPassword: async () => { writes.push('Microsoft'); if (status) throw { status }; },
      openAccount: (purpose: string) => { writes.push(purpose); return { id: 'another-case' }; },
      previewErasure: (id: string) => {
        reads.push(id);
        if (status) throw { status };
        return { organizations: [] };
      },
    }),
  });
  const state = exports.default!.setup({}, { expose() {} }) as {
    caseId: vue.Ref<string>; error: vue.Ref<string>; notice: vue.Ref<string>; password: vue.Ref<string>;
    privacyIntro?: vue.Ref<string>;
    select: (action: 'set_password' | 'set_microsoft_password') => Promise<void>;
    submit: () => Promise<void>;
  };
  await mounted();
  return { reads, writes, state };
}

async function mount(query: Record<string, unknown>, status?: number) {
  const { reads, writes, state } = await setupPage(query, { status });
  return { reads, writes, caseId: state.caseId.value, error: state.error.value };
}

test('057: Microsoft erasure return previews the existing request without opening another', async () => {
  const result = await mount({ notice: 'MICROSOFT_PRIVACY_VERIFIED', action: 'erasure', erasure_case: CASE });
  assert.deepEqual(result, { reads: [CASE], writes: [], caseId: CASE, error: '' });
});

test('057: missing or inaccessible erasure requests never create a replacement on return', async () => {
  for (const erasure_case of [undefined, [CASE], 'invalid', CASE]) {
    const result = await mount({ notice: 'MICROSOFT_PRIVACY_VERIFIED', action: 'erasure', erasure_case }, 404);
    assert.deepEqual(result, { reads: erasure_case === CASE ? [CASE] : [], writes: [], caseId: '', error: 'privacy.expired' });
  }
});

test('055: Google return does not implicitly create or reopen an erasure request', async () => {
  const result = await mount({ notice: 'GOOGLE_PRIVACY_VERIFIED' });
  assert.deepEqual(result, { reads: [], writes: [], caseId: '', error: '' });
});

for (const locale of ['es', 'en'] as const) {
  test(`057 (${locale}): the password confirmation names the provider used, even with both linked`, async () => {
    const t = translate(locale);
    for (const [action, provider] of [['set_password', 'Google'], ['set_microsoft_password', 'Microsoft']] as const) {
      const { state, writes } = await setupPage({}, { t });
      await state.select(action);
      state.password.value = 'new-password';
      await state.submit();
      assert.deepEqual(writes, [provider]);
      assert.equal(state.notice.value, locale === 'es'
        ? `Contraseña local establecida. Compruébala al desvincular ${provider}.`
        : `Local password set. Enter it to confirm unlinking ${provider}.`);
    }
  });

  test(`057 (${locale}): the Privacy introduction names only linked providers`, async () => {
    const t = translate(locale);
    for (const [google, microsoft] of [[false, false], [true, false], [false, true], [true, true]]) {
      const { state } = await setupPage({}, { t, google, microsoft });
      const intro = state.privacyIntro?.value ?? t('privacy.intro');
      assert.equal(intro.includes('Google'), google, intro);
      assert.equal(intro.includes('Microsoft'), microsoft, intro);
      assert.match(intro, locale === 'es' ? /tus datos/ : /your data/);
    }
  });
}

test('057: a password error does not show an unlinking instruction', async () => {
  const { state } = await setupPage({}, { status: 401 });
  await state.select('set_microsoft_password');
  await state.submit();
  assert.equal(state.notice.value, '');
  assert.equal(state.error.value, 'privacy.error');
});
