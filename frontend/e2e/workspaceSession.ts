import { expect, type Page } from '@playwright/test';
import { demoCredentials, type DemoCredentials } from './demo.ts';
import { E2E_LABELS, E2E_LOCALE, type E2ELocale, labelText } from './labels.ts';
import { nextDemoCode } from './totpCodes.ts';

const SETUP_TIMEOUT_MS = 120_000;

export async function waitForHydration(page: Page): Promise<void> {
  await page.waitForFunction(() => {
    const container = document.querySelector('#__nuxt');
    return container !== null && '__vue_app__' in container;
  }, undefined, { timeout: SETUP_TIMEOUT_MS });
}

export async function firstStep(
  page: Page, credentials: DemoCredentials, locale: E2ELocale = E2E_LOCALE, loginPath = '/login',
): Promise<void> {
  page.setDefaultNavigationTimeout(SETUP_TIMEOUT_MS);
  await page.goto(loginPath, { waitUntil: 'load' });
  await waitForHydration(page);
  await page.getByLabel(labelText(E2E_LABELS.loginEmail, locale), { exact: true }).fill(credentials.email);
  await page.getByLabel(labelText(E2E_LABELS.loginPassword, locale), { exact: true }).fill(credentials.password);
  await page.getByRole('button', { name: labelText(E2E_LABELS.loginSubmit, locale), exact: true }).click();
}

export async function signIn(page: Page, credentials: DemoCredentials = demoCredentials()): Promise<void> {
  await firstStep(page, credentials);
  await expect(page).toHaveURL(/\/(?:auth\/totp|workspace)(?:\?|$)/, { timeout: SETUP_TIMEOUT_MS });
  if (new URL(page.url()).pathname === '/auth/totp') {
    const input = page.getByLabel(labelText(E2E_LABELS.totpCode), { exact: true });
    await expect(input).toBeVisible();
    await input.fill(await nextDemoCode(credentials.email));
    await input.press('Enter');
  }
  await expect(page).toHaveURL(/\/workspace(?:\?|$)/, { timeout: SETUP_TIMEOUT_MS });
}

export async function ensureWorkspaceSession(page: Page, credentials: DemoCredentials = demoCredentials()): Promise<void> {
  page.setDefaultNavigationTimeout(SETUP_TIMEOUT_MS);
  await page.goto('/workspace', { waitUntil: 'load' });
  if (new URL(page.url()).pathname.replace(/\/+$/, '') === '/login') await signIn(page, credentials);
  await waitForHydration(page);
  await expect(page.getByText(labelText(E2E_LABELS.workspaceReady), { exact: true })).toBeVisible({ timeout: 30_000 });
}
