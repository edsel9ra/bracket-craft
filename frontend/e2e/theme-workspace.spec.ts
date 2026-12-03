import { expect, test } from '@playwright/test';
import { discoverDemoData } from './demo.ts';
import { assertNoDocumentOverflow } from './publicPolishChecks.ts';
import { assertTheme, auditTheme, chooseTheme, waitThemeHydration } from './themeChecks.ts';
import { installThemeFixtures, openThemeWorkspace } from './themeFixtures.ts';

test.use({ reducedMotion: 'reduce', trace: 'off', video: 'off' });
test.afterEach(async ({ page }) => { await page.unrouteAll({ behavior: 'ignoreErrors' }); });

for (const width of [1440, 390, 800]) test(`Workspace ${width}: selector, cookie, sesión, IDs únicos y axe en ambos temas`, async ({ page, context }, info) => {
  await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
  await context.clearCookies({ name: 'bc_theme' }); await installThemeFixtures(page);
  await openThemeWorkspace(page); await waitThemeHydration(page); await expect(page).toHaveURL(/\/workspace$/);
  await page.waitForLoadState('networkidle');
  const ids = await page.locator('select[id]').evaluateAll(elements => elements.map(element => element.id));
  expect(new Set(ids).size).toBe(ids.length);
  const user = (await context.cookies()).find(cookie => cookie.name === 'bc_user_id')?.value;
  expect(user).toBeTruthy();
  const requests: string[] = []; page.on('request', request => {
    const path = new URL(request.url()).pathname;
    if (path.startsWith('/api/v1/') && !(path === '/api/v1/account/preferences' && request.method() === 'GET')) requests.push(request.method());
  });
  for (const theme of ['light', 'dark'] as const) {
    await chooseTheme(page, theme); await assertTheme(page, theme, theme);
    expect((await context.cookies()).find(cookie => cookie.name === 'bc_theme')?.value).toBe(theme);
    expect((await context.cookies()).find(cookie => cookie.name === 'bc_user_id')?.value).toBe(user);
    await auditTheme(page, info, `workspace-${width}-${theme}`);
  }
  expect(requests).toEqual([]);
  await chooseTheme(page, 'light'); await page.reload(); await waitThemeHydration(page); await assertTheme(page, 'light', 'light');
  await expect(page).toHaveURL(/\/workspace$/);
  expect((await context.cookies()).find(cookie => cookie.name === 'bc_user_id')?.value).toBe(user);
  await chooseTheme(page, 'system');
  for (const colorScheme of ['dark', 'light'] as const) { await page.emulateMedia({ colorScheme }); await assertTheme(page, 'system', colorScheme); }
  if (width === 390) {
    let accountTheme = 'light';
    await page.route('**/api/v1/account/preferences', route => route.fulfill({
      json: { user_id: user, theme: accountTheme, locale: 'en', session_remaining_ms: 60_000 },
      headers: { 'Access-Control-Allow-Origin': route.request().headers()['origin'] ?? '*', 'Access-Control-Allow-Credentials': 'true' },
    }));
    for (const theme of ['light', 'dark'] as const) {
      accountTheme = theme;
      await page.reload();
      await waitThemeHydration(page);
      await assertTheme(page, theme, theme);
      await expect(page.locator('html')).toHaveAttribute('lang', 'en');
      await page.locator('.workspace-menu-toggle').click();
      const menu = page.locator('#workspace-mobile-menu');
      await assertNoDocumentOverflow(page);
      for (const name of ['Language · Account', 'Theme · Account']) {
        const selector = menu.getByRole('combobox', { name, exact: true });
        await expect(selector).toBeVisible();
        const box = await selector.boundingBox();
        expect(box).not.toBeNull();
        expect(box!.x).toBeGreaterThanOrEqual(0);
        expect(box!.x + box!.width).toBeLessThanOrEqual(width);
      }
    }
  }
});

