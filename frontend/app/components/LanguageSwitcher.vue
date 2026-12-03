<script setup lang="ts">
const props = withDefaults(defineProps<{ inline?: boolean; id?: string; localOnly?: boolean }>(), { inline: false, id: 'language-select', localOnly: false });

const { locale, localLocale, t, setLocale } = useI18n();
const { account, pending, error, saveChoice, retryChoice } = usePreferenceSelector('locale', () => props.localOnly);
const selected = computed(() => props.localOnly ? localLocale.value : locale.value);
const label = computed(() => account.value ? t('preferences.scoped', { field: t('language.label') }) : t('language.label'));

function change(event: Event) {
  const select = event.target as HTMLSelectElement;
  const value = select.value;
  if (value !== 'es' && value !== 'en') return;
  if (!account.value) { setLocale(value); return; }
  select.value = selected.value;
  void saveChoice(value);
}
</script>

<template>
  <div class="language-switcher" :class="{ 'language-switcher-inline': props.inline }">
    <label :for="props.id">{{ label }}</label>
    <select :id="props.id" :value="selected" :aria-label="label" :title="t(account ? 'preferences.account' : 'preferences.browser')" :aria-busy="pending || undefined" @change="change">
      <option value="es" :selected="selected === 'es'">{{ t('language.es') }}</option>
      <option value="en" :selected="selected === 'en'">{{ t('language.en') }}</option>
    </select>
    <span v-if="error" role="alert">{{ t(`preferences.${error}`) }}</span>
    <button v-if="error === 'failed'" type="button" @click="retryChoice">{{ t('common.retry') }}</button>
  </div>
</template>

<style scoped>
.language-switcher { position: fixed; right: 20px; bottom: 20px; z-index: 30; display: flex; align-items: center; gap: var(--space-2); padding: var(--space-2) var(--space-2) var(--space-2) var(--space-3); border: 1px solid var(--color-line); border-radius: var(--radius-pill); background: color-mix(in srgb, var(--color-surface) 94%, transparent); box-shadow: 0 12px 30px color-mix(in srgb, var(--color-shadow) 25%, transparent); backdrop-filter: blur(14px); }
.language-switcher-inline { position: static; right: auto; bottom: auto; z-index: auto; padding: var(--space-1) var(--space-2) var(--space-1) var(--space-2); box-shadow: none; backdrop-filter: none; }
.language-switcher label { color: var(--color-muted); font-size: var(--text-2xs); letter-spacing: 0.08em; text-transform: uppercase; }
.language-switcher select { padding: var(--space-1) var(--space-1); border: 0; background: transparent; color: var(--color-accent); font: inherit; font-size: var(--text-xs); font-weight: 800; cursor: pointer; }
.language-switcher select:focus { outline: 2px solid var(--color-accent); outline-offset: 2px; box-shadow: none; }
@media (max-width: 480px) { .language-switcher { right: 12px; bottom: 12px; } .language-switcher label { display: none; } }
</style>
