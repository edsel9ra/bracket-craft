<script setup lang="ts">
const props = withDefaults(defineProps<{ inline?: boolean; localOnly?: boolean }>(), { inline: false, localOnly: false });
const id = useId();
const { t } = useI18n();
const { preference, localTheme, setTheme } = useTheme();
const { account, pending, error, saveChoice, retryChoice } = usePreferenceSelector('theme', () => props.localOnly);
const choices = ['dark', 'light', 'system'] as const;
const selected = computed(() => props.localOnly ? localTheme.value : preference.value);
const label = computed(() => account.value ? t('preferences.scoped', { field: t('theme.label') }) : t('theme.label'));

function change(event: Event) {
  const select = event.target as HTMLSelectElement;
  if (!account.value) { setTheme(select.value); return; }
  const value = select.value;
  select.value = selected.value;
  void saveChoice(value);
}
</script>

<template>
  <div class="theme-switcher" :class="{ 'theme-switcher-inline': props.inline }">
    <label :for="id">{{ label }}</label>
    <select :id="id" :value="selected" :aria-label="label" :title="t(account ? 'preferences.account' : 'preferences.browser')" :aria-busy="pending || undefined" @change="change">
      <option v-for="choice in choices" :key="choice" :value="choice" :selected="selected === choice">{{ t(`theme.${choice}`) }}</option>
    </select>
    <span v-if="error" role="alert">{{ t(`preferences.${error}`) }}</span>
    <button v-if="error === 'failed'" type="button" @click="retryChoice">{{ t('common.retry') }}</button>
  </div>
</template>

<style scoped>
.theme-switcher { display: flex; flex: 0 0 auto; align-items: center; gap: var(--space-2); padding: var(--space-2) var(--space-2) var(--space-2) var(--space-3); border: 1px solid var(--color-line); border-radius: var(--radius-pill); background: color-mix(in srgb, var(--color-surface) 94%, transparent); }
.theme-switcher-inline { padding: var(--space-1) var(--space-2); }
.theme-switcher label { color: var(--color-muted); font-size: var(--text-2xs); letter-spacing: 0.08em; text-transform: uppercase; }
.theme-switcher select { padding: var(--space-1); border: 0; background: transparent; color: var(--color-accent); font: inherit; font-size: var(--text-xs); font-weight: 800; cursor: pointer; }
.theme-switcher select:focus { outline: 2px solid var(--color-accent); outline-offset: 2px; box-shadow: none; }
</style>
