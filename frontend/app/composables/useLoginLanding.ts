import { isTotpRequired, totpRedirect } from '~/utils/totp';

export function useLoginLanding() {
  const auth = useAuthStore();
  const { request } = useApi();

  return async (destination: string, fallback: string | null = null) => {
    if (auth.organizationId || destination.startsWith('/invitations/')) return destination;
    const adminDestination = /^\/admin(?:[/?#]|$)/.test(destination) ? destination : '/admin';
    try {
      await request('/platform/users?limit=1');
      return adminDestination;
    } catch (cause) {
      return isTotpRequired(cause) ? totpRedirect('/account/totp', adminDestination) : fallback;
    }
  };
}
