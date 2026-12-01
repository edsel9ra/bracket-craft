import { getApiCode, getApiStatus } from './api.ts';
import { safeInternalRedirect } from './navigation.ts';

export interface AccountSession {
  user_id: string;
  organization_id: string | null;
}

export type FirstStep = AccountSession | { next: 'totp' };
export type SecondFactorProof = { type: 'totp' | 'recovery'; code: string };
export type FirstFactorProof = { type: 'password'; password: string } | { type: 'google' } | { type: 'microsoft' };
export type ManagementAction = 'setup' | 'replacement' | 'regenerate' | 'disable';
export interface SetupMaterial { manual_key: string; qr_image: string }
export interface RecoveryCodes { recovery_codes: string[] }
export interface TotpStatus {
  active: boolean;
  required: boolean;
  setup_pending: boolean;
  google_reauth_ready: boolean;
}

export function managementActions(status: Pick<TotpStatus, 'active' | 'required'> | null): ManagementAction[] {
  if (!status) return [];
  if (!status.active) return ['setup'];
  return status.required ? ['replacement', 'regenerate'] : ['replacement', 'regenerate', 'disable'];
}

export async function completeFirstStep(response: FirstStep, adopt: (session: AccountSession) => Promise<void>) {
  if (!('next' in response)) await adopt(response);
  return response;
}

export function isTotpRequired(cause: unknown): boolean {
  return cause != null && getApiStatus(cause) === 403 && getApiCode(cause) === 'TOTP_REQUIRED';
}

function totpReturnPath(value: unknown, currentPage?: '/account/totp' | '/login'): string {
  const target = safeInternalRedirect(value, '');
  if (!target) return '';
  const path = decodeURIComponent(new URL(target, 'https://bracket-craft.invalid').pathname)
    .replace(/\/+$/, '').toLowerCase();
  return path === currentPage || ['/login', '/auth/totp', '/auth/callback'].includes(path) ? '' : target;
}

export function totpRedirect(path: '/account/totp' | '/login', target: unknown) {
  const redirect = totpReturnPath(target, path);
  return { path, query: redirect ? { redirect } : {} };
}

export function totpDestination(server: unknown, local?: unknown): string {
  return totpReturnPath(server) || totpReturnPath(local);
}

export function totpError(cause: unknown) {
  const error = cause as { status?: number; statusCode?: number; response?: Response } | null;
  switch (error?.statusCode ?? error?.status ?? error?.response?.status) {
    case 401: return { key: 'totp.error.invalid' };
    case 429: {
      const value = error?.response?.headers.get('Retry-After');
      const seconds = value && /^\d+$/.test(value) ? Number(value) : 0;
      return Number.isSafeInteger(seconds) && seconds > 0
        ? { key: 'totp.error.wait', params: { seconds } }
        : { key: 'totp.error.limited' };
    }
    case 503: return { key: 'totp.error.unavailable' };
    default: return { key: 'totp.error.unknown' };
  }
}
