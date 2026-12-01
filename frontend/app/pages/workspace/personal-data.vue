<script setup lang="ts">
import PageHeader from '~/components/ui/PageHeader.vue';
import Surface from '~/components/ui/Surface.vue';
import type { PlayerPrivacyCase, PlayerPrivacyRequest } from '~/composables/usePersonalData';
import { getApiStatus } from '~/utils/api';
import { normalizeOrganizationId } from '~/utils/validation';

definePageMeta({ middleware: 'auth' });

const PAGE_SIZE = 25;
const auth = useAuthStore();
const route = useRoute();
const { t, locale } = useI18n();
const api = usePersonalData();
const { confirm } = useConfirm({ singleFlight: true });
const allowed = computed(() => auth.hasPermission('MANAGE_PERSONAL_DATA_REQUESTS'));
const denied = ref(false);
const rows = ref<PlayerPrivacyCase[]>([]);
const offset = ref(0);
const busy = ref(false);
const error = ref('');
const notice = ref('');
const form = reactive<PlayerPrivacyRequest>({
  player_id: '', purpose: 'export', requester_kind: 'player', identity_accredited: false,
  mandate_accredited: false, recipient_email: '',
});
let generation = 0;
useHead(() => ({ title: `${t('privacy.player.title')} | Bracket Craft` }));

function clearForm() {
  form.player_id = '';
  form.identity_accredited = false;
  form.mandate_accredited = false;
  form.recipient_email = '';
}

function clear() {
  generation++;
  clearForm();
  rows.value = [];
  offset.value = 0;
  busy.value = false;
  error.value = '';
  notice.value = '';
  denied.value = false;
}

async function run(task: (current: () => boolean) => Promise<void>) {
  if (!allowed.value || denied.value || busy.value) return;
  const start = generation;
  const current = () => start === generation && allowed.value;
  busy.value = true;
  error.value = '';
  notice.value = '';
  try {
    await task(current);
  } catch (cause) {
    if (!current()) return;
    if ([401, 403, 404].includes(getApiStatus(cause))) {
      try {
        await readPage(current, offset.value);
      } catch (refreshCause) {
        if (!current()) return;
        if ([401, 403, 404].includes(getApiStatus(refreshCause))) {
          clear();
          denied.value = true;
          return;
        }
      }
    }
    if (current()) error.value = t('privacy.player.error');
  } finally {
    if (current()) busy.value = false;
  }
}

async function readPage(current: () => boolean, next: number) {
  const page = await api.listPlayer(next);
  if (current()) {
    rows.value = page;
    offset.value = next;
  }
}

const refresh = (next = offset.value) => run(current => readPage(current, next));

onMounted(() => {
  form.player_id = normalizeOrganizationId(route.query.player) ?? '';
  void refresh();
});
watch([() => auth.organizationId, () => auth.sessionVersion, allowed], () => {
  clear();
  void refresh();
}, { flush: 'sync' });
onBeforeUnmount(clear);

async function open() {
  const player = normalizeOrganizationId(form.player_id);
  if (!player) {
    error.value = t('privacy.player.invalidPlayer');
    return;
  }
  await run(async current => {
    await api.openPlayer({
      ...form, player_id: player,
      recipient_email: form.purpose === 'export' ? form.recipient_email : undefined,
      mandate_accredited: form.requester_kind === 'representative' && form.mandate_accredited,
    });
    if (!current()) return;
    clearForm();
    await readPage(current, 0);
    if (current()) notice.value = t('privacy.player.opened');
  });
}

async function resolveCase(row: PlayerPrivacyCase, action: 'erase' | 'revoke') {
  if (busy.value || denied.value || !allowed.value) return;
  const start = generation;
  const title = t(`privacy.player.${action}`);
  const target = t('privacy.player.target', { name: `${row.first_name} ${row.last_name}`, id: row.player_id });
  const message = `${target} ${t(`privacy.player.confirm.${action}`)}`;
  if (!await confirm({ title, message, confirmLabel: title, tone: 'danger' }) || generation !== start) return;

  await run(async current => {
    if (action === 'revoke') await api.revokePlayer(row.id);
    else await api.erasePlayer(row.id);
    if (current()) await readPage(current, offset.value);
  });
}

function formatDate(value: string) {
  return new Date(value).toLocaleString(String(locale.value), { dateStyle: 'medium', timeStyle: 'short' });
}
</script>

