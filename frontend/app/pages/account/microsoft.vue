<script setup lang="ts">
import Button from '~/components/ui/Button.vue';
import EmailVerificationCard from '~/components/EmailVerificationCard.vue';
import { microsoftErrorKey, microsoftOperation } from '~/utils/microsoftAuth';

definePageMeta({ middleware: ['session'] });

const api = useMicrosoft();
const route = useRoute();
const { t } = useI18n();
const operation = computed(() => microsoftOperation(route.query.operation));
const status = ref<{ linked: boolean; can_link: boolean } | null>(null);
const error = ref<string | null>(null);
const result = useTemplateRef<HTMLElement>('result');
const busy = ref(false);
const sent = ref(false);

useHead(() => ({ title: `${t('microsoft.account.title')} | Bracket Craft` }));

async function run(job: () => Promise<void>) {
  if (busy.value) return;
  busy.value = true;
  error.value = null;
  try { await job(); }
  catch (cause) { error.value = microsoftErrorKey(cause); }
  finally { busy.value = false; }
}

function load() {
  return run(async () => {
    status.value = await api.linkStatus();
    if (typeof route.query.error === 'string') error.value = microsoftErrorKey(route.query.error);
  });
}
onMounted(load);

function start() {
  return run(async () => {
    window.location.assign(await api.start('link'));
  });
}

function send() {
  return run(async () => {
    if (!operation.value) return;
    await api.requestMail(operation.value);
    sent.value = true;
  });
}

watch([error, sent], async () => {
  await nextTick();
  result.value?.focus();
});
</script>

<template>
  <EmailVerificationCard :title="t('microsoft.account.title')">
    <p v-if="error" ref="result" role="alert" tabindex="-1">{{ t(error) }}</p>
    <template v-if="status">
      <p role="status">{{ t(status.linked ? 'microsoft.account.linked' : 'microsoft.account.notLinked') }}</p>
      <template v-if="status.can_link && !status.linked">
        <p v-if="sent" ref="result" role="status" tabindex="-1">{{ t('microsoft.mail.sentLink') }}</p>
        <Button v-else-if="operation" :busy="busy" @click="send">{{ t('microsoft.mail.send') }}</Button>
        <Button v-else :busy="busy" @click="start">{{ t('microsoft.account.link') }}</Button>
      </template>
      <p v-else-if="!status.linked">{{ t('microsoft.unavailable') }}</p>
    </template>
    <p v-else-if="busy" role="status">{{ t('common.loading') }}</p>
    <Button v-else :busy="busy" @click="load">{{ t('common.retry') }}</Button>
    <NuxtLink to="/account/privacy">{{ t('privacy.title') }}</NuxtLink>
  </EmailVerificationCard>
</template>
