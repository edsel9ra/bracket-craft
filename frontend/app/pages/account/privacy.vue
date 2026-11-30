<script setup lang="ts">
import Surface from '~/components/ui/Surface.vue';
import type { ErasurePreview, PrivacyProof, PrivacyPurpose } from '~/composables/usePersonalData';
import { getApiStatus } from '~/utils/api';
import { saveExportFile } from '~/utils/exportDownload';

definePageMeta({ middleware: ['session'] });

const auth = useAuthStore();
const route = useRoute();
const { t } = useI18n();
const api = usePersonalData();
const totp = useTotp();
const { confirm } = useConfirm({ singleFlight: true });
useHead(() => ({ title: `${t('privacy.title')} | Bracket Craft` }));

type Action = PrivacyPurpose | 'set_password' | 'unlink';
const action = ref<Action | null>(null);
const password = ref('');
const code = ref('');
const hasPassword = ref(false);
const googleEnabled = ref(false);
const linked = ref(false);
const factor = ref(false);
const busy = ref(false);
const ready = ref(false);
const notice = ref('');
const error = ref('');
const caseId = ref('');
const exportId = ref('');
const preview = ref<ErasurePreview | null>(null);
const blocked = computed(() => preview.value?.platform_blocked || preview.value?.organizations.some(org => org.blocked));
const usesPassword = computed(() => hasPassword.value || action.value === 'set_password');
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
    const [local, status, enabled, googleLinked] = await Promise.all([
      totp.hasPassword(), totp.status(), auth.googleStatus(), auth.googleLinkStatus(),
    ]);
    if (!current()) return;
    hasPassword.value = local;
    factor.value = status.active;
    googleEnabled.value = enabled;
    linked.value = googleLinked;
    ready.value = true;
  });
}

onMounted(load);

async function select(next: Action) {
  await run(async current => {
    action.value = next;
    preview.value = null;
    caseId.value = '';
    notice.value = '';
    if (next === 'erasure') {
      const { id } = await api.openAccount(next);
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
  if (!purpose || purpose === 'unlink') return;
  await run(async current => {
    const response = await api.googleProof(purpose);
    if (current()) window.location.assign(response.authorization_url);
  });
}

async function submit() {
  const selected = action.value;
  if (busy.value || confirming || !selected || (selected === 'erasure' && (!preview.value || blocked.value))) return;
  const start = generation;
  const destructive = selected === 'erasure' || selected === 'unlink';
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
    } else if (selected === 'set_password') {
      await api.setGooglePassword(password.value, proof.totp_code);
      if (current()) {
        hasPassword.value = true;
        notice.value = t('privacy.passwordSet');
      }
    } else if (selected === 'unlink') {
      await api.unlinkGoogle(proof);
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
      <p>{{ t('privacy.intro') }}</p>
      <p v-if="route.query.error" role="alert">{{ t('privacy.googleError') }}</p>
      <p v-if="route.query.notice === 'GOOGLE_PRIVACY_VERIFIED'" role="status">{{ t('privacy.googleVerified') }}</p>
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-if="notice" role="status">{{ notice }}</p>
      <button v-if="!ready && !busy" class="button-secondary" type="button" @click="load">{{ t('privacy.retry') }}</button>
      <p v-if="busy" role="status">{{ t('privacy.working') }}</p>
      <template v-if="ready">
        <div class="privacy-actions">
          <button class="button-secondary" type="button" :disabled="busy" @click="select('export')">{{ t('privacy.action.export') }}</button>
          <button class="button-secondary" type="button" :disabled="busy" @click="select('erasure')">{{ t('privacy.action.erasure') }}</button>
          <button v-if="linked && !hasPassword && googleEnabled" class="button-secondary" type="button" :disabled="busy" @click="select('set_password')">
            {{ t('privacy.action.set_password') }}
          </button>
          <button v-if="linked && hasPassword" class="button-secondary" type="button" :disabled="busy" @click="select('unlink')">
            {{ t('privacy.action.unlink') }}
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
          <button v-if="(!hasPassword || action === 'set_password') && googleEnabled && linked" class="button-secondary" type="button" :disabled="busy" @click="verifyGoogle">
            {{ t('privacy.proveGoogle') }}
          </button>
          <label v-if="usesPassword">
            {{ t(action === 'set_password' ? 'privacy.newPassword' : 'privacy.password') }}
            <input
              v-model="password" type="password" :autocomplete="action === 'set_password' ? 'new-password' : 'current-password'"
              :minlength="action === 'set_password' ? 8 : 1" maxlength="128" required>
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
