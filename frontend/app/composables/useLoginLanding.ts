import { isTotpRequired, totpDestination, totpRedirect } from '~/utils/totp';

export function useLoginLanding() {
  const auth = useAuthStore();
  const { request } = useApi();

  return async (requested: unknown, fallback: string | null = null) => {
    const destination = totpDestination(requested);
    const workspaceRequested = destination && /^\/workspace(?:\/|$)/i.test(
      decodeURIComponent(new URL(destination, 'https://bracket-craft.invalid').pathname),
    );
    if (destination && (!workspaceRequested || auth.organizationId)) return destination;
    if (auth.organizationId) return '/workspace';
    try {
      await request('/platform/users?limit=1');
      return '/admin';
    } catch (cause) {
      return isTotpRequired(cause)
        ? totpRedirect('/account/totp', '/admin')
        : workspaceRequested ? '/organization' : fallback;
    }
  };
}
