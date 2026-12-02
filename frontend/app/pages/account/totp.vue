<script setup lang="ts">
import EmailVerificationCard from '~/components/EmailVerificationCard.vue';
import OrganizationSelect from '~/components/OrganizationSelect.vue';
import TotpProofForm from '~/components/totp/TotpProofForm.vue';
import TotpRecoveryCodes from '~/components/totp/TotpRecoveryCodes.vue';
import TotpSetupForm from '~/components/totp/TotpSetupForm.vue';
import Button from '~/components/ui/Button.vue';
import FormField from '~/components/ui/FormField.vue';
import { microsoftTotpAction } from '~/utils/microsoftAuth';
import { currentPasswordError } from '~/utils/passwordRecovery';
import { isTotpRequired, managementActions, totpError, totpRedirect, type FirstFactorProof, type ManagementAction, type SecondFactorProof, type SetupMaterial, type TotpStatus } from '~/utils/totp';

definePageMeta({ middleware: ['session'] });

const api = useTotp();
const microsoft = useMicrosoft();
const auth = useAuthStore();
const route = useRoute();
const router = useRouter();
const loginDestination = computed(() => totpRedirect('/login', route.query.redirect));
const { t } = useI18n();
const { switchingOrganization, organizationError, switchOrganization } = useOrganizationSwitch();
const { confirm } = useConfirm({ singleFlight: true });
const status = shallowRef<TotpStatus | null>(null);
const material = shallowRef<SetupMaterial | null>(null);
const codes = shallowRef<string[]>([]);
const action = shallowRef<ManagementAction | null>(null);
const password = shallowRef('');
const passwordTouched = shallowRef(false);
const passwordValidation = computed(() => useGoogle.value || useMicrosoftProof.value ? null : currentPasswordError(password.value));
const passwordError = computed(() => {
  const invalid = passwordTouched.value && passwordValidation.value;
  return invalid ? t(invalid.key, 'params' in invalid ? invalid.params : undefined) : null;
});
const passwordId = useId();
const hasPassword = shallowRef(false);
const googleAvailable = shallowRef(false);
const useGoogle = shallowRef(false);
const microsoftAvailable = shallowRef(false);
const microsoftProof = shallowRef<ManagementAction | null>(null);
const useMicrosoftProof = computed(() => microsoftProof.value !== null && microsoftProof.value === action.value);
const busy = shallowRef(false);
const error = shallowRef<ReturnType<typeof totpError> | null>(null);
const ended = shallowRef(false);
const result = useTemplateRef<HTMLElement>('result');
const actionTitle = useTemplateRef<HTMLElement>('actionTitle');
const actions = computed(() => managementActions(status.value));
const requiresEnrollment = computed(() => status.value?.required && !status.value.active);
const labels = {
  setup: 'totp.activate',
  replacement: 'totp.replace',
  regenerate: 'totp.regenerate',
  disable: 'totp.disable',
} as const;
let generation = 0;

useHead(() => ({ title: `${t('totp.account')} | Bracket Craft` }));

function clear() {
  generation++;
  material.value = null;
  codes.value = [];
  password.value = '';
  passwordTouched.value = false;
  action.value = null;
  microsoftProof.value = null;
  error.value = null;
  status.value = null;
  busy.value = false;
  ended.value = false;
}
watch(() => auth.sessionVersion, clear, { flush: 'sync' });
onBeforeUnmount(clear);
onMounted(load);

async function run(task: (current: () => boolean) => Promise<void>) {
  if (busy.value) return;
  busy.value = true;
  error.value = null;
  const version = generation;
  const current = () => version === generation;
  try {
    await task(current);
  } catch (cause) {
    if (!current()) return;
    error.value = isTotpRequired(cause) ? { key: 'totp.required' } : totpError(cause);
    await nextTick();
    result.value?.focus();
  } finally {
    if (current()) busy.value = false;
  }
}

