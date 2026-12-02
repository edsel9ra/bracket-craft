<script setup lang="ts">
import Surface from '~/components/ui/Surface.vue';
import type { ErasurePreview, PrivacyProof, PrivacyPurpose } from '~/composables/usePersonalData';
import { getApiStatus } from '~/utils/api';
import { saveExportFile } from '~/utils/exportDownload';
import { microsoftErrorKey, microsoftOperation } from '~/utils/microsoftAuth';

definePageMeta({ middleware: ['session'] });

const auth = useAuthStore();
const route = useRoute();
const { t } = useI18n();
const api = usePersonalData();
const microsoft = useMicrosoft();
const totp = useTotp();
const { confirm } = useConfirm({ singleFlight: true });
useHead(() => ({ title: `${t('privacy.title')} | Bracket Craft` }));

type Action = PrivacyPurpose | 'set_password' | 'unlink' | 'set_microsoft_password' | 'unlink_microsoft';
const action = ref<Action | null>(null);
const password = ref('');
const code = ref('');
const hasPassword = ref(false);
const googleEnabled = ref(false);
const linked = ref(false);
const microsoftEnabled = ref(false);
const microsoftLinked = ref(false);
const microsoftCanLink = ref(false);
const factor = ref(false);
const busy = ref(false);
const ready = ref(false);
const notice = ref('');
const error = ref('');
const caseId = ref('');
const exportId = ref('');
const preview = ref<ErasurePreview | null>(null);
const blocked = computed(() => preview.value?.platform_blocked || preview.value?.organizations.some(org => org.blocked));
const newPassword = computed(() => action.value === 'set_password' || action.value === 'set_microsoft_password');
const usesPassword = computed(() => hasPassword.value || newPassword.value);
const privacyIntro = computed(() => {
  if (!ready.value || (!linked.value && !microsoftLinked.value)) return t('privacy.intro');
  if (linked.value && microsoftLinked.value) return t('privacy.introBothProviders');
  return t('privacy.introProvider', { provider: linked.value ? 'Google' : 'Microsoft' });
});
let generation = 0;
let confirming = false;

function clear() {
  generation++;
  action.value = null;
  password.value = '';
  code.value = '';
  caseId.value = '';
  exportId.value = '';
  preview.value = null;
  error.value = '';
  notice.value = '';
  ready.value = false;
  busy.value = false;
}

watch(() => auth.sessionVersion, clear);
onBeforeUnmount(clear);

async function run(task: (current: () => boolean) => Promise<void>) {
  if (busy.value || confirming) return;
  const start = generation;
  const current = () => generation === start;
  busy.value = true;
  error.value = '';
  try {
    await task(current);
  } catch (cause) {
    if (current()) {
      error.value = t(getApiStatus(cause) === 404 ? 'privacy.expired' : 'privacy.error');
      if (getApiStatus(cause) === 404) exportId.value = '';
    }
  } finally {
    if (current()) {
      busy.value = false;
      password.value = '';
      code.value = '';
    }
  }
}

async function load() {
  await run(async current => {
    const [local, status, enabled, googleLinked, microsoftAvailable, microsoftLink] = await Promise.all([
      totp.hasPassword(), totp.status(), auth.googleStatus(), auth.googleLinkStatus(),
      microsoft.status(), microsoft.linkStatus().catch(() => null),
    ]);
    if (!current()) return;
    hasPassword.value = local;
    factor.value = status.active;
    googleEnabled.value = enabled;
    linked.value = googleLinked;
    microsoftEnabled.value = microsoftAvailable;
    microsoftLinked.value = microsoftLink?.linked ?? false;
    microsoftCanLink.value = microsoftLink?.can_link ?? false;
    ready.value = true;
  });
}

onMounted(async () => {
  await load();
  if (!ready.value || !microsoftLinked.value || route.query.notice !== 'MICROSOFT_PRIVACY_VERIFIED') return;
  const purpose = route.query.action;
  if (purpose === 'erasure') {
    const id = microsoftOperation(route.query.erasure_case);
    if (id) await select('erasure', id);
    else error.value = t('privacy.expired');
  } else if (purpose === 'export') await select(purpose);
  else if (purpose === 'set_password' && !hasPassword.value) await select('set_microsoft_password');
});

