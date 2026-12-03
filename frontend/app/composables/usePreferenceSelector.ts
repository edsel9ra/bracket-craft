import type { AccountPreferences } from '~/utils/accountPreferences';
import { isThemePreference } from '~/utils/theme';

export function usePreferenceSelector(field: keyof AccountPreferences, localOnly: () => boolean) {
  const { publicView } = usePreferencePresentation();
  const { owner, save, saveError } = useAccountPreferences();
  const account = computed(() => !localOnly() && !publicView.value && Boolean(owner.value));
  const pending = ref(false);
  const retry = shallowRef<{ user: string; value: string } | null>(null);
  const error = computed(() => retry.value && !localOnly() && !publicView.value ? saveError.value : null);
  watch([owner, publicView], ([user, isPublic]) => {
    if (isPublic || (user && retry.value?.user !== user)) retry.value = null;
  }, { flush: 'sync' });

  async function saveChoice(value: string, user = owner.value) {
    if (!user || !account.value || pending.value) return;
    const patch = field === 'theme'
      ? (isThemePreference(value) ? { theme: value } : null)
      : (value === 'es' || value === 'en' ? { locale: value } as const : null);
    if (!patch) return;
    pending.value = true;
    retry.value = { user, value };
    try {
      if (await save(patch, user)) retry.value = null;
    } finally {
      pending.value = false;
    }
  }

  function retryChoice() {
    if (retry.value && owner.value === retry.value.user) void saveChoice(retry.value.value, retry.value.user);
  }

  return { account, pending, error, saveChoice, retryChoice };
}
