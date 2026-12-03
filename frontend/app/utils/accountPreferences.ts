import { isThemePreference, normalizeTheme, type ThemePreference } from './theme.ts';
import { normalizeLocale } from './validation.ts';

export type PreferenceLocale = 'es' | 'en';
export type AccountPreferences = { theme: ThemePreference | null; locale: PreferenceLocale | null };
type PreferenceValues = { theme?: unknown; locale?: unknown };

export function isPublicPreferencesRoute(path: string): boolean {
  return path === '/' || /^\/(?:tournaments|players)(?:\/|$)/i.test(path);
}

export function resolvePreferences(local: PreferenceValues, account: PreferenceValues | null, publicView = false) {
  const stored = publicView ? null : account;
  return {
    theme: isThemePreference(stored?.theme) ? stored.theme : normalizeTheme(local.theme),
    locale: stored?.locale === 'es' || stored?.locale === 'en' ? stored.locale : normalizeLocale(local.locale),
  };
}
