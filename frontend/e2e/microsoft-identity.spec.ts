import { randomUUID } from 'node:crypto';
import { expect, test } from '@playwright/test';
import { demoApiBase } from './demo.ts';
import { assertNoDocumentOverflow } from './publicPolishChecks.ts';
import { control } from './realtimeHarness.ts';
import { assertTheme, auditTheme, waitThemeHydration } from './themeChecks.ts';
import { waitForHydration } from './workspaceSession.ts';

test.use({ storageState: { cookies: [], origins: [] }, video: 'off', trace: 'off', reducedMotion: 'reduce' });

test('057: confirma un alta con Microsoft y reentra en la misma cuenta', async ({ page, context, baseURL }, info) => {
  const id = randomUUID();
  const email = `e2e-microsoft-${id}@example.com`;
  const api = demoApiBase();
  await context.addCookies([
    { name: 'bc_locale', value: 'es', url: baseURL! },
    { name: 'bc_theme', value: 'dark', url: baseURL! },
  ]);
  await page.setViewportSize({ width: 390, height: 844 });
  await context.route('https://login.microsoftonline.com/**', async route => {
    const url = new URL(route.request().url());
    const callback = new URL(`${api}/auth/microsoft/callback`);
    expect(url.searchParams.get('redirect_uri')).toBe(callback.toString());
    const { code } = await control<{ code: string }>({
      action: 'microsoft_authorize', id, nonce: url.searchParams.get('nonce'), challenge: url.searchParams.get('code_challenge'),
    });
    callback.searchParams.set('state', url.searchParams.get('state')!);
    callback.searchParams.set('code', code);
    await route.fulfill({ status: 302, headers: { Location: callback.toString() } });
  });

  await page.goto('/login');
  await waitForHydration(page);
  await waitThemeHydration(page);
  await assertTheme(page, 'dark', 'dark');
  await assertNoDocumentOverflow(page);
  await auditTheme(page, info, 'microsoft-login-mobile-dark-es');
  await page.getByRole('button', { name: 'Continuar con Microsoft' }).press('Enter', { timeout: 10_000 });
  await expect(page).toHaveURL(/\/email\/microsoft\?operation=/);
  await waitThemeHydration(page);
  await expect.poll(async () => (await context.request.get(`${api}/auth/session`)).status()).toBe(401);
  await page.getByRole('textbox', { name: 'Email' }).fill(email);
  const requested = page.waitForResponse(response => new URL(response.url()).pathname.endsWith('/auth/microsoft/email/request'), { timeout: 10_000 });
  await page.getByRole('button', { name: 'Enviar enlace de confirmación' }).press('Enter');
  expect((await requested).status()).toBe(202);
  await expect(page.getByRole('status').filter({ hasText: 'Revisa tu buzón' })).toBeVisible();
  let link: string | null = null;
  await expect.poll(async () => {
    link = await control<string | null>({ action: 'microsoft_mail', id });
    return Boolean(link);
  }).toBe(true);
  await page.goto(link!);
  await expect(page).toHaveURL(/\/email\/microsoft$/);
  const confirm = page.getByRole('button', { name: 'Confirmar y crear cuenta' });
  await expect(confirm).toBeEnabled();
  await expect.poll(async () => (await context.request.get(`${api}/auth/session`)).status()).toBe(401);
  await confirm.press('Enter');
  await expect(page).toHaveURL(/\/organization$/);
  const session = await (await context.request.get(`${api}/auth/session`)).json();
  expect(session.user_id).toBeTruthy();
  expect(session.organization_id).toBeNull();

  const csrf = await context.request.get(`${api}/auth/csrf`);
  expect((await context.request.post(`${api}/auth/logout`, {
    headers: { Origin: baseURL!, 'X-CSRF-Token': csrf.headers()['x-csrf-token']! },
  })).status()).toBe(204);
  await context.addCookies([
    { name: 'bc_locale', value: 'en', url: baseURL! },
    { name: 'bc_theme', value: 'light', url: baseURL! },
  ]);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/login');
  await waitForHydration(page);
  await waitThemeHydration(page);
  await assertTheme(page, 'light', 'light');
  await assertNoDocumentOverflow(page);
  await auditTheme(page, info, 'microsoft-login-desktop-light-en');
  await page.getByRole('button', { name: 'Continue with Microsoft' }).press('Enter', { timeout: 10_000 });
  await expect(page).toHaveURL(/\/organization$/);
  const returned = await (await context.request.get(`${api}/auth/session`)).json();
  expect(returned.user_id).toBe(session.user_id);
});
