<script setup lang="ts">
import ConfirmDialog from '~/components/ui/ConfirmDialog.vue';
import PublicPreferences from '~/components/PublicPreferences.vue';
import { isPublicPreferencesRoute } from '~/utils/accountPreferences';
import { describeTheme } from '~/utils/theme';
const route = useRoute();
const { publicView } = usePreferencePresentation();
watch(() => route.path, (path) => { publicView.value = isPublicPreferencesRoute(path); }, { immediate: true, flush: 'sync' });
if (import.meta.client) startAccountPreferences();
const { preference } = useTheme();
useHead(() => describeTheme(preference.value));
const { locale, t } = useI18n();
useHead(() => ({ htmlAttrs: { lang: locale.value } }));
const isWorkspaceRoute = computed(() => (
  route.path === '/admin'
  || route.path.startsWith('/admin/')
  || route.path === '/workspace'
  || route.path.startsWith('/workspace/')
));
</script>

<template>
  <a class="skip-link" href="#main-content">{{ t('common.skip') }}</a>
  <nav v-if="!isWorkspaceRoute" :aria-label="t('common.preferencesNavigation')">
    <PublicPreferences :local-only="publicView" />
  </nav>
  <NuxtLoadingIndicator color="var(--color-accent)" :height="3" :throttle="160" />
  <NuxtPage :transition="{ name: 'page', mode: 'out-in' }" />
  <ConfirmDialog />
</template>