async function select(next: Action, existingCase?: string) {
  await run(async current => {
    action.value = next;
    preview.value = null;
    caseId.value = '';
    notice.value = '';
    if (next === 'erasure') {
      const id = existingCase ?? (await api.openAccount(next)).id;
      if (!current()) return;
      const summary = await api.previewErasure(id);
      if (!current()) return;
      preview.value = summary;
      caseId.value = id;
    }
  });
}

async function verifyGoogle() {
  const purpose = action.value;
  if (purpose !== 'export' && purpose !== 'erasure' && purpose !== 'set_password') return;
  await run(async current => {
    const response = await api.googleProof(purpose);
    if (current()) window.location.assign(response.authorization_url);
  });
}

async function verifyMicrosoft() {
  const selected = action.value;
  const purpose = selected === 'set_microsoft_password' ? 'set_password' : selected;
  if (purpose !== 'export' && purpose !== 'erasure' && purpose !== 'set_password') return;
  const erasure_case = caseId.value;
  if (purpose === 'erasure' && !erasure_case) return;
  await run(async current => {
    const url = await microsoft.start(purpose === 'erasure'
      ? { flow: 'privacy_reauth', purpose, erasure_case }
      : { flow: 'privacy_reauth', purpose });
    if (current()) window.location.assign(url);
  });
}

async function submit() {
  const selected = action.value;
  if (busy.value || confirming || !selected || (selected === 'erasure' && (!preview.value || blocked.value))) return;
  const start = generation;
  const destructive = selected === 'erasure' || selected === 'unlink' || selected === 'unlink_microsoft';
  const label = t(`privacy.action.${selected}`);
  confirming = true;
  const accepted = await confirm({
    title: label, message: t(`privacy.confirm.${selected}`), confirmLabel: label,
    tone: destructive ? 'danger' : 'primary',
  }).finally(() => { confirming = false; });
  if (generation !== start) return;
  if (!accepted) {
    password.value = '';
    code.value = '';
    return;
  }

  await run(async current => {
    const proof: PrivacyProof = {
      confirmed: true,
      password: hasPassword.value ? password.value : undefined,
      totp_code: factor.value ? code.value : undefined,
    };
    if (selected === 'export') {
      const { id } = await api.openAccount(selected);
      if (!current()) return;
      await api.confirmExport(id, proof);
      if (current()) exportId.value = id;
    } else if (selected === 'erasure' && preview.value) {
      await api.eraseAccount(caseId.value, { ...proof, confirmation: preview.value.confirmation });
    } else if (selected === 'set_password' || selected === 'set_microsoft_password') {
      const isMicrosoft = selected === 'set_microsoft_password';
      const setPassword = isMicrosoft ? api.setMicrosoftPassword : api.setGooglePassword;
      await setPassword(password.value, proof.totp_code);
      if (current()) {
        hasPassword.value = true;
        notice.value = t('privacy.passwordSet', { provider: isMicrosoft ? 'Microsoft' : 'Google' });
      }
    } else if (selected === 'unlink') {
      await api.unlinkGoogle(proof);
    } else if (selected === 'unlink_microsoft') {
      await api.unlinkMicrosoft(proof);
    }
    if (!current()) return;
    action.value = null;
    if (destructive) {
      auth.clearSession();
      await navigateTo('/login', { replace: true });
    }
  });
}

async function download() {
  await run(async current => {
    const blob = await api.downloadAccount(exportId.value);
    if (current()) saveExportFile(blob, 'personal-data.json');
  });
}
</script>

