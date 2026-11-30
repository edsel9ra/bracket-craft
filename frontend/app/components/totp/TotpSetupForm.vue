<script setup lang="ts">
import Button from '~/components/ui/Button.vue';
import FormField from '~/components/ui/FormField.vue';
import type { SetupMaterial } from '~/utils/totp';

defineProps<{ material: SetupMaterial; busy: boolean }>();
const emit = defineEmits<{ verify: [code: string]; cancel: [] }>();
const { t } = useI18n();
const id = useId();
const code = shallowRef('');
const title = useTemplateRef<HTMLElement>('title');
onMounted(() => title.value?.focus());

function submit() {
  if (!code.value.trim()) return;
  const value = code.value.trim();
  code.value = '';
  emit('verify', value);
}
</script>

<template>
  <form class="totp-setup" :aria-busy="busy" @submit.prevent="submit">
    <h2 ref="title" tabindex="-1">{{ t('totp.setupTitle') }}</h2>
    <p>{{ t('totp.setupHelp') }}</p>
    <img :src="material.qr_image" :alt="t('totp.qrAlt')" class="totp-qr">
    <p>{{ t('totp.manualKey') }} <code>{{ material.manual_key }}</code></p>
    <FormField :label="t('totp.code')" :for-id="id">
      <template #default="{ id: fieldId }">
        <input :id="fieldId" v-model="code" type="text" inputmode="numeric" autocomplete="one-time-code" required :disabled="busy">
      </template>
    </FormField>
    <Button type="submit" :busy="busy">{{ t('totp.verify') }}</Button>
    <Button type="button" variant="secondary" :disabled="busy" @click="emit('cancel')">{{ t('common.cancel') }}</Button>
  </form>
</template>

<style scoped>
.totp-setup { display: grid; gap: var(--space-3); }
.totp-setup h2, .totp-setup p { margin: 0; }
.totp-setup code { overflow-wrap: anywhere; }
.totp-qr { width: min(100%, 12rem); height: auto; }
</style>
