import type { AccountPreferences } from '~/utils/accountPreferences';
import type { PreferenceSaveError } from '~/utils/accountPreferencesSession';
import { isThemePreference } from '~/utils/theme';

export function usePreferenceSelector(field: keyof AccountPreferences, localOnly: () => boolean) {
  const { publicView } = usePreferencePresentation();
  const { owner, save } = useAccountPreferences();
  const account = computed(() => !localOnly() && !publicView.value && Boolean(owner.value));
  const pending = ref(false);
  const retry = shallowRef<{ user: string; value: string } | null>(null);
  const saveError = ref<PreferenceSaveError | null>(null);
  const error = computed(() => !localOnly() && !publicView.value ? saveError.value : null);
  let choice = 0;
  watch([owner, publicView], ([user, isPublic]) => {
    retry.value = null;
    saveError.value = null;
    if (user || isPublic) {
      choice++;
      pending.value = false;
    }
  }, { flush: 'sync' });

  async function saveChoice(value: string, user = owner.value) {
    if (!user || !account.value) return;
    const patch = field === 'theme'
      ? (isThemePreference(value) ? { theme: value } : null)
      : (value === 'es' || value === 'en' ? { locale: value } as const : null);
    if (!patch) return;
    const current = ++choice;
    pending.value = true;
    retry.value = null;
    saveError.value = null;
    try {
      await save(patch, user, failure => {
        if (current !== choice || publicView.value || localOnly()) return;
        saveError.value = failure;
        if (failure === 'failed') retry.value = { user, value };
      });
    } finally {
      if (current === choice) pending.value = false;
    }
  }

  function retryChoice() {
    if (retry.value && owner.value === retry.value.user) void saveChoice(retry.value.value, retry.value.user);
  }

  return { account, pending, error, saveChoice, retryChoice };
}
