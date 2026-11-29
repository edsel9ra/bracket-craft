<script setup lang="ts">
import EmailVerificationCard from '~/components/EmailVerificationCard.vue';
import TotpProofForm from '~/components/totp/TotpProofForm.vue';
import TotpRecoveryCodes from '~/components/totp/TotpRecoveryCodes.vue';
import TotpSetupForm from '~/components/totp/TotpSetupForm.vue';
import Button from '~/components/ui/Button.vue';
import { safeInternalRedirect } from '~/utils/navigation';
import { totpDestination, totpError, type SecondFactorProof, type SetupMaterial } from '~/utils/totp';

const loginLanding = useLoginLanding();

const auth = useAuthStore();
const route = useRoute();
const api = useTotp();
const { t } = useI18n();
const { confirm } = useConfirm({ singleFlight: true });
const state = shallowRef<'loading' | 'verify' | 'setup' | 'absent' | 'unavailable'>('loading');
const busy = shallowRef(false);
const error = shallowRef<ReturnType<typeof totpError> | null>(null);
const alert = useTemplateRef<HTMLElement>('challengeError');
const material = shallowRef<SetupMaterial | null>(null);
const codes = shallowRef<string[]>([]);
const lost = shallowRef(false);
let disposed = false;

onBeforeUnmount(() => {
  disposed = true;
  material.value = null;
  codes.value = [];
});

useHead(() => ({ title: `${t('totp.loginTitle')} | Bracket Craft` }));

async function fail(cause: unknown) {
  if (disposed) return;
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
    if (disposed) return;
    await auth.completeLogin(result);
    if (disposed) return;
    const destination = totpDestination(result.return_destination, route.query.redirect, Boolean(auth.organizationId));
    const landing = await loginLanding(destination, destination);
    if (!disposed && landing) await navigateTo(landing, { replace: true });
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
    if (disposed) return;
    const redirect = safeInternalRedirect(route.query.redirect, '');
    await navigateTo({ path: '/login', query: redirect ? { redirect } : {} }, { replace: true });
  } catch (cause) {
    await fail(cause);
  } finally {
    busy.value = false;
  }
}

async function recover(proof: SecondFactorProof) {
  if (busy.value || proof.type !== 'recovery') return;
  busy.value = true;
  error.value = null;
  try {
    const next = await api.lostDevice(proof.code);
    if (disposed) return;
    material.value = next;
    state.value = 'setup';
    lost.value = false;
  } catch (cause) {
    await fail(cause);
  } finally {
    busy.value = false;
  }
}

async function beginRecovery() {
  if (busy.value || !await confirm({ title: t('totp.lost'), message: t('totp.confirm.lost') }) || disposed) return;
  lost.value = true;
  error.value = null;
}

async function verifyReplacement(code: string) {
  if (busy.value) return;
  busy.value = true;
  error.value = null;
  try {
    const next = await api.confirmSetup(code);
    if (disposed) return;
    auth.clearSession();
    material.value = null;
    codes.value = next.recovery_codes;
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
    <template v-if="codes.length">
      <TotpRecoveryCodes :codes="codes" />
      <p role="status">{{ t('totp.signInAgain') }}</p>
      <NuxtLink to="/login">{{ t('common.login') }}</NuxtLink>
    </template>
    <TotpSetupForm v-else-if="material" :material="material" :busy="busy" @verify="verifyReplacement" @cancel="cancel" />
    <template v-else-if="state === 'verify' && lost">
      <p>{{ t('totp.lostHelp') }}</p>
      <TotpProofForm key="lost" :busy="busy" recovery-only @verify="recover" />
      <Button variant="secondary" :disabled="busy" @click="lost = false">{{ t('common.back') }}</Button>
    </template>
    <template v-else-if="state === 'verify'">
      <p>{{ t('totp.loginHelp') }}</p>
      <TotpProofForm key="verify" :busy="busy" @verify="verify" />
      <Button variant="secondary" :disabled="busy" @click="beginRecovery">{{ t('totp.lost') }}</Button>
    </template>
    <p v-else-if="state === 'setup'">{{ t('totp.setupMissing') }}</p>
    <Button v-else-if="state === 'unavailable'" type="button" variant="secondary" @click="load">
      {{ t('common.retry') }}
    </Button>
    <NuxtLink v-else-if="state === 'absent'" to="/login">{{ t('common.login') }}</NuxtLink>
    <Button
      v-if="!material && !codes.length && (state === 'verify' || state === 'setup')" type="button"
      variant="secondary" :disabled="busy" @click="cancel"
    >
      {{ t('common.cancel') }}
    </Button>
  </EmailVerificationCard>
</template>
