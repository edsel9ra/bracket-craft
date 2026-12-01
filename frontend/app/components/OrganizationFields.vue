<script setup lang="ts">
import FormField from '~/components/ui/FormField.vue';
import { normalizeOrganizationSlug } from '~/utils/organizationCreation';

defineProps<{ nameError: string | null; slugError: string | null }>();
const name = defineModel<string>('name', { required: true });
const slug = defineModel<string>('slug', { required: true });
const { t } = useI18n();

function updateSlug(event: Event, trimTrailing: boolean) {
  const input = event.target as HTMLInputElement;
  const normalized = normalizeOrganizationSlug(input.value, { trimTrailing });
  if (input.value !== normalized) input.value = normalized;
  slug.value = normalized;
}
</script>

<template>
  <FormField :label="t('organization.name')" :error="nameError" for-id="organization-name">
    <template #default="{ id, ariaDescribedby, ariaInvalid }">
      <input
        :id="id" v-model="name" type="text" autocomplete="organization" minlength="2" maxlength="100"
        required :aria-invalid="ariaInvalid ? true : undefined" :aria-describedby="ariaDescribedby"
      />
    </template>
  </FormField>
  <FormField :label="t('organization.slug')" :error="slugError" for-id="organization-slug" :hint="t('organization.slugHelp')">
    <template #default="{ id, ariaDescribedby, ariaInvalid }">
      <input
        :id="id" :value="slug" type="text" pattern="[a-z0-9\-]+" minlength="2" maxlength="100"
        autocomplete="off" autocapitalize="none" spellcheck="false" required
        :aria-invalid="ariaInvalid ? true : undefined" :aria-describedby="ariaDescribedby"
        @input="updateSlug($event, false)" @blur="updateSlug($event, true)"
      />
    </template>
  </FormField>
</template>

<style scoped>
input { width: 100%; padding: var(--space-3) var(--space-4); border: 1px solid var(--color-line); border-radius: var(--radius-sm); background: color-mix(in srgb, var(--color-canvas) 72%, transparent); color: var(--color-ink); }
input:hover { border-color: var(--color-muted); }
input:focus { border-color: var(--color-accent); box-shadow: 0 0 0 4px var(--accent-glow); }
</style>
