import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { runInNewContext } from 'node:vm';
import ts from 'typescript';
import * as vue from 'vue';
import { compileScript, parse } from 'vue/compiler-sfc';
import { renderToString } from 'vue/server-renderer';

import * as creation from '../app/utils/organizationCreation.ts';

function compile(component: string, globals: Record<string, unknown>, children: Record<string, vue.Component> = {}) {
  const path = new URL(`../app/components/${component}.vue`, import.meta.url);
  const { descriptor } = parse(readFileSync(path, 'utf8'));
  const script = compileScript(descriptor, { id: component, inlineTemplate: true }).content;
  const javascript = ts.transpileModule(script, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const exports: { default?: vue.Component } = {};
  runInNewContext(javascript, {
    exports,
    useI18n: () => ({ t: (key: string) => key }),
    ...globals,
    require: (spec: string) => {
      if (spec === 'vue') return vue;
      if (spec === '~/utils/organizationCreation') return creation;
      if (spec in children) return { __esModule: true, default: children[spec] };
      throw new Error(`unexpected import ${spec}`);
    },
  });
  return exports.default!;
}

test('the shared slug field keeps a separator while typing and trims a trailing separator on blur', async () => {
  const inputs: NonNullable<vue.VNode['props']>[] = [];
  const field = vue.defineComponent({ setup(_, { attrs, slots }) {
    return () => {
      const rendered = slots.default?.({ id: attrs['for-id'] });
      const props = rendered?.[0]?.props;
      if (attrs['for-id'] === 'organization-slug' && props) inputs.push(props);
      return rendered;
    };
  } });
  const component = compile('OrganizationFields', {}, { '~/components/ui/FormField.vue': field });
  await renderToString(vue.createSSRApp(component, { name: '', slug: '', nameError: null, slugError: null }));
  const [input] = inputs;
  assert.ok(input);
  const target = { value: '' };
  for (const character of 'mi-club') {
    target.value += character;
    input.onInput({ target });
  }
  assert.equal(target.value, 'mi-club');
  target.value += '-';
  input.onInput({ target });
  assert.equal(target.value, 'mi-club-');
  input.onBlur({ target });
  assert.equal(target.value, 'mi-club');
});

test('the organization selector distinguishes identical names without changing the selected UUID', async () => {
  const auth = {
    organizationId: 'second',
    organizations: [
      { id: 'first', name: 'Mi Club', slug: 'mi-club' },
      { id: 'second', name: 'Mi Club', slug: 'mi-club-norte' },
    ],
  };
  const selector = compile('OrganizationSelect', { useAuthStore: () => auth });
  const html = await renderToString(vue.createSSRApp(selector, { disabled: false }));
  assert.match(html, /<option value="first">Mi Club \(mi-club\)\s*<\/option>/);
  assert.match(html, /<select value="second"/);
  assert.match(html, /<option value="second">Mi Club \(mi-club-norte\)\s*<\/option>/);
});
