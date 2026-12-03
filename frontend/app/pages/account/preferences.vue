<script setup lang="ts">
import Button from '~/components/ui/Button.vue';
import FormField from '~/components/ui/FormField.vue';
import Surface from '~/components/ui/Surface.vue';
import type { AccountPreferences, PreferenceLocale } from '~/utils/accountPreferences';
import type { PreferencePatch } from '~/utils/accountPreferencesSession';
import type { ThemePreference } from '~/utils/theme';

definePageMeta({ middleware: ['session'] });

const auth = useAuthStore();
const route = useRoute();
const backTo = computed(() => route.query.from === 'admin' ? '/admin' : auth.organizationId ? '/workspace' : '/organization');
const { locale, t } = useI18n();
const { preference } = useTheme();
const { owner, saved, loading, saving, readError, saveError, load, save } = useAccountPreferences();
const draftTheme = ref<ThemePreference | ''>('');
const draftLocale = ref<PreferenceLocale | ''>('');
const confirmed = ref(false);
const edited = computed(() => Boolean(draftTheme.value || draftLocale.value));
const themes = ['dark', 'light', 'system'] as const;
const languages = ['es', 'en'] as const;
useHead(() => ({ title: `${t('preferences.title')} | Bracket Craft` }));

watch(owner, () => {
  draftTheme.value = '';
  draftLocale.value = '';
  confirmed.value = false;
}, { flush: 'sync' });

function savedLabel(field: keyof AccountPreferences) {
  const value = saved.value?.[field];
  return value ? t(`${field === 'theme' ? 'theme' : 'language'}.${value}`) : t('preferences.notSaved');
}

async function submit() {
  const user = owner.value;
  if (!user || !edited.value || saving.value) return;
  confirmed.value = false;
  const patch: PreferencePatch = {};
  if (draftTheme.value) patch.theme = draftTheme.value;
  if (draftLocale.value) patch.locale = draftLocale.value;
  if (await save(patch, user) && owner.value === user) {
    if (draftTheme.value === patch.theme) draftTheme.value = '';
    if (draftLocale.value === patch.locale) draftLocale.value = '';
    confirmed.value = true;
  }
}
</script>

<template>
  <main id="main-content" class="account-preferences-page">
    <Surface as="section" class="account-preferences-card">
      <NuxtLink :to="backTo">{{ t('common.back') }}</NuxtLink>
      <h1>{{ t('preferences.title') }}</h1>
      <p>{{ t('preferences.intro') }}</p>
      <p v-if="loading" role="status">{{ t('preferences.loading') }}</p>
      <p v-if="readError" role="alert">{{ t('preferences.loadFailed') }}</p>
      <Button v-if="readError" variant="secondary" @click="load">{{ t('common.retry') }}</Button>
      <form :aria-busy="saving" @submit.prevent="submit">
        <FormField for-id="account-preference-theme" :label="t('theme.label')">
          <select id="account-preference-theme" v-model="draftTheme" :disabled="!owner" aria-describedby="account-theme-state" @change="confirmed = false">
            <option value="">{{ t('preferences.keep') }}</option>
            <option v-for="theme in themes" :key="theme" :value="theme">{{ t(`theme.${theme}`) }}</option>
          </select>
        </FormField>
        <p id="account-theme-state">{{ t('preferences.fieldState', { saved: savedLabel('theme'), effective: t(`theme.${preference}`) }) }}</p>
        <FormField for-id="account-preference-locale" :label="t('language.label')">
          <select id="account-preference-locale" v-model="draftLocale" :disabled="!owner" aria-describedby="account-locale-state" @change="confirmed = false">
            <option value="">{{ t('preferences.keep') }}</option>
            <option v-for="language in languages" :key="language" :value="language">{{ t(`language.${language}`) }}</option>
          </select>
        </FormField>
        <p id="account-locale-state">{{ t('preferences.fieldState', { saved: savedLabel('locale'), effective: t(`language.${locale}`) }) }}</p>
        <Button type="submit" :aria-disabled="!owner || !edited || saving">
          {{ saving ? t('preferences.saving') : t('preferences.save') }}
        </Button>
        <p v-if="saveError" role="alert">{{ t(`preferences.${saveError}`) }}</p>
        <p v-else-if="!owner && !loading && !readError" role="status">{{ t('preferences.session') }}</p>
        <p v-if="confirmed" role="status">{{ t('preferences.saved') }}</p>
      </form>
    </Surface>
  </main>
</template>

<style scoped>
.account-preferences-page { min-height: 100vh; display: grid; place-items: center; padding: var(--space-6); }
.account-preferences-card { width: min(100%, 540px); padding: var(--space-6); }
.account-preferences-card form { display: grid; gap: var(--space-3); }
.account-preferences-card form p { margin: 0; }
.account-preferences-card button { justify-self: start; }
</style>
