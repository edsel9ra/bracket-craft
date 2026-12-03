import { randomUUID } from 'node:crypto';
import { expect, test, type Page } from '@playwright/test';
import { demoApiBase, DEMO_PASSWORD } from './demo.ts';
import { assertNoDocumentOverflow } from './publicPolishChecks.ts';
import { assertTheme, auditTheme, waitThemeHydration } from './themeChecks.ts';
import { firstStep } from './workspaceSession.ts';

function preferencesRequest(url: string) {
  return new URL(url).pathname === '/api/v1/account/preferences';
}

async function checkGeometry(page: Page) {
  await assertNoDocumentOverflow(page);
  for (const select of await page.locator('main select').all()) {
    const box = await select.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width).toBeLessThanOrEqual(page.viewportSize()!.width);
  }
}

test('F23: account saves are recovered on reload, while public settings stay local', async ({ browser, baseURL }, info) => {
  const origin = baseURL ?? 'http://localhost:3000';
  const id = randomUUID();
  const credentials = { email: `preferences-${id}@example.com`, password: DEMO_PASSWORD };
  const options = { baseURL: origin, reducedMotion: 'reduce' as const };
  const first = await browser.newContext(options);
  const second = await browser.newContext(options);
  try {
    const bootstrap = await first.request.get(`${demoApiBase()}/auth/csrf`);
    const csrf = (await first.cookies()).find(cookie => cookie.name === 'bc_csrf_token');
    expect(bootstrap.ok() && Boolean(csrf)).toBe(true);
    const registration = await first.request.post(`${demoApiBase()}/auth/register`, {
      headers: { 'X-CSRF-Token': decodeURIComponent(csrf!.value), Origin: origin },
      data: { ...credentials, full_name: 'E2E Preferences', organization_name: 'Preferences E2E', organization_slug: `preferences-${id}` },
    });
    expect(registration.status()).toBe(201);
    await first.clearCookies();
    for (const context of [first, second]) {
      await context.addCookies([{ name: 'bc_locale', value: 'es', url: origin }, { name: 'bc_theme', value: 'dark', url: origin }]);
    }
    const a = await first.newPage();
    const b = await second.newPage();
    await a.setViewportSize({ width: 390, height: 844 });
    await b.setViewportSize({ width: 800, height: 900 });

    for (const page of [a, b]) {
      await firstStep(page, credentials, 'es', '/login?redirect=%2Faccount%2Fpreferences');
      await expect(page).toHaveURL(/\/account\/preferences$/);
      await expect(page.locator('#account-preference-theme')).toBeEnabled();
      await assertTheme(page, 'dark', 'dark');
      await checkGeometry(page);
    }
    await auditTheme(a, info, 'account-preferences-390-dark-es');
    const theme = a.getByRole('combobox', { name: 'Tema', exact: true });
    const language = a.getByRole('combobox', { name: 'Idioma', exact: true });
    await theme.focus();
    await theme.press('End');
    await expect(theme).toHaveValue('system');
    await theme.press('ArrowUp');
    await expect(theme).toHaveValue('light');
    await theme.press('Tab');
    await expect(language).toBeFocused();
    await language.press('End');
    await expect(language).toHaveValue('en');
    await assertTheme(a, 'dark', 'dark');
    await language.press('Tab');
    const save = a.getByRole('button', { name: 'Guardar', exact: true });
    await expect(save).toBeFocused();
    const patch = a.waitForResponse(response => preferencesRequest(response.url()) && response.request().method() === 'PATCH');
    await save.press('Enter');
    expect((await patch).status()).toBe(200);
    await expect(a.getByText('Preferences saved.')).toBeVisible();
    await expect(a.getByRole('button', { name: 'Save', exact: true })).toBeFocused();
    await assertTheme(a, 'light', 'light');
    await expect(a.locator('html')).toHaveAttribute('lang', 'en');
    await expect(b.getByRole('heading', { name: 'Preferencias' })).toBeVisible();
    await assertTheme(b, 'dark', 'dark');

    await b.reload();
    await expect(b.getByRole('heading', { name: 'Preferences' })).toBeVisible();
    await assertTheme(b, 'light', 'light');
    await checkGeometry(b);
    await auditTheme(b, info, 'account-preferences-800-light-en');
    await b.setViewportSize({ width: 1440, height: 900 });
    await checkGeometry(b);
    await auditTheme(b, info, 'account-preferences-1440-light-en');

    const privateRequests: string[] = [];
    b.on('request', request => { if (preferencesRequest(request.url())) privateRequests.push(request.method()); });
    await b.goto('/');
    await waitThemeHydration(b);
    await assertTheme(b, 'dark', 'dark');
    await expect(b.locator('html')).toHaveAttribute('lang', 'es');
    const local = b.locator('.theme-switcher select');
    await expect(local).toHaveAttribute('title', 'Solo este navegador');
    await local.selectOption('system');
    await b.emulateMedia({ colorScheme: 'dark' });
    await assertTheme(b, 'system', 'dark');
    await b.emulateMedia({ colorScheme: 'light' });
    await assertTheme(b, 'system', 'light');
    expect(privateRequests).toEqual([]);
    await expect(a.locator('html')).toHaveAttribute('data-theme', 'light');
  } finally {
    await Promise.all([first.close(), second.close()]);
  }
});
