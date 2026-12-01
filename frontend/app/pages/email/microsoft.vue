<script setup lang="ts">
import EmailVerificationCard from '~/components/EmailVerificationCard.vue';
import Button from '~/components/ui/Button.vue';
import FormField from '~/components/ui/FormField.vue';
import { verificationTokenFromHash } from '~/utils/emailVerification';
import { microsoftErrorKey, microsoftOperation } from '~/utils/microsoftAuth';
import { safeInternalRedirect } from '~/utils/navigation';

const api = useMicrosoft();
const auth = useAuthStore();
const route = useRoute();
const router = useRouter();
const { t } = useI18n();
const operation = computed(() => microsoftOperation(route.query.operation));
const email = ref('');
const busy = ref(false);
const ready = ref(false);
const sent = ref(false);
const error = ref<string | null>(null);
const result = useTemplateRef<HTMLElement>('result');
const emailId = useId();
let token: string | null = null;

useHead(() => ({ title: `${t('microsoft.mail.title')} | Bracket Craft` }));
onMounted(async () => {
  token = verificationTokenFromHash(window.location.hash);
  if (window.location.hash) await router.replace(window.location.pathname + window.location.search);
  ready.value = Boolean(token);
  if (!ready.value && !operation.value) error.value = 'microsoft.invalid';
});
onBeforeUnmount(() => { token = null; });
watch([sent, error, ready], async () => {
  await nextTick();
  result.value?.focus();
});

async function requestMail() {
  if (!operation.value || busy.value) return;
  busy.value = true;
  error.value = null;
  try {
    await api.requestMail(operation.value, email.value.trim());
    sent.value = true;
  } catch (cause) {
    error.value = microsoftErrorKey(cause);
  } finally {
    busy.value = false;
  }
}

async function confirmMail(purpose: 'login' | 'link') {
  if (!token || !ready.value || busy.value) return;
  busy.value = true;
  error.value = null;
  try {
    const { next } = await api.confirmMail(token, purpose);
    token = null;
    ready.value = false;
    await navigateTo(safeInternalRedirect(next, '/login'), { replace: true });
  } catch (cause) {
    error.value = microsoftErrorKey(cause);
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <EmailVerificationCard :title="t('microsoft.mail.title')">
    <p v-if="error" ref="result" role="alert" tabindex="-1">{{ t(error) }}</p>
    <template v-if="ready">
      <p v-if="!error" ref="result" tabindex="-1">{{ t('microsoft.mail.review') }}</p>
      <Button :busy="busy" @click="confirmMail('login')">{{ t('microsoft.mail.confirmLogin') }}</Button>
      <Button v-if="auth.userId" variant="secondary" :busy="busy" @click="confirmMail('link')">
        {{ t('microsoft.mail.confirmLink') }}
      </Button>
    </template>
    <p v-else-if="sent && !error" ref="result" role="status" tabindex="-1">{{ t('microsoft.mail.sent') }}</p>
    <form v-else-if="operation" class="form-grid" @submit.prevent="requestMail">
      <FormField :for-id="emailId" :label="t('auth.email')">
        <template #default="{ id }">
          <input :id="id" v-model="email" autocomplete="email" type="email" maxlength="255" required :disabled="busy">
        </template>
      </FormField>
      <Button type="submit" :busy="busy">{{ t('microsoft.mail.send') }}</Button>
    </form>
    <NuxtLink to="/login">{{ t('common.login') }}</NuxtLink>
  </EmailVerificationCard>
</template>