async function load() {
  await run(async (current) => {
    const [nextStatus, local, enabled, microsoftEnabled] = await Promise.all([
      api.status(), api.hasPassword(), auth.googleStatus(), microsoft.status(),
    ]);
    const [linked, microsoftLinked] = await Promise.all([
      enabled && auth.googleLinkStatus(), microsoftEnabled && microsoft.linked().catch(() => false),
    ]);
    if (!current()) return;
    if (nextStatus.required && !nextStatus.active && !auth.organizations.length) {
      await auth.loadOrganizations({ preferredOrganizationId: auth.organizationId });
      if (!current()) return;
    }
    status.value = nextStatus;
    hasPassword.value = local;
    googleAvailable.value = linked;
    useGoogle.value = nextStatus.google_reauth_ready || !local;
    microsoftAvailable.value = microsoftLinked;
    const returned = microsoftTotpAction(route.query.notice, route.query.action);
    if (returned && microsoftLinked && actions.value.includes(returned)) {
      action.value = returned;
      microsoftProof.value = returned;
      await router.replace({ path: route.path, query: loginDestination.value.query });
      await nextTick();
      if (current()) actionTitle.value?.focus();
    }
    if (typeof route.query.error === 'string') {
      error.value = { key: 'totp.error.invalid' };
      await nextTick();
      result.value?.focus();
    }
  });
}

async function pick(next: ManagementAction) {
  if (busy.value) return;
  const version = generation;
  if (next !== 'setup' && !await confirm({
    title: t(labels[next]), message: t(`totp.confirm.${next}`), tone: next === 'disable' ? 'danger' : 'primary',
  })) return;
  if (version !== generation || busy.value) return;
  error.value = null;
  password.value = '';
  passwordTouched.value = false;
  action.value = next;
  microsoftProof.value = null;
  await nextTick();
  actionTitle.value?.focus();
}

async function submit(proof?: SecondFactorProof) {
  const selected = action.value;
  if (!selected || (selected !== 'setup' && !proof)) return;
  passwordTouched.value = true;
  if (passwordValidation.value) return;
  const first: FirstFactorProof = microsoftProof.value === selected ? { type: 'microsoft' }
    : useGoogle.value ? { type: 'google' } : { type: 'password', password: password.value };
  if (first.type === 'google' && !status.value?.google_reauth_ready) return;
  password.value = '';
  passwordTouched.value = false;
  await run(async (current) => {
    if (selected === 'setup') {
      const next = await api.setup(first);
      if (current()) material.value = next;
    } else if (selected === 'replacement' && proof) {
      const next = await api.replacement(first, proof);
      if (current()) material.value = next;
    } else if (selected === 'regenerate' && proof) {
      const next = await api.regenerate(first, proof);
      if (current()) {
        action.value = null;
        codes.value = next.recovery_codes;
        if (status.value) status.value = { ...status.value, google_reauth_ready: false };
      }
    } else if (selected === 'disable' && proof) {
      await api.disable(first, proof);
      if (current()) finish();
    }
  });
}

function finish(issued: string[] = []) {
  auth.clearSession();
  codes.value = issued;
  ended.value = true;
}

async function verify(code: string) {
  await run(async (current) => {
    const next = await api.confirmSetup(code);
    if (current()) finish(next.recovery_codes);
  });
}

async function cancel() {
  await run(async (current) => {
    if (material.value || status.value?.setup_pending) await api.cancelSetup();
    if (!current()) return;
    material.value = null;
    action.value = null;
    microsoftProof.value = null;
    password.value = '';
    if (status.value) status.value = { ...status.value, setup_pending: false, google_reauth_ready: false };
  });
}

async function startGoogle() {
  await run(async (current) => {
    const url = await api.startGoogle(loginDestination.value.query.redirect);
    if (current()) window.location.assign(url);
  });
}

async function startMicrosoft() {
  const purpose = action.value;
  if (!purpose || !microsoftAvailable.value) return;
  await run(async (current) => {
    const url = await microsoft.start({ flow: 'totp_reauth', purpose }, loginDestination.value.query.redirect);
    if (current()) window.location.assign(url);
  });
}
</script>

