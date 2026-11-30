import { expect, test } from '@playwright/test';
import { assertNoDocumentOverflow } from './publicPolishChecks.ts';
import { assertTheme, auditTheme, waitThemeHydration } from './themeChecks.ts';

const id = '05500000-0000-4000-8000-000000000001';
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
  await page.goto('/account/privacy');
  await waitThemeHydration(page);
  await expect(page.getByRole('heading', { name: 'Privacy and personal data', level: 1 })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Export my data' })).toBeVisible();
  await assertTheme(page, 'light', 'light');
  await assertNoDocumentOverflow(page);
  await auditTheme(page, info, 'personal-data-account-desktop-light-en');
});
