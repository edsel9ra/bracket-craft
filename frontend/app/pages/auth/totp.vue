<script setup lang="ts">
import EmailVerificationCard from '~/components/EmailVerificationCard.vue';
import TotpProofForm from '~/components/totp/TotpProofForm.vue';
import Button from '~/components/ui/Button.vue';
import { totpDestination, totpError, type SecondFactorProof } from '~/utils/totp';

const auth = useAuthStore();
const route = useRoute();
const api = useTotp();
const { t } = useI18n();
const state = shallowRef<'loading' | 'verify' | 'setup' | 'absent' | 'unavailable'>('loading');
const busy = shallowRef(false);
const error = shallowRef<ReturnType<typeof totpError> | null>(null);
const alert = useTemplateRef<HTMLElement>('challengeError');

useHead(() => ({ title: `${t('totp.loginTitle')} | Bracket Craft` }));

async function fail(cause: unknown) {
  error.value = totpError(cause);
  await nextTick();
  alert.value?.focus();
}

async function load() {
  state.value = 'loading';
  error.value = null;
  try {
    state.value = (await api.challenge()).step;
  } catch (cause) {
    state.value = totpError(cause).key === 'totp.error.invalid' ? 'absent' : 'unavailable';
    await fail(cause);
  }
}

onMounted(load);

async function verify(proof: SecondFactorProof) {
  if (busy.value || state.value !== 'verify') return;
  busy.value = true;
  error.value = null;
  try {
    const result = await api.verify(proof);
    await auth.completeLogin(result);
    await navigateTo(totpDestination(result.return_destination, route.query.redirect, Boolean(auth.organizationId)), { replace: true });
  } catch (cause) {
    await fail(cause);
  } finally {
    busy.value = false;
  }
}

async function cancel() {
  if (busy.value) return;
  busy.value = true;
  error.value = null;
  try {
    await api.cancelChallenge();
    await navigateTo('/login', { replace: true });
  } catch (cause) {
    await fail(cause);
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <EmailVerificationCard :title="t('totp.loginTitle')">
    <p v-if="state === 'loading'" role="status">{{ t('common.loading') }}</p>
    <p v-if="error" ref="challengeError" role="alert" tabindex="-1">{{ t(error.key, error.params) }}</p>
    <template v-if="state === 'verify'">
      <p>{{ t('totp.loginHelp') }}</p>
      <TotpProofForm :busy="busy" @verify="verify" />
    </template>
    <p v-else-if="state === 'setup'">{{ t('totp.setupMissing') }}</p>
    <Button v-else-if="state === 'unavailable'" type="button" variant="secondary" @click="load">
      {{ t('common.retry') }}
    </Button>
    <NuxtLink v-else-if="state === 'absent'" to="/login">{{ t('common.login') }}</NuxtLink>
    <Button
      v-if="state === 'verify' || state === 'setup'" type="button"
      variant="secondary" :disabled="busy" @click="cancel"
    >
      {{ t('common.cancel') }}
    </Button>
  </EmailVerificationCard>
</template>
