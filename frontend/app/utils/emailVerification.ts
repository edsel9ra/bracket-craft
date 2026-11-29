export function emailVerificationError(cause: unknown) {
  const error = cause as { status?: number; statusCode?: number; response?: Response } | null;
  switch (error?.statusCode ?? error?.status ?? error?.response?.status) {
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
