<script setup lang="ts">
import Surface from '~/components/ui/Surface.vue';
import { getApiStatus } from '~/utils/api';
import { saveExportFile } from '~/utils/exportDownload';
import { normalizeOrganizationId } from '~/utils/validation';

const { t } = useI18n();
const api = usePersonalData();
const id = ref('');
const code = ref('');
const token = ref('');
const error = ref('');
const busy = ref(false);
let generation = 0;

useHead(() => ({
  title: `${t('privacy.delivery.title')} | Bracket Craft`,
  meta: [{ name: 'robots', content: 'noindex' }, { name: 'referrer', content: 'no-referrer' }],
}));

function clear() {
  generation++;
  id.value = '';
  code.value = '';
  token.value = '';
  error.value = '';
  busy.value = false;
}
onBeforeUnmount(clear);

async function process(download: boolean) {
  const caseId = normalizeOrganizationId(id.value);
  if (!caseId) {
    error.value = t('privacy.delivery.invalidCase');
    return;
  }
  if (busy.value) return;
  const current = generation;
  busy.value = true;
  error.value = '';
  try {
    if (download) {
      const file = await api.downloadPlayer(caseId, token.value);
      if (generation === current) saveExportFile(file, file.type === 'application/zip' ? 'personal-data.zip' : 'personal-data.json');
    } else {
      const result = await api.redeemPlayer(caseId, code.value);
      if (generation === current) token.value = result.token;
    }
  } catch (cause) {
    if (generation !== current) return;
    if (getApiStatus(cause) === 404) {
      token.value = '';
      error.value = t('privacy.expired');
    } else {
      error.value = t('privacy.player.error');
    }
  } finally {
    if (generation === current) {
      code.value = '';
      busy.value = false;
    }
  }
}
</script>

<template>
  <main id="main-content" class="delivery-shell">
    <Surface as="section" class="delivery-card">
      <h1>{{ t('privacy.delivery.title') }}</h1>
      <p>{{ t('privacy.delivery.intro') }}</p>
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-if="busy" role="status">{{ t('privacy.working') }}</p>
      <form v-if="!token" class="delivery-form" @submit.prevent="process(false)">
        <label>{{ t('privacy.delivery.case') }} <input v-model.trim="id" maxlength="36" autocomplete="off" required></label>
        <label>{{ t('privacy.delivery.code') }}
          <input v-model.trim="code" type="password" minlength="43" maxlength="43" autocomplete="one-time-code" required>
        </label>
        <button class="button-primary" type="submit" :disabled="busy">{{ t('privacy.continue') }}</button>
      </form>
      <template v-else>
        <p role="status">{{ t('privacy.delivery.ready') }}</p>
        <button class="button-primary" type="button" :disabled="busy" @click="process(true)">{{ t('privacy.download') }}</button>
        <button class="button-secondary" type="button" @click="clear">{{ t('privacy.delivery.close') }}</button>
      </template>
    </Surface>
  </main>
</template>

<style scoped>
.delivery-shell { min-height: 100vh; display: grid; place-items: start center; padding: var(--space-5); }
.delivery-card, .delivery-form { display: grid; gap: var(--space-4); width: min(100%, 40rem); }
label { display: grid; gap: var(--space-2); }
</style>
