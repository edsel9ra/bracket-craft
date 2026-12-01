<script setup lang="ts">
defineProps<{ disabled: boolean }>();
const emit = defineEmits<{ change: [organizationId: string] }>();
const auth = useAuthStore();
const { t } = useI18n();

function onChange(event: Event) {
  emit('change', (event.target as HTMLSelectElement).value);
}
</script>

<template>
  <select
    :value="auth.organizationId || ''"
    :disabled="disabled"
    :aria-label="t('workspace.activeOrganization')"
    @change="onChange"
  >
    <option v-for="organization in auth.organizations" :key="organization.id" :value="organization.id">
      {{ organization.name }} ({{ organization.slug }})
    </option>
  </select>
</template>