<template>
  <main id="main-content" class="privacy-shell">
    <Surface as="section" class="privacy-card">
      <NuxtLink :to="auth.organizationId ? '/workspace' : '/organization'">{{ t('common.back') }}</NuxtLink>
      <h1>{{ t('privacy.title') }}</h1>
      <p>{{ privacyIntro }}</p>
      <p v-if="typeof route.query.error === 'string'" role="alert">
        {{ t(route.query.error.startsWith('MICROSOFT_') ? microsoftErrorKey(route.query.error) : 'privacy.googleError') }}
      </p>
      <p v-if="route.query.notice === 'GOOGLE_PRIVACY_VERIFIED'" role="status">{{ t('privacy.googleVerified') }}</p>
      <p v-if="route.query.notice === 'MICROSOFT_PRIVACY_VERIFIED'" role="status">{{ t('microsoft.account.verified') }}</p>
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-if="notice" role="status">{{ notice }}</p>
      <button v-if="!ready && !busy" class="button-secondary" type="button" @click="load">{{ t('privacy.retry') }}</button>
      <p v-if="busy" role="status">{{ t('privacy.working') }}</p>
      <template v-if="ready">
        <NuxtLink v-if="microsoftCanLink || microsoftLinked" to="/account/microsoft">{{ t('microsoft.account.title') }}</NuxtLink>
        <div class="privacy-actions">
          <button class="button-secondary" type="button" :disabled="busy" @click="select('export')">{{ t('privacy.action.export') }}</button>
          <button class="button-secondary" type="button" :disabled="busy" @click="select('erasure')">{{ t('privacy.action.erasure') }}</button>
          <button v-if="linked && !hasPassword && googleEnabled" class="button-secondary" type="button" :disabled="busy" @click="select('set_password')">
            {{ t('privacy.action.set_password') }}
          </button>
          <button v-if="linked && hasPassword" class="button-secondary" type="button" :disabled="busy" @click="select('unlink')">
            {{ t('privacy.action.unlink') }}
          </button>
          <button v-if="microsoftLinked && !hasPassword && microsoftEnabled" class="button-secondary" type="button" :disabled="busy" @click="select('set_microsoft_password')">
            {{ t('privacy.action.set_microsoft_password') }}
          </button>
          <button v-if="microsoftLinked && hasPassword" class="button-secondary" type="button" :disabled="busy" @click="select('unlink_microsoft')">
            {{ t('privacy.action.unlink_microsoft') }}
          </button>
        </div>
        <p v-if="!action && !exportId">{{ t('privacy.empty') }}</p>
        <template v-if="exportId">
          <p>{{ t('privacy.exportReady') }}</p>
          <button class="button-secondary" type="button" :disabled="busy" @click="download">{{ t('privacy.download') }}</button>
        </template>
        <div v-if="preview && action === 'erasure'">
          <p>{{ t('privacy.retention') }}</p>
          <p v-if="preview.platform_blocked" role="alert">{{ t('privacy.platformBlocked') }}</p>
          <ul v-if="preview.organizations.length">
            <li v-for="org in preview.organizations" :key="org.id">
              {{ org.name }} <strong v-if="org.blocked">{{ t('privacy.ownerBlocked') }}</strong>
            </li>
          </ul>
        </div>
        <form v-if="action && (action !== 'erasure' || (preview && !blocked))" class="privacy-card" @submit.prevent="submit">
          <h2>{{ t(`privacy.action.${action}`) }}</h2>
          <button v-if="(action === 'set_password' || (!hasPassword && (action === 'export' || action === 'erasure'))) && googleEnabled && linked" class="button-secondary" type="button" :disabled="busy" @click="verifyGoogle">
            {{ t('privacy.proveGoogle') }}
          </button>
          <button v-if="(action === 'set_microsoft_password' || (!hasPassword && (action === 'export' || action === 'erasure'))) && microsoftEnabled && microsoftLinked" class="button-secondary" type="button" :disabled="busy" @click="verifyMicrosoft">
            {{ t('microsoft.continue') }}
          </button>
          <label v-if="usesPassword">
            {{ t(newPassword ? 'privacy.newPassword' : 'privacy.password') }}
            <input
              v-model="password" type="password" :autocomplete="newPassword ? 'new-password' : 'current-password'"
              :minlength="newPassword ? 8 : 1" maxlength="128" required>
          </label>
          <label v-if="factor">
            {{ t('privacy.totp') }}
            <input v-model="code" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]{6}" maxlength="6" required>
          </label>
          <button class="button-primary" type="submit" :disabled="busy">{{ t('privacy.continue') }}</button>
        </form>
      </template>
    </Surface>
  </main>
</template>

<style scoped>
.privacy-shell { min-height: 100vh; padding: var(--space-5); display: grid; place-items: start center; }
.privacy-card { width: min(100%, 40rem); display: grid; gap: var(--space-4); padding: var(--space-4); }
.privacy-actions { display: flex; flex-wrap: wrap; gap: var(--space-3); }
label { display: grid; gap: var(--space-2); }
</style>
