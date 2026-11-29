<script setup lang="ts">
defineProps<{ codes: string[] }>();
const { t } = useI18n();
const title = useTemplateRef<HTMLElement>('title');
onMounted(() => title.value?.focus());
</script>

<template>
  <section>
    <h2 ref="title" tabindex="-1">{{ t('totp.codesTitle') }}</h2>
    <p>{{ t('totp.codesHelp') }}</p>
    <ul class="totp-codes">
      <li v-for="code in codes" :key="code"><code>{{ code }}</code></li>
    </ul>
  </section>
</template>

<style scoped>
.totp-codes { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 9rem), 1fr)); gap: var(--space-2); }
.totp-codes code { overflow-wrap: anywhere; }
</style>
