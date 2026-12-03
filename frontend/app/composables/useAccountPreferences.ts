import { createPreferencesSession } from '~/utils/accountPreferencesSession';

const documents = new WeakMap<object, ReturnType<typeof createPreferencesSession>>();

export function useAccountPreferences() {
  const app = useNuxtApp();
  let session = documents.get(app);
  if (!session) {
    const { saved } = usePreferencePresentation();
    const { request } = useApi();
    session = createPreferencesSession({
      request,
      now: () => performance.now(),
      schedule(run, delay) {
        const timer = setTimeout(run, delay);
        return () => clearTimeout(timer);
      },
    }, saved);
    documents.set(app, session);
  }
  return session;
}

export function startAccountPreferences() {
  const auth = useAuthStore();
  const { publicView } = usePreferencePresentation();
  const preferences = useAccountPreferences();
  const ready = ref(false);
  onNuxtReady(() => { ready.value = true; });
  watch([ready, () => auth.userId, () => auth.sessionVersion, publicView], ([mounted, user, generation, isPublic]) => {
    if (mounted) preferences.setContext(user ?? null, generation, isPublic);
  }, { flush: 'sync' });
  onScopeDispose(() => preferences.setContext(null, -1, true));
}
