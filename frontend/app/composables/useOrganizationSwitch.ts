import { isNotFound, isUnauthorized } from '~/utils/api';
import { safeInternalRedirect } from '~/utils/navigation';
import { isTotpRequired, totpRedirect } from '~/utils/totp';

export function useOrganizationSwitch() {
  const auth = useAuthStore();
  const route = useRoute();
  const tournamentsStore = useTournamentsStore();
  const { t, errorMessage } = useI18n();
  const switchingOrganization = shallowRef(false);
  const organizationError = shallowRef<string | null>(null);

  async function switchOrganization(nextOrganizationId: string, { openCurrent = false } = {}) {
    const previousOrganizationId = auth.organizationId;
    if (switchingOrganization.value || !nextOrganizationId) return false;
    if (nextOrganizationId === previousOrganizationId && !openCurrent) return true;

    switchingOrganization.value = true;
    organizationError.value = null;
    tournamentsStore.clear();
    auth.organizationId = nextOrganizationId;
    const isCurrent = auth.captureOrganizationContext();

    try {
      await auth.verifyWorkspace();
      if (!isCurrent()) return false;
      if (route.path === '/workspace') {
        await tournamentsStore.load();
      } else {
        if (await navigateTo('/workspace') === false) throw new Error(t('shell.organizationSwitchError'));
      }
      return true;
    } catch (cause) {
      if (!isCurrent() && auth.userId) return false;
      if (isTotpRequired(cause)) {
        if (route.path === '/account/totp') {
          const { redirect, ...query } = route.query;
          if (redirect !== undefined) {
            await navigateTo({ path: route.path, query }, { replace: true });
          }
        } else {
          if (await navigateTo(totpRedirect('/account/totp', route.path === '/workspace' ? route.fullPath : '/workspace')) === false) return false;
        }
        return true;
      }
      if (isUnauthorized(cause) || isNotFound(cause)) {
        await auth.logout();
        await navigateTo({ path: '/login', query: { redirect: safeInternalRedirect(route.fullPath, '/workspace') } });
        return false;
      }

      auth.organizationId = previousOrganizationId;
      await auth.verifyWorkspace().catch(() => undefined);
      organizationError.value = errorMessage(cause, t('shell.organizationSwitchError'));
      if (route.path === '/workspace') await tournamentsStore.load().catch(() => undefined);
      return false;
    } finally {
      switchingOrganization.value = false;
    }
  }

  return { switchingOrganization, organizationError, switchOrganization };
}
