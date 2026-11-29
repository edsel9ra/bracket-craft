<script setup lang="ts">
import EmailVerificationCard from '~/components/EmailVerificationCard.vue';
import Button from '~/components/ui/Button.vue';
import { emailVerificationError, verificationTokenFromHash } from '~/utils/emailVerification';

const auth = useAuthStore();
const router = useRouter();
const { getStatus, confirm } = useEmailVerification();
const { t } = useI18n();
useHead(() => ({ title: `${t('emailVerification.confirm.title')} | Bracket Craft` }));

const stage = ref<'loading' | 'invalid' | 'signIn' | 'checkFailed' | 'ready' | 'done'>('loading');
const sending = ref(false);
const failure = ref<ReturnType<typeof emailVerificationError> | null>(null);
const result = ref<HTMLElement | null>(null);
let token: string | null = null;

function requireSignIn() {
  token = null;
  stage.value = 'signIn';
}

async function checkSession() {
  if (!auth.userId) {
    requireSignIn();
    return;
  }
  failure.value = null;
  stage.value = 'loading';
  try {
    await getStatus();
    stage.value = 'ready';
  } catch (cause) {
    const error = emailVerificationError(cause);
    if (error.key === 'emailVerification.error.session') requireSignIn();
    else {
      failure.value = error;
      stage.value = 'checkFailed';
    }
  }
}

onMounted(async () => {
  token = verificationTokenFromHash(window.location.hash);
  if (window.location.hash) await router.replace(window.location.pathname + window.location.search);
  if (!token) {
    stage.value = 'invalid';
    return;
  }
  await checkSession();
});

async function submit() {
  if (stage.value !== 'ready' || sending.value || !token) return;
  sending.value = true;
  failure.value = null;
  try {
    await confirm(token);
    token = null;
    stage.value = 'done';
  } catch (cause) {
    const error = emailVerificationError(cause);
    if (error.key === 'emailVerification.error.invalid') {
      token = null;
      stage.value = 'invalid';
    } else if (error.key === 'emailVerification.error.session') requireSignIn();
    else failure.value = error;
  } finally {
    sending.value = false;
  }
  await nextTick();
  result.value?.focus();
}
</script>

<template>
  <EmailVerificationCard :title="t('emailVerification.confirm.title')">
    <p v-if="stage === 'loading'" role="status">{{ t('common.loading') }}</p>
    <template v-else-if="stage === 'invalid'">
      <p ref="result" role="alert" tabindex="-1">{{ t('emailVerification.error.invalid') }}</p>
      <NuxtLink to="/account/email">{{ t('emailVerification.send') }}</NuxtLink>
    </template>
    <template v-else-if="stage === 'signIn'">
      <p ref="result" role="status" tabindex="-1">{{ t('emailVerification.confirm.signIn') }}</p>
      <NuxtLink to="/login">{{ t('common.login') }}</NuxtLink>
    </template>
    <template v-else-if="stage === 'done'">
      <p ref="result" role="status" tabindex="-1">{{ t('emailVerification.confirm.success') }}</p>
      <NuxtLink to="/account/email">{{ t('emailVerification.title') }}</NuxtLink>
    </template>
    <template v-else>
      <p v-if="stage === 'ready'">{{ t('emailVerification.confirm.description') }}</p>
      <p v-if="failure" ref="result" role="alert" tabindex="-1">{{ t(failure.key, failure.params) }}</p>
      <Button v-if="stage === 'ready'" :busy="sending" @click="submit">
        {{ t(sending ? 'common.processing' : 'emailVerification.confirm.action') }}
      </Button>
      <Button v-else @click="checkSession">{{ t('common.retry') }}</Button>
    </template>
  </EmailVerificationCard>
</template>
