<script setup lang="ts">
import EmailVerificationCard from '~/components/EmailVerificationCard.vue';
import OrganizationFields from '~/components/OrganizationFields.vue';
import Button from '~/components/ui/Button.vue';
import type { OrganizationSummary } from '~/stores/auth';
import { getApiCode, getApiStatus } from '~/utils/api';
import { normalizeOrganizationSlug, organizationCreationErrorKey } from '~/utils/organizationCreation';

definePageMeta({ path: '/organization/new', middleware: ['session'] });

const auth = useAuthStore();
const { request } = useApi();
const { t } = useI18n();
const { switchingOrganization, organizationError, switchOrganization } = useOrganizationSwitch();
useHead(() => ({ title: `${t('organization.additional.title')} | Bracket Craft` }));
const name = ref('');
const slug = ref('');
const touched = ref(false);
const submitting = ref(false);
const loading = ref(!auth.organizations.length);
const eligible = ref(auth.organizations.length > 0);
const created = shallowRef<OrganizationSummary | null>(null);
const error = ref<string | null>(null);
const alert = useTemplateRef<HTMLElement>('alert');
const nameError = computed(() => touched.value && name.value.trim().length < 2 ? t('validation.minLength', { min: 2 }) : null);
const normalizedSlug = computed(() => normalizeOrganizationSlug(slug.value));
const slugError = computed(() => touched.value && normalizedSlug.value.length < 2 ? t('validation.minLength', { min: 2 }) : null);
let disposed = false;
onBeforeUnmount(() => { disposed = true; });

async function showError(message: string) {
  error.value = message;
  await nextTick();
  alert.value?.focus();
}

onMounted(async () => {
  if (!auth.organizations.length) {
    try {
      eligible.value = (await request<OrganizationSummary[]>('/organizations')).length > 0;
      if (!eligible.value) await showError(t('organization.additional.ineligible'));
    } catch {
      await showError(t('organization.additional.unavailable'));
    } finally {
      loading.value = false;
    }
  }
});

async function submit() {
  if (submitting.value || created.value || !eligible.value) return;
  touched.value = true;
  if (nameError.value || slugError.value) return;
  error.value = null;
  submitting.value = true;
  const version = auth.sessionVersion;
  try {
    const organization = await request<OrganizationSummary>('/organizations/additional', {
      method: 'POST', body: { name: name.value.trim(), slug: normalizedSlug.value },
    });
    if (disposed || auth.sessionVersion !== version) return;
    created.value = organization;
    await auth.refreshOrganizationList(organization).catch(() => undefined);
    if (!disposed && auth.sessionVersion === version) await openCreated();
  } catch (cause) {
    const status = getApiStatus(cause);
    const key = status === 0 ? 'organization.additional.unavailable' : organizationCreationErrorKey(getApiCode(cause), status, true);
    await showError(t(key));
  } finally {
    submitting.value = false;
  }
}

async function openCreated() {
  if (!created.value || switchingOrganization.value) return;
  error.value = null;
  const opened = await switchOrganization(created.value.id, { openCurrent: true }).catch(() => false);
  if (!opened && !disposed) {
    await showError(organizationError.value ?? t('organization.additional.openError'));
  }
}
</script>

<template>
  <EmailVerificationCard :title="t('organization.additional.title')">
    <p>{{ t('organization.additional.description') }}</p>
    <p v-if="error" ref="alert" class="field-error" role="alert" tabindex="-1">{{ error }}</p>
    <p v-if="loading" role="status">{{ t('common.loading') }}</p>
    <template v-else-if="created">
      <p role="status">{{ t('organization.additional.created') }}</p>
      <Button variant="primary" type="button" :disabled="submitting || switchingOrganization" @click="openCreated">
        {{ t('organization.additional.open') }}
      </Button>
    </template>
    <form v-else-if="eligible" class="fields" :aria-busy="submitting" novalidate @submit.prevent="submit">
      <OrganizationFields v-model:name="name" v-model:slug="slug" :name-error="nameError" :slug-error="slugError" />
      <Button variant="primary" type="submit" :disabled="submitting">
        {{ submitting ? t('organization.creating') : t('organization.create') }}
      </Button>
    </form>
    <NuxtLink :to="auth.organizationId ? '/workspace' : '/organization'">{{ t('common.back') }}</NuxtLink>
  </EmailVerificationCard>
</template>

<style scoped>
.fields { display: grid; gap: var(--space-4); }
</style>
