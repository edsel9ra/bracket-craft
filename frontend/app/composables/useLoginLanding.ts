import { isTotpRequired } from '~/utils/totp';

export function useLoginLanding() {
  const auth = useAuthStore();
  const { request } = useApi();

  return async (destination: string, fallback: string | null = null) => {
    if (auth.organizationId || destination.startsWith('/invitations/')) return destination;
    try {
      await request('/platform/users?limit=1');
      return '/admin';
    } catch (cause) {
      return isTotpRequired(cause) ? '/account/totp' : fallback;
    }
  };
}
