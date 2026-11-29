<script setup lang="ts">
import EmailVerificationCard from '~/components/EmailVerificationCard.vue';
import Button from '~/components/ui/Button.vue';
import { emailVerificationError } from '~/utils/emailVerification';

definePageMeta({ middleware: ['session'] });

const auth = useAuthStore();
const { getStatus, resend } = useEmailVerification();
const { t } = useI18n();
useHead(() => ({ title: `${t('emailVerification.title')} | Bracket Craft` }));

const verified = ref<boolean | null>(null);
const loading = ref(true);
const sending = ref(false);
const accepted = ref(false);
const failure = ref<ReturnType<typeof emailVerificationError> | null>(null);
const result = ref<HTMLElement | null>(null);

async function load() {
  loading.value = true;
  failure.value = null;
  try {
    verified.value = await getStatus();
  } catch (cause) {
    failure.value = emailVerificationError(cause);
  } finally {
    loading.value = false;
  }
}

onMounted(load);

async function submit() {
  if (sending.value || verified.value !== false) return;
  sending.value = true;
  accepted.value = false;
  failure.value = null;
  try {
    await resend();
    accepted.value = true;
  } catch (cause) {
    failure.value = emailVerificationError(cause);
  } finally {
    sending.value = false;
  }
  await nextTick();
  result.value?.focus();
}
</script>

<template>
  <EmailVerificationCard :title="t('emailVerification.title')">
    <NuxtLink :to="auth.organizationId ? '/workspace' : '/login'">{{ t('common.back') }}</NuxtLink>
    <p v-if="loading" role="status">{{ t('common.loading') }}</p>
    <p v-else-if="verified !== null" role="status">
      {{ t(verified ? 'emailVerification.verified' : 'emailVerification.pending') }}
    </p>
    <p v-if="failure" ref="result" role="alert" tabindex="-1">{{ t(failure.key, failure.params) }}</p>
    <p v-if="accepted" ref="result" role="status" tabindex="-1">{{ t('emailVerification.accepted') }}</p>
    <Button v-if="verified === false" :busy="sending" @click="submit">
      {{ t(sending ? 'common.processing' : 'emailVerification.send') }}
    </Button>
    <Button v-else-if="!loading && verified === null" @click="load">{{ t('common.retry') }}</Button>
  </EmailVerificationCard>
</template>
