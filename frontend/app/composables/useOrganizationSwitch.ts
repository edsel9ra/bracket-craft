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

  async function switchOrganization(nextOrganizationId: string) {
    const previousOrganizationId = auth.organizationId;
    if (switchingOrganization.value || !nextOrganizationId || nextOrganizationId === previousOrganizationId) return;

    switchingOrganization.value = true;
    organizationError.value = null;
    tournamentsStore.clear();
    auth.organizationId = nextOrganizationId;

    try {
      await auth.verifyWorkspace();
      if (route.path === '/workspace') {
        await tournamentsStore.load();
      } else {
        await navigateTo('/workspace');
      }
    } catch (cause) {
      if (isTotpRequired(cause)) {
        if (route.path === '/account/totp') {
          const { redirect, ...query } = route.query;
          if (redirect !== undefined) {
            await navigateTo({ path: route.path, query }, { replace: true });
          }
        } else {
          await navigateTo(totpRedirect('/account/totp', route.path === '/workspace' ? route.fullPath : '/workspace'));
        }
        return;
      }
      if (isUnauthorized(cause) || isNotFound(cause)) {
        await auth.logout();
        await navigateTo({ path: '/login', query: { redirect: safeInternalRedirect(route.fullPath, '/workspace') } });
        return;
      }

      auth.organizationId = previousOrganizationId;
      await auth.verifyWorkspace().catch(() => undefined);
      organizationError.value = errorMessage(cause, t('shell.organizationSwitchError'));
      if (route.path === '/workspace') await tournamentsStore.load().catch(() => undefined);
    } finally {
      switchingOrganization.value = false;
    }
  }

  return { switchingOrganization, organizationError, switchOrganization };
}