<template>
  <EmailVerificationCard :title="t('totp.account')">
    <p v-if="error" ref="result" role="alert" tabindex="-1">{{ t(error.key, error.params) }}</p>
    <NuxtLink v-if="requiresEnrollment && auth.organizations.length" to="/organization/new">{{ t('organization.additional.title') }}</NuxtLink>
    <div v-if="requiresEnrollment && auth.organizations.length > 1" class="field">
      <OrganizationSelect
        :disabled="busy || switchingOrganization"
        @change="switchOrganization"
      />
      <p v-if="organizationError" class="field-error" role="alert">{{ organizationError }}</p>
    </div>
    <template v-if="codes.length">
      <TotpRecoveryCodes :codes="codes" />
      <Button v-if="!ended" @click="codes = []">{{ t('common.back') }}</Button>
    </template>
    <template v-if="ended">
      <p role="status">{{ t('totp.signInAgain') }}</p>
      <NuxtLink :to="loginDestination">{{ t('common.login') }}</NuxtLink>
    </template>
    <template v-else-if="material">
      <TotpSetupForm :material="material" :busy="busy" @verify="verify" @cancel="cancel" />
    </template>
    <template v-else-if="!status">
      <p v-if="busy" role="status">{{ t('common.loading') }}</p>
      <Button v-else-if="error" @click="load">{{ t('common.retry') }}</Button>
    </template>
    <template v-else-if="!codes.length">
      <p role="status">{{ t(status.active ? 'totp.active' : 'totp.inactive') }}</p>
      <p v-if="status.required">{{ t('totp.required') }}</p>
      <template v-if="action">
        <h2 ref="actionTitle" tabindex="-1">{{ t(labels[action]) }}</h2>
        <Button v-if="!useMicrosoftProof && googleAvailable && hasPassword" variant="secondary" @click="useGoogle = !useGoogle; password = ''; passwordTouched = false">
          {{ t(useGoogle ? 'totp.usePassword' : 'totp.useGoogle') }}
        </Button>
        <Button v-if="microsoftAvailable && !useMicrosoftProof" variant="secondary" :busy="busy" @click="startMicrosoft">
          {{ t('microsoft.continue') }}
        </Button>
        <Button v-if="!useMicrosoftProof && useGoogle && googleAvailable && !status.google_reauth_ready" :busy="busy" @click="startGoogle">
          {{ t('totp.useGoogle') }}
        </Button>
        <template v-else-if="hasPassword || status.google_reauth_ready || useMicrosoftProof">
          <form v-if="action === 'setup'" class="totp-first" @submit.prevent="submit()">
            <FormField v-if="!useGoogle && !useMicrosoftProof" :for-id="passwordId" :label="t('totp.password')" :error="passwordError">
              <template #default="{ id, ariaDescribedby, ariaInvalid }">
                <input :id="id" v-model="password" type="password" autocomplete="current-password" required :disabled="busy" :aria-describedby="ariaDescribedby" :aria-invalid="ariaInvalid ? true : undefined">
              </template>
            </FormField>
            <Button type="submit" :busy="busy">{{ t('totp.activate') }}</Button>
          </form>
          <TotpProofForm v-else :busy="busy" @verify="submit">
            <FormField v-if="!useGoogle && !useMicrosoftProof" :for-id="passwordId" :label="t('totp.password')" :error="passwordError">
              <template #default="{ id, ariaDescribedby, ariaInvalid }">
                <input :id="id" v-model="password" type="password" autocomplete="current-password" required :disabled="busy" :aria-describedby="ariaDescribedby" :aria-invalid="ariaInvalid ? true : undefined">
              </template>
            </FormField>
          </TotpProofForm>
        </template>
        <p v-else-if="!microsoftAvailable">{{ t('totp.error.unavailable') }}</p>
        <Button variant="secondary" :disabled="busy" @click="cancel">{{ t('common.cancel') }}</Button>
      </template>
      <template v-else-if="status.setup_pending">
        <p>{{ t('totp.setupMissing') }}</p>
        <Button variant="secondary" :busy="busy" @click="cancel">{{ t('common.cancel') }}</Button>
      </template>
      <template v-else>
        <Button v-for="item in actions" :key="item" variant="secondary" :disabled="busy" @click="pick(item)">
          {{ t(labels[item]) }}
        </Button>
        <NuxtLink v-if="!requiresEnrollment" :to="auth.organizationId ? '/workspace' : '/organization'">{{ t('common.back') }}</NuxtLink>
        <Button v-else variant="secondary" @click="auth.logout().then(() => navigateTo('/login'))">{{ t('common.logout') }}</Button>
      </template>
    </template>
  </EmailVerificationCard>
</template>

<style scoped>
.totp-first { display: grid; gap: var(--space-3); }
</style>
