import { mkdir } from 'node:fs/promises';
import { join } from 'node:path';
import { expect, test, type Locator, type Page } from '@playwright/test';
import { assertNoDocumentOverflow } from './publicPolishChecks.ts';
import { assertTheme, auditTheme, waitThemeHydration } from './themeChecks.ts';

const PROOF = 'abc-_'.repeat(8) + 'abc';
const USER_ID = '00000000-0000-4000-8000-000000000053';
const PREFIX = '/api/v1/auth/email-verification';
const CSRF = 'e2e-csrf-token-053';

async function installContract(page: Page) {
  const writes: { action: string; body: unknown; csrf: string | undefined; organization: string | undefined }[] = [];
  const state = { status: 200, verified: false, resend: 202, confirm: 204 };
  await page.route(`**${PREFIX}**`, async (route) => {
    const request = route.request();
    const action = new URL(request.url()).pathname.slice(PREFIX.length);
    const headers = {
      'Access-Control-Allow-Origin': new URL(page.url()).origin,
      'Access-Control-Allow-Credentials': 'true',
      'Access-Control-Expose-Headers': 'Retry-After',
    };
    if (request.method() === 'OPTIONS') {
      return route.fulfill({ status: 204, headers: {
        ...headers, 'Access-Control-Allow-Methods': 'GET, POST', 'Access-Control-Allow-Headers': 'Content-Type, X-CSRF-Token',
      } });
    }
    if (request.method() === 'GET' && !action) {
      return route.fulfill({ status: state.status, headers, json: { verified: state.verified } });
    }
    if (request.method() !== 'POST') return route.fulfill({ status: 405, headers });
    const fields = request.headers();
    writes.push({ action, body: request.postDataJSON(), csrf: fields['x-csrf-token'], organization: fields['x-organization-id'] });
    if (action === '/resend') {
      return route.fulfill({ status: state.resend, headers: { ...headers, 'Retry-After': '247' }, json: {} });
    }
    if (action === '/confirm' && state.confirm === 204) {
      state.verified = true;
      return route.fulfill({ status: 204, headers });
    }
    if (action === '/confirm') {
      return route.fulfill({ status: state.confirm, headers, json: { detail: 'EMAIL_VERIFICATION_INVALID' } });
    }
    return route.fulfill({ status: 404, headers });
  });
  return { writes, state };
}

async function useKeyboard(page: Page, target: Locator) {
  for (let presses = 0; presses < 12; presses++) {
    if (await target.evaluate((el) => el === document.activeElement)) break;
    await page.keyboard.press('Tab');
  }
  await expect(target).toBeFocused();
  await page.keyboard.press('Enter');
}

async function capture(page: Page, name: string) {
  const directory = process.env.BC_053_SCREENSHOT_DIR;
  if (!directory) return;
  await mkdir(directory, { recursive: true });
  await page.screenshot({ path: join(directory, `${name}.png`), animations: 'disabled' });
}

test.use({ storageState: { cookies: [], origins: [] }, reducedMotion: 'reduce', trace: 'off', video: 'off' });
test.afterEach(async ({ page }) => { await page.unrouteAll({ behavior: 'ignoreErrors' }); });

