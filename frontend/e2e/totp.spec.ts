import { randomUUID } from 'node:crypto';
import { setTimeout } from 'node:timers/promises';
import { expect, test, type Locator, type Page } from '@playwright/test';
import { demoApiBase, demoCredentials, DEMO_PASSWORD } from './demo.ts';
import { E2E_LABELS, labelText } from './labels.ts';
import { assertNoDocumentOverflow } from './publicPolishChecks.ts';
import { assertTheme, auditTheme, waitThemeHydration } from './themeChecks.ts';
import { authenticatorCode } from './totpCodes.ts';
import { firstStep } from './workspaceSession.ts';

test.use({ storageState: { cookies: [], origins: [] }, trace: 'off', video: 'off', screenshot: 'off' });

async function submitProof(
  page: Page, field: Locator, value: () => string, path: string, status: number,
) {
  const submit = async () => {
    await field.fill(value());
    const [response] = await Promise.all([
      page.waitForResponse(response => response.request().method() === 'POST' && new URL(response.url()).pathname.endsWith(path)),
      field.press('Enter'),
    ]);
    return response;
  };
  let response = await submit();
  if (response.status() === 429) {
    const wait = Number(response.headers()['retry-after']);
    expect(wait).toBeGreaterThan(0);
    expect(wait).toBeLessThanOrEqual(60);
    await setTimeout(wait * 1_000);
    response = await submit();
  }
  expect(response.status(), path).toBe(status);
}

for (const width of [1440, 390]) for (const theme of ['dark', 'light'] as const) {
  test.describe(`054 ${width} ${theme}`, () => {
    test.use({ viewport: { width, height: 900 } });
    const lifecycle = width === 1440 && theme === 'dark';
    test(lifecycle ? 'owner gate, manual enrollment, pending challenge and lost device' : 'challenge accessibility and cancellation', async ({ page, context, baseURL }, info) => {
      const locale = theme === 'light' ? 'en' : 'es';
      const en = locale === 'en';
      const origin = baseURL ?? 'http://localhost:3000';
      await context.addCookies([
        { name: 'bc_locale', value: locale, url: origin },
        { name: 'bc_theme', value: theme, url: origin },
      ]);
      if (!lifecycle) {
        await firstStep(page, demoCredentials(), locale);
        await expect(page).toHaveURL(/\/auth\/totp$/);
        await waitThemeHydration(page);
        await assertTheme(page, theme, theme);
        await assertNoDocumentOverflow(page);
        await auditTheme(page, info, `totp-challenge-${width}-${theme}`);
        const cancel = page.getByRole('button', { name: en ? 'Cancel' : 'Cancelar', exact: true });
        await cancel.focus();
        await page.keyboard.press('Enter');
        await expect(page).toHaveURL(/\/login$/);
        await page.goto('/auth/totp');
        await expect(page.getByRole('alert')).toHaveText(en
          ? 'The code or attempt is invalid or has expired.'
          : 'El código o intento no es válido o ha caducado.');
        return;
      }
      const id = randomUUID();
      const credentials = { email: `totp-${id}@example.com`, password: DEMO_PASSWORD };
      const csrfResponse = await context.request.get(`${demoApiBase()}/auth/csrf`);
      const csrf = (await context.cookies()).find(cookie => cookie.name === 'bc_csrf_token');
      expect(csrfResponse.ok() && Boolean(csrf), 'CSRF bootstrap').toBe(true);
      const registered = await context.request.post(`${demoApiBase()}/auth/register`, {
        headers: { 'X-CSRF-Token': decodeURIComponent(csrf!.value), Origin: origin },
        data: { ...credentials, full_name: 'E2E Owner', organization_name: 'TOTP E2E', organization_slug: `totp-${id}` },
      });
      expect(registered.status(), 'create a unique owner using the normal endpoint').toBe(201);
      await firstStep(page, credentials, locale);
      await expect(page).toHaveURL(url => url.pathname === '/account/totp' && url.searchParams.get('redirect') === '/workspace');
      await waitThemeHydration(page);
      await assertTheme(page, theme, theme);
      const setup = page.getByRole('button', { name: en ? 'Set up second factor' : 'Configurar segundo factor', exact: true });
      await setup.focus();
      await expect(setup).toBeFocused();
      await page.keyboard.press('Enter');
      const password = page.getByLabel(en ? 'Current password' : 'Contraseña actual', { exact: true });
      await submitProof(page, password, () => credentials.password, '/auth/totp/setup', 201);
      const setupForm = page.locator('form').filter({ has: page.getByRole('img', { name: en ? 'Authenticator setup QR code' : 'Código QR de configuración del autenticador' }) });
      await expect(setupForm).toBeVisible();
      const validQr = await setupForm.getByRole('img').evaluate((image: HTMLImageElement) => image.complete && image.naturalWidth > 0);
      expect(validQr, 'QR renders without inspecting its content').toBe(true);
      await assertNoDocumentOverflow(page);
      const key = (await setupForm.locator('code').textContent())?.trim();
      if (!key) throw new Error('manual key missing');
      const inputLabel = en ? 'Authenticator code' : 'Código de autenticación';
      const codeField = page.getByLabel(inputLabel, { exact: true });
      await submitProof(page, codeField, () => authenticatorCode(key), '/auth/totp/setup/confirm', 200);
      const recoveryHeading = en ? 'Save your recovery codes' : 'Guarda tus códigos de recuperación';
      await expect(page.getByRole('heading', { name: recoveryHeading })).toBeFocused();
      const codes = await page.locator('section ul code').allTextContents();
      expect(codes.length).toBe(10);
      await page.getByRole('link', { name: labelText(E2E_LABELS.loginSubmit, locale), exact: true }).click();
      await expect(page).toHaveURL(url => url.pathname === '/login' && url.searchParams.get('redirect') === '/workspace');
      await firstStep(page, credentials, locale, '/login?redirect=/workspace');
      await expect(page).toHaveURL(url => url.pathname === '/auth/totp' && url.searchParams.get('redirect') === '/workspace');
      await page.reload();
      await expect(page.getByLabel(inputLabel, { exact: true })).toBeVisible();
      const session = await context.request.get(`${demoApiBase()}/auth/session`);
      expect(session.status()).toBe(401);
      await auditTheme(page, info, `totp-challenge-${width}-${theme}`);
      await page.getByRole('button', { name: en ? 'I lost my authenticator' : 'He perdido mi autenticador' }).click();
      const dialog = page.getByRole('alertdialog').or(page.getByRole('dialog'));
      await expect(dialog).toBeVisible();
      await dialog.getByRole('button', { name: en ? 'Confirm' : 'Confirmar', exact: true }).click();
      const recovery = page.getByLabel(en ? 'Recovery code' : 'Código de recuperación', { exact: true });
      await submitProof(page, recovery, () => codes[0]!, '/auth/totp/challenge/replacement', 201);
      const replacement = (await setupForm.locator('code').textContent())?.trim();
      if (!replacement) throw new Error('replacement key missing');
      await submitProof(page, codeField, () => authenticatorCode(replacement), '/auth/totp/setup/confirm', 200);
      await expect(page.getByRole('heading', { name: recoveryHeading })).toBeFocused();
      expect(await page.locator('section ul code').count()).toBe(10);
      expect((await context.request.get(`${demoApiBase()}/auth/session`)).status()).toBe(401);
    });
  });
}