for (const width of [1100, 1440, 390]) test(`Workspace ${width}: account preference retry stays in view`, async ({ page, context }) => {
  await page.setViewportSize({ width, height: 900 });
  await installThemeFixtures(page);
  const user = (await context.cookies()).find(cookie => cookie.name === 'bc_user_id')?.value;
  expect(user).toBeTruthy();
  let accountTheme: 'light' | 'dark' = 'light';
  let locale = 'en';
  let failTheme = true;
  await page.route('**/api/v1/account/preferences', async route => {
    const request = route.request();
    const headers = {
      'Access-Control-Allow-Origin': request.headers()['origin'] ?? '*',
      'Access-Control-Allow-Credentials': 'true',
      'Access-Control-Allow-Methods': 'GET, PATCH',
      'Access-Control-Allow-Headers': request.headers()['access-control-request-headers'] ?? '',
    };
    if (request.method() === 'OPTIONS') return route.fulfill({ status: 204, headers });
    if (request.method() === 'PATCH') {
      const patch = request.postDataJSON();
      expect(patch.expected_user_id).toBe(user);
      if (patch.theme) {
        if (failTheme) return route.fulfill({ status: 503, headers });
        accountTheme = patch.theme;
      }
      if (patch.locale) locale = patch.locale;
    }
    return route.fulfill({
      json: { user_id: user, theme: accountTheme, locale, session_remaining_ms: 60_000 },
      headers,
    });
  });

  if (width === 390) {
    await openThemeWorkspace(page);
  } else {
    const { tournamentId } = await discoverDemoData();
    await page.goto(`/workspace/tournaments/${tournamentId}`);
  }
  await waitThemeHydration(page);
  if (width === 390) await page.locator('.workspace-menu-toggle').click();
  const controls = page.locator(width === 390 ? '#workspace-mobile-menu' : '.workspace-desktop-controls');
  const themeSelect = controls.locator('.theme-switcher select');
  const languageSelect = controls.locator('.language-switcher select');
  const calendar = page.locator('.workspace-tournament-links a[href$="/calendar"]');
  if (width !== 390) {
    await page.evaluate(() => scrollTo(0, document.documentElement.scrollHeight));
    await expect.poll(() => page.evaluate(() => scrollY)).toBeGreaterThan(0);
    await calendar.click({ trial: true });
  }
  for (const theme of ['light', 'dark'] as const) {
    const next = theme === 'light' ? 'dark' : 'light';
    await assertTheme(page, theme, theme);
    failTheme = true;
    const firstLayout = width === 390 ? null : await calendar.evaluateHandle(link => {
      const header = document.querySelector('.workspace-topbar')!;
      const control = header.querySelector('.workspace-desktop-controls .theme-switcher')!;
      const sample: { belowHeader: boolean; receivesClicks: boolean }[] = [];
      const observer = new MutationObserver(() => {
        if (!control.querySelector('[role="alert"]')) return;
        const { x, y, width, height } = link.getBoundingClientRect();
        sample.push({
          belowHeader: y >= header.getBoundingClientRect().bottom,
          receivesClicks: link.contains(document.elementFromPoint(x + width / 2, y + height / 2)),
        });
        observer.disconnect();
      });
      observer.observe(control, { childList: true, subtree: true });
      return sample;
    });
    await themeSelect.selectOption(next);
    const alert = controls.getByRole('alert');
    const retry = controls.getByRole('button', { name: /^(Retry|Reintentar)$/ });
    if (firstLayout) {
      await expect(alert).toBeVisible();
      expect(await firstLayout.jsonValue()).toEqual([{ belowHeader: true, receivesClicks: true }]);
      await firstLayout.dispose();
    }
    for (const language of ['en', 'es']) {
      await languageSelect.selectOption(language);
      await expect(page.locator('html')).toHaveAttribute('lang', language);
      await expect(alert).toContainText(language === 'en' ? 'Could not save' : 'No se pudo guardar');
      await expect(retry).toHaveText(language === 'en' ? 'Retry' : 'Reintentar');
      await expect(retry).toBeVisible();
      const box = await retry.boundingBox();
      expect(box).not.toBeNull();
      expect.soft(box!.x, `${width} ${theme} ${language}: retry left`).toBeGreaterThanOrEqual(0);
      expect.soft(box!.x + box!.width, `${width} ${theme} ${language}: retry right`).toBeLessThanOrEqual(width);
      const { scrollWidth, viewport } = await page.evaluate(() => ({
        scrollWidth: document.documentElement.scrollWidth,
        viewport: innerWidth,
      }));
      expect.soft(scrollWidth, `${width} ${theme} ${language}: document width`).toBeLessThanOrEqual(viewport);
      if (width !== 390) {
        await page.evaluate(() => scrollTo(0, document.documentElement.scrollHeight));
        await expect.poll(() => page.evaluate(() => scrollY)).toBeGreaterThan(0);
        await expect.poll(() => calendar.evaluate(element => {
          const header = document.querySelector('.workspace-topbar')!.getBoundingClientRect();
          const { x, y, width, height } = element.getBoundingClientRect();
          return {
            belowHeader: y >= header.bottom,
            receivesClicks: element.contains(document.elementFromPoint(x + width / 2, y + height / 2)),
          };
        }), { message: `${width} ${theme} ${language}: calendar stays clickable below the sticky header` })
          .toEqual({ belowHeader: true, receivesClicks: true });
      }
    }
    failTheme = false;
    await retry.click();
    await expect(alert).toHaveCount(0);
    await assertTheme(page, next, next);
    if (width !== 390) await calendar.click({ trial: true });
  }
});
