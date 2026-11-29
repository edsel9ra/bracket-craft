export function verificationTokenFromHash(hash: string): string | null {
  return /^#[A-Za-z0-9_-]{43}$/.test(hash) ? hash.slice(1) : null;
}

export function emailVerificationError(cause: unknown) {
  const error = cause as { status?: number; statusCode?: number; response?: Response; data?: { detail?: unknown } } | null;
  switch (error?.statusCode ?? error?.status ?? error?.response?.status) {
    case 400:
      return { key: error?.data?.detail === 'EMAIL_VERIFICATION_INVALID'
        ? 'emailVerification.error.invalid' : 'emailVerification.error.unknown' };
    case 401: return { key: 'emailVerification.error.session' };
    case 429: {
      const value = error?.response?.headers.get('Retry-After');
      const seconds = value && /^\d+$/.test(value) ? Number(value) : 0;
      return Number.isSafeInteger(seconds) && seconds > 0
        ? { key: 'emailVerification.error.wait', params: { seconds } }
        : { key: 'emailVerification.error.limited' };
    }
    case 503: return { key: 'emailVerification.error.unavailable' };
    default: return { key: 'emailVerification.error.unknown' };
  }
}
