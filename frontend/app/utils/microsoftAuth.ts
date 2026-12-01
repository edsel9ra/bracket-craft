import type { ManagementAction } from './totp.ts';

export function microsoftTotpAction(notice: unknown, action: unknown): ManagementAction | null {
  if (notice !== 'MICROSOFT_TOTP_VERIFIED') return null;
  return action === 'setup' || action === 'replacement' || action === 'regenerate' || action === 'disable'
    ? action : null;
}

export function microsoftOperation(value: unknown): string | null {
  return typeof value === 'string' && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(value)
    ? value : null;
}

export function microsoftErrorKey(cause: unknown): string {
  const data = (cause as { data?: { detail?: { code?: unknown } } } | undefined)?.data;
  const code = typeof cause === 'string' ? cause : data?.detail?.code;
  switch (code) {
    case 'MICROSOFT_UNAVAILABLE': return 'microsoft.unavailable';
    case 'MICROSOFT_CANCELLED': return 'microsoft.cancelled';
    case 'MICROSOFT_MAIL_CONFLICT': return 'microsoft.conflict';
    case 'RATE_LIMITED': return 'totp.error.limited';
    default: return 'microsoft.invalid';
  }
}
