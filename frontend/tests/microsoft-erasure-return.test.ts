import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import test from 'node:test';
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

async function mount(query: Record<string, unknown>, status?: number) {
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
    useAuthStore: () => ({ googleStatus: () => true, googleLinkStatus: () => true }),
    useI18n: () => ({ t: (key: string) => key }),
    useConfirm: () => ({}),
    useMicrosoft: () => ({ status: () => true, linkStatus: async () => ({ linked: true }) }),
    useTotp: () => ({ hasPassword: () => false, status: () => ({ active: false }) }),
    usePersonalData: () => ({
      openAccount: (purpose: string) => { writes.push(purpose); return { id: 'another-case' }; },
      previewErasure: (id: string) => {
        reads.push(id);
        if (status) throw { status };
        return { organizations: [] };
      },
    }),
  });
  const state = exports.default!.setup({}, { expose() {} }) as { caseId: vue.Ref<string>; error: vue.Ref<string> };
  await mounted();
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
