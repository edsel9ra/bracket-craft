import { expect, test } from '@playwright/test';
import { assertNoDocumentOverflow } from './publicPolishChecks.ts';
import { assertTheme, auditTheme, waitThemeHydration } from './themeChecks.ts';

const id = '05500000-0000-4000-8000-000000000001';
const erasures = [
  { id: '05500000-0000-4000-8000-000000000002', player_id: '05500000-0000-4000-8000-000000000003' },
  { id: '05500000-0000-4000-8000-000000000004', player_id: '05500000-0000-4000-8000-000000000005' },
] as const;
const erasureRows = erasures.map(target => ({
  ...target, first_name: 'Jugador', last_name: 'Sintético', purpose: 'erasure',
  requester_kind: 'player', status: 'pending', expires_at: '2035-01-01T00:00:00Z',
}));
const queue = '**/api/v1/privacy/player/requests';

test('F19: prepared Workspace session can review and revoke a request by keyboard', async ({ page, context, baseURL }, info) => {
  const url = baseURL ?? 'http://localhost:3000';
  await context.addCookies([
    { name: 'bc_locale', value: 'es', url },
    { name: 'bc_theme', value: 'dark', url },
  ]);
  await page.setViewportSize({ width: 390, height: 844 });
  let status = 200;
  let rows: object[] = [];
  const replyHeaders = {
    'Access-Control-Allow-Origin': new URL(url).origin,
    'Access-Control-Allow-Credentials': 'true',
    'Access-Control-Allow-Headers': 'Content-Type, X-Organization-ID, X-CSRF-Token',
    'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
  };
  await page.route(`${queue}**`, async route => {
    if (route.request().method() === 'OPTIONS') return route.fulfill({ status: 204, headers: replyHeaders });
    if (route.request().url().endsWith(`/${id}/revoke`)) {
      expect(route.request().method()).toBe('POST');
      rows = [];
      return route.fulfill({ status: 204, headers: replyHeaders });
    }
    if (route.request().url().endsWith('/erase')) {
      expect(route.request().method()).toBe('POST');
      expect(new URL(route.request().url()).pathname).toBe(`/api/v1/privacy/player/requests/${erasures[1].id}/erase`);
      rows = rows.filter(row => row !== erasureRows[1]);
      return route.fulfill({ status: 204, headers: replyHeaders });
    }
    return route.fulfill({ status, json: rows, headers: replyHeaders });
  });
  await page.goto('/workspace/personal-data');
  await waitThemeHydration(page);
  await expect(page.getByRole('heading', { name: 'Expedientes de jugador', level: 1 })).toBeVisible();
  await expect(page.getByText('No hay expedientes en esta página.')).toBeVisible();
  await assertTheme(page, 'dark', 'dark');
  await assertNoDocumentOverflow(page);
  await auditTheme(page, info, 'personal-data-workspace-390-dark-es');

  rows = [{
    id, player_id: id, first_name: 'Jugador', last_name: 'Sintético',
    purpose: 'export', requester_kind: 'representative', status: 'authorized',
    expires_at: '2035-01-01T00:00:00Z',
  }];
  await page.reload();
  await waitThemeHydration(page);
  const revoke = page.getByRole('button', { name: 'Denegar o revocar' });
  await revoke.press('Enter');
  const dialog = page.getByRole('dialog', { name: 'Denegar o revocar' });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('button', { name: 'Cancelar' })).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(dialog.getByRole('button', { name: 'Denegar o revocar' })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page.getByText('No hay expedientes en esta página.')).toBeVisible();

  rows = erasureRows;
  await page.reload();
  const cards = page.getByRole('article').filter({ has: page.getByRole('heading', { name: 'Jugador Sintético · Borrado' }) });
  await expect(cards).toHaveCount(2);
  const first = cards.filter({ hasText: erasures[0].player_id });
  const second = cards.filter({ hasText: erasures[1].player_id });
  await expect(first).toBeVisible();
  const erase = second.getByRole('button', { name: 'Confirmar borrado' });
  await erase.press('Enter');
  const eraseDialog = page.getByRole('dialog', { name: 'Confirmar borrado' });
  await expect(eraseDialog).toContainText(erasures[1].player_id);
  await expect(eraseDialog).not.toContainText(erasures[0].player_id);
  await page.keyboard.press('Escape');
  await expect(eraseDialog).toBeHidden();
  await expect.soft(erase, await page.evaluate(() => `active element: ${document.activeElement?.tagName}`)).toBeFocused();
  await erase.press('Enter');
  await eraseDialog.getByRole('button', { name: 'Confirmar borrado' }).click();
  await expect(second).toHaveCount(0);
  await expect(first).toBeVisible();

  status = 503;
  await page.reload();
  await expect(page.getByRole('alert')).toContainText('No se pudo completar');
  status = 404;
  await page.getByRole('button', { name: 'Volver a intentar' }).click();
  await expect(page.getByRole('alert')).toHaveText('No tienes acceso a estos expedientes.');

  await context.addCookies([
    { name: 'bc_locale', value: 'en', url },
    { name: 'bc_theme', value: 'light', url },
  ]);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.route('**/api/v1/auth/password', route => route.fulfill({ json: { has_password: true }, headers: replyHeaders }));
  await page.route('**/api/v1/auth/totp/status', route => route.fulfill({ json: { active: true }, headers: replyHeaders }));
  await page.goto('/account/privacy');
  await waitThemeHydration(page);
  await expect(page.getByRole('heading', { name: 'Privacy and personal data', level: 1 })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Export my data' })).toBeVisible();
  await assertTheme(page, 'light', 'light');
  await assertNoDocumentOverflow(page);
  await auditTheme(page, info, 'personal-data-account-desktop-light-en');
  await page.getByRole('button', { name: 'Export my data' }).click();
  await page.getByLabel('Current password').fill('synthetic-password');
  await page.getByLabel('Six-digit authentication code').fill('123456');
  const proceed = page.getByRole('button', { name: 'Continue', exact: true });
  await proceed.press('Enter');
  const exportDialog = page.getByRole('dialog', { name: 'Export my data' });
  await expect(exportDialog).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(exportDialog).toBeHidden();
  await expect(proceed, await page.evaluate(() => `active element: ${document.activeElement?.tagName}`)).toBeFocused();
  await expect(page.getByLabel('Current password')).toHaveValue('');
  await expect(page.getByLabel('Six-digit authentication code')).toHaveValue('');
});
