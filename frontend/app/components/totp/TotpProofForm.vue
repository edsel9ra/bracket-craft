<script setup lang="ts">
import Button from '~/components/ui/Button.vue';
import FormField from '~/components/ui/FormField.vue';
import type { SecondFactorProof } from '~/utils/totp';

const props = defineProps<{ busy: boolean; recoveryOnly?: boolean }>();
const emit = defineEmits<{ verify: [proof: SecondFactorProof] }>();
const { t } = useI18n();
const recovery = shallowRef(Boolean(props.recoveryOnly));
const code = shallowRef('');
const input = useTemplateRef<HTMLInputElement>('proofInput');
const id = useId();

function submit() {
  const value = code.value.trim();
  if (!value) return;
  code.value = '';
  emit('verify', { type: recovery.value ? 'recovery' : 'totp', code: value });
}

async function toggle() {
  recovery.value = !recovery.value;
  code.value = '';
  await nextTick();
  input.value?.focus();
}
</script>

<template>
  <form class="proof-form" :aria-busy="busy" @submit.prevent="submit">
    <slot />
    <FormField :label="t(recovery ? 'totp.recoveryCode' : 'totp.code')" :for-id="id">
      <template #default="{ id: fieldId }">
        <input
          :id="fieldId" ref="proofInput" v-model="code" type="text" required
          :autocomplete="recovery ? 'off' : 'one-time-code'"
          :inputmode="recovery ? 'text' : 'numeric'" :disabled="busy"
        />
      </template>
    </FormField>
    <Button type="submit" :busy="busy">{{ t('totp.verify') }}</Button>
    <Button v-if="!recoveryOnly" type="button" variant="secondary" :disabled="busy" @click="toggle">
      {{ t(recovery ? 'totp.useAuthenticator' : 'totp.useRecovery') }}
    </Button>
  </form>
</template>

<style scoped>
.proof-form { display: grid; gap: var(--space-3); }
</style>