for (const width of [1440, 390]) for (const theme of ['dark', 'light'] as const) {
  test.describe(`053 ${width} ${theme}`, () => {
    test.use({ viewport: { width, height: width === 390 ? 844 : 900 } });

    test('cuenta sin organización, solicitud y confirmación explícita con teclado y axe', async ({ page, context, baseURL }, info) => {
      const en = theme === 'light';
      await context.addCookies([
        { name: 'bc_theme', value: theme, url: baseURL! },
        { name: 'bc_locale', value: en ? 'en' : 'es', url: baseURL! },
        { name: 'bc_user_id', value: USER_ID, url: baseURL! },
        { name: 'bc_csrf_token', value: CSRF, url: baseURL! },
      ]);
      const { writes, state } = await installContract(page);
      await page.goto('/account/email');
      await waitThemeHydration(page);
      await assertTheme(page, theme, theme);
      await expect(page.getByRole('heading', { level: 1 })).toHaveText(en ? 'Email verification' : 'Verificación del correo');
      const request = page.getByRole('button', { name: en ? 'Request a verification link' : 'Solicitar enlace de verificación' });
      await expect(request).toBeEnabled();
      await expect(page.getByText(en ? /Your email is pending verification/ : /Tu correo está pendiente de verificación/)).toBeVisible();
      await assertNoDocumentOverflow(page);
      await auditTheme(page, info, `email-account-${width}-${theme}`);
      await capture(page, `account-email-${width}-${theme}`);
      state.resend = 429;
      await useKeyboard(page, request);
      const wait = page.getByRole('alert').filter({ hasText: '247 s' });
      await expect(wait).toBeFocused();
      state.resend = 202;
      await useKeyboard(page, request);
      await expect(page.getByRole('status').filter({ hasText: en ? 'Request received' : 'Solicitud recibida' })).toBeFocused();
      expect(writes).toEqual(Array.from({ length: 2 }, () => ({ action: '/resend', body: null, csrf: CSRF, organization: undefined })));

      await page.goto(`/email/verify#${PROOF}`);
      await waitThemeHydration(page);
      await expect(page).toHaveURL(/\/email\/verify$/);
      const confirm = page.getByRole('button', { name: en ? 'Confirm email' : 'Confirmar correo' });
      await expect(confirm).toBeEnabled();
      expect(writes).toHaveLength(2);
      expect(await page.evaluate(() => JSON.stringify(history.state))).not.toContain(PROOF);
      expect(await page.evaluate(() => JSON.stringify([localStorage, sessionStorage]))).not.toContain(PROOF);
      await assertNoDocumentOverflow(page);
      await auditTheme(page, info, `email-verify-${width}-${theme}`);
      await capture(page, `email-verify-${width}-${theme}`);
      await useKeyboard(page, confirm);
      await expect(page.getByRole('status').filter({ hasText: en ? 'You are still signed in' : 'Tu sesión sigue abierta' })).toBeFocused();
      expect(writes.at(-1)).toEqual({ action: '/confirm', body: { token: PROOF }, csrf: CSRF, organization: undefined });
      expect((await context.cookies()).find(({ name }) => name === 'bc_user_id')?.value).toBe(USER_ID);
      await page.getByRole('link', { name: en ? 'Email verification' : 'Verificación del correo' }).press('Enter');
      await expect(page.getByText(en ? 'Your email is verified.' : 'Tu correo está verificado.')).toBeVisible();
      await expect(request).toHaveCount(0);
    });
  });
}

test('sin sesión no se envía la prueba ni se incluye en la ruta de login', async ({ page }) => {
  const { writes } = await installContract(page);
  await page.goto(`/email/verify#${PROOF}`);
  await waitThemeHydration(page);
  await expect(page).toHaveURL(/\/email\/verify$/);
  await expect(page.getByRole('link', { name: 'Entrar' })).toHaveAttribute('href', '/login');
  await expect(page.getByText(/vuelve a abrir el enlace/)).toBeVisible();
  await expect(page.getByRole('button', { name: 'Confirmar correo' })).toHaveCount(0);
  expect(writes).toEqual([]);
});

test('un fallo de servicio permite reintentar, pero un rechazo genérico ofrece pedir otro enlace', async ({ page, context, baseURL }) => {
  await context.addCookies([
    { name: 'bc_user_id', value: USER_ID, url: baseURL! },
    { name: 'bc_csrf_token', value: CSRF, url: baseURL! },
  ]);
  const { writes, state } = await installContract(page);
  await page.goto('/email/verify');
  await expect(page.getByRole('alert').filter({ hasText: 'El enlace no es válido o ha caducado.' })).toBeVisible();
  await page.goto('about:blank');
  await page.goto(`/email/verify#${PROOF}`);
  const confirm = page.getByRole('button', { name: 'Confirmar correo' });
  state.confirm = 503;
  await confirm.click();
  await expect(page.getByRole('alert').filter({ hasText: 'El servicio no está disponible' })).toBeFocused();
  state.confirm = 400;
  await confirm.click();
  await expect(page.getByRole('alert').filter({ hasText: 'El enlace no es válido o ha caducado.' })).toBeFocused();
  await expect(page.getByRole('link', { name: 'Solicitar enlace de verificación' })).toHaveAttribute('href', '/account/email');
  await expect(confirm).toHaveCount(0);
  expect(writes.map(({ body }) => body)).toEqual([{ token: PROOF }, { token: PROOF }]);
});