<template>
  <WorkspaceShell :breadcrumbs="[{ label: t('privacy.player.title') }]">
    <main id="main-content" class="container player-privacy">
      <PageHeader :title="t('privacy.player.title')" />
      <p v-if="!allowed || denied" role="alert">{{ t('privacy.player.denied') }}</p>
      <template v-else>
        <p v-if="error" role="alert">{{ error }}</p>
        <p v-if="notice" role="status">{{ notice }}</p>
        <p v-if="busy" role="status">{{ t('privacy.working') }}</p>
        <Surface as="section">
          <h2>{{ t('privacy.player.open') }}</h2>
          <p>{{ t('privacy.player.accreditation') }}</p>
          <form class="player-privacy" @submit.prevent="open">
            <label>{{ t('privacy.player.id') }} <input v-model.trim="form.player_id" required maxlength="36" autocomplete="off"></label>
            <label>{{ t('privacy.player.purpose') }}
              <select v-model="form.purpose">
                <option value="export">{{ t('privacy.player.purpose.export') }}</option>
                <option value="erasure">{{ t('privacy.player.purpose.erasure') }}</option>
              </select>
            </label>
            <label>{{ t('privacy.player.requester') }}
              <select v-model="form.requester_kind">
                <option value="player">{{ t('privacy.player.kind.player') }}</option>
                <option value="representative">{{ t('privacy.player.kind.representative') }}</option>
              </select>
            </label>
            <label v-if="form.purpose === 'export'">
              {{ t('privacy.player.email') }} <input v-model.trim="form.recipient_email" type="email" maxlength="254" autocomplete="off" required>
            </label>
            <label><input v-model="form.identity_accredited" type="checkbox" required> {{ t('privacy.player.identity') }}</label>
            <label v-if="form.requester_kind === 'representative'">
              <input v-model="form.mandate_accredited" type="checkbox" required> {{ t('privacy.player.mandate') }}
            </label>
            <button type="submit" class="button-primary" :disabled="busy">{{ t('privacy.player.open') }}</button>
          </form>
        </Surface>
        <section class="player-privacy">
          <h2>{{ t('privacy.player.queue') }}</h2>
          <p>{{ t('privacy.player.retention') }}</p>
          <p v-if="!rows.length && !busy && !error">{{ t('privacy.player.empty') }}</p>
          <button v-if="error && !rows.length" type="button" class="button-secondary" :disabled="busy" @click="refresh()">{{ t('privacy.retry') }}</button>
          <Surface v-for="row in rows" :key="row.id" as="article">
            <h3>{{ row.first_name }} {{ row.last_name }} · {{ t(`privacy.player.purpose.${row.purpose}`) }}</h3>
            <p class="player-reference">{{ t('privacy.player.reference', { id: row.player_id }) }}</p>
            <p>{{ t(`privacy.player.status.${row.status}`) }} · {{ t(`privacy.player.kind.${row.requester_kind}`) }}</p>
            <p>{{ t('privacy.player.expiry', { date: formatDate(row.expires_at) }) }}</p>
            <div class="privacy-buttons">
              <button v-if="row.purpose === 'erasure' && row.status === 'pending'" type="button" class="button-secondary" :disabled="busy" @click="resolveCase(row, 'erase')">{{ t('privacy.player.erase') }}</button>
              <button v-if="row.status === 'pending' || row.status === 'authorized'" type="button" class="button-secondary" :disabled="busy" @click="resolveCase(row, 'revoke')">{{ t('privacy.player.revoke') }}</button>
            </div>
          </Surface>
          <div class="privacy-buttons">
            <button v-if="offset" type="button" class="button-secondary" :disabled="busy" @click="refresh(offset - PAGE_SIZE)">{{ t('privacy.player.previous') }}</button>
            <button v-if="rows.length === PAGE_SIZE" type="button" class="button-secondary" :disabled="busy" @click="refresh(offset + PAGE_SIZE)">{{ t('privacy.player.next') }}</button>
          </div>
        </section>
      </template>
    </main>
  </WorkspaceShell>
</template>

<style scoped>
.player-privacy { display: grid; gap: var(--space-4); padding-block: var(--space-4); }
.privacy-buttons { display: flex; flex-wrap: wrap; gap: var(--space-2); }
.player-reference { overflow-wrap: anywhere; }
form label { display: block; }
form input:not([type='checkbox']), form select { display: block; width: 100%; }
</style>
