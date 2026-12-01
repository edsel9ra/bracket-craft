import { randomUUID } from 'node:crypto';
import { expect, test } from '@playwright/test';

import { assertNoDocumentOverflow } from './publicPolishChecks.ts';
import { assertTheme, auditTheme, waitThemeHydration } from './themeChecks.ts';

test('F21: create an organization from the prepared Workspace and return to the source', async ({ page, context, baseURL }, info) => {
  const url = baseURL ?? 'http://localhost:3000';
  const slug = `e2e-org-${randomUUID()}`;
  const organizationName = 'Organización de prueba F21';
  await context.addCookies([
    { name: 'bc_locale', value: 'es', url },
    { name: 'bc_theme', value: 'dark', url },
  ]);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/workspace');
  await waitThemeHydration(page);
  const source = (await context.cookies(url)).find(cookie => cookie.name === 'bc_organization_id')?.value;
  expect(source).toBeTruthy();
  const originTournament = page.locator('a[href^="/workspace/tournaments/"]').first();
  await expect(originTournament).toBeVisible();
  const originHref = await originTournament.getAttribute('href');

  await page.locator('.workspace-menu-toggle').click();
  await expect(page.getByRole('link', { name: 'Crear otra organización' })).toBeVisible();
  await assertNoDocumentOverflow(page);
  await page.getByRole('link', { name: 'Crear otra organización' }).press('Enter');
  await expect(page).toHaveURL(/\/organization\/new$/);
  const name = page.getByRole('textbox', { name: 'Nombre de la organización' });
  await expect(name).toBeVisible();
  await assertTheme(page, 'dark', 'dark');
  await assertNoDocumentOverflow(page);
  await auditTheme(page, info, 'additional-organization-390-dark-es');
  await name.fill(organizationName);
  await name.press('Tab');
  const identifier = page.getByRole('textbox', { name: 'Identificador de la organización' });
  await expect(identifier).toBeFocused();
  await identifier.pressSequentially(`${slug}-`);
  const response = page.waitForResponse(res => new URL(res.url()).pathname === '/api/v1/organizations/additional'
    && res.request().method() === 'POST' && res.status() === 201);
  await identifier.press('Enter');
  const created: { id: string; slug: string } = await (await response).json();
  expect(created.slug).toBe(slug);

  await expect(page).toHaveURL(/\/workspace$/);
  await expect(page.getByText('Aún no tienes torneos en esta organización.')).toBeVisible();
  await expect(page.locator(`a[href="${originHref}"]`)).toHaveCount(0);
  await context.addCookies([
    { name: 'bc_locale', value: 'en', url },
    { name: 'bc_theme', value: 'light', url },
  ]);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.reload();
  await waitThemeHydration(page);
  await assertTheme(page, 'light', 'light');
  const select = page.getByRole('combobox', { name: 'Active organization' });
  await expect(select).toHaveValue(created.id);
  await expect(page.getByText('You have no tournaments in this organization yet.')).toBeVisible();
  await assertNoDocumentOverflow(page);
  await auditTheme(page, info, 'additional-organization-workspace-light-en');
  await select.selectOption(source!);
  await expect(select).toHaveValue(source!);
  await expect(page.locator(`a[href="${originHref}"]`).first()).toBeVisible();
  await page.getByRole('link', { name: 'Members', exact: true }).click({ timeout: 5000 });
  await expect(page).toHaveURL(/\/workspace\/members$/);
});
