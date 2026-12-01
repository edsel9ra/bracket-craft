import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

import { organizationCreationErrorKey } from '../app/utils/organizationCreation.ts';

const source = (path: string) => readFileSync(new URL(`../app/${path}`, import.meta.url), 'utf8');

test('the additional form requires a session, not Workspace access', () => {
  const form = source('pages/organization-new.vue');
  assert.match(form, /path: '\/organization\/new', middleware: \['session'\]/);
  assert.match(form, /!auth\.organizations\.length/);
  assert.match(form, /if \(submitting\.value/);
  assert.match(form, /alert\.value\?\.focus\(\)/);
  assert.match(source('pages/organization.vue'), /if \(auth\.organizationId\)/);
});

test('eligible users can open the form from Workspace and TOTP enrollment', () => {
  assert.match(source('components/WorkspaceShell.vue'), /v-if="auth\.organizations\.length" to="\/organization\/new"/);
  assert.match(source('pages/account/totp.vue'), /v-if="requiresEnrollment && auth\.organizations\.length" to="\/organization\/new"/);
});

test('additional creation maps only its applicable failures to localized keys', () => {
  assert.equal(organizationCreationErrorKey('ORGANIZATION_SLUG_TAKEN', 409, true), 'organization.slugTaken');
  assert.equal(organizationCreationErrorKey(null, 403, true), 'organization.additional.ineligible');
  assert.equal(organizationCreationErrorKey(null, 429, true), 'organization.additional.rateLimited');
  assert.equal(organizationCreationErrorKey(null, 503, true), 'organization.additional.unavailable');
  assert.equal(organizationCreationErrorKey(null, 409, true), 'organization.error');
});
